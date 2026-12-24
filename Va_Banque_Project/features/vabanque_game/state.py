from __future__ import annotations

from dataclasses import asdict, dataclass, replace
import math
import re
from typing import Literal, cast


PLAYERS = ("Player1", "Player2", "Player3")
CATEGORIES = tuple(f"Category {number}" for number in range(1, 7))
QUESTIONS_PER_CATEGORY = 5
BUZZ_SECONDS = 4.5
ANSWER_SECONDS = 5.0
SOUND_DURATION_SECONDS = 33 * 1152 / 44100
PLAYER_INDICES = (0, 1, 2)
PREMIA_ROW_DEFAULT_WEIGHTS = (0.03, 0.07, 0.30, 0.40, 0.20)
PREMIA_MINIMUM_WAGERS = {1: 500, 2: 1000}
ANIMATION_FONT_SIZE_REFERENCE_WIDTH_PX = 1920
ANIMATION_FONT_SIZE_BASE_PX = {
    "opening_title": 240,
    "sliding_title": 60,
    "sliding_category": 32,
    "board_values": 80,
    "board_categories": 32,
    "selected_question": 32,
}
ANIMATION_FONT_SIZE_MIN_SCALE = 0.5
ANIMATION_FONT_SIZE_MAX_SCALE = 4
ANIMATION_FONT_SIZE_STEP_PX = 1
ANIMATION_FONT_SETTINGS_UNIT = "px_at_1920"
HOST_DISPLAY_SIZE_BOUNDS = {
    "question_cell_height_px": (10, 160),
    "category_cell_height_px": (10, 160),
    "category_font_size_px": (8, 100),
    "question_value_font_size_px": (8, 180),
    "controller_text_font_size_px": (8, 64),
}
HOST_DISPLAY_SIZE_STEP_PX = 1
BUZZER_KEY_PLAYER_MAP = {
    "ControlLeft": 0,
    "Space": 1,
    "NumpadEnter": 2,
}

GameStatus = Literal["not_started", "active", "finished"]
GamePhase = Literal["ready", "reading", "buzz_open", "answering", "awaiting_host"]
BuzzerState = Literal["CLOSED", "OPEN", "LOCKED"]
AnswerResult = Literal["correct", "incorrect", "no_answer"]
SoundKind = Literal["timer", "premia"]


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
class QuizQuestion:
    clue: str
    answer: str


@dataclass(frozen=True)
class QuizCategory:
    source_record_id: int
    category: str
    level_1_hierarchy: str
    questions: tuple[QuizQuestion, ...]


@dataclass(frozen=True)
class QuestionHistoryEntry:
    question_id: str
    round_number: int
    category: str
    label: str
    result: AnswerResult
    closed_at: float


@dataclass(frozen=True)
class ScoreChange:
    question_id: str | None
    team_index: int
    delta: int
    source: Literal["question", "premia", "manual"] = "manual"


@dataclass(frozen=True)
class AnimationFontSettings:
    opening_title: int = 314
    sliding_title: int = 155
    sliding_category: int = 128
    board_values: int = 115
    board_categories: int = 34
    selected_question: int = 103


@dataclass(frozen=True)
class HostDisplaySettings:
    question_cell_height_px: int = 42
    category_cell_height_px: int = 78
    category_font_size_px: int = 21
    question_value_font_size_px: int = 56
    controller_text_font_size_px: int = 17


@dataclass(frozen=True)
class GameState:
    status: GameStatus
    game_id: str | None
    board_animation_id: str | None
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
    buzzer_state: BuzzerState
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
    quiz_categories: tuple[QuizCategory, ...] = ()
    used_category_record_ids: tuple[int, ...] = ()
    score_history: tuple[ScoreChange, ...] = ()
    animation_font_settings: AnimationFontSettings = AnimationFontSettings()
    host_display_settings: HostDisplaySettings = HostDisplaySettings()
    premia_question_id: str | None = None
    premia_row_weights: tuple[float, float, float, float, float] = (
        PREMIA_ROW_DEFAULT_WEIGHTS
    )
    premia_player_index: int | None = None
    premia_wager: int | None = None
    premia_resolved: bool = False
    sound_kind: SoundKind | None = None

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
    def is_premia_question(self) -> bool:
        return (
            self.selected_question_id is not None
            and self.selected_question_id == self.premia_question_id
        )

    @property
    def unused_question_ids(self) -> tuple[str, ...]:
        used_question_ids = set(self.used_question_ids)
        return tuple(
            question.question_id
            for question in questions_for_game_state(self)
            if question.question_id not in used_question_ids
        )

    @property
    def timer_started_at(self) -> float | None:
        if self.sound_at is None:
            return None
        if self.phase == "buzz_open":
            return self.sound_at - BUZZ_SECONDS
        if self.phase == "answering":
            return self.sound_at - ANSWER_SECONDS
        return None


