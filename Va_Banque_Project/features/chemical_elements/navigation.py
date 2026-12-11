import streamlit as st

from features.chemical_elements.learn_and_study import (
    render as render_learn_and_study,
)
from features.chemical_elements.identify_the_element import (
    render as render_identify_the_element,
)
from features.chemical_elements.guess_the_element import (
    render as render_guess_the_element,
)


_TAB_SELECTION_KEY = "chemical_elements_tab_selection"
_LEARN_AND_STUDY = "Learn & Study"
_GUESS_THE_ELEMENT = "Guess the element"
_IDENTIFY_THE_ELEMENT = "Identify the element"


def render() -> None:
    if st.session_state.get(_TAB_SELECTION_KEY) == "Quiz":
        st.session_state[_TAB_SELECTION_KEY] = _GUESS_THE_ELEMENT

    with st.sidebar:
        st.markdown("**Chemical Elements Table Tabs:**")
        with st.container(key="chemical-elements-tab-list"):
            selected_tab = st.radio(
                "Chemical Elements Table Tabs",
                (
                    _LEARN_AND_STUDY,
                    _GUESS_THE_ELEMENT,
                    _IDENTIFY_THE_ELEMENT,
                ),
                index=0,
                key=_TAB_SELECTION_KEY,
                label_visibility="collapsed",
            )
        st.divider()

    if selected_tab == _GUESS_THE_ELEMENT:
        render_guess_the_element()
    elif selected_tab == _IDENTIFY_THE_ELEMENT:
        render_identify_the_element()
    else:
        render_learn_and_study()
