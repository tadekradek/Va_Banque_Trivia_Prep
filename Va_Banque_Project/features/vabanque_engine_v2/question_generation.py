from __future__ import annotations

import json
from collections.abc import Sequence

from features.vabanque_engine_v2.calibration_ladders import (
    CalibrationReference,
)
from features.vabanque_engine_v2.config import PREVIOUS_QUESTIONS_MODES


QUESTION_DIFFICULTY_TEXT = (
    "Poziom trudności: 1/5 – najbardziej podstawowe, powszechnie znane "
    "informacje z kategorii; odpowiedź oczywista dla przeciętnego uczestnika "
    "teleturnieju z podstawową wiedzą ogólną. Unikaj wiedzy specjalistycznej.",
    "Poziom trudności: 2/5 – dobrze znane informacje z kategorii; odpowiedź "
    "znana większości osób z dobrą wiedzą ogólną, ale nie tak oczywista jak "
    "na poziomie 1. Wybieraj znane encje lub popularne fakty, unikaj wiedzy "
    "specjalistycznej.",
    "Poziom trudności: 3/5 – średni poziom teleturniejowy; odpowiedź zna "
    "osoba, która regularnie ogląda teleturnieje lub interesuje się tematem. "
    "Wybieraj encje lub fakty znane tylko częściowo, ale bez wiedzy "
    "specjalistycznej.",
    "Poziom trudności: 4/5 – trudniejszy poziom; odpowiedź zna osoba dobrze "
    "obeznana z dziedziną, ale nadal w zasięgu erudyty. Wybieraj mniej "
    "oczywiste encje lub mniej znane fakty o znanych encjach, bez wiedzy "
    "akademickiej i niszowej.",
    "Poziom trudności: 5/5 – pytania dla doświadczonych graczy "
    "teleturniejowych; mniej oczywista encja lub fakt, który zna tylko ktoś "
    "bardzo dobrze obeznany z kategorią. Nadal musi być możliwy do znania "
    "przez erudytę: bez wiedzy specjalistycznej, akademickiej i nadmiernie "
    "niszowej.",
)


def build_agent_message(
    question_number: int,
    *,
    generated_category: str,
    perspective: str | None,
    answer_type: str,
    calibration_ladders: Sequence[CalibrationReference] | None,
    previous_questions: Sequence[object] = (),
    previous_questions_mode: str = "answers_only",
) -> str:
    if not 1 <= question_number <= len(QUESTION_DIFFICULTY_TEXT):
        raise ValueError("Question number must be from 1 to 5.")
    if not generated_category.strip() or not answer_type.strip():
        raise ValueError("Category and answer type are required.")
    if previous_questions_mode not in PREVIOUS_QUESTIONS_MODES:
        raise ValueError(
            "Previous-questions mode must be 'answers_only' or 'full'."
        )

    lines = [f"Kategoria: {generated_category}"]
    if perspective is not None and perspective.strip():
        lines.append(f"Perspektywa: {perspective.strip()}")
    lines.extend(
        (
            f"Typ Odpowiedzi: {answer_type.strip()}",
            QUESTION_DIFFICULTY_TEXT[question_number - 1],
            "",
            "Skala odniesienia (przykłady skali rozpoznawalności, nie wzór stylu):",
            _format_calibration_ladders(calibration_ladders),
        )
    )

    formatted_previous = format_previous_questions(
        previous_questions,
        previous_questions_mode,
    )
    if formatted_previous:
        lines.extend(
            (
                "",
                "Poprzednie Pytania:",
                formatted_previous,
            )
        )
    return "\n".join(lines)


def format_previous_questions(
    previous_questions: Sequence[object],
    mode: str = "answers_only",
) -> str:
    if mode not in PREVIOUS_QUESTIONS_MODES:
        raise ValueError(
            "Previous-questions mode must be 'answers_only' or 'full'."
        )
    if not previous_questions:
        return ""

    formatted_questions = []
    for index, question in enumerate(previous_questions, start=1):
        if not isinstance(question, dict):
            raise ValueError(
                f"Previous question {index} must be a JSON object."
            )
        answer = question.get("answer")
        topic = question.get("topic")
        if not isinstance(answer, str) or not answer.strip():
            raise ValueError(
                f"Previous question {index} must contain a non-empty answer."
            )
        item: dict[str, str] = {"answer": answer.strip()}
        if isinstance(topic, str) and topic.strip():
            item["topic"] = topic.strip()
        if mode == "full":
            clue = question.get("clue")
            if not isinstance(clue, str) or not clue.strip():
                raise ValueError(
                    f"Previous question {index} must contain a non-empty clue."
                )
            item["clue"] = clue.strip()
        formatted_questions.append(item)
    return json.dumps(formatted_questions, ensure_ascii=False, indent=2)


def _format_calibration_ladders(
    calibration_ladders: Sequence[CalibrationReference] | None,
) -> str:
    if not calibration_ladders:
        return "{{calibration_ladders}}"
    return "\n".join(
        ladder.as_prompt_line() for ladder in calibration_ladders
    )
