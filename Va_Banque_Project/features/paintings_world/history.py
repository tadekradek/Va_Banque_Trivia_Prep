import json
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal
from uuid import uuid4

from features.paintings_world.ordering import randomize_painting_ids


HISTORY_PATH = (
    Path(__file__).resolve().parents[2] / ".data" / "paintings_world_quizzes.json"
)


@dataclass(frozen=True)
class QuizItemResult:
    title_solved: bool = False
    artist_solved: bool = False
    title_had_incorrect_answer: bool | None = False
    artist_had_incorrect_answer: bool | None = False
    revealed: bool = False
    polish_title: str = ""
    artist_name: str = ""


@dataclass(frozen=True)
class QuizFieldStatistics:
    knew_first_attempt: int
    revealed: int
    eventually_identified: int
    first_attempt_items: tuple[str, ...]


@dataclass(frozen=True)
class QuizRecord:
    quiz_id: str
    started_at: str
    painting_ids: tuple[str, ...]
    categories: tuple[str, ...] = ()
    painting_order: tuple[str, ...] = ()
    total_available_items: int | None = None
    results: tuple[QuizItemResult | None, ...] = ()


@dataclass(frozen=True)
class QuizStatistics:
    title: QuizFieldStatistics
    author: QuizFieldStatistics
    revealed: int
    did_not_know_at_all: int
    tracked: int
    total_available_items: int | None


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
        categories = quiz.get("categories", [])
        if (
            not isinstance(categories, list)
            or any(not isinstance(category, str) for category in categories)
        ):
            raise ValueError(f"Quiz history file has an invalid quiz record: {path}")
        painting_ids = tuple(quiz["painting_ids"])
        painting_order = quiz.get("painting_order", [])
        total_available_items = quiz.get("total_available_items")
        if (
            not isinstance(painting_order, list)
            or any(not isinstance(item, str) for item in painting_order)
            or len(set(painting_order)) != len(painting_order)
            or (
                total_available_items is not None
                and (
                    type(total_available_items) is not int
                    or total_available_items < 1
                )
            )
            or (
                total_available_items is not None
                and total_available_items != len(painting_order)
            )
        ):
            raise ValueError(f"Quiz history file has an invalid quiz record: {path}")
        if "results" not in quiz:
            results: tuple[QuizItemResult | None, ...] = (None,) * len(painting_ids)
        else:
            raw_results = quiz["results"]
            if (
                not isinstance(raw_results, list)
                or len(raw_results) != len(painting_ids)
            ):
                raise ValueError(f"Quiz history file has an invalid quiz record: {path}")
            parsed_results: list[QuizItemResult | None] = []
            result_fields = {
                "title_solved",
                "artist_solved",
                "title_had_incorrect_answer",
                "artist_had_incorrect_answer",
                "revealed",
                "polish_title",
                "artist_name",
            }
            legacy_result_fields = {
                "title_solved",
                "artist_solved",
                "had_incorrect_answer",
                "revealed",
            }
            for result in raw_results:
                if result is None:
                    parsed_results.append(None)
                    continue
                if not isinstance(result, dict):
                    raise ValueError(
                        f"Quiz history file has an invalid quiz record: {path}"
                    )
                if set(result) == legacy_result_fields:
                    if any(type(result[field]) is not bool for field in result):
                        raise ValueError(
                            f"Quiz history file has an invalid quiz record: {path}"
                        )
                    legacy_miss = result["had_incorrect_answer"]
                    parsed_results.append(
                        QuizItemResult(
                            title_solved=result["title_solved"],
                            artist_solved=result["artist_solved"],
                            title_had_incorrect_answer=(
                                None if legacy_miss else False
                            ),
                            artist_had_incorrect_answer=(
                                None if legacy_miss else False
                            ),
                            revealed=result["revealed"],
                        )
                    )
                    continue
                if (
                    set(result) != result_fields
                    or any(
                        type(result[field]) is not bool
                        for field in (
                            "title_solved",
                            "artist_solved",
                            "revealed",
                        )
                    )
                    or any(
                        result[field] is not None
                        and type(result[field]) is not bool
                        for field in (
                            "title_had_incorrect_answer",
                            "artist_had_incorrect_answer",
                        )
                    )
                    or not isinstance(result["polish_title"], str)
                    or not isinstance(result["artist_name"], str)
                ):
                    raise ValueError(
                        f"Quiz history file has an invalid quiz record: {path}"
                    )
                parsed_results.append(QuizItemResult(**result))
            results = tuple(parsed_results)
        records.append(
            QuizRecord(
                quiz_id=quiz["quiz_id"],
                started_at=quiz["started_at"],
                painting_ids=painting_ids,
                categories=tuple(categories),
                painting_order=tuple(painting_order),
                total_available_items=total_available_items,
                results=results,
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


def _field_statistics(
    results: tuple[QuizItemResult | None, ...],
    *,
    field: Literal["title", "author"],
) -> QuizFieldStatistics:
    known_first_attempt: list[str] = []
    revealed = 0
    eventually_identified = 0
    for result in results:
        if result is None:
            continue
        if field == "title":
            solved = result.title_solved
            had_incorrect_answer = result.title_had_incorrect_answer
            item_name = result.polish_title
        else:
            solved = result.artist_solved
            had_incorrect_answer = result.artist_had_incorrect_answer
            item_name = result.artist_name

        if result.revealed and not solved:
            revealed += 1
        if solved and had_incorrect_answer is False:
            known_first_attempt.append(item_name)
        if solved and had_incorrect_answer is True and not result.revealed:
            eventually_identified += 1

    return QuizFieldStatistics(
        knew_first_attempt=len(known_first_attempt),
        revealed=revealed,
        eventually_identified=eventually_identified,
        first_attempt_items=tuple(
            dict.fromkeys(item for item in known_first_attempt if item)
        ),
    )


def quiz_statistics(quiz: QuizRecord) -> QuizStatistics:
    tracked_results = tuple(result for result in quiz.results if result is not None)
    return QuizStatistics(
        title=_field_statistics(tracked_results, field="title"),
        author=_field_statistics(tracked_results, field="author"),
        revealed=sum(result.revealed for result in tracked_results),
        did_not_know_at_all=sum(
            result.revealed
            and not result.title_solved
            and not result.artist_solved
            for result in tracked_results
        ),
        tracked=len(tracked_results),
        total_available_items=quiz.total_available_items,
    )


def start_quiz(
    available_painting_ids: tuple[str, ...],
    path: Path = HISTORY_PATH,
    *,
    categories: tuple[str, ...] = (),
    artist_by_id: dict[str, str] | None = None,
) -> QuizHistory:
    history = load_quiz_history(path)
    if not available_painting_ids:
        raise ValueError("There are no paintings with available image files.")
    painting_order = randomize_painting_ids(
        available_painting_ids,
        artist_by_id,
    )
    quiz_id = str(uuid4())
    quiz = QuizRecord(
        quiz_id=quiz_id,
        started_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        painting_ids=(painting_order[0],),
        categories=categories,
        painting_order=painting_order,
        total_available_items=len(painting_order),
        results=(QuizItemResult(),),
    )
    updated = QuizHistory(
        quizzes=(*history.quizzes, quiz),
        active_quiz_id=quiz_id,
    )
    _save_quiz_history(updated, path)
    return updated


def record_quiz_item_result(
    quiz_id: str,
    item_index: int,
    *,
    title_solved: bool,
    artist_solved: bool,
    title_had_incorrect_answer: bool = False,
    artist_had_incorrect_answer: bool = False,
    revealed: bool = False,
    polish_title: str = "",
    artist_name: str = "",
    path: Path = HISTORY_PATH,
) -> QuizHistory:
    history = load_quiz_history(path)
    active_quiz = next(
        (quiz for quiz in history.quizzes if quiz.quiz_id == quiz_id),
        None,
    )
    if active_quiz is None:
        raise ValueError("The quiz is not in the saved history.")
    if item_index < 0 or item_index >= len(active_quiz.painting_ids):
        raise ValueError("The quiz item is not in the saved history.")

    results = list(active_quiz.results)
    if len(results) < len(active_quiz.painting_ids):
        results.extend([None] * (len(active_quiz.painting_ids) - len(results)))
    previous = results[item_index] or QuizItemResult()

    def merge_incorrect(previous_value: bool | None, current_value: bool) -> bool | None:
        if previous_value is None:
            return True if current_value else None
        return previous_value or current_value

    results[item_index] = QuizItemResult(
        title_solved=previous.title_solved or title_solved,
        artist_solved=previous.artist_solved or artist_solved,
        title_had_incorrect_answer=merge_incorrect(
            previous.title_had_incorrect_answer,
            title_had_incorrect_answer,
        ),
        artist_had_incorrect_answer=merge_incorrect(
            previous.artist_had_incorrect_answer,
            artist_had_incorrect_answer,
        ),
        revealed=previous.revealed or revealed,
        polish_title=polish_title or previous.polish_title,
        artist_name=artist_name or previous.artist_name,
    )
    updated_quiz = QuizRecord(
        quiz_id=active_quiz.quiz_id,
        started_at=active_quiz.started_at,
        painting_ids=active_quiz.painting_ids,
        categories=active_quiz.categories,
        painting_order=active_quiz.painting_order,
        total_available_items=active_quiz.total_available_items,
        results=tuple(results),
    )
    updated = QuizHistory(
        quizzes=tuple(
            updated_quiz if quiz.quiz_id == quiz_id else quiz
            for quiz in history.quizzes
        ),
        active_quiz_id=history.active_quiz_id,
    )
    _save_quiz_history(updated, path)
    return updated


def advance_quiz(
    available_painting_ids: tuple[str, ...],
    quiz_id: str | None = None,
    path: Path = HISTORY_PATH,
    *,
    artist_by_id: dict[str, str] | None = None,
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
    if not available_painting_ids:
        raise ValueError("There are no paintings with available image files.")
    if (
        active_quiz.painting_order
        and set(active_quiz.painting_order) == set(available_painting_ids)
    ):
        painting_order = active_quiz.painting_order
    else:
        painting_order = randomize_painting_ids(
            available_painting_ids,
            artist_by_id,
        )
    if len(active_quiz.painting_ids) % len(painting_order) == 0:
        painting_order = randomize_painting_ids(
            available_painting_ids,
            artist_by_id,
        )
    next_id = painting_order[len(active_quiz.painting_ids) % len(painting_order)]
    previous_results = active_quiz.results
    if len(previous_results) < len(active_quiz.painting_ids):
        previous_results = (
            *previous_results,
            *((None,) * (len(active_quiz.painting_ids) - len(previous_results))),
        )
    updated_quiz = QuizRecord(
        quiz_id=active_quiz.quiz_id,
        started_at=active_quiz.started_at,
        painting_ids=(*active_quiz.painting_ids, next_id),
        categories=active_quiz.categories,
        painting_order=painting_order,
        total_available_items=len(painting_order),
        results=(*previous_results, QuizItemResult()),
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


def finish_quiz(
    quiz_id: str,
    path: Path = HISTORY_PATH,
) -> QuizHistory:
    history = load_quiz_history(path)
    if not any(quiz.quiz_id == quiz_id for quiz in history.quizzes):
        raise ValueError("The quiz is not in the saved history.")
    updated = QuizHistory(
        quizzes=history.quizzes,
        active_quiz_id=(
            None
            if history.active_quiz_id == quiz_id
            else history.active_quiz_id
        ),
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
