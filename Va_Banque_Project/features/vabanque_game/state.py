from __future__ import annotations

from dataclasses import asdict, dataclass
import re
from typing import Literal, cast


PLAYERS = ("Player1", "Player2", "Player3")
CATEGORIES = tuple(f"Category {number}" for number in range(1, 7))
QUESTIONS_PER_CATEGORY = 5
BUZZ_SECONDS = 4.5
ANSWER_SECONDS = 5.0
SOUND_DURATION_SECONDS = 33 * 1152 / 44100
PLAYER_INDICES = (0, 1, 2)

GameStatus = Literal["not_started", "active", "finished"]
GamePhase = Literal["ready", "reading", "buzz_open", "answering", "awaiting_host"]
AnswerResult = Literal["correct", "incorrect", "no_answer"]


@dataclass(frozen=True)
class Team:
    team_id: str
    name: str
    score: int = 0


@dataclass(frozen=True)
class Question:
    question_id: str
    round_number: int
    category_number: int
    question_number: int
    category: str
    label: str
    points: int
    question_text: str
    answer_text: str


@dataclass(frozen=True)
class QuestionHistoryEntry:
    question_id: str
    round_number: int
    category: str
    label: str
    result: AnswerResult
    closed_at: float


@dataclass(frozen=True)
class GameState:
    status: GameStatus
    current_round: int
    teams: tuple[Team, Team, Team]
    question_history: tuple[QuestionHistoryEntry, ...]
    used_question_ids: tuple[str, ...]
    selected_question_id: str | None
    selected_category: str | None
    question_text: str
    answer_text: str
    question_revealed: bool
    answer_revealed: bool
    phase: GamePhase
    eligible_player_indices: tuple[int, ...]
    buzzed_player_index: int | None
    timer_deadline: float | None
    sound_at: float | None
    sound_event_id: str | None
    last_answer_result: AnswerResult | None
    feedback: str
    question_display_full_screen: bool
    scoreboard_display_full_screen: bool
    state_version: int = 0

    @property
    def started(self) -> bool:
        return self.status == "active"

    @property
    def scores(self) -> tuple[int, int, int]:
        return (self.teams[0].score, self.teams[1].score, self.teams[2].score)

    @property
    def player_names(self) -> tuple[str, str, str]:
        return (self.teams[0].name, self.teams[1].name, self.teams[2].name)

    @property
    def active_question_id(self) -> str | None:
        return self.selected_question_id

    @property
    def unused_question_ids(self) -> tuple[str, ...]:
        used_question_ids = set(self.used_question_ids)
        return tuple(
            question.question_id
            for question in questions_for_round(self.current_round)
            if question.question_id not in used_question_ids
        )


def initial_game_state(*, state_version: int = 0) -> GameState:
    return GameState(
        status="not_started",
        current_round=1,
        teams=(
            Team("team_1", PLAYERS[0]),
            Team("team_2", PLAYERS[1]),
            Team("team_3", PLAYERS[2]),
        ),
        question_history=(),
        used_question_ids=(),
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
        last_answer_result=None,
        feedback="",
        question_display_full_screen=False,
        scoreboard_display_full_screen=False,
        state_version=state_version,
    )


def questions_for_round(round_number: int) -> tuple[Question, ...]:
    if isinstance(round_number, bool) or not isinstance(round_number, int):
        raise ValueError("The round number must be a positive whole number.")
    if round_number < 1:
        raise ValueError("The round number must be a positive whole number.")

    return tuple(
        Question(
            question_id=(
                f"round_{round_number}_category_{category_number}_"
                f"question_{question_number}"
            ),
            round_number=round_number,
            category_number=category_number,
            question_number=question_number,
            category=f"Category {category_number}",
            label=f"Question {question_number}",
            points=question_number * 100,
            question_text=(
                f"Question Category {category_number} {question_number * 100}"
            ),
            answer_text=(
                f"Answer Category {category_number} {question_number * 100}"
            ),
        )
        for category_number in range(1, len(CATEGORIES) + 1)
        for question_number in range(1, QUESTIONS_PER_CATEGORY + 1)
    )


def question_for_id(question_id: str) -> Question:
    match = re.fullmatch(
        r"round_(\d+)_category_(\d+)_question_(\d+)",
        question_id,
    )
    if match is None:
        raise ValueError(f"Unknown Vabanque question: {question_id}")
    round_number, category_number, question_number = (
        int(value) for value in match.groups()
    )
    if (
        round_number < 1
        or not 1 <= category_number <= len(CATEGORIES)
        or not 1 <= question_number <= QUESTIONS_PER_CATEGORY
    ):
        raise ValueError(f"Unknown Vabanque question: {question_id}")
    return questions_for_round(round_number)[
        (category_number - 1) * QUESTIONS_PER_CATEGORY + question_number - 1
    ]


