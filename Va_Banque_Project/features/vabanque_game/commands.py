from __future__ import annotations

from dataclasses import replace
import time
from typing import Any
from uuid import uuid4

from features.vabanque_game.state import (
    ANSWER_SECONDS,
    BUZZ_SECONDS,
    PLAYER_INDICES,
    SOUND_DURATION_SECONDS,
    AnswerResult,
    GameState,
    QuizCategory,
    QuizQuestion,
    QuestionHistoryEntry,
    Team,
    initial_game_state,
    question_for_game_state,
    questions_for_game_state,
)


class InvalidGameCommand(ValueError):
    pass


def _required_string(payload: dict[str, Any], key: str) -> str:
    value = payload.get(key)
    if not isinstance(value, str) or not value:
        raise InvalidGameCommand(f"Command requires a non-empty {key}.")
    return value


def _required_int(payload: dict[str, Any], key: str) -> int:
    value = payload.get(key)
    if isinstance(value, bool) or not isinstance(value, int):
        raise InvalidGameCommand(f"Command requires a whole-number {key}.")
    return value


def _required_quiz_categories(
    payload: dict[str, Any],
) -> tuple[QuizCategory, ...]:
    categories = payload.get("quiz_categories")
    if not isinstance(categories, list) or len(categories) != 6:
        raise InvalidGameCommand(
            "Select exactly six categories from the saved inventory."
        )

    selected_categories: list[QuizCategory] = []
    seen_record_ids: set[int] = set()
    for category in categories:
        if not isinstance(category, dict):
            raise InvalidGameCommand(
                "The saved category selection is invalid."
            )
        record_id = category.get("source_record_id")
        name = category.get("category")
        hierarchy = category.get("level_1_hierarchy")
        questions = category.get("questions")
        if (
            isinstance(record_id, bool)
            or not isinstance(record_id, int)
            or record_id < 1
            or record_id in seen_record_ids
        ):
            raise InvalidGameCommand(
                "Selected saved categories must have unique record IDs."
            )
        if not isinstance(name, str) or not name.strip():
            raise InvalidGameCommand(
                "Every selected saved category must have a name."
            )
        if not isinstance(hierarchy, str) or not hierarchy.strip():
            raise InvalidGameCommand(
                "Every selected saved category must have a hierarchy."
            )
        if not isinstance(questions, list) or len(questions) != 5:
            raise InvalidGameCommand(
                "Each selected category must contain exactly five questions."
            )

        selected_questions: list[QuizQuestion] = []
        for question in questions:
            if not isinstance(question, dict):
                raise InvalidGameCommand(
                    "A selected category contains an invalid question."
                )
            clue = question.get("clue")
            answer = question.get("answer")
            if not isinstance(clue, str) or not clue.strip():
                raise InvalidGameCommand(
                    "Each selected question must contain a clue."
                )
            if not isinstance(answer, str) or not answer.strip():
                raise InvalidGameCommand(
                    "Each selected question must contain an answer."
                )
            selected_questions.append(
                QuizQuestion(clue=clue.strip(), answer=answer.strip())
            )

        selected_categories.append(
            QuizCategory(
                source_record_id=record_id,
                category=name.strip(),
                level_1_hierarchy=hierarchy.strip(),
                questions=tuple(selected_questions),
            )
        )
        seen_record_ids.add(record_id)
    return tuple(selected_categories)


def _require_active_game(game_state: GameState) -> None:
    if game_state.status != "active":
        raise InvalidGameCommand("Start a game before using this command.")


def _require_question(game_state: GameState) -> None:
    if game_state.selected_question_id is None:
        raise InvalidGameCommand("Select a question before using this command.")


def _with_buzz_window(game_state: GameState, started_at: float) -> GameState:
    return replace(
        game_state,
        phase="buzz_open",
        buzzed_player_index=None,
        timer_deadline=started_at + BUZZ_SECONDS + SOUND_DURATION_SECONDS,
        sound_at=started_at + BUZZ_SECONDS,
        sound_event_id=uuid4().hex,
        feedback="Buzzers are open for the remaining players.",
    )


