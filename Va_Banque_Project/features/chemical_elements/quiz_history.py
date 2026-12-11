"""Persistent records and statistics for chemical-elements quizzes."""

import json
import random
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal
from uuid import uuid4


QuizMode = Literal["symbol", "element_name", "atomic_number", "atomic_mass"]
QuizStatus = Literal["active", "completed", "forfeited"]
QUIZ_MODES = frozenset(
    {"symbol", "element_name", "atomic_number", "atomic_mass"}
)
HISTORY_PATH = (
    Path(__file__).resolve().parents[2]
    / ".data"
    / "chemical_elements_quizzes.json"
)
IDENTIFY_HISTORY_PATH = (
    Path(__file__).resolve().parents[2]
    / ".data"
    / "chemical_elements_identify_quizzes.json"
)


@dataclass(frozen=True)
class QuizQuestionResult:
    incorrect_guesses: tuple[int, ...] = ()
    incorrect_answers: tuple[str, ...] = ()
    solved: bool = False
    revealed: bool = False


@dataclass(frozen=True)
class QuizRecord:
    quiz_id: str
    started_at: str
    mode: QuizMode
    element_order: tuple[int, ...]
    current_index: int
    status: QuizStatus
    results: tuple[QuizQuestionResult, ...]


@dataclass(frozen=True)
class QuizHistory:
    quizzes: tuple[QuizRecord, ...]
    active_quiz_id: str | None


@dataclass(frozen=True)
class QuizStatistics:
    total_elements: int
    elements_presented: int
    elements_completed: int
    correct_first_try: int
    solved_after_incorrect_guesses: int
    revealed: int
    incorrect_attempts: int


def load_quiz_history(path: Path = HISTORY_PATH) -> QuizHistory:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return QuizHistory(quizzes=(), active_quiz_id=None)
    except json.JSONDecodeError as error:
        raise ValueError(f"Chemical-elements quiz history is invalid JSON: {path}") from error

    if not isinstance(raw, dict):
        raise ValueError(f"Chemical-elements quiz history must be an object: {path}")
    raw_quizzes = raw.get("quizzes")
    active_quiz_id = raw.get("active_quiz_id")
    if (
        not isinstance(raw_quizzes, list)
        or (
            active_quiz_id is not None
            and not isinstance(active_quiz_id, str)
        )
    ):
        raise ValueError(f"Chemical-elements quiz history has an invalid structure: {path}")

    quizzes = tuple(_parse_quiz_record(quiz, path) for quiz in raw_quizzes)
    if len({quiz.quiz_id for quiz in quizzes}) != len(quizzes):
        raise ValueError(f"Chemical-elements quiz history has duplicate IDs: {path}")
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
        raise ValueError(f"Active chemical-elements quiz is inconsistent: {path}")
    return QuizHistory(quizzes, active_quiz_id)


def _parse_quiz_record(value: object, path: Path) -> QuizRecord:
    if not isinstance(value, dict):
        raise ValueError(f"Chemical-elements quiz history has an invalid record: {path}")

    quiz_id = value.get("quiz_id")
    started_at = value.get("started_at")
    mode = value.get("mode")
    raw_order = value.get("element_order")
    current_index = value.get("current_index")
    status = value.get("status")
    raw_results = value.get("results")
    if (
        not isinstance(quiz_id, str)
        or not isinstance(started_at, str)
        or not isinstance(mode, str)
        or mode not in QUIZ_MODES
        or not isinstance(raw_order, list)
        or any(type(number) is not int or number < 1 for number in raw_order)
        or len(set(raw_order)) != len(raw_order)
        or type(current_index) is not int
        or not isinstance(status, str)
        or status not in {"active", "completed", "forfeited"}
        or not isinstance(raw_results, list)
        or len(raw_results) != len(raw_order)
        or current_index < 0
        or current_index > len(raw_order)
        or (status == "active" and current_index == len(raw_order))
        or (status == "completed" and current_index != len(raw_order))
    ):
        raise ValueError(f"Chemical-elements quiz history has an invalid record: {path}")

    results: list[QuizQuestionResult] = []
    for result in raw_results:
        if not isinstance(result, dict):
            raise ValueError(f"Chemical-elements quiz history has an invalid result: {path}")
        incorrect_guesses = result.get("incorrect_guesses")
        incorrect_answers = result.get("incorrect_answers", [])
        solved = result.get("solved")
        revealed = result.get("revealed")
        required_result_fields = {
            "incorrect_guesses",
            "solved",
            "revealed",
        }
        allowed_result_fields = required_result_fields | {"incorrect_answers"}
        if (
            not required_result_fields.issubset(result)
            or not set(result).issubset(allowed_result_fields)
            or not isinstance(incorrect_guesses, list)
            or any(
                type(number) is not int or number < 1
                for number in incorrect_guesses
            )
            or not isinstance(incorrect_answers, list)
            or any(not isinstance(answer, str) for answer in incorrect_answers)
            or type(solved) is not bool
            or type(revealed) is not bool
            or (solved and revealed)
        ):
            raise ValueError(f"Chemical-elements quiz history has an invalid result: {path}")
        results.append(
            QuizQuestionResult(
                incorrect_guesses=tuple(incorrect_guesses),
                incorrect_answers=tuple(incorrect_answers),
                solved=solved,
                revealed=revealed,
            )
        )

    return QuizRecord(
        quiz_id=quiz_id,
        started_at=started_at,
        mode=mode,
        element_order=tuple(raw_order),
        current_index=current_index,
        status=status,
        results=tuple(results),
    )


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


