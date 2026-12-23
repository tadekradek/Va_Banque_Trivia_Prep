from __future__ import annotations

from dataclasses import dataclass
import json
import textwrap

from features.vabanque_engine.question_flow import (
    QUESTION_COUNT,
    GeneratedQuestion,
)
from features.vabanque_engine_v2.answer_types import (
    DrawnAnswerType,
    GeneratedAnswerTypeGroup,
)


@dataclass(frozen=True)
class QuestionFlow:
    category: str
    level_1_hierarchy: str
    answer_type_groups: tuple[GeneratedAnswerTypeGroup, ...]
    draws: tuple[DrawnAnswerType, ...]
    questions: tuple[GeneratedQuestion, ...]

    @property
    def category_name(self) -> str:
        return self.category.rsplit(">", 1)[-1].strip()


def build_question_graph_dot(flow: QuestionFlow) -> str:
    if not flow.category.strip() or not flow.level_1_hierarchy.strip():
        raise ValueError("The question flow must contain a category.")
    if not flow.answer_type_groups:
        raise ValueError("The question flow must contain answer-type groups.")
    if len(flow.draws) != QUESTION_COUNT:
        raise ValueError("The question flow must contain five drawn types.")
    if len(flow.questions) != QUESTION_COUNT:
        raise ValueError("The question flow must contain five questions.")

    lines = [
        "digraph V2QuestionFlow {",
        (
            '  graph [rankdir=LR, bgcolor="transparent", nodesep="0.35", '
            'ranksep="0.65", splines=polyline];'
        ),
        (
            '  node [shape=box, style="rounded,filled", fontname="Arial", '
            'fontsize=10, margin="0.16,0.12", color="#64748b"];'
        ),
        (
            '  edge [color="#64748b", arrowsize=0.8, tailport=e, '
            'headport=w];'
        ),
        (
            "  category [label="
            + _dot_label(
                (
                    f"Generated category: {_wrap(flow.category)}",
                    f"Level-1 hierarchy: {_wrap(flow.level_1_hierarchy)}",
                )
            )
            + ', fillcolor="#e0f2fe"];'
        ),
    ]

    group_ids = tuple(
        f"type_group_{index}"
        for index in range(1, len(flow.answer_type_groups) + 1)
    )
    for group_id, group in zip(group_ids, flow.answer_type_groups):
        group_lines = [_wrap(group.group_name)]
        group_lines.extend(
            _wrap(f"- {answer_type.type} ({answer_type.form})")
            for answer_type in group.types
        )
        lines.append(
            f"  {group_id} [label={_dot_label(group_lines)}, "
            'fillcolor="#ede9fe"];'
        )
    if len(group_ids) > 1:
        lines.append("  { rank=same; " + "; ".join(group_ids) + "; }")

    drawn_type_lines = ["Drawn answer types"]
    drawn_type_lines.extend(
        f"{question_number}/5: {draw.group_name} | "
        f"{_wrap(draw.type)} ({draw.form})"
        for question_number, draw in enumerate(flow.draws, start=1)
    )
    lines.append(
        "  drawn_types [label="
        + _dot_label(drawn_type_lines)
        + ', fillcolor="#dcfce7"];'
    )

    question_ids = tuple(
        f"question_{question_number}"
        for question_number in range(1, QUESTION_COUNT + 1)
    )
    for question_number, (question_id, question, draw) in enumerate(
        zip(question_ids, flow.questions, flow.draws),
        start=1,
    ):
        question_label = (
            f"{question_number}/5",
            f"Category: {_wrap(flow.category)}",
            f"Perspektywa: {_wrap(draw.group_name)}",
            f"Question type: {_wrap(draw.type)}",
            f"Clue: {_wrap(question.clue)}",
            f"Correct answer: {_wrap(question.answer)}",
        )
        lines.append(
            f"  {question_id} [label={_dot_label(question_label)}, "
            'fillcolor="#f1f5f9"];'
        )
    lines.append("  { rank=same; " + "; ".join(question_ids) + "; }")

    lines.extend(f"  category -> {group_id};" for group_id in group_ids)
    lines.extend(f"  {group_id} -> drawn_types;" for group_id in group_ids)
    lines.extend(
        f"  drawn_types -> {question_id};" for question_id in question_ids
    )
    lines.append("}")
    return "\n".join(lines)


def _dot_label(lines: tuple[str, ...] | list[str]) -> str:
    return json.dumps("\n".join(lines), ensure_ascii=False)


def _wrap(value: str, width: int = 34) -> str:
    return textwrap.fill(
        value,
        width=width,
        break_long_words=False,
        break_on_hyphens=False,
    )