def transition_game_state(
    current: GameState,
    command_type: str,
    payload: dict[str, Any],
    *,
    now: float | None = None,
) -> tuple[GameState, str] | None:
    command_time = time.time() if now is None else now

    if command_type == "START_GAME":
        if current.status == "active":
            raise InvalidGameCommand("A game is already in progress.")
        names = payload.get("team_names")
        if not isinstance(names, list) or len(names) != len(current.teams):
            raise InvalidGameCommand("Provide exactly three team names.")
        normalized_names = tuple(
            name.strip()
            for name in names
            if isinstance(name, str)
        )
        if (
            len(normalized_names) != len(current.teams)
            or any(not name or len(name) > 24 for name in normalized_names)
        ):
            raise InvalidGameCommand(
                "Team names must contain between 1 and 24 characters."
            )
        quiz_categories = _required_quiz_categories(payload)
        started = initial_game_state(state_version=current.state_version)
        teams = tuple(
            Team(team.team_id, name)
            for team, name in zip(started.teams, normalized_names)
        )
        return (
            replace(
                started,
                status="active",
                game_id=uuid4().hex,
                teams=(teams[0], teams[1], teams[2]),
                quiz_categories=quiz_categories,
                used_category_record_ids=tuple(
                    category.source_record_id
                    for category in quiz_categories
                ),
                question_display_full_screen=(
                    current.question_display_full_screen
                ),
                scoreboard_display_full_screen=(
                    current.scoreboard_display_full_screen
                ),
            ),
            "GAME_STARTED",
        )

    if command_type == "START_BOARD_ANIMATION":
        _require_active_game(current)
        if current.selected_question_id is not None:
            raise InvalidGameCommand(
                "Close the active question before starting the board animation."
            )
        if current.board_animation_id is not None:
            raise InvalidGameCommand(
                "The question-board animation has already started."
            )
        return (
            replace(current, board_animation_id=uuid4().hex),
            "BOARD_ANIMATION_STARTED",
        )

    if command_type == "RESET_GAME":
        reset = initial_game_state(state_version=current.state_version)
        return (
            replace(
                reset,
                question_display_full_screen=(
                    current.question_display_full_screen
                ),
                scoreboard_display_full_screen=(
                    current.scoreboard_display_full_screen
                ),
            ),
            "GAME_RESET",
        )

    if command_type == "FINISH_GAME":
        _require_active_game(current)
        if current.selected_question_id is not None:
            raise InvalidGameCommand("Close the active question before ending the game.")
        return (
            replace(
                current,
                status="finished",
                phase="ready",
                timer_deadline=None,
                sound_at=None,
                sound_event_id=None,
                feedback="Game finished.",
            ),
            "GAME_FINISHED",
        )

    if command_type == "SELECT_QUESTION":
        _require_active_game(current)
        if current.selected_question_id is not None:
            raise InvalidGameCommand("Close the active question first.")
        question_id = _required_string(payload, "question_id")
        try:
            question = question_for_game_state(current, question_id)
        except ValueError as error:
            raise InvalidGameCommand(str(error)) from error
        if question.round_number != current.current_round:
            raise InvalidGameCommand("That question belongs to a different round.")
        if question_id in current.used_question_ids:
            raise InvalidGameCommand("That question has already been used.")
        return (
            replace(
                current,
                selected_question_id=question.question_id,
                selected_category=question.category,
                question_text=question.question_text,
                answer_text=question.answer_text,
                question_revealed=True,
                answer_revealed=False,
                phase="reading",
                eligible_player_indices=PLAYER_INDICES,
                buzzed_player_index=None,
                timer_deadline=None,
                sound_at=None,
                sound_event_id=None,
                last_answer_result=None,
                feedback="Read the question aloud, then open the buzzers.",
            ),
            "QUESTION_SELECTED",
        )

    if command_type == "REVEAL_QUESTION":
        _require_active_game(current)
        _require_question(current)
        if current.question_revealed:
            raise InvalidGameCommand("The question is already revealed.")
        return (
            replace(
                current,
                question_revealed=True,
                feedback="Question revealed.",
            ),
            "QUESTION_REVEALED",
        )

    if command_type == "OPEN_BUZZERS":
        _require_active_game(current)
        _require_question(current)
        if not current.question_revealed:
            raise InvalidGameCommand("Reveal the question before opening buzzers.")
        if current.phase != "reading":
            raise InvalidGameCommand("The question is not ready for a buzz window.")
        if not current.eligible_player_indices:
            raise InvalidGameCommand("No players remain eligible to buzz in.")
        return _with_buzz_window(current, command_time), "BUZZERS_OPENED"

    if command_type == "SUBMIT_BUZZ":
        _require_active_game(current)
        player_index = _required_int(payload, "player_index")
        if player_index not in PLAYER_INDICES:
            raise InvalidGameCommand("The buzzer player index must be 0, 1, or 2.")
        if (
            current.phase != "buzz_open"
            or current.timer_deadline is None
            or command_time >= current.timer_deadline
            or player_index not in current.eligible_player_indices
        ):
            raise InvalidGameCommand("The buzz window is closed for that player.")
        return (
            replace(
                current,
                phase="answering",
                eligible_player_indices=tuple(
                    index
                    for index in current.eligible_player_indices
                    if index != player_index
                ),
                buzzed_player_index=player_index,
                timer_deadline=(
                    command_time + ANSWER_SECONDS + SOUND_DURATION_SECONDS
                ),
                sound_at=command_time + ANSWER_SECONDS,
                sound_event_id=uuid4().hex,
                feedback=(
                    f"{current.teams[player_index].name} buzzed in. "
                    "The host is listening for an answer."
                ),
            ),
            "PLAYER_BUZZED",
        )

    if command_type == "TIMER_EXPIRED":
        expected_sound_event_id = payload.get("sound_event_id")
        if (
            current.phase not in {"buzz_open", "answering"}
            or current.timer_deadline is None
            or current.sound_event_id != expected_sound_event_id
            or command_time < current.timer_deadline
        ):
            return None
        if current.phase == "buzz_open":
            feedback = "No player clicked for question."
            event_type = "BUZZ_WINDOW_CLOSED"
            last_answer_result: AnswerResult | None = "no_answer"
        else:
            if current.buzzed_player_index is None:
                raise RuntimeError("The answer timer has no buzzer player.")
            name = current.teams[current.buzzed_player_index].name
            feedback = (
                f"{name}'s answer time expired. "
                "Give the remaining players a chance or close the question."
            )
            event_type = "ANSWER_TIME_EXPIRED"
            last_answer_result = current.last_answer_result
        return (
            replace(
                current,
                phase="awaiting_host",
                timer_deadline=None,
                sound_at=None,
                sound_event_id=None,
                last_answer_result=last_answer_result,
                feedback=feedback,
            ),
            event_type,
        )

    if command_type == "CHANCE_REMAINING":
        _require_active_game(current)
        _require_question(current)
        if current.phase not in {"answering", "awaiting_host"}:
            raise InvalidGameCommand("There is no player answer to judge.")
        if current.buzzed_player_index is None:
            raise InvalidGameCommand("No player has buzzed in on this question.")
        if not current.eligible_player_indices:
            updated = replace(
                current,
                phase="awaiting_host",
                timer_deadline=None,
                sound_at=None,
                sound_event_id=None,
                last_answer_result="incorrect",
                feedback="All three players have had a chance. Close the question.",
            )
            return updated, "CHANCE_EXHAUSTED"
        next_window = _with_buzz_window(
            replace(current, last_answer_result="incorrect"),
            command_time,
        )
        return next_window, "CHANCE_FOR_REMAINING_PLAYERS"

    if command_type in {"REVEAL_ANSWER", "MARK_ANSWER_CORRECT"}:
        _require_active_game(current)
        _require_question(current)
        if not current.question_revealed:
            raise InvalidGameCommand("Reveal the question before its answer.")
        if current.phase not in {"reading", "answering", "awaiting_host"}:
            raise InvalidGameCommand("Wait for the current buzz window to finish.")
        answer_result: AnswerResult | None = (
            "correct" if command_type == "MARK_ANSWER_CORRECT" else None
        )
        if command_type == "MARK_ANSWER_CORRECT" and (
            current.phase != "answering"
            or current.buzzed_player_index is None
        ):
            raise InvalidGameCommand("No player answer is waiting to be judged.")
        return (
            replace(
                current,
                answer_revealed=True,
                phase="awaiting_host",
                timer_deadline=None,
                sound_at=None,
                sound_event_id=None,
                last_answer_result=answer_result or current.last_answer_result,
                feedback=(
                    "Correct answer. Close the question when ready."
                    if answer_result
                    else "Answer revealed."
                ),
            ),
            (
                "ANSWER_REVEALED"
                if command_type == "REVEAL_ANSWER"
                else "ANSWER_MARKED_CORRECT"
            ),
        )

    if command_type == "CLOSE_QUESTION":
        _require_active_game(current)
        _require_question(current)
        if current.phase != "awaiting_host":
            raise InvalidGameCommand("The active question is not ready to close.")
        question = question_for_game_state(
            current,
            current.selected_question_id or "",
        )
        result = current.last_answer_result or (
            "no_answer" if current.buzzed_player_index is None else "incorrect"
        )
        return (
            replace(
                current,
                question_history=(
                    *current.question_history,
                    QuestionHistoryEntry(
                        question_id=question.question_id,
                        round_number=current.current_round,
                        category=question.category,
                        label=question.label,
                        result=result,
                        closed_at=command_time,
                    ),
                ),
                used_question_ids=(
                    *current.used_question_ids,
                    question.question_id,
                ),
                selected_question_id=None,
                selected_category=None,
                question_text="",
                answer_text="",
                question_revealed=False,
                answer_revealed=False,
                phase="ready",
                eligible_player_indices=PLAYER_INDICES,
                buzzed_player_index=None,
                timer_deadline=None,
                sound_at=None,
                sound_event_id=None,
                feedback="Question closed. Choose the next question.",
            ),
            "QUESTION_CLOSED",
        )

    if command_type in {"UPDATE_SCORE", "ADJUST_SCORE"}:
        _require_active_game(current)
        team_index = _required_int(payload, "team_index")
        if team_index not in PLAYER_INDICES:
            raise InvalidGameCommand("Team index must be 0, 1, or 2.")
        teams = list(current.teams)
        if command_type == "UPDATE_SCORE":
            score = _required_int(payload, "score")
        else:
            delta = _required_int(payload, "delta")
            score = teams[team_index].score + delta
        teams[team_index] = replace(teams[team_index], score=score)
        return (
            replace(
                current,
                teams=(teams[0], teams[1], teams[2]),
                feedback=f"{teams[team_index].name}'s score updated.",
            ),
            "SCORE_UPDATED",
        )

    if command_type == "CHANGE_ROUND":
        _require_active_game(current)
        if current.selected_question_id is not None:
            raise InvalidGameCommand("Close the active question first.")
        if any(
            question.question_id not in current.used_question_ids
            for question in questions_for_game_state(current)
        ):
            raise InvalidGameCommand(
                "Finish the current board before starting the next round."
            )
        quiz_categories = _required_quiz_categories(payload)
        used_record_ids = set(current.used_category_record_ids)
        if any(
            category.source_record_id in used_record_ids
            for category in quiz_categories
        ):
            raise InvalidGameCommand(
                "Choose six saved categories not used in previous rounds."
            )
        next_round = current.current_round + 1
        return (
            replace(
                current,
                current_round=next_round,
                quiz_categories=quiz_categories,
                used_category_record_ids=(
                    *current.used_category_record_ids,
                    *(
                        category.source_record_id
                        for category in quiz_categories
                    ),
                ),
                feedback=(
                    f"Round {next_round} started with new categories."
                ),
            ),
            "ROUND_CHANGED",
        )

    if command_type == "SET_DISPLAY_MODE":
        display = _required_string(payload, "display")
        full_screen = payload.get("full_screen")
        if display not in {"question", "scoreboard"}:
            raise InvalidGameCommand("Unknown display mode.")
        if not isinstance(full_screen, bool):
            raise InvalidGameCommand("The full_screen option must be a boolean.")
        field_name = (
            "question_display_full_screen"
            if display == "question"
            else "scoreboard_display_full_screen"
        )
        if getattr(current, field_name) == full_screen:
            return None
        return replace(current, **{field_name: full_screen}), "DISPLAY_MODE_CHANGED"

    raise InvalidGameCommand(f"Unknown game command: {command_type}")
