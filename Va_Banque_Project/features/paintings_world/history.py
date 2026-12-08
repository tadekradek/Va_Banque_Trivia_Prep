import json
import random
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4


HISTORY_PATH = (
    Path(__file__).resolve().parents[2] / ".data" / "paintings_world_quizzes.json"
)


@dataclass(frozen=True)
class QuizRecord:
    quiz_id: str
    started_at: str
    painting_ids: tuple[str, ...]


@dataclass(frozen=True)
class QuizHistory:
    quizzes: tuple[QuizRecord, ...]
    active_quiz_id: str | None


def load_quiz_history(path: Path = HISTORY_PATH) -> QuizHistory:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return QuizHistory(quizzes=(), active_quiz_id=None)
    except json.JSONDecodeError as error:
        raise ValueError(f"Quiz history file is invalid JSON: {path}") from error

    if not isinstance(raw, dict):
        raise ValueError(f"Quiz history file must contain an object: {path}")
    quizzes = raw.get("quizzes")
    active_quiz_id = raw.get("active_quiz_id")
    if (
        not isinstance(quizzes, list)
        or (
            active_quiz_id is not None
            and not isinstance(active_quiz_id, str)
        )
    ):
        raise ValueError(f"Quiz history file has an invalid structure: {path}")

    records: list[QuizRecord] = []
    for quiz in quizzes:
        if (
            not isinstance(quiz, dict)
            or not isinstance(quiz.get("quiz_id"), str)
            or not isinstance(quiz.get("started_at"), str)
            or not isinstance(quiz.get("painting_ids"), list)
            or any(not isinstance(item, str) for item in quiz["painting_ids"])
        ):
            raise ValueError(f"Quiz history file has an invalid quiz record: {path}")
        records.append(
            QuizRecord(
                quiz_id=quiz["quiz_id"],
                started_at=quiz["started_at"],
                painting_ids=tuple(quiz["painting_ids"]),
            )
        )

    if active_quiz_id is not None and not any(
        quiz.quiz_id == active_quiz_id for quiz in records
    ):
        raise ValueError(f"Active quiz is missing from quiz history: {path}")
    return QuizHistory(tuple(records), active_quiz_id)


def _save_quiz_history(history: QuizHistory, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = path.with_suffix(path.suffix + ".tmp")
    temporary_path.write_text(
        json.dumps(
            {
                "quizzes": [asdict(quiz) for quiz in history.quizzes],
                "active_quiz_id": history.active_quiz_id,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    temporary_path.replace(path)


def _next_painting_id(
    history: QuizHistory,
    available_painting_ids: tuple[str, ...],
) -> str:
    if not available_painting_ids:
        raise ValueError("There are no paintings with available image files.")

    display_counts = {painting_id: 0 for painting_id in available_painting_ids}
    for quiz in history.quizzes:
        for painting_id in quiz.painting_ids:
            if painting_id in display_counts:
                display_counts[painting_id] += 1
    least_displayed = min(display_counts.values())
    candidates = [
        painting_id
        for painting_id, count in display_counts.items()
        if count == least_displayed
    ]
    return random.choice(candidates)


def start_quiz(
    available_painting_ids: tuple[str, ...],
    path: Path = HISTORY_PATH,
) -> QuizHistory:
    history = load_quiz_history(path)
    quiz_id = str(uuid4())
    first_painting_id = _next_painting_id(history, available_painting_ids)
    quiz = QuizRecord(
        quiz_id=quiz_id,
        started_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        painting_ids=(first_painting_id,),
    )
    updated = QuizHistory(
        quizzes=(*history.quizzes, quiz),
        active_quiz_id=quiz_id,
    )
    _save_quiz_history(updated, path)
    return updated


def advance_quiz(
    available_painting_ids: tuple[str, ...],
    quiz_id: str | None = None,
    path: Path = HISTORY_PATH,
) -> QuizHistory:
    history = load_quiz_history(path)
    target_quiz_id = quiz_id or history.active_quiz_id
    active_quiz = next(
        (
            quiz
            for quiz in history.quizzes
            if quiz.quiz_id == target_quiz_id
        ),
        None,
    )
    if active_quiz is None:
        raise ValueError("Start a quiz before moving to the next painting.")

    next_id = _next_painting_id(history, available_painting_ids)
    updated_quiz = QuizRecord(
        quiz_id=active_quiz.quiz_id,
        started_at=active_quiz.started_at,
        painting_ids=(*active_quiz.painting_ids, next_id),
    )
    updated = QuizHistory(
        quizzes=tuple(
            updated_quiz if quiz.quiz_id == active_quiz.quiz_id else quiz
            for quiz in history.quizzes
        ),
        active_quiz_id=active_quiz.quiz_id,
    )
    _save_quiz_history(updated, path)
    return updated


def delete_quiz(quiz_id: str, path: Path = HISTORY_PATH) -> QuizHistory:
    history = load_quiz_history(path)
    quizzes = tuple(quiz for quiz in history.quizzes if quiz.quiz_id != quiz_id)
    if len(quizzes) == len(history.quizzes):
        return history
    updated = QuizHistory(
        quizzes=quizzes,
        active_quiz_id=(
            None if history.active_quiz_id == quiz_id else history.active_quiz_id
        ),
    )
    _save_quiz_history(updated, path)
    return updated


def clear_quiz_history(path: Path = HISTORY_PATH) -> QuizHistory:
    history = QuizHistory(quizzes=(), active_quiz_id=None)
    _save_quiz_history(history, path)
    return history
