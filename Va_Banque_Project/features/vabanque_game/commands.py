from __future__ import annotations

from dataclasses import replace
import math
import random
import time
from typing import Any, Literal
from uuid import uuid4

from features.vabanque_engine.saved_categories import leaf_category_name
from features.vabanque_game.state import (
    ANSWER_SECONDS,
    BUZZ_SECONDS,
    BUZZER_KEY_PLAYER_MAP,
    FINAL_ANSWER_SECONDS,
    FINAL_QUESTION_ID,
    PLAYER_INDICES,
    PREMIA_ROW_DEFAULT_WEIGHTS,
    SOUND_DURATION_SECONDS,
    AnswerResult,
    FinalWagerSnapshot,
    GameState,
    QuizCategory,
    QuizQuestion,
    animation_font_size_bounds,
    host_display_size_bounds,
    premia_wager_limit,
    QuestionHistoryEntry,
    ScoreChange,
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
    *,
    key: str = "quiz_categories",
    expected_count: int = 6,
) -> tuple[QuizCategory, ...]:
    categories = payload.get(key)
    category_label = "category" if expected_count == 1 else "categories"
    count_label = "six" if expected_count == 6 else str(expected_count)
    if (
        not isinstance(categories, list)
        or len(categories) != expected_count
    ):
        raise InvalidGameCommand(
            f"Select exactly {count_label} {category_label} for the quiz."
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
            or record_id == 0
            or record_id in seen_record_ids
        ):
            raise InvalidGameCommand(
                "Selected categories must have unique nonzero record IDs."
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
                category=leaf_category_name(name.strip()),
                level_1_hierarchy=hierarchy.strip(),
                questions=tuple(selected_questions),
            )
        )
        seen_record_ids.add(record_id)
    return tuple(selected_categories)


def _required_premia_row_weights(
    payload: dict[str, Any],
) -> tuple[float, float, float, float, float]:
    weights = payload.get(
        "premia_row_weights",
        PREMIA_ROW_DEFAULT_WEIGHTS,
    )
    if (
        not isinstance(weights, (list, tuple))
        or len(weights) != len(PREMIA_ROW_DEFAULT_WEIGHTS)
        or any(
            isinstance(weight, bool)
            or not isinstance(weight, (int, float))
            or not math.isfinite(float(weight))
            or not 0 <= float(weight) <= 1
            for weight in weights
        )
    ):
        raise InvalidGameCommand(
            "Premia question probabilities must contain five values from 0 to 1."
        )
    normalized_weights = tuple(float(weight) for weight in weights)
    if not math.isclose(
        sum(normalized_weights),
        1.0,
        rel_tol=0.0,
        abs_tol=1e-6,
    ):
        raise InvalidGameCommand(
            "Premia question probabilities must add up to 100%."
        )
    return normalized_weights


def _draw_premia_question_ids(
    round_number: int,
    weights: tuple[float, float, float, float, float],
) -> tuple[str, ...]:
    if round_number not in {1, 2}:
        return ()
    available_cells = [
        (category_number, question_number)
        for category_number in range(1, 7)
        for question_number in range(1, 6)
    ]
    selected_cells: list[tuple[int, int]] = []
    for _ in range(round_number):
        selected_cell = random.choices(
            available_cells,
            weights=[
                weights[question_number - 1]
                for _, question_number in available_cells
            ],
            k=1,
        )[0]
        selected_cells.append(selected_cell)
        available_cells.remove(selected_cell)
    return tuple(
        f"round_{round_number}_category_{category_number}_"
        f"question_{question_number}"
        for category_number, question_number in selected_cells
    )


def _require_active_game(game_state: GameState) -> None:
    if game_state.status != "active":
        raise InvalidGameCommand("Start a game before using this command.")


def _require_question(game_state: GameState) -> None:
    if game_state.selected_question_id is None:
        raise InvalidGameCommand("Select a question before using this command.")


def _require_round_complete(
    game_state: GameState,
    round_number: int,
) -> None:
    if game_state.selected_question_id is not None:
        raise InvalidGameCommand("Close the active question first.")
    questions = questions_for_game_state(game_state, round_number)
    if not questions or any(
        question.question_id not in game_state.used_question_ids
        for question in questions
    ):
        raise InvalidGameCommand(
            f"Finish Round {round_number} before starting the next stage."
        )


def _require_premia_question(game_state: GameState) -> None:
    _require_question(game_state)
    if not game_state.is_premia_question:
        raise InvalidGameCommand("The selected question is not a Premia question.")


def _premia_wager_limit(game_state: GameState) -> int:
    if game_state.premia_player_index is None:
        raise InvalidGameCommand("Select the Premia player first.")
    return premia_wager_limit(game_state)


def _with_buzz_window(game_state: GameState, started_at: float) -> GameState:
    return replace(
        game_state,
        phase="buzz_open",
        buzzer_state="OPEN",
        buzzed_player_index=None,
        timer_deadline=started_at + BUZZ_SECONDS + SOUND_DURATION_SECONDS,
        sound_at=started_at + BUZZ_SECONDS,
        sound_event_id=uuid4().hex,
        sound_kind="timer",
        feedback="Buzzers are open for the remaining players.",
    )


