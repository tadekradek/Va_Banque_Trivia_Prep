from __future__ import annotations

from collections.abc import Callable
import sqlite3

import streamlit as st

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
    for question_number, question in enumerate(record.questions, start=1):
        st.markdown(f"**Question {question_number}**")
        st.write(f"Clue: {question.clue}")
        st.write(f"Correct answer: {question.answer}")
