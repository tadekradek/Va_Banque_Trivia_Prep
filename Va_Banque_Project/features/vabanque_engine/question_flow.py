from __future__ import annotations

from dataclasses import dataclass
import json
import textwrap

from features.vabanque_engine.answer_types import AnswerTypeGroup


QUESTION_COUNT = 5


@dataclass(frozen=True)
class GeneratedQuestion:
    clue: str
    answer: str

    def as_dict(self) -> dict[str, str]:
        return {"clue": self.clue, "answer": self.answer}


@dataclass(frozen=True)
class QuestionFlow:
    original_category: str
    level_1_hierarchy: str
    category: str
    tweaker_performed: bool
    question_type_groups: tuple[AnswerTypeGroup, ...]
    answer_types: tuple[str, ...] | None
    questions: tuple[GeneratedQuestion, ...]


def parse_generated_question(
    content: str,
    question_number: int,
) -> GeneratedQuestion:
    try:
        payload = json.loads(content)
    except json.JSONDecodeError as error:
        raise ValueError(
            f"Question {question_number}/5 response is not valid JSON."
        ) from error

    if not isinstance(payload, dict):
        raise ValueError(
            f"Question {question_number}/5 response must be a JSON object."
        )

    clue = payload.get("clue")
    answer = payload.get("answer")
    if (
        not isinstance(clue, str)
        or not clue.strip()
        or not isinstance(answer, str)
        or not answer.strip()
    ):
        raise ValueError(
            f"Question {question_number}/5 response must contain non-empty "
            "string fields 'clue' and 'answer'."
        )
    return GeneratedQuestion(clue=clue.strip(), answer=answer.strip())


def build_question_graph_dot(flow: QuestionFlow) -> str:
    if len(flow.questions) != QUESTION_COUNT:
        raise ValueError("The question flow must contain five questions.")
    if not flow.category.strip() or not flow.original_category.strip():
        raise ValueError("The question flow must contain a category.")
    if not flow.level_1_hierarchy.strip():
        raise ValueError("The question flow must contain a level-1 hierarchy.")

    if flow.tweaker_performed:
        answer_types = (
            "Not drawn (category twist applied)",
        ) * QUESTION_COUNT
        group_labels = ("Type generation bypassed\nCategory twist applied",)
        group_ids = ("types_bypassed",)
    else:
        if (
            flow.answer_types is None
            or len(flow.answer_types) != QUESTION_COUNT
            or any(not answer_type.strip() for answer_type in flow.answer_types)
        ):
            raise ValueError(
                "The question flow must contain five drawn answer types."
            )
        if not flow.question_type_groups:
            raise ValueError(
                "The question flow must contain generated answer-type groups."
            )
        answer_types = flow.answer_types
        group_ids = tuple(
            f"type_group_{index}"
            for index in range(1, len(flow.question_type_groups) + 1)
        )
        group_labels = tuple(
            "\n".join(
                (
                    _wrap(group.name),
                    *(
                        _wrap(f"- {answer_type}")
                        for answer_type in group.types
                    ),
                )
            )
            for group in flow.question_type_groups
        )

    lines = [
        "digraph QuestionFlow {",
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
                    f"Generated category: {_wrap(flow.original_category)}",
                    f"Level-1 hierarchy: {_wrap(flow.level_1_hierarchy)}",
                )
            )
            + ', fillcolor="#e0f2fe"];'
        ),
    ]

    if flow.tweaker_performed:
        tweaker_label = (
            "Tweaker: performed",
            f"Tweaked category: {_wrap(flow.category)}",
        )
    else:
        tweaker_label = ("Tweaker: not performed",)
    lines.extend(
        (
            "  tweaker [label="
            + _dot_label(tweaker_label)
            + ', fillcolor="#fef3c7"];',
        )
    )

    for node_id, label in zip(group_ids, group_labels):
        lines.append(
            f"  {node_id} [label={json.dumps(label, ensure_ascii=False)}, "
            'fillcolor="#ede9fe"];'
        )
    if len(group_ids) > 1:
        lines.append(
            "  { rank=same; " + "; ".join(group_ids) + "; }"
        )

    answer_type_label = ["Answer types"]
    answer_type_label.extend(
        f"{index}/5: {_wrap(answer_type)}"
        for index, answer_type in enumerate(answer_types, start=1)
    )
    lines.append(
        "  drawn_types [label="
        + _dot_label(answer_type_label)
        + ', fillcolor="#dcfce7"];'
    )

    question_ids = tuple(
        f"question_{question_number}"
        for question_number in range(1, QUESTION_COUNT + 1)
    )
    for question_number, (question_id, question) in enumerate(
        zip(question_ids, flow.questions),
        start=1,
    ):
        question_type = answer_types[question_number - 1]
        question_label = (
            f"{question_number}/5",
            f"Category: {_wrap(flow.category)}",
            f"Question type: {_wrap(question_type)}",
            f"Clue: {_wrap(question.clue)}",
            f"Correct answer: {_wrap(question.answer)}",
        )
        lines.append(
            f"  {question_id} [label={_dot_label(question_label)}, "
            'fillcolor="#f1f5f9"];'
        )
    lines.append("  { rank=same; " + "; ".join(question_ids) + "; }")

    lines.append("  category -> tweaker;")
    lines.extend(f"  tweaker -> {node_id};" for node_id in group_ids)
    lines.extend(
        f"  {node_id} -> drawn_types;" for node_id in group_ids
    )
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
