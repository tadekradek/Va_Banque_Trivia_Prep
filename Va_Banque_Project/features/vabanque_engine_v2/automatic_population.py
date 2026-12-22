from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter
from uuid import uuid4

from features.free_chat.history import record_prompt, save_prompt_response
from features.free_chat.ui import OpenAIChatSettings
from features.study_assistant.context import build_context
from features.vabanque_engine.generation import (
    GeneratedCategory,
    generate_categories,
)
from features.vabanque_engine.question_flow import (
    QUESTION_COUNT,
    GeneratedQuestion,
    parse_generated_question,
)
from features.vabanque_engine.saved_categories import save_category
from features.vabanque_engine_v2.answer_types import (
    DrawnAnswerType,
    GeneratedAnswerTypeGroup,
    draw_answer_types,
    parse_generated_answer_type_pool,
)
from features.vabanque_engine_v2.calibration_ladders import (
    CalibrationReference,
    sample_calibration_references,
)
from features.vabanque_engine_v2.config import (
    QUESTION_GENERATION_LOG_PATH,
    QUESTION_GENERATION_MODE,
    TYPE_ANSWER_GENERATION_LOG_PATH,
    TYPE_ANSWER_VALIDATION_RETRY_LIMIT,
    TYPE_DATABASE_PATH,
)
from features.vabanque_engine_v2.data import (
    AnswerTypePromptContext,
    Domain,
    load_answer_class_distribution,
    load_answer_type_prompt_context,
)
from features.vabanque_engine_v2.question_generation import (
    build_agent_message,
)
from features.vabanque_engine_v2.question_log import (
    append_question_generation_log,
)
from features.vabanque_engine_v2.question_flow import (
    QuestionFlow,
    build_question_graph_dot,
)
from features.vabanque_engine_v2.type_generation_log import (
    append_type_generation_log,
)
from features.vabanque_engine_v2.types_database import (
    save_type_database_entry,
)
from services.ai import create_response, response_statistics


@dataclass(frozen=True)
class AutomaticPopulationResult:
    category: str
    level_1_hierarchy: str
    record_id: int
    graph_dot: str
    token_usage: tuple[dict[str, object], ...]
    warnings: tuple[str, ...]
    duration_seconds: float


def run_automatic_population(
    *,
    domains: tuple[Domain, ...],
    level1_weights: Mapping[str, float],
    level2_probability: float,
    level3_probability: float,
    type_settings: OpenAIChatSettings,
    question_settings: OpenAIChatSettings,
    previous_questions_mode: str,
    type_prompt_history_path: Path,
    question_prompt_history_directory: Path,
    type_api_key: str,
    question_api_key: str,
    set_step: Callable[[str], None],
) -> AutomaticPopulationResult:
    started_at = perf_counter()
    token_usage: list[dict[str, object]] = []
    warnings: list[str] = []
    level1_ids = tuple(
        domain.domain_id
        for domain in domains
        if domain.hierarchy_level == 1
    )
    generated_category = generate_categories(
        domains,
        level1_weights,
        {domain_id: level2_probability for domain_id in level1_ids},
        {domain_id: level3_probability for domain_id in level1_ids},
        1,
    )[0]
    category_context = load_answer_type_prompt_context(
        generated_category.path[-1].domain_id
    )

    set_step("Generating types of answers...")
    groups = _generate_answer_type_groups(
        category_context,
        type_settings,
        type_prompt_history_path,
        type_api_key,
        token_usage,
        warnings,
    )
    saved_types = save_type_database_entry(
        category_context.domain_id,
        category_context.domain_path,
        groups,
        TYPE_DATABASE_PATH,
    )
    draws = draw_answer_types(saved_types.groups, QUESTION_COUNT)

    question_context = question_settings.instructions.strip()
    if not question_context:
        raise ValueError(
            "The shared V2 Question Generator system context is empty."
        )

    series_id = uuid4().hex
    questions: list[GeneratedQuestion] = []
    previous_questions: list[dict[str, str]] = []
    for question_number, draw in enumerate(draws, start=1):
        set_step(f"Drawing calibration ladders for Question {question_number}...")
        calibrations = sample_calibration_references(
            generated_category.level1.domain_id
        )
        prompt = build_agent_message(
            question_number,
            generated_category=category_context.domain_path,
            perspective=draw.group_name,
            answer_type=draw.type,
            calibration_ladders=calibrations,
            previous_questions=previous_questions,
            previous_questions_mode=previous_questions_mode,
        )
        set_step(f"Generating Question {question_number}...")
        response = _run_chat_request(
            prompt=prompt,
            settings=question_settings,
            context_message="",
            history_path=_question_history_path(
                question_prompt_history_directory,
                question_number,
            ),
            history_title=f"V2 Question {question_number}/5",
            api_key=question_api_key,
            token_usage=token_usage,
            warnings=warnings,
        )
        question = parse_generated_question(response, question_number)
        _log_question(
            category_context,
            draw,
            question_number,
            calibrations,
            series_id,
            question,
        )
        questions.append(question)
        previous_questions.append(
            {
                "topic": draw.type,
                "clue": question.clue,
                "answer": question.answer,
            }
        )

    flow = _build_question_flow(
        generated_category,
        category_context,
        saved_types.groups,
        draws,
        tuple(questions),
    )
    set_step("Generating question graph and saving category...")
    graph_dot = build_question_graph_dot(flow)
    record_id = save_category(
        flow.category,
        flow.level_1_hierarchy,
        flow.questions,
    )
    return AutomaticPopulationResult(
        category=flow.category,
        level_1_hierarchy=flow.level_1_hierarchy,
        record_id=record_id,
        graph_dot=graph_dot,
        token_usage=tuple(token_usage),
        warnings=tuple(warnings),
        duration_seconds=perf_counter() - started_at,
    )


