from __future__ import annotations

from contextlib import closing
from dataclasses import asdict, dataclass, replace
import json
import os
from pathlib import Path
import re
import sqlite3
from threading import Lock
import time
from typing import Any, Protocol
from uuid import uuid4

from features.vabanque_game.commands import transition_game_state
from features.vabanque_game.state import (
    AnimationFontSettings,
    HostDisplaySettings,
    PLAYER_INDICES,
    PLAYERS,
    GameState,
    QuestionHistoryEntry,
    animation_font_settings_from_dict,
    game_state_from_dict,
    game_state_to_dict,
    host_display_settings_from_dict,
    initial_game_state,
    question_for_id,
)
from shared.config import DATA_DIR


DATABASE_PATH = Path(
    os.getenv(
        "VABANQUE_DATABASE_PATH",
        str(DATA_DIR / "vabanque_game_state.sqlite3"),
    )
)
_DISPLAY_DEFAULTS_VERSION_KEY = "display_size_defaults_version"
_DISPLAY_DEFAULTS_VERSION = 1


@dataclass(frozen=True)
class GameEvent:
    event_id: str
    state_version: int
    event_type: str
    command_id: str | None
    payload: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "event_id": self.event_id,
            "state_version": self.state_version,
            "type": self.event_type,
            "command_id": self.command_id,
            "payload": self.payload,
        }

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> GameEvent:
        return cls(
            event_id=str(value["event_id"]),
            state_version=int(value["state_version"]),
            event_type=str(value["type"]),
            command_id=(
                str(value["command_id"])
                if value.get("command_id") is not None
                else None
            ),
            payload=dict(value["payload"]),
        )


@dataclass(frozen=True)
class CommandResult:
    state: GameState
    event: GameEvent | None
    duplicate: bool = False


class GameRepository(Protocol):
    def initialize(self, app_run_id: str | None = None) -> GameState: ...

    def load_state(self) -> GameState: ...

    def apply_command(
        self,
        command_id: str,
        command_type: str,
        payload: dict[str, Any],
        *,
        now: float | None = None,
    ) -> CommandResult: ...


