"""Persistent records and statistics for country-map quizzes."""

import json
import random
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal
from uuid import uuid4


QuizStatus = Literal["active", "completed", "forfeited"]
QUIZ_STATUSES = frozenset({"active", "completed", "forfeited"})
HISTORY_PATH = (
    Path(__file__).resolve().parents[2]
    / ".data"
    / "maps_country_quizzes.json"
)


@dataclass(frozen=True)
class CountryQuestionResult:
    incorrect_guesses: tuple[str, ...] = ()
    solved: bool = False


@dataclass(frozen=True)
class CountryQuizRecord:
    quiz_id: str
    started_at: str
    continent: str
    country_order: tuple[str, ...]
    current_index: int
    status: QuizStatus
    results: tuple[CountryQuestionResult, ...]


@dataclass(frozen=True)
class CountryQuizHistory:
    quizzes: tuple[CountryQuizRecord, ...]
    active_quiz_id: str | None


@dataclass(frozen=True)
class CountryQuizStatistics:
    total_countries: int
    countries_presented: int
    countries_completed: int
    correct_first_try: int
    solved_after_incorrect_guesses: int
    incorrect_attempts: int


def load_quiz_history(path: Path = HISTORY_PATH) -> CountryQuizHistory:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return CountryQuizHistory(quizzes=(), active_quiz_id=None)
    except json.JSONDecodeError as error:
        raise ValueError(f"Country quiz history is invalid JSON: {path}") from error

    if not isinstance(raw, dict):
        raise ValueError(f"Country quiz history must be an object: {path}")
    raw_quizzes = raw.get("quizzes")
    active_quiz_id = raw.get("active_quiz_id")
    if (
        not isinstance(raw_quizzes, list)
        or (
            active_quiz_id is not None
            and not isinstance(active_quiz_id, str)
        )
    ):
        raise ValueError(f"Country quiz history has an invalid structure: {path}")

    quizzes = tuple(_parse_quiz_record(quiz, path) for quiz in raw_quizzes)
    if len({quiz.quiz_id for quiz in quizzes}) != len(quizzes):
        raise ValueError(f"Country quiz history has duplicate IDs: {path}")
    active_quizzes = tuple(quiz for quiz in quizzes if quiz.status == "active")
    if (
        (active_quiz_id is None and active_quizzes)
        or (
            active_quiz_id is not None
            and (
                len(active_quizzes) != 1
                or active_quizzes[0].quiz_id != active_quiz_id
            )
        )
    ):
        raise ValueError(f"Active country quiz is inconsistent: {path}")
    return CountryQuizHistory(quizzes, active_quiz_id)


def _parse_quiz_record(value: object, path: Path) -> CountryQuizRecord:
    if not isinstance(value, dict):
        raise ValueError(f"Country quiz history has an invalid record: {path}")

    quiz_id = value.get("quiz_id")
    started_at = value.get("started_at")
    continent = value.get("continent")
    raw_order = value.get("country_order")
    current_index = value.get("current_index")
    status = value.get("status")
    raw_results = value.get("results")
    if (
        not isinstance(quiz_id, str)
        or not isinstance(started_at, str)
        or not isinstance(continent, str)
        or not continent.strip()
        or not isinstance(raw_order, list)
        or not raw_order
        or any(not isinstance(country_id, str) or not country_id for country_id in raw_order)
        or len(set(raw_order)) != len(raw_order)
        or type(current_index) is not int
        or not isinstance(status, str)
        or status not in QUIZ_STATUSES
        or not isinstance(raw_results, list)
        or len(raw_results) != len(raw_order)
        or current_index < 0
        or current_index > len(raw_order)
        or (status == "active" and current_index == len(raw_order))
        or (status == "completed" and current_index != len(raw_order))
    ):
        raise ValueError(f"Country quiz history has an invalid record: {path}")

    results: list[CountryQuestionResult] = []
    for result in raw_results:
        if not isinstance(result, dict):
            raise ValueError(f"Country quiz history has an invalid result: {path}")
        incorrect_guesses = result.get("incorrect_guesses")
        solved = result.get("solved")
        if (
            set(result) != {"incorrect_guesses", "solved"}
            or not isinstance(incorrect_guesses, list)
            or any(
                not isinstance(country_id, str) or not country_id
                for country_id in incorrect_guesses
            )
            or type(solved) is not bool
        ):
            raise ValueError(f"Country quiz history has an invalid result: {path}")
        results.append(
            CountryQuestionResult(
                incorrect_guesses=tuple(incorrect_guesses),
                solved=solved,
            )
        )

    return CountryQuizRecord(
        quiz_id=quiz_id,
        started_at=started_at,
        continent=continent,
        country_order=tuple(raw_order),
        current_index=current_index,
        status=status,
        results=tuple(results),
    )


def _save_quiz_history(history: CountryQuizHistory, path: Path) -> None:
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


