import streamlit as st

from features.maps.guess_capitals import render as render_guess_capitals
from features.maps.guess_country import (
    CONTINENT_SELECTION_KEY,
    render as render_guess_country,
)


_TAB_SELECTION_KEY = "maps_tab_selection"
_GUESS_COUNTRY = "Guess Country"
_GUESS_CAPITALS = "Guess Capitals"


def render() -> None:
    with st.sidebar:
        st.markdown("**Around the World Map Tabs:**")
        with st.container(key="maps-tab-list"):
            selected_tab = st.radio(
                "Around the World Map Tabs",
                (_GUESS_COUNTRY, _GUESS_CAPITALS),
                index=0,
                key=_TAB_SELECTION_KEY,
                label_visibility="collapsed",
            )
        st.divider()

    if selected_tab == _GUESS_CAPITALS:
        st.title("Around the World Map")
        render_guess_capitals()
    else:
        continent = st.session_state.get(CONTINENT_SELECTION_KEY, "Europe")
        st.title(f"Around the World Map - {continent}")
        render_guess_country()
