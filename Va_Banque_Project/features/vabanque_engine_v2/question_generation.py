from __future__ import annotations

import json
from collections.abc import Sequence

from features.vabanque_engine_v2.calibration_ladders import (
    CalibrationReference,
)
from features.vabanque_engine_v2.config import PREVIOUS_QUESTIONS_MODES


QUESTION_DIFFICULTY_TEXT = (
    "Poziom trudności: 1/5 – najbardziej podstawowe, powszechnie znane "
    "informacje; odpowiedź zna każdy dorosły Polak, także osoba, która "
    "tematem się nie interesuje. Wybieraj najsłynniejszą encję z kategorii "
    "i jej najsłynniejszy fakt. Jeden wyraźny trop w wskazówce jest dozwolony.",
    "Poziom trudności: 2/5 – dobrze znane informacje; odpowiedź zna "
    "większość osób z dobrą wiedzą ogólną, nawet bez zainteresowania tematem. "
    "Wybieraj znane encje i popularne fakty. Jeden wyraźny trop w wskazówce "
    "jest dozwolony.",
    "Poziom trudności: 3/5 – średni poziom teleturniejowy; odpowiedź zna "
    "osoba, która regularnie ogląda teleturnieje lub interesuje się tematem "
    "rekreacyjnie. Wybieraj encje rozpoznawalne, ale nie pierwsze z brzegu, "
    "albo mniej oczywisty fakt o bardzo znanej encji.",
    "Poziom trudności: 4/5 – trudniejszy poziom; odpowiedź zna osoba "
    "zorientowana w temacie (zaangażowany kibic, czytelnik, hobbysta) oraz "
    "erudyta. Wybieraj mniej oczywisty fakt o znanej encji albo encję znaną "
    "z mediów głównego nurtu, ale rzadziej wspominaną.",
    "Poziom trudności: 5/5 – pytania dla doświadczonych graczy "
    "teleturniejowych. Trudność buduj głównie przez mniej oczywisty fakt o "
    "znanej encji, a nie przez encję niszową. Encja i fakt muszą nadal "
    "pochodzić z wiedzy dostępnej w mediach ogólnych, szkole lub popkulturze, "
    "a nie ze środowiska danej dziedziny.",
)

DEPTH_TEXT = {
    1: (
        "Głębokość 1 (dział główny): Pula encji jest ogromna, więc pełna "
        "skala 1-5 ma sens. Pytaj o kanon całego działu (największe epoki, "
        "dzieła, postacie, pojęcia), a nie o jego poddziedziny. Poziom 5 to "
        "nadal fakt z kanonu, tylko mniej oczywisty."
    ),
    2: (
        "Głębokość 2 (poddziedzina): Zakres jest węższy, ale szczegółowość "
        "pytań taka sama jak na głębokości 1. Pytaj o główne, powszechnie "
        "znane zagadnienia poddziedziny (kiedy i gdzie raczej niż kto i jak "
        "dowodził). Trudność podnoś wyborem mniej oczywistego faktu, nie "
        "niszowej encji."
    ),
    3: (
        "Głębokość 3 (wąski wycinek): Skala trudności działa tak samo jak "
        "w szerokich kategoriach: 5/5 ma być równie trudne dla widza jak "
        "piątka w każdej innej kategorii. W wąskim wycinku trudność budujesz "
        "głównie przez mniej oczywisty fakt o znanej encji, a nie przez "
        "encję znaną tylko środowisku. Nigdy nie schodź do drugiego planu "
        "(trenerzy, sędziowie, działacze), szczegółów jednej walki, meczu "
        "lub edycji ani do pytań wymagających znajomości dwóch encji naraz, "
        "na żadnym poziomie. Jeśli kategoria ma mało znanych encji, "
        "wyczerpuj je faktami o rosnącym stopniu trudności zamiast sięgać "
        "po niszowe."
    ),
}


def build_agent_message(
    question_number: int,
    *,
    generated_category: str,
    hierarchy: str,
    selected_level: int,
    category_brief: str,
    avoid: Sequence[str],
    forbidden_answers: Sequence[str] = (),
    perspective: str | None,
    answer_type: str,
    answer_shape: str,
    calibration_ladders: Sequence[CalibrationReference] | None,
    previous_questions: Sequence[object] = (),
    previous_questions_mode: str = "answers_only",
) -> str:
    if not 1 <= question_number <= len(QUESTION_DIFFICULTY_TEXT):
        raise ValueError("Question number must be from 1 to 5.")
    if (
        not generated_category.strip()
        or not hierarchy.strip()
        or not answer_type.strip()
    ):
        raise ValueError(
            "Category, hierarchy, and answer type are required."
        )
    if selected_level not in (1, 2, 3):
        raise ValueError("Selected category level must be from 1 to 3.")
    if any(not isinstance(item, str) or not item.strip() for item in avoid):
        raise ValueError("Avoid items must be non-empty strings.")
    if any(
        not isinstance(item, str) or not item.strip()
        for item in forbidden_answers
    ):
        raise ValueError("Forbidden answers must be non-empty strings.")
    if previous_questions_mode not in PREVIOUS_QUESTIONS_MODES:
        raise ValueError(
            "Previous-questions mode must be 'answers_only' or 'full'."
        )

    lines = [
        f"Kategoria: {generated_category.strip()}",
        f"Hierarchia: {hierarchy.strip()}",
        f"Wylosowany poziom: {selected_level}",
        f"Głębokość: {DEPTH_TEXT[selected_level]}",
        "Opis kategorii: "
        + (
            category_brief.strip()
            if category_brief.strip()
            else "brak danych (typ zapisany przed aktualizacją)"
        ),
        "Unikaj: "
        + (
            "; ".join(item.strip() for item in avoid)
            if avoid
            else "brak danych (typ zapisany przed aktualizacją)"
        ),
    ]
    if forbidden_answers:
        lines.append(
            "Zakazane odpowiedzi: "
            + "; ".join(answer.strip() for answer in forbidden_answers)
        )
    if perspective is not None and perspective.strip():
        lines.append(f"Perspektywa: {perspective.strip()}")
    lines.extend(
        (
            f"Typ Odpowiedzi: {answer_type.strip()}",
            "Kształt odpowiedzi: "
            + (
                answer_shape.strip()
                if answer_shape.strip()
                else "brak danych (typ zapisany przed aktualizacją)"
            ),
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
