from __future__ import annotations

import sqlite3
from collections.abc import Callable

import streamlit as st

from features.vabanque_engine.forbidden_categories_ui import (
    render_forbidden_categories,
)
from features.vabanque_engine_v2.saved_rounds import (
    SavedRoundRecord,
    TokenUsageSummary,
    load_saved_rounds,
)


def render_page(
    load_records: Callable[[], tuple[SavedRoundRecord, ...]] = (
        load_saved_rounds
    ),
) -> None:
    st.title("Saved Rounds inventory")
    try:
        records = load_records()
    except (OSError, sqlite3.Error, ValueError) as error:
        st.error(f"Could not load saved rounds inventory: {error}")
        return

    if not records:
        st.caption("No saved rounds yet.")
        return

    for record in records:
        if st.button(
            f"{record.record_id}. Round of {len(record.categories)} "
            f"categories · {record.saved_at}",
            key=f"vabanque_saved_round_{record.record_id}",
            use_container_width=True,
        ):
            _show_saved_round_record(record)


@st.dialog("Saved round", width="large")
def _show_saved_round_record(record: SavedRoundRecord) -> None:
    st.caption(f"Round {record.record_id} · Saved at {record.saved_at}")
    _render_usage_summary(record.token_usage_summary)
    for category_index, category in enumerate(record.categories, start=1):
        st.markdown(f"### Category {category_index}: {category.category}")
        st.caption(f"Level 1 hierarchy: {category.level_1_hierarchy}")
        if category.token_summary is not None:
            _render_usage_summary(category.token_summary)
        render_forbidden_categories(
            category.forbidden_categories,
            title=(
                f"Forbidden categories and answers for {category.category}"
            ),
        )
        for question_number, question in enumerate(
            category.questions,
            start=1,
        ):
            st.markdown(f"**Question {question_number}**")
            st.write(f"Clue: {question.clue}")
            st.write(f"Correct answer: {question.answer}")
        if category_index < len(record.categories):
            st.divider()


def _render_usage_summary(summary: TokenUsageSummary) -> None:
    def display(value: int | float | None) -> str:
        return str(value) if value is not None else "unavailable"

    cost = (
        f"${summary.gpt_6_luna_cost_usd:.8f}"
        if summary.gpt_6_luna_cost_usd is not None
        else "unavailable"
    )
    st.caption(
        "Tokens · input: "
        f"{display(summary.input_tokens)} · output: "
        f"{display(summary.output_tokens)} · reasoning: "
        f"{display(summary.reasoning_tokens)} · GPT-6 Luna API cost: {cost}"
    )