def start_quiz(
    mode: QuizMode,
    atomic_numbers: tuple[int, ...],
    path: Path = HISTORY_PATH,
    *,
    question_count: int | None = None,
) -> QuizHistory:
    if mode not in QUIZ_MODES:
        raise ValueError(f"Unknown chemical-elements quiz mode: {mode}")
    if (
        not atomic_numbers
        or any(type(number) is not int or number < 1 for number in atomic_numbers)
        or len(set(atomic_numbers)) != len(atomic_numbers)
    ):
        raise ValueError("A quiz requires a unique list of valid atomic numbers.")
    if question_count is None:
        question_count = len(atomic_numbers)
    if type(question_count) is not int or not 1 <= question_count <= len(atomic_numbers):
        raise ValueError(
            "The number of quiz questions must be between 1 and the number "
            "of available elements."
        )

    history = load_quiz_history(path)
    quizzes = tuple(
        replace(quiz, status="forfeited")
        if quiz.quiz_id == history.active_quiz_id
        else quiz
        for quiz in history.quizzes
    )
    element_order = tuple(random.sample(atomic_numbers, question_count))
    quiz = QuizRecord(
        quiz_id=str(uuid4()),
        started_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        mode=mode,
        element_order=element_order,
        current_index=0,
        status="active",
        results=tuple(QuizQuestionResult() for _ in element_order),
    )
    updated = QuizHistory((*quizzes, quiz), quiz.quiz_id)
    _save_quiz_history(updated, path)
    return updated


def _active_quiz(history: QuizHistory, quiz_id: str) -> QuizRecord:
    quiz = next((item for item in history.quizzes if item.quiz_id == quiz_id), None)
    if quiz is None or history.active_quiz_id != quiz_id or quiz.status != "active":
        raise ValueError("The chemical-elements quiz is not active in history.")
    if quiz.current_index >= len(quiz.element_order):
        raise ValueError("The chemical-elements quiz has no remaining questions.")
    return quiz


def _save_updated_quiz(
    history: QuizHistory,
    updated_quiz: QuizRecord,
    *,
    active_quiz_id: str | None,
    path: Path,
) -> QuizHistory:
    updated = QuizHistory(
        quizzes=tuple(
            updated_quiz if quiz.quiz_id == updated_quiz.quiz_id else quiz
            for quiz in history.quizzes
        ),
        active_quiz_id=active_quiz_id,
    )
    _save_quiz_history(updated, path)
    return updated


def forfeit_active_quiz(path: Path = HISTORY_PATH) -> QuizHistory:
    history = load_quiz_history(path)
    if history.active_quiz_id is None:
        return history
    active_quiz = _active_quiz(history, history.active_quiz_id)
    return _save_updated_quiz(
        history,
        replace(active_quiz, status="forfeited"),
        active_quiz_id=None,
        path=path,
    )