def start_quiz(
    continent: str,
    country_ids: tuple[str, ...],
    path: Path = HISTORY_PATH,
) -> CountryQuizHistory:
    if not isinstance(continent, str) or not continent.strip():
        raise ValueError("A country quiz requires a continent.")
    if (
        not country_ids
        or any(not isinstance(country_id, str) or not country_id for country_id in country_ids)
        or len(set(country_ids)) != len(country_ids)
    ):
        raise ValueError("A quiz requires a unique list of country IDs.")

    history = load_quiz_history(path)
    quizzes = tuple(
        replace(quiz, status="forfeited")
        if quiz.quiz_id == history.active_quiz_id
        else quiz
        for quiz in history.quizzes
    )
    country_order = tuple(random.sample(country_ids, len(country_ids)))
    quiz = CountryQuizRecord(
        quiz_id=str(uuid4()),
        started_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        continent=continent.strip(),
        country_order=country_order,
        current_index=0,
        status="active",
        results=tuple(CountryQuestionResult() for _ in country_order),
    )
    updated = CountryQuizHistory((*quizzes, quiz), quiz.quiz_id)
    _save_quiz_history(updated, path)
    return updated


def _active_quiz(history: CountryQuizHistory, quiz_id: str) -> CountryQuizRecord:
    quiz = next((item for item in history.quizzes if item.quiz_id == quiz_id), None)
    if (
        quiz is None
        or history.active_quiz_id != quiz_id
        or quiz.status != "active"
    ):
        raise ValueError("The country quiz is not active in history.")
    if quiz.current_index >= len(quiz.country_order):
        raise ValueError("The country quiz has no remaining questions.")
    return quiz


def _save_updated_quiz(
    history: CountryQuizHistory,
    updated_quiz: CountryQuizRecord,
    *,
    active_quiz_id: str | None,
    path: Path,
) -> CountryQuizHistory:
    updated = CountryQuizHistory(
        quizzes=tuple(
            updated_quiz if quiz.quiz_id == updated_quiz.quiz_id else quiz
            for quiz in history.quizzes
        ),
        active_quiz_id=active_quiz_id,
    )
    _save_quiz_history(updated, path)
    return updated


def forfeit_active_quiz(path: Path = HISTORY_PATH) -> CountryQuizHistory:
    history = load_quiz_history(path)
    if history.active_quiz_id is None:
        return history
    quiz = _active_quiz(history, history.active_quiz_id)
    return _save_updated_quiz(
        history,
        replace(quiz, status="forfeited"),
        active_quiz_id=None,
        path=path,
    )


def record_guess(
    quiz_id: str,
    guessed_country_id: str,
    path: Path = HISTORY_PATH,
) -> CountryQuizHistory:
    history = load_quiz_history(path)
    quiz = _active_quiz(history, quiz_id)
    if (
        not isinstance(guessed_country_id, str)
        or guessed_country_id not in quiz.country_order
    ):
        raise ValueError("The selected country is not part of this quiz.")

    results = list(quiz.results)
    result = results[quiz.current_index]
    if result.solved:
        raise ValueError("This country question has already been completed.")

    if guessed_country_id != quiz.country_order[quiz.current_index]:
        results[quiz.current_index] = replace(
            result,
            incorrect_guesses=(*result.incorrect_guesses, guessed_country_id),
        )
        return _save_updated_quiz(
            history,
            replace(quiz, results=tuple(results)),
            active_quiz_id=quiz_id,
            path=path,
        )

    results[quiz.current_index] = replace(result, solved=True)
    next_index = quiz.current_index + 1
    finished = next_index == len(quiz.country_order)
    return _save_updated_quiz(
        history,
        replace(
            quiz,
            current_index=next_index,
            status="completed" if finished else "active",
            results=tuple(results),
        ),
        active_quiz_id=None if finished else quiz_id,
        path=path,
    )


def quiz_statistics(quiz: CountryQuizRecord) -> CountryQuizStatistics:
    completed_results = tuple(result for result in quiz.results if result.solved)
    return CountryQuizStatistics(
        total_countries=len(quiz.country_order),
        countries_presented=min(quiz.current_index + 1, len(quiz.country_order)),
        countries_completed=len(completed_results),
        correct_first_try=sum(
            result.solved and not result.incorrect_guesses
            for result in quiz.results
        ),
        solved_after_incorrect_guesses=sum(
            result.solved and bool(result.incorrect_guesses)
            for result in quiz.results
        ),
        incorrect_attempts=sum(
            len(result.incorrect_guesses) for result in quiz.results
        ),
    )


def delete_quiz(
    quiz_id: str,
    path: Path = HISTORY_PATH,
) -> CountryQuizHistory:
    history = load_quiz_history(path)
    quizzes = tuple(quiz for quiz in history.quizzes if quiz.quiz_id != quiz_id)
    if len(quizzes) == len(history.quizzes):
        return history
    updated = CountryQuizHistory(
        quizzes=quizzes,
        active_quiz_id=(
            None if history.active_quiz_id == quiz_id else history.active_quiz_id
        ),
    )
    _save_quiz_history(updated, path)
    return updated


def clear_quiz_history(path: Path = HISTORY_PATH) -> CountryQuizHistory:
    updated = CountryQuizHistory(quizzes=(), active_quiz_id=None)
    _save_quiz_history(updated, path)
    return updated
