from __future__ import annotations

import hashlib

from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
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
from features.vabanque_engine.saved_categories import (
    ForbiddenCategoryRecord,
    load_saved_categories,
    save_category,
)
from features.vabanque_engine_v2.answer_types import (
    DrawnAnswerType,
    GeneratedAnswerTypeGroup,
    GeneratedAnswerTypePool,
    draw_answer_types,
    parse_generated_answer_type_pool,
)
from features.vabanque_engine_v2.category_similarity import (
    find_similar_categories,
    forbidden_answers_from_matches,
)
from features.vabanque_engine_v2.calibration_ladders import (
    CalibrationReference,
    sample_calibration_references,
)
from features.vabanque_engine_v2.config import (
    CUSTOM_CATEGORY_PROMPT_HISTORY_PATH,
    QUESTION_GENERATION_LOG_PATH,
    QUESTION_GENERATION_MODE,
    TYPE_ANSWER_GENERATION_LOG_PATH,
    TYPE_DATABASE_PATH,
)
from features.vabanque_engine_v2.custom_category import (
    build_custom_category_prompt,
    parse_custom_category_response,
    sample_custom_category_examples,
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
    record_id: int | None
    graph_dot: str
    token_usage: tuple[dict[str, object], ...]
    warnings: tuple[str, ...]
    duration_seconds: float
    questions: tuple[GeneratedQuestion, ...] = ()
    forbidden_categories: tuple[ForbiddenCategoryRecord, ...] = ()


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
    category_context: AnswerTypePromptContext | None = None,
    save_to_category_inventory: bool = True,
    initial_token_usage: tuple[dict[str, object], ...] = (),
) -> AutomaticPopulationResult:
    started_at = perf_counter()
    token_usage: list[dict[str, object]] = []
    warnings: list[str] = []
    level1_ids = tuple(
        domain.domain_id
        for domain in domains
        if domain.hierarchy_level == 1
    )
    if category_context is None:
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
    else:
        root_name = category_context.level1_hierarchy.casefold()
        root = next(
            (
                domain
                for domain in domains
                if domain.hierarchy_level == 1
                and domain.domain_name.casefold() == root_name
            ),
            None,
        )
        if root is None:
            raise ValueError(
                "The custom category's Level 1 hierarchy is not available "
                "in the V2 category database."
            )
        generated_category = GeneratedCategory(root)
        custom_category_id = hashlib.sha256(
            category_context.domain_path.strip().casefold().encode("utf-8")
        ).hexdigest()
        category_context = replace(
            category_context,
            domain_id=f"custom-round-{custom_category_id}",
        )

    set_step("Generating types of answers...")
    type_pool = _generate_answer_type_groups(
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
        type_pool.groups,
        TYPE_DATABASE_PATH,
        category_brief=type_pool.category_brief,
        avoid=type_pool.avoid,
    )
    draws = draw_answer_types(saved_types.groups, QUESTION_COUNT)

    question_context = question_settings.instructions.strip()
    if not question_context:
        raise ValueError(
            "The shared V2 Question Generator system context is empty."
        )

    set_step("Comparing the category with the saved category inventory...")
    similar_categories = find_similar_categories(
        category_context.category_name,
    )
    forbidden_answers = forbidden_answers_from_matches(similar_categories)
    forbidden_categories = tuple(
        ForbiddenCategoryRecord(
            category_path=match.category_path,
            similarity=match.similarity,
            answers=match.answers,
        )
        for match in similar_categories
    )
    set_step(
        f"Marked {len(forbidden_categories)} similar saved categories and "
        f"{len(forbidden_answers)} answers as forbidden."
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
            generated_category=category_context.category_name,
            hierarchy=category_context.domain_path,
            selected_level=category_context.hierarchy_level,
            category_brief=saved_types.category_brief,
            avoid=saved_types.avoid,
            forbidden_answers=forbidden_answers,
            perspective=draw.group_name,
            answer_type=draw.type,
            answer_shape=draw.answer_shape,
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
    _validate_generated_questions(flow.questions)
    set_step("Generating question graph and saving category...")
    graph_dot = build_question_graph_dot(flow)
    record_id = (
        save_category(
            flow.category_name,
            flow.level_1_hierarchy,
            flow.questions,
            token_usage=(*initial_token_usage, *token_usage),
            forbidden_categories=forbidden_categories,
        )
        if save_to_category_inventory
        else None
    )
    saved_category = None
    if record_id is not None:
        saved_records = load_saved_categories(record_ids=(record_id,))
        if len(saved_records) != 1:
            raise ValueError(
                "Generated category was saved but could not be reloaded "
                "from Saved Category Inventory."
            )
        saved_category = saved_records[0]
    return AutomaticPopulationResult(
        category=(
            saved_category.category
            if saved_category is not None
            else flow.category
        ),
        level_1_hierarchy=(
            saved_category.level_1_hierarchy
            if saved_category is not None
            else flow.level_1_hierarchy
        ),
        record_id=record_id,
        graph_dot=graph_dot,
        token_usage=tuple(token_usage),
        warnings=tuple(warnings),
        duration_seconds=perf_counter() - started_at,
        questions=(
            saved_category.questions
            if saved_category is not None
            else flow.questions
        ),
        forbidden_categories=(
            saved_category.forbidden_categories
            if saved_category is not None
            else forbidden_categories
        ),
    )


def _validate_generated_questions(
    questions: tuple[GeneratedQuestion, ...],
) -> None:
    if len(questions) != QUESTION_COUNT:
        raise ValueError(
            f"A generated category must contain exactly {QUESTION_COUNT} "
            "questions."
        )
    for question_number, question in enumerate(questions, start=1):
        if (
            not isinstance(question, GeneratedQuestion)
            or not isinstance(question.clue, str)
            or not question.clue.strip()
            or not isinstance(question.answer, str)
            or not question.answer.strip()
        ):
            raise ValueError(
                f"Question {question_number}/{QUESTION_COUNT} must contain "
                "non-empty string fields 'clue' and 'answer'."
            )


def generate_custom_category_context(
    *,
    topic: str,
    settings: OpenAIChatSettings,
    api_key: str,
    token_usage: list[dict[str, object]],
    warnings: list[str],
) -> AnswerTypePromptContext:
    if not topic.strip():
        raise ValueError("A suggested category title is required.")
    if ">" in topic:
        raise ValueError(
            "Suggested category titles cannot contain the hierarchy "
            "separator '>'."
        )
    if not settings.context_message.strip():
        raise ValueError(
            "The Custom Category Model Context is empty. Restore or enter a "
            "non-empty context before generating a round."
        )

    examples = sample_custom_category_examples()
    prompt = build_custom_category_prompt(topic, examples)
    response = _run_chat_request(
        prompt=prompt,
        settings=settings,
        context_message=settings.context_message,
        history_path=CUSTOM_CATEGORY_PROMPT_HISTORY_PATH,
        history_title="V2 Round Custom Category generator",
        api_key=api_key,
        token_usage=token_usage,
        warnings=warnings,
    )
    category_context = parse_custom_category_response(response)
    path_parts = tuple(
        part.strip() for part in category_context.domain_path.split(">")
    )
    if len(path_parts) == 1 and topic.strip().casefold() != path_parts[0].casefold():
        domain_path = f"{path_parts[0]} > {topic.strip()}"
    else:
        domain_path = " > ".join((*path_parts[:-1], topic.strip()))
    return replace(category_context, domain_path=domain_path)


def _generate_answer_type_groups(
    context: AnswerTypePromptContext,
    settings: OpenAIChatSettings,
    history_path: Path,
    api_key: str,
    token_usage: list[dict[str, object]],
    warnings: list[str],
) -> GeneratedAnswerTypePool:
    base_prompt = (
        f"Kategoria: {context.category_name}\n"
        f"Hierarchia: {context.domain_path}\n"
        f"Poziom 1: {context.level1_hierarchy}\n"
        f"Wylosowany poziom: {context.hierarchy_level}\n"
        f"Ocena kategorii: {context.ocena}\n"
        f"Rozkład klas odpowiedzi: {context.rozklad}"
    )
    response = _run_chat_request(
        prompt=base_prompt,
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
            1,
            response,
            TYPE_ANSWER_GENERATION_LOG_PATH,
        )
    except (OSError, ValueError) as error:
        warnings.append(
            "The type response was generated, but its analysis could "
            f"not be logged: {error}"
        )
    return parse_generated_answer_type_pool(response)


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
        prompt_cache_mode=settings.prompt_cache_mode,
    )
    usage: dict[str, object] = {
        "model": settings.model,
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
    distribution = (
        dict(context.answer_class_distribution)
        if context.answer_class_distribution
        else load_answer_class_distribution(context.domain_id)
    )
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