def record_incorrect_guess(
    quiz_id: str,
    guessed_atomic_number: int,
    path: Path = HISTORY_PATH,
) -> QuizHistory:
    history = load_quiz_history(path)
    quiz = _active_quiz(history, quiz_id)
    if type(guessed_atomic_number) is not int or guessed_atomic_number < 1:
        raise ValueError("The selected element must have a valid atomic number.")
    results = list(quiz.results)
    result = results[quiz.current_index]
    if result.solved or result.revealed:
        raise ValueError("This quiz question has already been completed.")
    results[quiz.current_index] = replace(
        result,
        incorrect_guesses=(*result.incorrect_guesses, guessed_atomic_number),
    )
    return _save_updated_quiz(
        history,
        replace(quiz, results=tuple(results)),
        active_quiz_id=quiz_id,
        path=path,
    )


def record_incorrect_answer(
    quiz_id: str,
    answer: str,
    path: Path = HISTORY_PATH,
) -> QuizHistory:
    if not isinstance(answer, str) or not answer.strip():
        raise ValueError("An incorrect answer must contain text.")
    history = load_quiz_history(path)
    quiz = _active_quiz(history, quiz_id)
    results = list(quiz.results)
    result = results[quiz.current_index]
    if result.solved or result.revealed:
        raise ValueError("This quiz question has already been completed.")
    results[quiz.current_index] = replace(
        result,
        incorrect_answers=(*result.incorrect_answers, answer.strip()),
    )
    return _save_updated_quiz(
        history,
        replace(quiz, results=tuple(results)),
        active_quiz_id=quiz_id,
        path=path,
    )


def record_correct_answer(
    quiz_id: str,
    path: Path = HISTORY_PATH,
) -> QuizHistory:
    history = load_quiz_history(path)
    quiz = _active_quiz(history, quiz_id)
    results = list(quiz.results)
    result = results[quiz.current_index]
    if result.solved or result.revealed:
        raise ValueError("This quiz question has already been completed.")
    results[quiz.current_index] = replace(result, solved=True)
    return _save_updated_quiz(
        history,
        replace(quiz, results=tuple(results)),
        active_quiz_id=quiz_id,
        path=path,
    )


def reveal_current_answer(
    quiz_id: str,
    path: Path = HISTORY_PATH,
) -> QuizHistory:
    history = load_quiz_history(path)
    quiz = _active_quiz(history, quiz_id)
    results = list(quiz.results)
    result = results[quiz.current_index]
    if result.solved or result.revealed:
        raise ValueError("This quiz question has already been completed.")
    results[quiz.current_index] = replace(result, revealed=True)
    return _save_updated_quiz(
        history,
        replace(quiz, results=tuple(results)),
        active_quiz_id=quiz_id,
        path=path,
    )


def advance_quiz(
    quiz_id: str,
    path: Path = HISTORY_PATH,
) -> QuizHistory:
    history = load_quiz_history(path)
    quiz = _active_quiz(history, quiz_id)
    result = quiz.results[quiz.current_index]
    if not result.solved and not result.revealed:
        raise ValueError("Complete or reveal the current answer before advancing.")

    next_index = quiz.current_index + 1
    finished = next_index == len(quiz.element_order)
    updated_quiz = replace(
        quiz,
        current_index=next_index,
        status="completed" if finished else "active",
    )
    return _save_updated_quiz(
        history,
        updated_quiz,
        active_quiz_id=None if finished else quiz_id,
        path=path,
    )


def quiz_statistics(quiz: QuizRecord) -> QuizStatistics:
    completed_results = tuple(
        result for result in quiz.results if result.solved or result.revealed
    )
    return QuizStatistics(
        total_elements=len(quiz.element_order),
        elements_presented=min(quiz.current_index + 1, len(quiz.element_order)),
        elements_completed=len(completed_results),
        correct_first_try=sum(
            result.solved
            and not result.incorrect_guesses
            and not result.incorrect_answers
            for result in quiz.results
        ),
        solved_after_incorrect_guesses=sum(
            result.solved
            and bool(result.incorrect_guesses or result.incorrect_answers)
            for result in quiz.results
        ),
        revealed=sum(result.revealed for result in quiz.results),
        incorrect_attempts=sum(
            len(result.incorrect_guesses) + len(result.incorrect_answers)
            for result in quiz.results
        ),
    )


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
    updated = QuizHistory(quizzes=(), active_quiz_id=None)
    _save_quiz_history(updated, path)
    return updated
