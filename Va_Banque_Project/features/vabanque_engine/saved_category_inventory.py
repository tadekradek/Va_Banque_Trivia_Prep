from __future__ import annotations

from collections.abc import Callable
import sqlite3

import streamlit as st

from features.vabanque_engine.forbidden_categories_ui import (
    render_forbidden_categories,
)
from features.vabanque_engine.saved_categories import (
    SavedCategoryRecord,
    load_saved_categories,
)


def render_sidebar(
    load_records: Callable[
        [], tuple[SavedCategoryRecord, ...]
    ] = load_saved_categories,
) -> None:
    with st.sidebar.expander("Saved Category Inventory", expanded=False):
        _render_saved_category_buttons(load_records)


def render_page() -> None:
    st.title("Saved Category Inventory")
    _render_saved_category_buttons(load_saved_categories)


def _render_saved_category_buttons(
    load_records: Callable[[], tuple[SavedCategoryRecord, ...]],
) -> None:
    try:
        records = load_records()
    except (OSError, sqlite3.Error, ValueError) as error:
        st.error(f"Could not load saved category inventory: {error}")
        return

    if not records:
        st.caption("No saved categories yet.")
        return

    for record in records:
        if st.button(
            f"{record.record_id}. {record.category}",
            key=f"vabanque_saved_category_{record.record_id}",
            use_container_width=True,
        ):
            _show_saved_category_record(record)


@st.dialog("Saved category", width="large")
def _show_saved_category_record(record: SavedCategoryRecord) -> None:
    st.subheader(record.category)
    st.caption(f"Record {record.record_id} · Saved at {record.saved_at}")
    st.write(f"Level 1 hierarchy: {record.level_1_hierarchy}")
    token_summary = record.token_usage_summary
    cost = (
        f"${token_summary.gpt_6_luna_cost_usd:.8f}"
        if token_summary.gpt_6_luna_cost_usd is not None
        else "unavailable"
    )
    st.caption(
        "Token usage · input: "
        f"{_display_token_count(token_summary.input_tokens)} · output: "
        f"{_display_token_count(token_summary.output_tokens)} · reasoning: "
        f"{_display_token_count(token_summary.reasoning_tokens)} · "
        f"GPT-6 Luna API cost: {cost} · "
        f"API calls: {len(record.token_usage)}"
    )
    render_forbidden_categories(record.forbidden_categories)
    for question_number, question in enumerate(record.questions, start=1):
        st.markdown(f"**Question {question_number}**")
        st.write(f"Clue: {question.clue}")
        st.write(f"Correct answer: {question.answer}")


def _display_token_count(value: int | None) -> str:
    return str(value) if value is not None else "unavailable"
