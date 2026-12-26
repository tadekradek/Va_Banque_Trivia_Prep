from __future__ import annotations

import streamlit as st

from features.vabanque_engine.saved_categories import ForbiddenCategoryRecord


def render_forbidden_categories(
    records: tuple[ForbiddenCategoryRecord, ...],
    *,
    title: str = "Forbidden categories and answers",
) -> None:
    if not records:
        st.caption(
            "No forbidden-category matches were recorded for this category."
        )
        return

    with st.expander(title, expanded=False):
        for record in records:
            with st.expander(
                f"{record.category_path} · similarity "
                f"{record.similarity:.3f}",
                expanded=False,
            ):
                if not record.answers:
                    st.caption("No answers were saved for this category.")
                    continue
                st.write("Answers marked as forbidden:")
                for answer in record.answers:
                    st.markdown(f"- {answer}")
