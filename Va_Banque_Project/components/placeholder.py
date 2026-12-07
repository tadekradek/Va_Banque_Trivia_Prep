import streamlit as st


def render_placeholder(title: str) -> None:
    st.title(title)
    st.info("This page is a placeholder for a future feature.")