def premia_wager_limit(game_state: GameState) -> int:
    if game_state.premia_player_index is None:
        raise ValueError("Select the Premia player first.")
    minimum_wager = PREMIA_MINIMUM_WAGERS.get(game_state.current_round, 0)
    return max(
        game_state.teams[game_state.premia_player_index].score,
        minimum_wager,
    )


def initial_game_state(
    *,
    state_version: int = 0,
    animation_font_settings: AnimationFontSettings | None = None,
    host_display_settings: HostDisplaySettings | None = None,
) -> GameState:
    return GameState(
        status="not_started",
        game_id=None,
        board_animation_id=None,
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
        buzzer_state="CLOSED",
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
        quiz_categories=(),
        used_category_record_ids=(),
        animation_font_settings=(
            animation_font_settings or AnimationFontSettings()
        ),
        host_display_settings=(
            host_display_settings or HostDisplaySettings()
        ),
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


def questions_for_game_state(
    game_state: GameState,
    round_number: int | None = None,
) -> tuple[Question, ...]:
    questions = questions_for_round(
        game_state.current_round if round_number is None else round_number
    )
    if not game_state.quiz_categories:
        return questions
    if len(game_state.quiz_categories) != len(CATEGORIES):
        raise ValueError("A Vabanque game must contain exactly six categories.")

    return tuple(
        replace(
            question,
            category=category.category,
            question_text=category.questions[
                question.question_number - 1
            ].clue,
            answer_text=category.questions[
                question.question_number - 1
            ].answer,
        )
        for question in questions
        for category in (
            game_state.quiz_categories[question.category_number - 1],
        )
    )


def question_for_game_state(
    game_state: GameState,
    question_id: str,
) -> Question:
    base_question = question_for_id(question_id)
    return questions_for_game_state(
        game_state,
        base_question.round_number,
    )[
        (base_question.category_number - 1) * QUESTIONS_PER_CATEGORY
        + base_question.question_number
        - 1
    ]


def game_state_to_dict(game_state: GameState) -> dict[str, object]:
    result = asdict(game_state)
    result["is_premia_question"] = game_state.is_premia_question
    result["animation_font_settings_unit"] = ANIMATION_FONT_SETTINGS_UNIT
    result["timer_started_at"] = game_state.timer_started_at
    result["teams"] = [asdict(team) for team in game_state.teams]
    result["question_history"] = [
        asdict(entry) for entry in game_state.question_history
    ]
    result["score_history"] = [
        asdict(entry) for entry in game_state.score_history
    ]
    result["used_question_ids"] = list(game_state.used_question_ids)
    result["unused_question_ids"] = list(game_state.unused_question_ids)
    result["eligible_player_indices"] = list(
        game_state.eligible_player_indices
    )
    result["scores"] = list(game_state.scores)
    result["player_names"] = list(game_state.player_names)
    result["quiz_categories"] = [
        {
            "source_record_id": category.source_record_id,
            "category": category.category,
            "level_1_hierarchy": category.level_1_hierarchy,
            "questions": [
                asdict(question) for question in category.questions
            ],
        }
        for category in game_state.quiz_categories
    ]
    result["used_category_record_ids"] = list(
        game_state.used_category_record_ids
    )
    if game_state.selected_question_id is None:
        result["selected_question"] = None
    else:
        result["selected_question"] = asdict(
            question_for_game_state(
                game_state,
                game_state.selected_question_id,
            )
        )
    return result


def _quiz_categories_from_value(
    value: object,
) -> tuple[QuizCategory, ...]:
    if not isinstance(value, list):
        raise ValueError("Vabanque categories must be a list.")
    if not value:
        return ()
    if len(value) != len(CATEGORIES):
        raise ValueError("A Vabanque game must contain exactly six categories.")

    categories: list[QuizCategory] = []
    seen_record_ids: set[int] = set()
    for item in value:
        if not isinstance(item, dict):
            raise ValueError("Vabanque game contains an invalid category.")
        record_id = item.get("source_record_id")
        category_name = item.get("category")
        hierarchy = item.get("level_1_hierarchy")
        raw_questions = item.get("questions")
        if (
            isinstance(record_id, bool)
            or not isinstance(record_id, int)
            or record_id == 0
            or record_id in seen_record_ids
        ):
            raise ValueError(
                "Vabanque category records must have unique nonzero IDs."
            )
        if not isinstance(category_name, str) or not category_name.strip():
            raise ValueError("Vabanque categories must have a name.")
        if not isinstance(hierarchy, str) or not hierarchy.strip():
            raise ValueError("Vabanque categories must have a hierarchy.")
        if (
            not isinstance(raw_questions, list)
            or len(raw_questions) != QUESTIONS_PER_CATEGORY
        ):
            raise ValueError(
                "Each Vabanque category must contain five questions."
            )

        questions: list[QuizQuestion] = []
        for raw_question in raw_questions:
            if not isinstance(raw_question, dict):
                raise ValueError(
                    "Vabanque category contains an invalid question."
                )
            clue = raw_question.get("clue")
            answer = raw_question.get("answer")
            if not isinstance(clue, str) or not clue.strip():
                raise ValueError("Vabanque questions must contain a clue.")
            if not isinstance(answer, str) or not answer.strip():
                raise ValueError("Vabanque questions must contain an answer.")
            questions.append(QuizQuestion(clue=clue, answer=answer))

        categories.append(
            QuizCategory(
                source_record_id=record_id,
                category=category_name,
                level_1_hierarchy=hierarchy,
                questions=tuple(questions),
            )
        )
        seen_record_ids.add(record_id)
    return tuple(categories)


def animation_font_size_bounds(setting_name: str) -> tuple[int, int]:
    base_size = ANIMATION_FONT_SIZE_BASE_PX.get(setting_name)
    if base_size is None:
        raise ValueError(f"Unknown animation font setting {setting_name!r}.")
    return (
        round(base_size * ANIMATION_FONT_SIZE_MIN_SCALE),
        round(base_size * ANIMATION_FONT_SIZE_MAX_SCALE),
    )


def host_display_size_bounds(setting_name: str) -> tuple[int, int]:
    try:
        return HOST_DISPLAY_SIZE_BOUNDS[setting_name]
    except KeyError as error:
        raise ValueError(
            f"Unknown host display setting {setting_name!r}."
        ) from error


def _legacy_animation_font_setting(
    values: dict[str, object],
    setting_name: str,
) -> int:
    setting = values.get(setting_name, 100)
    if (
        isinstance(setting, bool)
        or not isinstance(setting, int)
        or not 50 <= setting <= 400
        or (setting - 50) % 5
    ):
        raise ValueError(
            f"Legacy animation font percentage {setting_name!r} is invalid."
        )
    return round(
        ANIMATION_FONT_SIZE_BASE_PX[setting_name] * setting / 100
    )


def _animation_font_setting(
    values: dict[str, object],
    setting_name: str,
    default: int,
) -> int:
    setting = values.get(setting_name, default)
    minimum, maximum = animation_font_size_bounds(setting_name)
    if (
        isinstance(setting, bool)
        or not isinstance(setting, int)
        or not minimum <= setting <= maximum
    ):
        raise ValueError(
            f"Animation font setting {setting_name!r} is invalid."
        )
    return setting


def animation_font_settings_from_dict(
    value: object,
    *,
    unit: str = ANIMATION_FONT_SETTINGS_UNIT,
) -> AnimationFontSettings:
    if not isinstance(value, dict):
        raise ValueError("Vabanque animation font settings must be an object.")
    if unit == "percent":
        value = {
            setting_name: _legacy_animation_font_setting(value, setting_name)
            for setting_name in ANIMATION_FONT_SIZE_BASE_PX
        }
    elif unit != ANIMATION_FONT_SETTINGS_UNIT:
        raise ValueError("Vabanque animation font settings use an unknown unit.")
    defaults = AnimationFontSettings()
    return AnimationFontSettings(
        opening_title=_animation_font_setting(
            value,
            "opening_title",
            defaults.opening_title,
        ),
        sliding_title=_animation_font_setting(
            value,
            "sliding_title",
            defaults.sliding_title,
        ),
        sliding_category=_animation_font_setting(
            value,
            "sliding_category",
            defaults.sliding_category,
        ),
        board_values=_animation_font_setting(
            value,
            "board_values",
            defaults.board_values,
        ),
        board_categories=_animation_font_setting(
            value,
            "board_categories",
            defaults.board_categories,
        ),
        selected_question=_animation_font_setting(
            value,
            "selected_question",
            defaults.selected_question,
        ),
    )


def host_display_settings_from_dict(value: object) -> HostDisplaySettings:
    if not isinstance(value, dict):
        raise ValueError("Vabanque host display settings must be an object.")
    defaults = HostDisplaySettings()
    setting_values: dict[str, int] = {}
    for setting_name, default in (
        ("question_cell_height_px", defaults.question_cell_height_px),
        ("category_cell_height_px", defaults.category_cell_height_px),
        ("category_font_size_px", defaults.category_font_size_px),
        ("question_value_font_size_px", defaults.question_value_font_size_px),
        (
            "controller_text_font_size_px",
            defaults.controller_text_font_size_px,
        ),
    ):
        setting = value.get(setting_name, default)
        minimum, maximum = host_display_size_bounds(setting_name)
        if (
            isinstance(setting, bool)
            or not isinstance(setting, int)
            or not minimum <= setting <= maximum
        ):
            raise ValueError(
                f"Host display setting {setting_name!r} is invalid."
            )
        setting_values[setting_name] = setting
    return HostDisplaySettings(
        question_cell_height_px=setting_values["question_cell_height_px"],
        category_cell_height_px=setting_values["category_cell_height_px"],
        category_font_size_px=setting_values["category_font_size_px"],
        question_value_font_size_px=setting_values[
            "question_value_font_size_px"
        ],
        controller_text_font_size_px=setting_values[
            "controller_text_font_size_px"
        ],
    )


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
    raw_font_settings = value.get("animation_font_settings", {})
    font_settings_unit = value.get(
        "animation_font_settings_unit",
        "percent",
    )
    if not isinstance(font_settings_unit, str):
        raise ValueError("Vabanque animation font settings unit is invalid.")
    animation_font_settings = animation_font_settings_from_dict(
        raw_font_settings,
        unit=font_settings_unit,
    )
    host_display_settings = host_display_settings_from_dict(
        value.get("host_display_settings", {})
    )
    raw_score_history = value.get("score_history", [])
    if not isinstance(raw_score_history, list):
        raise ValueError("Vabanque score history must be a list.")
    score_history_entries: list[ScoreChange] = []
    for item in raw_score_history:
        if not isinstance(item, dict):
            raise ValueError("Vabanque game state contains invalid score history.")
        question_id = item.get("question_id")
        team_index = item.get("team_index")
        delta = item.get("delta")
        source = item.get("source", "manual")
        if (
            (question_id is not None and (
                not isinstance(question_id, str) or not question_id.strip()
            ))
            or isinstance(team_index, bool)
            or not isinstance(team_index, int)
            or team_index not in PLAYER_INDICES
            or isinstance(delta, bool)
            or not isinstance(delta, int)
            or delta == 0
            or not isinstance(source, str)
            or source not in {"question", "premia", "manual"}
        ):
            raise ValueError("Vabanque game state contains invalid score history.")
        score_history_entries.append(
            ScoreChange(
                question_id=question_id,
                team_index=team_index,
                delta=delta,
                source=cast(Literal["question", "premia", "manual"], source),
            )
        )
    quiz_categories = _quiz_categories_from_value(
        value.get("quiz_categories", [])
    )
    raw_used_category_ids = value.get(
        "used_category_record_ids",
        [category.source_record_id for category in quiz_categories],
    )
    if not isinstance(raw_used_category_ids, list):
        raise ValueError("Used category record IDs must be a list.")
    used_category_record_ids = tuple(
        int(record_id)
        for record_id in raw_used_category_ids
        if isinstance(record_id, int) and not isinstance(record_id, bool)
    )
    if (
        len(used_category_record_ids) != len(raw_used_category_ids)
        or any(record_id == 0 for record_id in used_category_record_ids)
        or len(set(used_category_record_ids))
        != len(used_category_record_ids)
    ):
        raise ValueError("Used category record IDs must be unique nonzero IDs.")
    if not {
        category.source_record_id for category in quiz_categories
    }.issubset(used_category_record_ids):
        raise ValueError("Current categories must be marked as used.")

    raw_premia_weights = value.get(
        "premia_row_weights",
        list(PREMIA_ROW_DEFAULT_WEIGHTS),
    )
    if (
        not isinstance(raw_premia_weights, (list, tuple))
        or len(raw_premia_weights) != len(PREMIA_ROW_DEFAULT_WEIGHTS)
        or any(
            isinstance(weight, bool)
            or not isinstance(weight, (int, float))
            or not math.isfinite(float(weight))
            or not 0 <= float(weight) <= 1
            for weight in raw_premia_weights
        )
    ):
        raise ValueError("Premia row weights must contain five values from 0 to 1.")
    premia_row_weights = tuple(
        float(weight) for weight in raw_premia_weights
    )
    if not math.isclose(
        sum(premia_row_weights),
        1.0,
        rel_tol=0.0,
        abs_tol=1e-6,
    ):
        raise ValueError("Premia row weights must add up to 100%.")

    raw_premia_question_id = value.get("premia_question_id")
    if raw_premia_question_id is not None and (
        not isinstance(raw_premia_question_id, str)
        or not raw_premia_question_id.strip()
    ):
        raise ValueError("Premia question ID must be a non-empty string.")
    raw_premia_player_index = value.get("premia_player_index")
    if (
        raw_premia_player_index is not None
        and (
            isinstance(raw_premia_player_index, bool)
            or not isinstance(raw_premia_player_index, int)
            or raw_premia_player_index not in PLAYER_INDICES
        )
    ):
        raise ValueError("Premia player index must be 0, 1, or 2.")
    raw_premia_wager = value.get("premia_wager")
    if (
        raw_premia_wager is not None
        and (
            isinstance(raw_premia_wager, bool)
            or not isinstance(raw_premia_wager, int)
            or raw_premia_wager < 1
        )
    ):
        raise ValueError("Premia wager must be a positive whole number.")
    raw_premia_resolved = value.get("premia_resolved", False)
    if not isinstance(raw_premia_resolved, bool):
        raise ValueError("Premia resolution state must be a boolean.")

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
    raw_buzzed_player_index = value.get("buzzed_player_index")
    buzzed_player_index = (
        int(raw_buzzed_player_index)
        if raw_buzzed_player_index is not None
        else None
    )
    raw_buzzer_state = value.get("buzzer_state")
    if raw_buzzer_state is None:
        buzzer_state = (
            "OPEN"
            if raw_phase == "buzz_open"
            else (
                "LOCKED"
                if raw_phase == "answering"
                or (
                    raw_phase == "awaiting_host"
                    and buzzed_player_index is not None
                    and value.get("last_answer_result") != "correct"
                )
                else "CLOSED"
            )
        )
    else:
        buzzer_state = str(raw_buzzer_state)
    if buzzer_state not in {"CLOSED", "OPEN", "LOCKED"}:
        raise ValueError(f"Unknown Vabanque buzzer state: {buzzer_state}")
    raw_sound_kind = value.get("sound_kind")
    if raw_sound_kind is None and value.get("sound_event_id") is not None:
        raw_sound_kind = "timer"
    if raw_sound_kind not in {None, "timer", "premia"}:
        raise ValueError(f"Unknown Vabanque sound kind: {raw_sound_kind}")

    return GameState(
        status=cast(GameStatus, raw_status),
        game_id=(
            str(value["game_id"])
            if value.get("game_id") is not None
            else None
        ),
        board_animation_id=(
            str(value["board_animation_id"])
            if value.get("board_animation_id") is not None
            else None
        ),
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
        buzzer_state=cast(BuzzerState, buzzer_state),
        eligible_player_indices=eligible_player_indices,
        buzzed_player_index=buzzed_player_index,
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
        sound_kind=cast(SoundKind | None, raw_sound_kind),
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
        quiz_categories=quiz_categories,
        used_category_record_ids=used_category_record_ids,
        score_history=tuple(score_history_entries),
        animation_font_settings=animation_font_settings,
        host_display_settings=host_display_settings,
        premia_question_id=raw_premia_question_id,
        premia_row_weights=cast(
            tuple[float, float, float, float, float],
            premia_row_weights,
        ),
        premia_player_index=raw_premia_player_index,
        premia_wager=raw_premia_wager,
        premia_resolved=raw_premia_resolved,
    )