def _with_score_change(
    game_state: GameState,
    team_index: int,
    delta: int,
    *,
    source: Literal["question", "premia", "final", "manual"] = "manual",
) -> GameState:
    teams = list(game_state.teams)
    team = teams[team_index]
    teams[team_index] = replace(team, score=team.score + delta)
    return replace(
        game_state,
        teams=(teams[0], teams[1], teams[2]),
        score_history=(
            *game_state.score_history,
            ScoreChange(
                question_id=game_state.selected_question_id,
                team_index=team_index,
                delta=delta,
                source=source,
            ),
        ),
        feedback=f"{team.name}'s score changed by {delta:+,} points.",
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
        round_2_categories = _required_quiz_categories(
            payload,
            key="round_2_categories",
        )
        final_category = _required_quiz_categories(
            payload,
            key="final_category",
            expected_count=1,
        )[0]
        final_question_number = payload.get("final_question_number")
        if (
            isinstance(final_question_number, bool)
            or not isinstance(final_question_number, int)
            or not 1 <= final_question_number <= 5
        ):
            raise InvalidGameCommand(
                "Choose a Final question from 1 to 5."
            )
        round_2_excludes_roots = payload.get(
            "round_2_excludes_roots",
            False,
        )
        if not isinstance(round_2_excludes_roots, bool):
            raise InvalidGameCommand(
                "Round 2 root exclusion must be a boolean."
            )
        if round_2_excludes_roots:
            first_round_roots = {
                category.level_1_hierarchy.casefold()
                for category in quiz_categories
            }
            if any(
                category.level_1_hierarchy.casefold() in first_round_roots
                for category in round_2_categories
            ):
                raise InvalidGameCommand(
                    "Round 2 categories cannot use a Round 1 Level 1 category."
                )
        selected_record_ids = [
            category.source_record_id
            for category in (*quiz_categories, *round_2_categories)
        ]
        if final_category.source_record_id in selected_record_ids:
            raise InvalidGameCommand(
                "The Final category must be different from the round categories."
            )
        if len(set(selected_record_ids)) != len(selected_record_ids):
            raise InvalidGameCommand(
                "Round categories must have unique saved category records."
            )
        premia_row_weights = _required_premia_row_weights(payload)
        premia_question_ids = _draw_premia_question_ids(
            1,
            premia_row_weights,
        )
        started = initial_game_state(
            state_version=current.state_version,
            animation_font_settings=current.animation_font_settings,
            host_display_settings=current.host_display_settings,
        )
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
                round_2_categories=round_2_categories,
                final_category=final_category,
                final_question_number=final_question_number,
                used_category_record_ids=tuple(
                    category.source_record_id
                    for category in quiz_categories
                ),
                premia_question_id=premia_question_ids[0],
                additional_premia_question_ids=premia_question_ids[1:],
                premia_row_weights=premia_row_weights,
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
        if current.current_round == 3:
            raise InvalidGameCommand(
                "The question-board animation is not used in the Final."
            )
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

    if command_type == "FINISH_ROUND_FOR_TEST":
        _require_active_game(current)
        if current.current_round not in {1, 2}:
            raise InvalidGameCommand(
                "The test shortcut is available only in Round 1 or Round 2."
            )
        if current.selected_question_id is not None:
            raise InvalidGameCommand("Close the active question first.")
        round_questions = questions_for_game_state(
            current,
            current.current_round,
        )
        if not round_questions:
            raise InvalidGameCommand("The current round has no questions.")
        used = set(current.used_question_ids)
        newly_used_ids = tuple(
            question.question_id
            for question in round_questions
            if question.question_id not in used
        )
        if not newly_used_ids:
            return None
        return (
            replace(
                current,
                used_question_ids=(
                    *current.used_question_ids,
                    *newly_used_ids,
                ),
                feedback=(
                    f"Round {current.current_round} marked complete "
                    "for testing."
                ),
            ),
            "ROUND_FINISHED_FOR_TEST",
        )

    if command_type == "GO_TO_ROUND_2":
        _require_active_game(current)
        if current.current_round != 1:
            raise InvalidGameCommand("Round 2 can only follow Round 1.")
        _require_round_complete(current, 1)
        if len(current.round_2_categories) != 6:
            raise InvalidGameCommand("Round 2 is not configured.")
        round_2_ids = tuple(
            category.source_record_id
            for category in current.round_2_categories
        )
        if any(
            record_id in current.used_category_record_ids
            for record_id in round_2_ids
        ):
            raise InvalidGameCommand(
                "Round 2 categories were already used."
            )
        premia_question_ids = _draw_premia_question_ids(
            2,
            current.premia_row_weights,
        )
        return (
            replace(
                current,
                current_round=2,
                quiz_categories=current.round_2_categories,
                used_category_record_ids=(
                    *current.used_category_record_ids,
                    *round_2_ids,
                ),
                premia_question_id=(
                    premia_question_ids[0]
                    if premia_question_ids
                    else None
                ),
                additional_premia_question_ids=premia_question_ids[1:],
                premia_player_index=None,
                premia_wager=None,
                premia_resolved=False,
                selected_question_id=None,
                selected_category=None,
                question_text="",
                answer_text="",
                question_revealed=False,
                answer_revealed=False,
                phase="ready",
                buzzer_state="CLOSED",
                eligible_player_indices=PLAYER_INDICES,
                buzzed_player_index=None,
                timer_deadline=None,
                sound_at=None,
                sound_event_id=None,
                sound_kind=None,
                board_animation_id=uuid4().hex,
                last_answer_result=None,
                feedback="Round 2 started with its configured categories.",
            ),
            "ROUND_2_STARTED",
        )

    if command_type == "GO_TO_FINAL":
        _require_active_game(current)
        if current.current_round != 2:
            raise InvalidGameCommand("The Final can only follow Round 2.")
        _require_round_complete(current, 2)
        if current.final_category is None:
            raise InvalidGameCommand("The Final category is not configured.")
        if current.final_category.source_record_id in (
            current.used_category_record_ids
        ):
            raise InvalidGameCommand("The Final category was already used.")
        eligible = tuple(
            index
            for index, team in enumerate(current.teams)
            if team.score > 0
        )
        return (
            replace(
                current,
                current_round=3,
                quiz_categories=(),
                used_category_record_ids=(
                    *current.used_category_record_ids,
                    current.final_category.source_record_id,
                ),
                final_category_revealed=False,
                final_answer_revealed=False,
                final_wagers=(None, None, None),
                final_wager_saved_player_indices=(),
                final_wager_history=(),
                final_resolved_player_indices=(),
                selected_question_id=None,
                selected_category=None,
                question_text="",
                answer_text="",
                question_revealed=False,
                answer_revealed=False,
                phase="ready",
                buzzer_state="CLOSED",
                eligible_player_indices=eligible,
                buzzed_player_index=None,
                timer_deadline=None,
                sound_at=None,
                sound_event_id=None,
                sound_kind=None,
                board_animation_id=None,
                last_answer_result=None,
                feedback="Final round. Present the Final category when ready.",
            ),
            "FINAL_STARTED",
        )

    if command_type == "PRESENT_FINAL_CATEGORY":
        _require_active_game(current)
        if current.current_round != 3 or current.final_category is None:
            raise InvalidGameCommand("The Final is not ready.")
        if current.final_category_revealed:
            raise InvalidGameCommand("The Final category is already displayed.")
        return (
            replace(
                current,
                final_category_revealed=True,
                feedback="Final category displayed. Enter each eligible player's wager.",
            ),
            "FINAL_CATEGORY_PRESENTED",
        )

    if command_type == "UPDATE_FINAL_WAGER_DRAFT":
        _require_active_game(current)
        if (
            current.current_round != 3
            or not current.final_category_revealed
            or current.selected_question_id is not None
        ):
            raise InvalidGameCommand(
                "Final wagers can only be edited before displaying the question."
            )
        player_index = _required_int(payload, "player_index")
        if player_index not in current.eligible_player_indices:
            raise InvalidGameCommand("This player is not eligible for the Final.")
        wager = _required_int(payload, "wager")
        maximum_wager = current.teams[player_index].score
        if wager < 0 or wager > maximum_wager:
            raise InvalidGameCommand(
                f"The Final wager must be between 0 and {maximum_wager:,}."
            )
        wagers = list(current.final_wagers)
        saved_players = tuple(
            index
            for index in current.final_wager_saved_player_indices
            if index != player_index
        )
        if (
            wagers[player_index] == wager
            and saved_players == current.final_wager_saved_player_indices
        ):
            return None
        wagers[player_index] = wager
        return (
            replace(
                current,
                final_wagers=(wagers[0], wagers[1], wagers[2]),
                final_wager_saved_player_indices=saved_players,
                final_wager_history=(
                    *current.final_wager_history,
                    FinalWagerSnapshot(
                        wagers=current.final_wagers,
                        saved_player_indices=(
                            current.final_wager_saved_player_indices
                        ),
                    ),
                ),
                feedback=(
                    f"{current.teams[player_index].name}'s Final wager "
                    "updated but not saved."
                ),
            ),
            "FINAL_WAGER_DRAFT_UPDATED",
        )

    if command_type == "SET_FINAL_WAGER":
        _require_active_game(current)
        if current.current_round != 3 or not current.final_category_revealed:
            raise InvalidGameCommand("Present the Final category first.")
        if current.selected_question_id is not None:
            raise InvalidGameCommand(
                "Final wagers cannot be changed after displaying the question."
            )
        player_index = _required_int(payload, "player_index")
        if player_index not in current.eligible_player_indices:
            raise InvalidGameCommand("This player is not eligible for the Final.")
        all_in = payload.get("all_in", False)
        if not isinstance(all_in, bool):
            raise InvalidGameCommand("Final all-in choice must be a boolean.")
        maximum_wager = current.teams[player_index].score
        wager = (
            maximum_wager
            if all_in
            else _required_int(payload, "wager")
        )
        if wager < 0 or wager > maximum_wager:
            raise InvalidGameCommand(
                f"The Final wager must be between 0 and {maximum_wager:,}."
            )
        if (
            current.final_wagers[player_index] == wager
            and player_index in current.final_wager_saved_player_indices
        ):
            return None
        wagers = list(current.final_wagers)
        wagers[player_index] = wager
        saved_players = tuple(
            sorted(
                set(current.final_wager_saved_player_indices)
                | {player_index}
            )
        )
        return (
            replace(
                current,
                final_wagers=(wagers[0], wagers[1], wagers[2]),
                final_wager_saved_player_indices=saved_players,
                final_wager_history=(
                    *current.final_wager_history,
                    FinalWagerSnapshot(
                        wagers=current.final_wagers,
                        saved_player_indices=(
                            current.final_wager_saved_player_indices
                        ),
                    ),
                ),
                feedback=(
                    f"{current.teams[player_index].name}'s Final wager saved."
                ),
            ),
            "FINAL_WAGER_SET",
        )

    if command_type == "DISPLAY_FINAL_QUESTION":
        _require_active_game(current)
        if (
            current.current_round != 3
            or current.final_category is None
            or current.final_question_number is None
            or not current.final_category_revealed
        ):
            raise InvalidGameCommand(
                "Present the Final category before displaying the question."
            )
        if any(
            current.final_wagers[index] is None
            or index not in current.final_wager_saved_player_indices
            for index in current.eligible_player_indices
        ):
            raise InvalidGameCommand(
                "Set a wager for every eligible player before displaying the question."
            )
        if current.selected_question_id is not None:
            raise InvalidGameCommand("The Final question is already displayed.")
        return (
            replace(
                current,
                selected_question_id=FINAL_QUESTION_ID,
                selected_category=current.final_category.category,
                question_text=current.final_category.questions[
                    current.final_question_number - 1
                ].clue,
                answer_text=current.final_category.questions[
                    current.final_question_number - 1
                ].answer,
                question_revealed=True,
                answer_revealed=False,
                phase="answering",
                buzzer_state="LOCKED",
                eligible_player_indices=current.eligible_player_indices,
                buzzed_player_index=None,
                timer_deadline=(
                    command_time
                    + FINAL_ANSWER_SECONDS
                    + SOUND_DURATION_SECONDS
                ),
                sound_at=command_time + FINAL_ANSWER_SECONDS,
                sound_event_id=uuid4().hex,
                sound_kind="timer",
                last_answer_result=None,
                feedback="Final question displayed. Players have 30 seconds to answer.",
            ),
            "FINAL_QUESTION_DISPLAYED",
        )

    if command_type == "REVEAL_FINAL_ANSWER":
        _require_active_game(current)
        if (
            current.current_round != 3
            or current.selected_question_id != FINAL_QUESTION_ID
            or current.phase != "awaiting_host"
        ):
            raise InvalidGameCommand(
                "Wait for Final answer time to finish before revealing the answer."
            )
        if current.final_answer_revealed:
            raise InvalidGameCommand("The Final answer is already revealed.")
        finished_without_players = not current.eligible_player_indices
        final_question = question_for_game_state(
            current,
            FINAL_QUESTION_ID,
        )
        updated = replace(
            current,
            answer_revealed=True,
            final_answer_revealed=True,
            used_question_ids=(
                *current.used_question_ids,
                FINAL_QUESTION_ID,
            ),
            status="finished" if finished_without_players else current.status,
            phase="awaiting_host",
            feedback=(
                "No players qualified for the Final. Game finished."
                if finished_without_players
                else f"Final answer: {final_question.answer_text}"
            ),
        )
        return updated, "FINAL_ANSWER_REVEALED"

    if command_type == "RESOLVE_FINAL_WAGER":
        _require_active_game(current)
        if (
            current.current_round != 3
            or current.selected_question_id != FINAL_QUESTION_ID
            or not current.final_answer_revealed
        ):
            raise InvalidGameCommand(
                "Reveal the Final answer before resolving wagers."
            )
        player_index = _required_int(payload, "player_index")
        if player_index not in current.eligible_player_indices:
            raise InvalidGameCommand("This player is not eligible for the Final.")
        if player_index in current.final_resolved_player_indices:
            raise InvalidGameCommand("This player's Final wager is already resolved.")
        wager = current.final_wagers[player_index]
        if wager is None:
            raise InvalidGameCommand("Set this player's Final wager first.")
        result = _required_string(payload, "result")
        if result not in {"award", "deduct"}:
            raise InvalidGameCommand("Final result must be award or deduct.")
        delta = wager if result == "award" else -wager
        scored = (
            _with_score_change(
                current,
                player_index,
                delta,
                source="final",
            )
            if delta
            else current
        )
        resolved = (
            *current.final_resolved_player_indices,
            player_index,
        )
        game_finished = set(resolved) == set(current.eligible_player_indices)
        final_question = question_for_game_state(
            current,
            FINAL_QUESTION_ID,
        )
        return (
            replace(
                scored,
                final_resolved_player_indices=resolved,
                status="finished" if game_finished else scored.status,
                feedback=(
                    f"{current.teams[player_index].name}: {result} "
                    f"{wager:,} Final points."
                    + (
                        " Game finished."
                        if game_finished
                        else " Resolve the remaining players' wagers."
                    )
                ),
                question_history=(
                    (
                        *scored.question_history,
                        QuestionHistoryEntry(
                            question_id=FINAL_QUESTION_ID,
                            round_number=3,
                            category=final_question.category,
                            label="Final",
                            result="correct" if result == "award" else "incorrect",
                            closed_at=command_time,
                        ),
                    )
                    if game_finished
                    else scored.question_history
                ),
            ),
            "FINAL_WAGER_RESOLVED",
        )

    if command_type == "RESET_GAME":
        reset = initial_game_state(
            state_version=current.state_version,
            animation_font_settings=current.animation_font_settings,
            host_display_settings=current.host_display_settings,
        )
        return (
            replace(
                reset,
                premia_row_weights=current.premia_row_weights,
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
                buzzer_state="CLOSED",
                timer_deadline=None,
                sound_at=None,
                sound_event_id=None,
                sound_kind=None,
                feedback="Game finished.",
            ),
            "GAME_FINISHED",
        )

    if command_type == "SELECT_QUESTION":
        _require_active_game(current)
        if current.current_round == 3:
            raise InvalidGameCommand(
                "Use the Final controls instead of selecting a board question."
            )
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
        is_premia = question_id in current.premia_question_ids
        return (
            replace(
                current,
                selected_question_id=question.question_id,
                selected_category=question.category,
                question_text=question.question_text,
                answer_text=question.answer_text,
                question_revealed=not is_premia,
                answer_revealed=False,
                phase="reading",
                buzzer_state="CLOSED",
                eligible_player_indices=PLAYER_INDICES,
                buzzed_player_index=None,
                timer_deadline=None,
                sound_at=command_time if is_premia else None,
                sound_event_id=uuid4().hex if is_premia else None,
                sound_kind="premia" if is_premia else None,
                last_answer_result=None,
                premia_player_index=None,
                premia_wager=None,
                premia_resolved=False,
                feedback=(
                    "PREMIA! Select a player and set the wager."
                    if is_premia
                    else "Read the question aloud, then open the buzzers."
                ),
            ),
            "QUESTION_SELECTED",
        )

    if command_type == "REVEAL_QUESTION":
        _require_active_game(current)
        _require_question(current)
        if current.is_premia_question:
            raise InvalidGameCommand(
                "Use the Premia controls to reveal this question."
            )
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

    if command_type == "SELECT_PREMIA_PLAYER":
        _require_active_game(current)
        _require_premia_question(current)
        if current.phase != "reading" or current.question_revealed:
            raise InvalidGameCommand(
                "Select the Premia player before displaying the question."
            )
        player_index = _required_int(payload, "player_index")
        if player_index not in PLAYER_INDICES:
            raise InvalidGameCommand("Premia player index must be 0, 1, or 2.")
        return (
            replace(
                current,
                premia_player_index=player_index,
                premia_wager=None,
            ),
            "PREMIA_PLAYER_SELECTED",
        )

    if command_type == "SET_PREMIA_WAGER":
        _require_active_game(current)
        _require_premia_question(current)
        if current.phase != "reading" or current.question_revealed:
            raise InvalidGameCommand(
                "Set the Premia wager before displaying the question."
            )
        maximum_wager = _premia_wager_limit(current)
        all_in = payload.get("all_in", False)
        if not isinstance(all_in, bool):
            raise InvalidGameCommand("Premia all-in choice must be a boolean.")
        wager = (
            maximum_wager
            if all_in
            else _required_int(payload, "wager")
        )
        if wager < 1 or wager > maximum_wager:
            raise InvalidGameCommand(
                f"The Premia wager must be between 1 and {maximum_wager:,}."
            )
        return (
            replace(current, premia_wager=wager),
            "PREMIA_WAGER_SET",
        )

    if command_type == "DISPLAY_PREMIA_QUESTION":
        _require_active_game(current)
        _require_premia_question(current)
        if current.phase != "reading" or current.question_revealed:
            raise InvalidGameCommand("The Premia question is not ready to display.")
        if current.premia_player_index is None or current.premia_wager is None:
            raise InvalidGameCommand(
                "Select a Premia player and wager before displaying the question."
            )
        maximum_wager = _premia_wager_limit(current)
        if not 1 <= current.premia_wager <= maximum_wager:
            raise InvalidGameCommand(
                f"The Premia wager must be between 1 and {maximum_wager:,}."
            )
        return (
            replace(
                current,
                question_revealed=True,
                feedback=(
                    "Read the Premia question aloud, then start Premia question time."
                ),
            ),
            "PREMIA_QUESTION_DISPLAYED",
        )

    if command_type == "START_PREMIA_TIME":
        _require_active_game(current)
        _require_premia_question(current)
        if (
            current.phase != "reading"
            or not current.question_revealed
            or current.premia_player_index is None
            or current.premia_wager is None
        ):
            raise InvalidGameCommand(
                "Display the Premia question and set a player and wager first."
            )
        started_at = command_time
        return (
            replace(
                current,
                phase="answering",
                buzzer_state="LOCKED",
                eligible_player_indices=(current.premia_player_index,),
                buzzed_player_index=current.premia_player_index,
                timer_deadline=(
                    started_at + ANSWER_SECONDS + SOUND_DURATION_SECONDS
                ),
                sound_at=started_at + ANSWER_SECONDS,
                sound_event_id=uuid4().hex,
                sound_kind="timer",
                feedback=(
                    f"{current.teams[current.premia_player_index].name} "
                    "has Premia question time."
                ),
            ),
            "PREMIA_TIME_STARTED",
        )

    if command_type == "RESOLVE_PREMIA":
        _require_active_game(current)
        _require_premia_question(current)
        if (
            current.phase not in {"answering", "awaiting_host"}
            or current.premia_resolved
            or current.premia_player_index is None
            or current.premia_wager is None
        ):
            raise InvalidGameCommand(
                "Start Premia question time before scoring the wager."
            )
        result = _required_string(payload, "result")
        if result not in {"award", "deduct"}:
            raise InvalidGameCommand("Premia result must be award or deduct.")
        delta = current.premia_wager if result == "award" else -current.premia_wager
        scored = _with_score_change(
            current,
            current.premia_player_index,
            delta,
            source="premia",
        )
        return (
            replace(
                scored,
                phase="awaiting_host",
                buzzer_state="LOCKED",
                timer_deadline=None,
                sound_at=None,
                sound_event_id=None,
                sound_kind=None,
                premia_resolved=True,
                last_answer_result=(
                    "correct" if result == "award" else "incorrect"
                ),
                feedback=(
                    f"{current.teams[current.premia_player_index].name}: "
                    f"{result} {current.premia_wager:,} Premia points."
                ),
            ),
            "PREMIA_RESOLVED",
        )

    if command_type == "OPEN_BUZZERS":
        _require_active_game(current)
        _require_question(current)
        if current.is_final_question:
            raise InvalidGameCommand(
                "The Final has a timed answer period instead of buzzers."
            )
        if current.is_premia_question:
            raise InvalidGameCommand(
                "Use Start Premia question time instead of opening the buzzers."
            )
        if not current.question_revealed:
            raise InvalidGameCommand("Reveal the question before opening buzzers.")
        if current.phase != "reading" or current.buzzer_state != "CLOSED":
            raise InvalidGameCommand("The question is not ready for a buzz window.")
        opened = replace(current, eligible_player_indices=PLAYER_INDICES)
        return _with_buzz_window(opened, command_time), "BUZZERS_OPENED"

    if command_type == "SUBMIT_BUZZ":
        if current.is_premia_question:
            return None
        key = payload.get("key")
        if not isinstance(key, str):
            raise InvalidGameCommand("The buzzer key must be a key code.")
        player_index = BUZZER_KEY_PLAYER_MAP.get(key)
        if player_index is None:
            return None
        if (
            current.status != "active"
            or current.buzzer_state != "OPEN"
            or current.phase != "buzz_open"
            or current.timer_deadline is None
            or command_time >= current.timer_deadline
            or player_index not in current.eligible_player_indices
        ):
            return None
        return (
            replace(
                current,
                phase="answering",
                buzzer_state="LOCKED",
                buzzed_player_index=player_index,
                timer_deadline=(
                    command_time + ANSWER_SECONDS + SOUND_DURATION_SECONDS
                ),
                sound_at=command_time + ANSWER_SECONDS,
                sound_event_id=uuid4().hex,
                sound_kind="timer",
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
            current.buzzer_state == "CLOSED"
            or current.phase not in {"buzz_open", "answering"}
            or current.timer_deadline is None
            or current.sound_event_id != expected_sound_event_id
            or command_time < current.timer_deadline
        ):
            return None
        if current.phase == "buzz_open":
            feedback = "No player clicked for question."
            event_type = "BUZZ_WINDOW_CLOSED"
            last_answer_result: AnswerResult | None = "no_answer"
        elif current.is_final_question:
            feedback = (
                "Final answer time expired. Reveal the answer and resolve wagers."
            )
            event_type = "FINAL_ANSWER_TIME_EXPIRED"
            last_answer_result = None
        else:
            if current.buzzed_player_index is None:
                raise RuntimeError("The answer timer has no buzzer player.")
            name = current.teams[current.buzzed_player_index].name
            feedback = (
                f"{name}'s Premia time expired. Award or deduct the wager."
                if current.is_premia_question
                else (
                    f"{name}'s answer time expired. "
                    "Give the remaining players a chance or close the question."
                )
            )
            event_type = "ANSWER_TIME_EXPIRED"
            last_answer_result = current.last_answer_result
        return (
            replace(
                current,
                phase="awaiting_host",
                buzzer_state=(
                    "CLOSED" if current.buzzer_state == "OPEN" else "LOCKED"
                ),
                timer_deadline=None,
                sound_at=None,
                sound_event_id=None,
                sound_kind=None,
                last_answer_result=last_answer_result,
                feedback=feedback,
            ),
            event_type,
        )

    if command_type == "CHANCE_REMAINING":
        _require_active_game(current)
        _require_question(current)
        if current.is_premia_question:
            raise InvalidGameCommand(
                "Only the selected Premia player can answer this question."
            )
        if (
            current.phase not in {"answering", "awaiting_host"}
            or current.buzzer_state != "LOCKED"
        ):
            raise InvalidGameCommand("There is no player answer to judge.")
        if current.buzzed_player_index is None:
            raise InvalidGameCommand("No player has buzzed in on this question.")
        if current.last_answer_result == "correct":
            raise InvalidGameCommand("The correct answer has ended this question.")
        remaining_eligible = tuple(
            index
            for index in current.eligible_player_indices
            if index != current.buzzed_player_index
        )
        if not remaining_eligible:
            updated = replace(
                current,
                phase="awaiting_host",
                buzzer_state="CLOSED",
                eligible_player_indices=(),
                timer_deadline=None,
                sound_at=None,
                sound_event_id=None,
                sound_kind=None,
                last_answer_result="incorrect",
                feedback="All three players have had a chance. Close the question.",
            )
            return updated, "CHANCE_EXHAUSTED"
        next_window = _with_buzz_window(
            replace(
                current,
                eligible_player_indices=remaining_eligible,
                last_answer_result="incorrect",
            ),
            command_time,
        )
        return next_window, "CHANCE_FOR_REMAINING_PLAYERS"

    if command_type in {"REVEAL_ANSWER", "MARK_ANSWER_CORRECT"}:
        _require_active_game(current)
        _require_question(current)
        if current.is_final_question:
            raise InvalidGameCommand(
                "Use the Final answer and wager controls to resolve this question."
            )
        if current.is_premia_question:
            raise InvalidGameCommand(
                "Use the Premia wager buttons to resolve this question."
            )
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
                buzzer_state=(
                    "CLOSED"
                    if command_type == "MARK_ANSWER_CORRECT"
                    else current.buzzer_state
                ),
                timer_deadline=None,
                sound_at=None,
                sound_event_id=None,
                sound_kind=None,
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
        if current.is_final_question:
            raise InvalidGameCommand(
                "Resolve all Final wagers before finishing the game."
            )
        if current.is_premia_question and not current.premia_resolved:
            raise InvalidGameCommand(
                "Resolve the Premia wager before closing the question."
            )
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
                buzzer_state="CLOSED",
                eligible_player_indices=PLAYER_INDICES,
                buzzed_player_index=None,
                timer_deadline=None,
                sound_at=None,
                sound_event_id=None,
                sound_kind=None,
                premia_player_index=None,
                premia_wager=None,
                premia_resolved=False,
                feedback="Question closed. Choose the next question.",
            ),
            "QUESTION_CLOSED",
        )

    if command_type == "SET_QUESTION_SCORE":
        _require_active_game(current)
        _require_question(current)
        if current.is_final_question:
            raise InvalidGameCommand(
                "Use the Final wager controls to score this question."
            )
        if current.is_premia_question:
            raise InvalidGameCommand(
                "Use the Premia wager buttons to score this question."
            )
        result = _required_string(payload, "result")
        if result not in {"award", "deduct"}:
            raise InvalidGameCommand("Score result must be award or deduct.")
        team_index = _required_int(payload, "team_index")
        if team_index not in PLAYER_INDICES:
            raise InvalidGameCommand("Team index must be 0, 1, or 2.")
        question = question_for_game_state(
            current,
            current.selected_question_id or "",
        )
        delta = question.points if result == "award" else -question.points
        updated = _with_score_change(
            current,
            team_index,
            delta,
            source="question",
        )
        return updated, "SCORE_UPDATED"

    if command_type == "EDIT_TEAM_SCORE":
        _require_active_game(current)
        if current.current_round == 3:
            raise InvalidGameCommand(
                "Final scores are resolved through player wagers."
            )
        if current.is_premia_question and not current.premia_resolved:
            raise InvalidGameCommand(
                "Resolve the Premia wager before editing scores."
            )
        team_index = _required_int(payload, "team_index")
        delta = _required_int(payload, "delta")
        if team_index not in PLAYER_INDICES:
            raise InvalidGameCommand("Team index must be 0, 1, or 2.")
        if delta not in {-100, 100}:
            raise InvalidGameCommand("Manual score edits must be exactly 100 points.")
        return (
            _with_score_change(current, team_index, delta),
            "SCORE_UPDATED",
        )

    if command_type == "REVERT_SCORE":
        _require_active_game(current)
        if current.current_round == 3:
            if current.selected_question_id is not None:
                raise InvalidGameCommand(
                    "Final wagers cannot be reverted after displaying the question."
                )
            if not current.final_wager_history:
                raise InvalidGameCommand(
                    "There is no Final wager change to revert."
                )
            previous_wagers = current.final_wager_history[-1]
            return (
                replace(
                    current,
                    final_wagers=previous_wagers.wagers,
                    final_wager_saved_player_indices=(
                        previous_wagers.saved_player_indices
                    ),
                    final_wager_history=current.final_wager_history[:-1],
                    feedback="Reverted the latest Final wager change.",
                ),
                "FINAL_WAGER_REVERTED",
            )
        if current.is_premia_question and not current.premia_resolved:
            raise InvalidGameCommand(
                "Resolve the Premia wager before reverting scores."
            )
        if not current.score_history:
            raise InvalidGameCommand("There is no score change to revert.")
        change = current.score_history[-1]
        teams = list(current.teams)
        team = teams[change.team_index]
        teams[change.team_index] = replace(
            team,
            score=team.score - change.delta,
        )
        return (
            replace(
                current,
                teams=(teams[0], teams[1], teams[2]),
                score_history=current.score_history[:-1],
                feedback=(
                    f"Reverted {team.name}'s {change.delta:+,} point change."
                ),
            ),
            "SCORE_REVERTED",
        )

    if command_type in {"UPDATE_SCORE", "ADJUST_SCORE"}:
        _require_active_game(current)
        if current.current_round == 3:
            raise InvalidGameCommand(
                "Final scores are resolved through player wagers."
            )
        if current.is_premia_question and not current.premia_resolved:
            raise InvalidGameCommand(
                "Resolve the Premia wager before editing scores."
            )
        team_index = _required_int(payload, "team_index")
        if team_index not in PLAYER_INDICES:
            raise InvalidGameCommand("Team index must be 0, 1, or 2.")
        teams = list(current.teams)
        if command_type == "UPDATE_SCORE":
            score = _required_int(payload, "score")
            delta = score - teams[team_index].score
        else:
            delta = _required_int(payload, "delta")
        if delta == 0:
            return None
        return _with_score_change(current, team_index, delta), "SCORE_UPDATED"

    if command_type == "CHANGE_ROUND":
        _require_active_game(current)
        if current.current_round != 1:
            raise InvalidGameCommand(
                "Use the configured Round 2 and Final transitions."
            )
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
        premia_question_ids = _draw_premia_question_ids(
            next_round,
            current.premia_row_weights,
        )
        return (
            replace(
                current,
                current_round=next_round,
                premia_question_id=(
                    premia_question_ids[0]
                    if premia_question_ids
                    else None
                ),
                additional_premia_question_ids=premia_question_ids[1:],
                premia_player_index=None,
                premia_wager=None,
                premia_resolved=False,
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

    if command_type == "SET_ANIMATION_FONT_SETTING":
        _require_active_game(current)
        setting = _required_string(payload, "setting")
        value = _required_int(payload, "value")
        setting_fields = {
            "opening_title",
            "sliding_title",
            "sliding_category",
            "board_values",
            "board_categories",
            "selected_question",
        }
        if setting not in setting_fields:
            raise InvalidGameCommand("Unknown animation font setting.")
        minimum, maximum = animation_font_size_bounds(setting)
        if not minimum <= value <= maximum:
            raise InvalidGameCommand(
                f"Animation font size must be between {minimum}px and "
                f"{maximum}px at the 1920px reference width."
            )
        if getattr(current.animation_font_settings, setting) == value:
            return None
        font_settings = replace(
            current.animation_font_settings,
            **{setting: value},
        )
        return (
            replace(current, animation_font_settings=font_settings),
            "ANIMATION_FONT_SETTING_CHANGED",
        )

    if command_type == "SET_HOST_DISPLAY_SETTING":
        _require_active_game(current)
        setting = _required_string(payload, "setting")
        value = _required_int(payload, "value")
        try:
            minimum, maximum = host_display_size_bounds(setting)
        except ValueError as error:
            raise InvalidGameCommand(
                "Unknown host display setting."
            ) from error
        if not minimum <= value <= maximum:
            raise InvalidGameCommand(
                f"Host display size must be between {minimum}px and "
                f"{maximum}px."
            )
        if getattr(current.host_display_settings, setting) == value:
            return None
        display_settings = replace(
            current.host_display_settings,
            **{setting: value},
        )
        return (
            replace(current, host_display_settings=display_settings),
            "HOST_DISPLAY_SETTING_CHANGED",
        )

    if command_type in {
        "SAVE_ANIMATION_FONT_DEFAULTS",
        "SAVE_DISPLAY_DEFAULTS",
    }:
        _require_active_game(current)
        return (
            replace(current, feedback="Display settings saved as defaults."),
            "DISPLAY_DEFAULTS_SAVED",
        )

    raise InvalidGameCommand(f"Unknown game command: {command_type}")
