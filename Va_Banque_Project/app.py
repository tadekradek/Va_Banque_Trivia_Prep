import sys

import streamlit as st
from dotenv import load_dotenv

from shared.config import PROJECT_DIR


if sys.version_info[:2] != (3, 14):
    raise RuntimeError("This project requires Python 3.14.")

load_dotenv(PROJECT_DIR / ".env", override=True)
load_dotenv(PROJECT_DIR.parent / ".env", override=True)

st.set_page_config(
    page_title="Va Banque Trivia Prep",
    page_icon="🧠",
    layout="wide",
    initial_sidebar_state="expanded",
)

page = st.navigation(
    {
        "Free Chat": [
            st.Page("pages/free_chat.py", title="Flexible GPT"),
        ],
        "Functionalities": [
            st.Page(
                "pages/paintings_world.py",
                title="Paintings (World)",
            ),
            st.Page("pages/paintings_poland.py", title="Paintings (Poland)"),
            st.Page("pages/music_trivia.py", title="Music Trivia"),
            st.Page(
                "pages/vabanque_game.py",
                title="Vabanque Game",
                default=True,
            ),
            st.Page(
                "pages/chemical_elements_table.py",
                title="Chemical Elements Table",
            ),
            st.Page("pages/polish_kings.py", title="Polish Kings"),
            st.Page("pages/united_states_of_america.py", title="United States of America"),
            st.Page("pages/dates_in_polish_history.py", title="Dates in Polish History"),
            st.Page("pages/around_the_world_map.py", title="Around the World Map"),
            st.Page(
                "pages/day_in_calendar_in_polish_history.py",
                title="Day in Calendar in Polish History",
            ),
            st.Page("pages/ii_world_war.py", title="II World War"),
            st.Page("pages/which_book_poland.py", title="Which book is that? (Poland)"),
            st.Page("pages/which_book_world.py", title="Which book is that? (World)"),
            st.Page("pages/greek_mythology.py", title="Greek Mythology"),
            st.Page("pages/opera.py", title="Opera"),
            st.Page("pages/classical_music.py", title="Classical Music"),
        ],
        "Engines": [
            st.Page("pages/vabanque_engine.py", title="Vabanque Engine v1"),
            st.Page(
                "pages/vabanque_engine_v2.py",
                title="Vabanque Engine v2",
            ),
            st.Page(
                "pages/vabanque_saved_categories.py",
                title="Saved Category Inventory",
            ),
            st.Page(
                "pages/vabanque_saved_rounds.py",
                title="Saved Rounds inventory",
            ),
        ],
    },
    position="sidebar",
)

st.markdown(
    """
    <style>
    [data-testid="stSidebar"] {
        width: 21.735rem !important;
        min-width: 21.735rem !important;
    }
    [data-testid="stSidebarCollapseButton"],
    [data-testid="stSidebarCollapseButton"] button {
        position: fixed !important;
        top: 0 !important;
        left: calc(21.735rem - 48px) !important;
        right: auto !important;
        inset-inline-start: calc(21.735rem - 48px) !important;
        inset-inline-end: auto !important;
        width: 48px !important;
        height: 48px !important;
        margin: 0 !important;
        transform: none !important;
        z-index: 9999 !important;
    }
    [data-testid="stSidebarCollapsedControl"],
    [data-testid="stSidebarCollapsedControl"] button {
        position: fixed !important;
        top: 0 !important;
        left: 0 !important;
        right: auto !important;
        inset-inline-start: 0 !important;
        inset-inline-end: auto !important;
        width: 48px !important;
        height: 48px !important;
        margin: 0 !important;
        transform: none !important;
        z-index: 9999 !important;
    }
    [data-testid="stSidebar"] .stButton button {
        width: 100%;
        border-radius: 12px;
        text-align: left;
    }
    [data-testid="stSidebarNav"] a[data-testid="stSidebarNavLink"][href*="paintings_world"],
    [data-testid="stSidebarNav"] a[data-testid="stSidebarNavLink"][href*="music_trivia"] {
        border: 4px solid #f4c20d !important;
        border-radius: 12px;
        box-shadow: inset 0 0 0 1px #9a7600;
    }
    .stButton button[kind="primary"] {
        background-color: #35c76f;
        border: 3px solid #111111;
        color: #111111;
        font-weight: 700;
    }
    .stButton button[kind="primary"]:hover {
        background-color: #2fb665;
        border-color: #111111;
        color: #111111;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

page.run()