class SQLiteGameRepository:
    def __init__(self, database_path: Path = DATABASE_PATH) -> None:
        self.database_path = database_path
        self._initialization_lock = Lock()
        self._initialized = False

    def _connect(self) -> sqlite3.Connection:
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.database_path, timeout=15)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA busy_timeout = 15000")
        connection.execute("PRAGMA journal_mode = WAL")
        return connection

    def _ensure_schema(self, connection: sqlite3.Connection) -> None:
        if self._initialized:
            return
        with self._initialization_lock:
            if self._initialized:
                return

            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS game_preferences (
                    preference_key TEXT PRIMARY KEY,
                    value_json TEXT NOT NULL
                )
                """
            )
            tables = {
                row["name"]
                for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                )
            }
            if "game_state" in tables:
                columns = {
                    row["name"]
                    for row in connection.execute("PRAGMA table_info(game_state)")
                }
                if "state_json" not in columns:
                    self._migrate_legacy_table(connection)

            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS game_state (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    state_json TEXT NOT NULL,
                    state_version INTEGER NOT NULL,
                    app_run_id TEXT NOT NULL DEFAULT '',
                    updated_at REAL NOT NULL
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS game_event_log (
                    event_id TEXT PRIMARY KEY,
                    state_version INTEGER NOT NULL,
                    command_id TEXT UNIQUE,
                    event_json TEXT NOT NULL,
                    created_at REAL NOT NULL
                )
                """
            )
            self._migrate_display_defaults(connection)
            connection.commit()
            self._initialized = True

    @staticmethod
    def _migrate_display_defaults(
        connection: sqlite3.Connection,
    ) -> None:
        row = connection.execute(
            """
            SELECT value_json FROM game_preferences
            WHERE preference_key = ?
            """,
            (_DISPLAY_DEFAULTS_VERSION_KEY,),
        ).fetchone()
        if row is not None and row["value_json"] == str(
            _DISPLAY_DEFAULTS_VERSION
        ):
            return

        connection.execute(
            """
            INSERT OR REPLACE INTO game_preferences (
                preference_key, value_json
            ) VALUES ('animation_font_defaults_px', ?)
            """,
            (json.dumps(asdict(AnimationFontSettings())),),
        )
        connection.execute(
            """
            DELETE FROM game_preferences
            WHERE preference_key = 'animation_font_defaults'
            """
        )
        connection.execute(
            """
            INSERT OR REPLACE INTO game_preferences (
                preference_key, value_json
            ) VALUES ('host_display_defaults_px', ?)
            """,
            (json.dumps(asdict(HostDisplaySettings())),),
        )
        connection.execute(
            """
            INSERT OR REPLACE INTO game_preferences (
                preference_key, value_json
            ) VALUES (?, ?)
            """,
            (
                _DISPLAY_DEFAULTS_VERSION_KEY,
                str(_DISPLAY_DEFAULTS_VERSION),
            ),
        )

    def _load_animation_font_defaults(
        self,
        connection: sqlite3.Connection,
    ) -> AnimationFontSettings:
        row = connection.execute(
            """
            SELECT value_json FROM game_preferences
            WHERE preference_key = 'animation_font_defaults_px'
            """
        ).fetchone()
        unit = "px_at_1920"
        if row is None:
            row = connection.execute(
                """
                SELECT value_json FROM game_preferences
                WHERE preference_key = 'animation_font_defaults'
                """
            ).fetchone()
            unit = "percent"
        if row is None:
            return AnimationFontSettings()
        try:
            value = json.loads(row["value_json"])
        except json.JSONDecodeError as error:
            raise ValueError(
                "Saved Vabanque animation font defaults are invalid JSON."
            ) from error
        return animation_font_settings_from_dict(value, unit=unit)

    def _load_host_display_defaults(
        self,
        connection: sqlite3.Connection,
    ) -> HostDisplaySettings:
        row = connection.execute(
            """
            SELECT value_json FROM game_preferences
            WHERE preference_key = 'host_display_defaults_px'
            """
        ).fetchone()
        if row is None:
            return HostDisplaySettings()
        try:
            value = json.loads(row["value_json"])
        except json.JSONDecodeError as error:
            raise ValueError(
                "Saved Vabanque host display defaults are invalid JSON."
            ) from error
        return host_display_settings_from_dict(value)

    def _initial_game_state(
        self,
        connection: sqlite3.Connection,
        *,
        state_version: int = 0,
    ) -> GameState:
        return initial_game_state(
            state_version=state_version,
            animation_font_settings=self._load_animation_font_defaults(
                connection
            ),
            host_display_settings=self._load_host_display_defaults(connection),
        )

    def _migrate_legacy_table(self, connection: sqlite3.Connection) -> None:
        legacy_row = connection.execute(
            "SELECT * FROM game_state WHERE id = 1"
        ).fetchone()
        migrated_state = (
            self._legacy_state(legacy_row)
            if legacy_row is not None
            else self._initial_game_state(connection)
        )
        legacy_app_run_id = (
            str(legacy_row["app_run_id"])
            if legacy_row is not None and "app_run_id" in legacy_row.keys()
            else ""
        )
        connection.execute("ALTER TABLE game_state RENAME TO game_state_legacy")
        connection.execute(
            """
            CREATE TABLE game_state (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                state_json TEXT NOT NULL,
                state_version INTEGER NOT NULL,
                app_run_id TEXT NOT NULL DEFAULT '',
                updated_at REAL NOT NULL
            )
            """
        )
        connection.execute(
            """
            INSERT INTO game_state (
                id, state_json, state_version, app_run_id, updated_at
            ) VALUES (1, ?, ?, ?, ?)
            """,
            (
                json.dumps(game_state_to_dict(migrated_state)),
                migrated_state.state_version,
                legacy_app_run_id,
                time.time(),
            ),
        )
        connection.execute("DROP TABLE game_state_legacy")

    @staticmethod
    def _legacy_state(row: sqlite3.Row) -> GameState:
        state = initial_game_state()
        try:
            names = tuple(
                str(name)
                for name in json.loads(
                    row["player_names_json"]
                    if "player_names_json" in row.keys()
                    else json.dumps(PLAYERS)
                )
            )
            scores = tuple(
                int(score)
                for score in json.loads(row["scores_json"])
            )
            if len(names) != len(PLAYERS) or len(scores) != len(PLAYERS):
                raise ValueError("Legacy game data must contain three players.")
            teams = tuple(
                replace(team, name=names[index], score=scores[index])
                for index, team in enumerate(state.teams)
            )
            old_used_ids = json.loads(row["used_question_ids_json"])
            used_ids = tuple(
                _legacy_question_id(str(question_id))
                for question_id in old_used_ids
            )
            history = tuple(
                QuestionHistoryEntry(
                    question_id=question_id,
                    round_number=1,
                    category=question_for_id(question_id).category,
                    label=question_for_id(question_id).label,
                    result="no_answer",
                    closed_at=0.0,
                )
                for question_id in used_ids
            )
            old_active_id = row["active_question_id"]
            active_question_id = (
                _legacy_question_id(str(old_active_id))
                if old_active_id is not None
                else None
            )
            active_question = (
                question_for_id(active_question_id)
                if active_question_id is not None
                else None
            )
            eligible = (
                tuple(
                    int(index)
                    for index in json.loads(
                        row["eligible_player_indices_json"]
                    )
                )
                if "eligible_player_indices_json" in row.keys()
                else PLAYER_INDICES
            )
            old_phase = str(row["phase"]) if "phase" in row.keys() else "ready"
            phase = (
                old_phase
                if old_phase
                in {"ready", "reading", "buzz_open", "answering", "awaiting_host"}
                else "ready"
            )
            buzzed_player_index = (
                int(row["buzzed_player_index"])
                if "buzzed_player_index" in row.keys()
                and row["buzzed_player_index"] is not None
                else None
            )
            buzzer_state = (
                "OPEN"
                if phase == "buzz_open"
                else (
                    "LOCKED"
                    if phase in {"answering", "awaiting_host"}
                    and buzzed_player_index is not None
                    else "CLOSED"
                )
            )
            return replace(
                state,
                status="active" if bool(row["started"]) else "not_started",
                teams=(teams[0], teams[1], teams[2]),
                used_question_ids=used_ids,
                question_history=history,
                selected_question_id=active_question_id,
                selected_category=(
                    active_question.category if active_question else None
                ),
                question_text=(
                    active_question.question_text if active_question else ""
                ),
                answer_text=(
                    active_question.answer_text if active_question else ""
                ),
                question_revealed=active_question is not None,
                phase=phase,
                buzzer_state=buzzer_state,
                eligible_player_indices=eligible,
                buzzed_player_index=buzzed_player_index,
                timer_deadline=(
                    float(row["timer_deadline"])
                    if row["timer_deadline"] is not None
                    else None
                ),
                sound_at=(
                    float(row["sound_at"])
                    if "sound_at" in row.keys() and row["sound_at"] is not None
                    else None
                ),
                sound_event_id=(
                    str(row["sound_event_id"])
                    if "sound_event_id" in row.keys()
                    and row["sound_event_id"] is not None
                    else None
                ),
                feedback=str(row["feedback"]),
                question_display_full_screen=(
                    bool(row["main_fullscreen"])
                    if "main_fullscreen" in row.keys()
                    else False
                ),
                scoreboard_display_full_screen=(
                    bool(row["players_fullscreen"])
                    if "players_fullscreen" in row.keys()
                    else False
                ),
            )
        except (KeyError, TypeError, json.JSONDecodeError, ValueError) as error:
            raise ValueError(
                "Could not safely migrate the existing Vabanque game state."
            ) from error

    def initialize(self, app_run_id: str | None = None) -> GameState:
        with closing(self._connect()) as connection:
            self._ensure_schema(connection)
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT * FROM game_state WHERE id = 1"
            ).fetchone()
            if row is None:
                state = self._initial_game_state(connection)
                connection.execute(
                    """
                    INSERT INTO game_state (
                        id, state_json, state_version, app_run_id, updated_at
                    ) VALUES (1, ?, ?, ?, ?)
                    """,
                    (
                        json.dumps(game_state_to_dict(state)),
                        state.state_version,
                        app_run_id or "",
                        time.time(),
                    ),
                )
            else:
                state = self._state_from_row(row)
                stored_run_id = str(row["app_run_id"])
                if app_run_id and stored_run_id != app_run_id:
                    state = self._initial_game_state(
                        connection,
                        state_version=state.state_version + 1
                    )
                    event = self._make_event(
                        state,
                        "GAME_RESET",
                        f"app-start:{app_run_id}",
                        {"state": game_state_to_dict(state)},
                    )
                    connection.execute(
                        """
                        UPDATE game_state
                        SET state_json = ?, state_version = ?, app_run_id = ?,
                            updated_at = ?
                        WHERE id = 1
                        """,
                        (
                            json.dumps(game_state_to_dict(state)),
                            state.state_version,
                            app_run_id,
                            time.time(),
                        ),
                    )
                    self._save_event(connection, event)
            connection.commit()
            return state

    def load_state(self) -> GameState:
        with closing(self._connect()) as connection:
            self._ensure_schema(connection)
            row = connection.execute(
                "SELECT * FROM game_state WHERE id = 1"
            ).fetchone()
        if row is None:
            raise RuntimeError("The Vabanque game state is not initialized.")
        return self._state_from_row(row)

    def apply_command(
        self,
        command_id: str,
        command_type: str,
        payload: dict[str, Any],
        *,
        now: float | None = None,
    ) -> CommandResult:
        with closing(self._connect()) as connection:
            self._ensure_schema(connection)
            connection.execute("BEGIN IMMEDIATE")
            previous_event = connection.execute(
                """
                SELECT event_json FROM game_event_log WHERE command_id = ?
                """,
                (command_id,),
            ).fetchone()
            row = connection.execute(
                "SELECT * FROM game_state WHERE id = 1"
            ).fetchone()
            if row is None:
                raise RuntimeError("The Vabanque game state is not initialized.")
            current_state = self._state_from_row(row)
            if previous_event is not None:
                connection.commit()
                event = GameEvent.from_dict(
                    json.loads(previous_event["event_json"])
                )
                return CommandResult(current_state, event, duplicate=True)

            transition = transition_game_state(
                current_state,
                command_type,
                payload,
                now=now,
            )
            if transition is None:
                connection.commit()
                return CommandResult(current_state, None)

            next_state, event_type = transition
            save_display_defaults = command_type in {
                "SAVE_ANIMATION_FONT_DEFAULTS",
                "SAVE_DISPLAY_DEFAULTS",
            }
            if next_state == current_state and not save_display_defaults:
                connection.commit()
                return CommandResult(current_state, None)
            if save_display_defaults:
                connection.execute(
                    """
                    INSERT OR REPLACE INTO game_preferences (
                        preference_key, value_json
                    ) VALUES ('animation_font_defaults_px', ?)
                    """,
                    (
                        json.dumps(
                            game_state_to_dict(next_state)[
                                "animation_font_settings"
                            ]
                        ),
                    ),
                )
                connection.execute(
                    """
                    INSERT OR REPLACE INTO game_preferences (
                        preference_key, value_json
                    ) VALUES ('host_display_defaults_px', ?)
                    """,
                    (json.dumps(asdict(next_state.host_display_settings)),),
                )
            next_state = replace(
                next_state,
                state_version=current_state.state_version + 1,
            )
            event = self._make_event(
                next_state,
                event_type,
                command_id,
                {"state": game_state_to_dict(next_state)},
            )
            connection.execute(
                """
                UPDATE game_state
                SET state_json = ?, state_version = ?, updated_at = ?
                WHERE id = 1
                """,
                (
                    json.dumps(game_state_to_dict(next_state)),
                    next_state.state_version,
                    time.time(),
                ),
            )
            self._save_event(connection, event)
            connection.commit()
            return CommandResult(next_state, event)

    @staticmethod
    def _state_from_row(row: sqlite3.Row) -> GameState:
        value = json.loads(row["state_json"])
        if not isinstance(value, dict):
            raise ValueError("Persisted Vabanque state is not an object.")
        state = game_state_from_dict(value)
        return replace(state, state_version=int(row["state_version"]))

    @staticmethod
    def _make_event(
        game_state: GameState,
        event_type: str,
        command_id: str | None,
        payload: dict[str, Any],
    ) -> GameEvent:
        return GameEvent(
            event_id=uuid4().hex,
            state_version=game_state.state_version,
            event_type=event_type,
            command_id=command_id,
            payload=payload,
        )

    @staticmethod
    def _save_event(
        connection: sqlite3.Connection,
        event: GameEvent,
    ) -> None:
        connection.execute(
            """
            INSERT INTO game_event_log (
                event_id, state_version, command_id, event_json, created_at
            ) VALUES (?, ?, ?, ?, ?)
            """,
            (
                event.event_id,
                event.state_version,
                event.command_id,
                json.dumps(event.to_dict()),
                time.time(),
            ),
        )


def _legacy_question_id(question_id: str) -> str:
    match = re.fullmatch(r"category_(\d+)_question_(\d+)", question_id)
    if match is None:
        raise ValueError(f"Unknown legacy question identifier: {question_id}")
    category_number, question_number = match.groups()
    return f"round_1_category_{category_number}_question_{question_number}"