def game_state_to_dict(game_state: GameState) -> dict[str, object]:
    result = asdict(game_state)
    result["teams"] = [asdict(team) for team in game_state.teams]
    result["question_history"] = [
        asdict(entry) for entry in game_state.question_history
    ]
    result["used_question_ids"] = list(game_state.used_question_ids)
    result["unused_question_ids"] = list(game_state.unused_question_ids)
    result["eligible_player_indices"] = list(
        game_state.eligible_player_indices
    )
    result["scores"] = list(game_state.scores)
    result["player_names"] = list(game_state.player_names)
    if game_state.selected_question_id is None:
        result["selected_question"] = None
    else:
        result["selected_question"] = asdict(
            question_for_id(game_state.selected_question_id)
        )
    return result


def game_state_from_dict(value: dict[str, object]) -> GameState:
    raw_teams = value.get("teams")
    raw_history = value.get("question_history")
    if not isinstance(raw_teams, list) or len(raw_teams) != len(PLAYERS):
        raise ValueError("Vabanque game state must contain three teams.")
    if not isinstance(raw_history, list):
        raise ValueError("Vabanque question history must be a list.")

    teams = tuple(
        Team(
            team_id=str(item["team_id"]),
            name=str(item["name"]),
            score=int(item["score"]),
        )
        for item in raw_teams
        if isinstance(item, dict)
    )
    if len(teams) != len(PLAYERS):
        raise ValueError("Vabanque game state contains an invalid team.")
    history = tuple(
        QuestionHistoryEntry(
            question_id=str(item["question_id"]),
            round_number=int(item["round_number"]),
            category=str(item["category"]),
            label=str(item["label"]),
            result=cast(AnswerResult, item["result"]),
            closed_at=float(item["closed_at"]),
        )
        for item in raw_history
        if isinstance(item, dict)
    )
    if len(history) != len(raw_history):
        raise ValueError("Vabanque game state contains invalid question history.")

    raw_eligible = value.get("eligible_player_indices", list(PLAYER_INDICES))
    if not isinstance(raw_eligible, list):
        raise ValueError("Eligible player indices must be a list.")
    eligible_player_indices = tuple(int(index) for index in raw_eligible)
    raw_status = str(value["status"])
    raw_phase = str(value["phase"])
    if raw_status not in {"not_started", "active", "finished"}:
        raise ValueError(f"Unknown Vabanque game status: {raw_status}")
    if raw_phase not in {
        "ready",
        "reading",
        "buzz_open",
        "answering",
        "awaiting_host",
    }:
        raise ValueError(f"Unknown Vabanque game phase: {raw_phase}")

    return GameState(
        status=cast(GameStatus, raw_status),
        current_round=int(value["current_round"]),
        teams=(teams[0], teams[1], teams[2]),
        question_history=history,
        used_question_ids=tuple(
            str(question_id)
            for question_id in value.get("used_question_ids", [])
        ),
        selected_question_id=(
            str(value["selected_question_id"])
            if value.get("selected_question_id") is not None
            else None
        ),
        selected_category=(
            str(value["selected_category"])
            if value.get("selected_category") is not None
            else None
        ),
        question_text=str(value.get("question_text", "")),
        answer_text=str(value.get("answer_text", "")),
        question_revealed=bool(value["question_revealed"]),
        answer_revealed=bool(value["answer_revealed"]),
        phase=cast(GamePhase, raw_phase),
        eligible_player_indices=eligible_player_indices,
        buzzed_player_index=(
            int(value["buzzed_player_index"])
            if value.get("buzzed_player_index") is not None
            else None
        ),
        timer_deadline=(
            float(value["timer_deadline"])
            if value.get("timer_deadline") is not None
            else None
        ),
        sound_at=(
            float(value["sound_at"])
            if value.get("sound_at") is not None
            else None
        ),
        sound_event_id=(
            str(value["sound_event_id"])
            if value.get("sound_event_id") is not None
            else None
        ),
        last_answer_result=(
            cast(AnswerResult, value["last_answer_result"])
            if value.get("last_answer_result") is not None
            else None
        ),
        feedback=str(value.get("feedback", "")),
        question_display_full_screen=bool(
            value.get("question_display_full_screen", False)
        ),
        scoreboard_display_full_screen=bool(
            value.get("scoreboard_display_full_screen", False)
        ),
        state_version=int(value.get("state_version", 0)),
    )
