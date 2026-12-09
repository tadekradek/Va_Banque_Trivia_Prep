import json
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from features.paintings_world.ordering import randomize_painting_ids


LEARNING_HISTORY_PATH = (
    Path(__file__).resolve().parents[2]
    / ".data"
    / "paintings_world_learning_history.json"
)


@dataclass(frozen=True)
class LearningRecord:
    session_id: str
    category: str
    started_at: str
    painting_order: tuple[str, ...]
    viewed_painting_ids: tuple[str, ...]


@dataclass(frozen=True)
class LearningHistory:
    sessions: tuple[LearningRecord, ...]
    active_session_id: str | None


def load_learning_history(
    path: Path = LEARNING_HISTORY_PATH,
) -> LearningHistory:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return LearningHistory(sessions=(), active_session_id=None)
    except json.JSONDecodeError as error:
        raise ValueError(f"Learning history file is invalid JSON: {path}") from error

    if not isinstance(raw, dict):
        raise ValueError(f"Learning history file must contain an object: {path}")
    sessions = raw.get("sessions")
    active_session_id = raw.get("active_session_id")
    if (
        not isinstance(sessions, list)
        or (
            active_session_id is not None
            and not isinstance(active_session_id, str)
        )
    ):
        raise ValueError(f"Learning history file has an invalid structure: {path}")

    records: list[LearningRecord] = []
    for session in sessions:
        if (
            not isinstance(session, dict)
            or not isinstance(session.get("session_id"), str)
            or not isinstance(session.get("category"), str)
            or not isinstance(session.get("started_at"), str)
            or not isinstance(session.get("painting_order"), list)
            or not isinstance(session.get("viewed_painting_ids"), list)
            or any(not isinstance(item, str) for item in session["painting_order"])
            or any(
                not isinstance(item, str)
                for item in session["viewed_painting_ids"]
            )
        ):
            raise ValueError(f"Learning history has an invalid session record: {path}")
        if (
            len(set(session["painting_order"])) != len(session["painting_order"])
            or session["viewed_painting_ids"]
            != session["painting_order"][: len(session["viewed_painting_ids"])]
        ):
            raise ValueError(f"Learning history has invalid painting progress: {path}")
        records.append(
            LearningRecord(
                session_id=session["session_id"],
                category=session["category"],
                started_at=session["started_at"],
                painting_order=tuple(session["painting_order"]),
                viewed_painting_ids=tuple(session["viewed_painting_ids"]),
            )
        )

    if active_session_id is not None and not any(
        session.session_id == active_session_id for session in records
    ):
        raise ValueError(f"Active learning session is missing from history: {path}")
    return LearningHistory(tuple(records), active_session_id)


def _save_learning_history(history: LearningHistory, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = path.with_suffix(path.suffix + ".tmp")
    temporary_path.write_text(
        json.dumps(
            {
                "sessions": [asdict(session) for session in history.sessions],
                "active_session_id": history.active_session_id,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    temporary_path.replace(path)


def start_learning_session(
    category: str,
    painting_ids: tuple[str, ...],
    path: Path = LEARNING_HISTORY_PATH,
    *,
    artist_by_id: dict[str, str] | None = None,
) -> LearningHistory:
    if not category.strip():
        raise ValueError("Select a category before starting a Learn session.")
    if not painting_ids:
        raise ValueError("The selected category has no paintings.")

    history = load_learning_history(path)
    ordered_ids = randomize_painting_ids(painting_ids, artist_by_id)
    session = LearningRecord(
        session_id=str(uuid4()),
        category=category,
        started_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        painting_order=ordered_ids,
        viewed_painting_ids=(ordered_ids[0],),
    )
    updated = LearningHistory(
        sessions=(*history.sessions, session),
        active_session_id=session.session_id,
    )
    _save_learning_history(updated, path)
    return updated


def advance_learning_session(
    session_id: str,
    path: Path = LEARNING_HISTORY_PATH,
) -> LearningHistory:
    history = load_learning_history(path)
    session = next(
        (item for item in history.sessions if item.session_id == session_id),
        None,
    )
    if session is None:
        raise ValueError("The Learn session is not in the saved history.")
    if len(session.viewed_painting_ids) >= len(session.painting_order):
        raise ValueError("All paintings in this category have been viewed.")

    updated_session = LearningRecord(
        session_id=session.session_id,
        category=session.category,
        started_at=session.started_at,
        painting_order=session.painting_order,
        viewed_painting_ids=(
            *session.viewed_painting_ids,
            session.painting_order[len(session.viewed_painting_ids)],
        ),
    )
    updated = LearningHistory(
        sessions=tuple(
            updated_session if item.session_id == session_id else item
            for item in history.sessions
        ),
        active_session_id=history.active_session_id,
    )
    _save_learning_history(updated, path)
    return updated


def finish_learning_session(
    session_id: str,
    path: Path = LEARNING_HISTORY_PATH,
) -> LearningHistory:
    history = load_learning_history(path)
    if not any(session.session_id == session_id for session in history.sessions):
        raise ValueError("The Learn session is not in the saved history.")
    updated = LearningHistory(
        sessions=history.sessions,
        active_session_id=(
            None
            if history.active_session_id == session_id
            else history.active_session_id
        ),
    )
    _save_learning_history(updated, path)
    return updated


def delete_learning_session(
    session_id: str,
    path: Path = LEARNING_HISTORY_PATH,
) -> LearningHistory:
    history = load_learning_history(path)
    sessions = tuple(
        session for session in history.sessions if session.session_id != session_id
    )
    if len(sessions) == len(history.sessions):
        return history
    updated = LearningHistory(
        sessions=sessions,
        active_session_id=(
            None
            if history.active_session_id == session_id
            else history.active_session_id
        ),
    )
    _save_learning_history(updated, path)
    return updated


def clear_learning_history(
    path: Path = LEARNING_HISTORY_PATH,
) -> LearningHistory:
    history = LearningHistory(sessions=(), active_session_id=None)
    _save_learning_history(history, path)
    return history