def _generate_answer_type_groups(
    context: AnswerTypePromptContext,
    settings: OpenAIChatSettings,
    history_path: Path,
    api_key: str,
    token_usage: list[dict[str, object]],
    warnings: list[str],
) -> tuple[GeneratedAnswerTypeGroup, ...]:
    base_prompt = (
        f"Kategoria: {context.domain_path}\n"
        f"Ocena kategorii: {context.ocena}\n"
        f"Rozkład klas odpowiedzi: {context.rozklad}"
    )
    validation_error: ValueError | None = None
    for attempt in range(1, TYPE_ANSWER_VALIDATION_RETRY_LIMIT + 2):
        prompt = base_prompt
        if validation_error is not None:
            prompt = (
                f"{base_prompt}\n\n"
                "Poprzednia odpowiedź nie przeszła walidacji. "
                f"Błąd: {validation_error}\n"
                "Wygeneruj poprawiony JSON zgodny ze schematem. "
                "Zwróć wyłącznie JSON, bez dodatkowego tekstu."
            )
        response = _run_chat_request(
            prompt=prompt,
            settings=settings,
            context_message=settings.context_message,
            history_path=history_path,
            history_title="V2 Type of Answers generator",
            api_key=api_key,
            token_usage=token_usage,
            warnings=warnings,
        )
        try:
            append_type_generation_log(
                context.domain_id,
                context.domain_path,
                attempt,
                response,
                TYPE_ANSWER_GENERATION_LOG_PATH,
            )
        except (OSError, ValueError) as error:
            warnings.append(
                "The type response was generated, but its analysis could "
                f"not be logged: {error}"
            )
        try:
            return parse_generated_answer_type_pool(response).groups
        except ValueError as error:
            validation_error = error

    raise ValueError(
        "Answer types remained invalid after "
        f"{TYPE_ANSWER_VALIDATION_RETRY_LIMIT} retries: {validation_error}"
    )


def _run_chat_request(
    *,
    prompt: str,
    settings: OpenAIChatSettings,
    context_message: str,
    history_path: Path,
    history_title: str,
    api_key: str,
    token_usage: list[dict[str, object]],
    warnings: list[str],
) -> str:
    prompt_record = record_prompt(prompt, history_path)
    input_messages: list[dict[str, str]] = []
    if context_message.strip():
        input_messages.append(
            {"role": "user", "content": context_message}
        )
    input_messages.extend(build_context([], prompt))
    response = create_response(
        api_key=api_key,
        model=settings.model,
        instructions=settings.instructions.strip(),
        input=input_messages,
        max_output_tokens=settings.max_output_tokens,
        reasoning_effort=settings.reasoning_effort,
        verbosity=settings.verbosity,
        thinking_enabled=settings.thinking_enabled,
    )
    usage: dict[str, object] = {
        **response_statistics(response),
        "output_token_limit": settings.max_output_tokens,
    }
    token_usage.append(usage)
    if usage["status"] != "completed":
        raise ValueError(
            f"{history_title} response status: {usage['status']}; "
            f"reason: {usage.get('incomplete_reason') or 'unavailable'}."
        )

    answer = response.output_text.strip()
    if not answer:
        raise ValueError(f"{history_title} returned an empty response.")
    try:
        save_prompt_response(prompt_record.prompt_id, answer, history_path)
    except (OSError, ValueError) as error:
        warnings.append(
            f"{history_title} response was generated, but its prompt history "
            f"could not be updated: {error}"
        )
    return answer


def _build_question_flow(
    generated_category: GeneratedCategory,
    context: AnswerTypePromptContext,
    groups: tuple[GeneratedAnswerTypeGroup, ...],
    draws: tuple[DrawnAnswerType, ...],
    questions: tuple[GeneratedQuestion, ...],
) -> QuestionFlow:
    return QuestionFlow(
        category=context.domain_path,
        level_1_hierarchy=generated_category.level1.domain_name,
        answer_type_groups=groups,
        draws=draws,
        questions=questions,
    )


def _log_question(
    context: AnswerTypePromptContext,
    draw: DrawnAnswerType,
    difficulty: int,
    calibrations: tuple[CalibrationReference, ...],
    series_id: str,
    question: GeneratedQuestion,
) -> None:
    distribution = load_answer_class_distribution(context.domain_id)
    normalized_type = draw.type.strip().casefold()
    answer_class = next(
        (
            class_name
            for class_name in distribution
            if class_name.casefold() == normalized_type
        ),
        None,
    )
    append_question_generation_log(
        {
            "domain_id": context.domain_id,
            "mode": QUESTION_GENERATION_MODE,
            "perspective": draw.group_name,
            "answer_type": draw.type,
            "answer_form": draw.form,
            "answer_class": answer_class,
            "difficulty": difficulty,
            "calibration_domain_ids": [
                ladder.main_category_id
                for ladder in calibrations
                if ladder.main_category_id is not None
            ],
            "calibration_root_labels": [
                ladder.level_1_hierarchy for ladder in calibrations
            ],
            "series_id": series_id,
            "clue": question.clue,
            "answer": question.answer,
        },
        QUESTION_GENERATION_LOG_PATH,
    )


def _question_history_path(
    directory: Path,
    question_number: int,
) -> Path:
    return Path(directory) / (
        f"vabanque_engine_v2_question_{question_number}_of_5_prompts.json"
    )
