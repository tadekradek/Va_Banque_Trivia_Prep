from __future__ import annotations

from base64 import b64encode
from dataclasses import replace
from html import escape
import math
from pathlib import Path
import random
import sqlite3

import streamlit as st
from dotenv import load_dotenv

from features.vabanque_game import api_client, components
from features.vabanque_game.api_client import (
    CommandRejected,
    GameAPIError,
)
from features.vabanque_engine.saved_categories import load_saved_categories
from features.vabanque_engine_v2 import custom_category_ui
from features.vabanque_engine_v2 import round_generation
from features.vabanque_engine_v2 import ui as vabanque_engine_v2_ui
from features.vabanque_engine_v2.automatic_population import (
    AutomaticPopulationResult,
)
from features.vabanque_engine_v2.config import (
    ROUND_CATEGORY_COUNT,
    TYPE_ANSWER_PROMPT_HISTORY_PATH,
)
from features.vabanque_engine_v2.data import Domain, load_domains
from features.vabanque_engine_v2.saved_rounds import (
    SavedRoundCategory,
    load_saved_rounds,
    save_round,
)
from features.vabanque_engine_v2.saved_rounds import (
    SavedRoundRecord,
)
from features.vabanque_game.state import (
    HOST_DISPLAY_SIZE_STEP_PX,
    ANIMATION_FONT_SIZE_REFERENCE_WIDTH_PX,
    ANIMATION_FONT_SIZE_STEP_PX,
    GameState,
    PLAYERS,
    PREMIA_ROW_DEFAULT_WEIGHTS,
    FINAL_QUESTION_ID,
    QUESTIONS_PER_CATEGORY,
    animation_font_size_bounds,
    host_display_size_bounds,
    premia_wager_limit,
    question_for_game_state,
)
from services.ai import AI_API_ERRORS, require_api_key
from shared.config import PROJECT_DIR

_CONTROLLER_SCALE_PERCENT = 100
_CONTROLLER_TEXT_AREA_MIN_HEIGHT_PX = 60
_CONTROLLER_TEXT_AREA_FONT_PADDING_PX = 20
_SOUND_PATH = (
    Path(__file__).resolve().parent
    / "assets"
    / "jeopardy_error_sound.mp3"
)
_PREMIA_SOUND_PATH = (
    Path(__file__).resolve().parent
    / "assets"
    / "premia_entrance.mp3"
)
_PREMIA_WAGER_WIDGET_KEY = "vabanque-premia-wager"
_PREMIA_WIDGET_QUESTION_KEY = "vabanque-premia-widget-question-id"
_SAVED_ROUND_SELECT_KEY = "vabanque-selected-round-record-id"
_CATEGORY_SELECTION_MODES = (
    "Select individual categories",
    "Select whole rounds",
)


@st.cache_data(show_spinner=False)
def _sound_data_uri() -> str:
    encoded_sound = b64encode(_SOUND_PATH.read_bytes()).decode("ascii")
    return f"data:audio/mpeg;base64,{encoded_sound}"


@st.cache_data(show_spinner=False)
def _premia_sound_data_uri() -> str:
    encoded_sound = b64encode(_PREMIA_SOUND_PATH.read_bytes()).decode("ascii")
    return f"data:audio/mpeg;base64,{encoded_sound}"


def render() -> None:
    try:
        game_state = api_client.load_game_state()
    except GameAPIError as error:
        st.error(str(error))
        st.info("Launch the application through app_run.py to start FastAPI.")
        return

    if game_state.status == "not_started":
        st.title("Vabanque Game")

    st.session_state.pop("vabanque_command_confirmation", None)
    command_feedback = st.session_state.pop(
        "vabanque_command_feedback",
        None,
    )
    if command_feedback:
        level, message = command_feedback
        if level == "warning":
            st.warning(message)
        else:
            st.error(message)

    _render_host_button_styles()
    _render_controller(game_state)
    premia_sound_data_uri = (
        _premia_sound_data_uri()
        if (
            game_state.status == "active"
            and game_state.premia_question_ids
            and game_state.selected_question_id is None
        )
        else ""
    )
    sound_data_uri = ""
    if game_state.sound_event_id is not None:
        sound_data_uri = (
            premia_sound_data_uri or _premia_sound_data_uri()
            if game_state.sound_kind == "premia"
            else _sound_data_uri()
        )
    components.render_sound_player(
        game_state,
        sound_data_uri,
        premia_sound_data_uri,
    )
    components.render_controller_event_bridge(
        game_state.state_version,
        api_client.DISPLAY_BASE_URL,
    )


def _render_controller(game_state: GameState) -> None:
    if st.session_state.pop("vabanque-setup-clear-pending", False):
        for key in tuple(st.session_state.keys()):
            if key.startswith("vabanque-setup-"):
                st.session_state.pop(key, None)
        st.session_state.pop("vabanque-selected-category-record-ids", None)
        st.session_state.pop(_SAVED_ROUND_SELECT_KEY, None)

    if game_state.status == "not_started":
        _render_game_setup(game_state)
        return

    if game_state.status == "finished":
        st.subheader("Final scores")
        score_columns = st.columns(len(game_state.teams))
        for column, team in zip(score_columns, game_state.teams):
            with column:
                st.metric(team.name, f"{team.score:,}")
        if st.button(
            "Start a new game",
            type="primary",
            key="vabanque-finished-start-new-game",
        ):
            _run_command("RESET_GAME", {}, "New game setup opened.")
            for index in range(len(PLAYERS)):
                st.session_state.pop(f"vabanque-team-name-{index}", None)
                st.session_state.pop(f"vabanque-score-edit-open-{index}", None)
            _clear_category_selection_widgets()
            st.rerun()
        _render_beginning_game_panel(game_state)
        return

    if game_state.current_round == 3:
        _render_final_host_panel(game_state)
    else:
        components.render_question_board(
            game_state,
            _select_question,
            interactive=True,
            compact=True,
            compact_scale=_CONTROLLER_SCALE_PERCENT,
            host_display_settings=game_state.host_display_settings,
        )

        _render_question_controls_panel(game_state)
        if (
            game_state.selected_question_id is None
            and not game_state.unused_question_ids
            and game_state.current_round in {1, 2}
        ):
            _render_round_transition(game_state)
        elif (
            game_state.selected_question_id is None
            and game_state.current_round in {1, 2}
        ):
            _render_finish_round_button(game_state)

        _render_score_controls(game_state)

    if game_state.current_round == 3:
        revert_column, finish_column = st.columns(2)
        history_column = reset_column = None
    else:
        revert_column, history_column, reset_column, finish_column = st.columns(4)
    with revert_column:
        is_final = game_state.current_round == 3
        if st.button(
            "Revert",
            disabled=(
                (
                    not game_state.final_wager_history
                    or game_state.selected_question_id is not None
                )
                if is_final
                else (
                    not game_state.score_history
                    or (
                        game_state.is_premia_question
                        and not game_state.premia_resolved
                    )
                )
            ),
            key="vabanque-revert-score",
            use_container_width=True,
        ):
            _run_command(
                "REVERT_SCORE",
                {},
                (
                    "Last Final wager change reverted."
                    if is_final
                    else "Last score change reverted."
                ),
            )
            st.rerun()
    if history_column is not None and reset_column is not None:
        with history_column:
            if st.button(
                "History",
                key="vabanque-score-history",
                use_container_width=True,
            ):
                _render_score_history_dialog(game_state)
        with reset_column:
            if st.button("Reset game and scores", key="vabanque-reset-game"):
                _run_command("RESET_GAME", {}, "Game reset.")
                for index in range(len(PLAYERS)):
                    st.session_state.pop(f"vabanque-team-name-{index}", None)
                    st.session_state.pop(
                        f"vabanque-score-edit-open-{index}",
                        None,
                    )
                _clear_category_selection_widgets()
                st.rerun()
    with finish_column:
        if st.button(
            "End game",
            disabled=game_state.selected_question_id is not None,
            key="vabanque-finish-game",
        ):
            _run_command("FINISH_GAME", {}, "Game finished.")
            st.rerun()

    st.subheader(
        "Final" if game_state.current_round == 3
        else f"Round {game_state.current_round}"
    )
    _render_beginning_game_panel(game_state)
    _render_premia_info_panel(game_state)


def _render_animation_font_controls(game_state: GameState) -> None:
    st.subheader("Animation display font sizes")
    settings = (
        (
            "opening_title",
            "Opening Va banque title",
            game_state.animation_font_settings.opening_title,
        ),
        (
            "sliding_title",
            "Sliding panel title",
            game_state.animation_font_settings.sliding_title,
        ),
        (
            "sliding_category",
            "Sliding panel category",
            game_state.animation_font_settings.sliding_category,
        ),
        (
            "board_values",
            "Board question values",
            game_state.animation_font_settings.board_values,
        ),
        (
            "board_categories",
            "Board category names",
            game_state.animation_font_settings.board_categories,
        ),
        (
            "selected_question",
            "Selected question text",
            game_state.animation_font_settings.selected_question,
        ),
    )
    for setting, _, value in settings:
        widget_key = f"vabanque-animation-font-{setting}"
        _sync_slider_value(widget_key, value)

    for row_start in range(0, len(settings), 3):
        columns = st.columns(3)
        for column, (setting, label, value) in zip(
            columns,
            settings[row_start : row_start + 3],
        ):
            minimum, maximum = animation_font_size_bounds(setting)
            widget_key = f"vabanque-animation-font-{setting}"
            with column:
                st.slider(
                    label,
                    min_value=minimum,
                    max_value=maximum,
                    step=ANIMATION_FONT_SIZE_STEP_PX,
                    format="%d px",
                    help=(
                        f"Approximate size at a "
                        f"{ANIMATION_FONT_SIZE_REFERENCE_WIDTH_PX}px-wide "
                        "display; it scales responsively on other widths."
                    ),
                    key=widget_key,
                    on_change=_save_animation_font_setting,
                    args=(setting, widget_key),
                )
def _save_animation_font_setting(setting: str, widget_key: str) -> None:
    _run_command(
        "SET_ANIMATION_FONT_SETTING",
        {
            "setting": setting,
            "value": st.session_state[widget_key],
        },
        "Animation display font size updated.",
    )


def _render_host_display_controls(game_state: GameState) -> None:
    st.subheader("Host panel display sizes")
    settings = (
        (
            "question_cell_height_px",
            "Green question cell height",
            game_state.host_display_settings.question_cell_height_px,
        ),
        (
            "category_cell_height_px",
            "Category cell height",
            game_state.host_display_settings.category_cell_height_px,
        ),
        (
            "question_value_font_size_px",
            "Question value size",
            game_state.host_display_settings.question_value_font_size_px,
        ),
        (
            "category_font_size_px",
            "Category name size",
            game_state.host_display_settings.category_font_size_px,
        ),
        (
            "controller_text_font_size_px",
            "Question, answer, information & buzzer text",
            game_state.host_display_settings.controller_text_font_size_px,
        ),
    )
    for row_start in range(0, len(settings), 2):
        columns = st.columns(2)
        for column, (setting, label, value) in zip(
            columns,
            settings[row_start : row_start + 2],
        ):
            minimum, maximum = host_display_size_bounds(setting)
            widget_key = f"vabanque-host-display-{setting}"
            _sync_slider_value(widget_key, value)
            with column:
                st.slider(
                    label,
                    min_value=minimum,
                    max_value=maximum,
                    step=HOST_DISPLAY_SIZE_STEP_PX,
                    format="%d px",
                    help="Set the size in CSS pixels in the host panel.",
                    key=widget_key,
                    on_change=_save_host_display_setting,
                    args=(setting, widget_key),
                )
    if st.button(
        "Save all display sizes as defaults",
        key="vabanque-save-display-defaults",
        use_container_width=True,
    ):
        receipt = _run_command(
            "SAVE_DISPLAY_DEFAULTS",
            {},
            "Display settings saved as defaults.",
        )
        if receipt is not None:
            st.success("Display settings saved as defaults.")


def _sync_slider_value(widget_key: str, value: int) -> None:
    """Align Streamlit's cached widget value with the API-backed game state."""
    st.session_state[widget_key] = value


def _save_host_display_setting(setting: str, widget_key: str) -> None:
    _run_command(
        "SET_HOST_DISPLAY_SETTING",
        {
            "setting": setting,
            "value": st.session_state[widget_key],
        },
        "Host panel display size updated.",
    )


def _render_host_button_styles() -> None:
    button_wrappers = (
        ".st-key-vabanque-start-game-form",
        ".st-key-vabanque-start-next-round",
        ".st-key-vabanque-finished-start-new-game",
        ".st-key-vabanque-question-controls-panel",
        ".st-key-vabanque-start-animation",
        ".st-key-vabanque-save-animation-font-defaults",
        ".st-key-vabanque-finish-game",
        ".st-key-vabanque-reset-game",
        ".st-key-vabanque-revert-score",
        ".st-key-vabanque-score-history",
        *(
            selector
            for index in range(len(PLAYERS))
            for selector in (
                f".st-key-vabanque-award-{index}",
                f".st-key-vabanque-deduct-{index}",
                f".st-key-vabanque-score-edit-{index}",
                f".st-key-vabanque-score-plus-{index}",
                f".st-key-vabanque-score-minus-{index}",
                f".st-key-vabanque-final-save-wager-{index}",
            )
        ),
    )
    button_selectors = tuple(
        f"{wrapper} button" for wrapper in button_wrappers
    )
    enabled_selectors = ",\n".join(
        f"{selector}:not(:disabled)" for selector in button_selectors
    )
    disabled_selectors = ",\n".join(
        f"{selector}:disabled" for selector in button_selectors
    )
    st.markdown(
        f"""
        <style>
        {enabled_selectors} {{
            border-color: #198754 !important;
            background: #198754 !important;
            color: #ffffff !important;
        }}
        {enabled_selectors}:hover {{
            border-color: #157347 !important;
            background: #157347 !important;
        }}
        {disabled_selectors} {{
            border-color: #000000 !important;
            background: #000000 !important;
            color: #808080 !important;
            -webkit-text-fill-color: #808080 !important;
            opacity: 1 !important;
            cursor: default !important;
        }}
        </style>
        """,
        unsafe_allow_html=True,
    )


def _render_question_controls_panel(game_state: GameState) -> None:
    controller_text_font_size_px = (
        game_state.host_display_settings.controller_text_font_size_px
    )
    controller_text_box_height_px = max(
        _CONTROLLER_TEXT_AREA_MIN_HEIGHT_PX,
        round(controller_text_font_size_px * 1.2)
        + _CONTROLLER_TEXT_AREA_FONT_PADDING_PX,
    )
    has_question = game_state.selected_question_id is not None
    is_premia = game_state.is_premia_question
    can_open_buzzers = (
        has_question
        and not is_premia
        and game_state.phase == "reading"
        and game_state.question_revealed
    )
    can_start_premia_time = (
        is_premia
        and game_state.phase == "reading"
        and game_state.question_revealed
        and game_state.premia_player_index is not None
        and game_state.premia_wager is not None
    )
    if (
        game_state.phase == "answering"
        and game_state.buzzed_player_index is None
    ):
        raise RuntimeError("The answering phase has no buzzer team.")
    can_mark_correct = (
        has_question
        and not is_premia
        and game_state.phase == "answering"
    )
    can_offer_chance = not is_premia and has_question and (
        (
            game_state.phase == "answering"
            and game_state.buzzer_state == "LOCKED"
        )
        or (
            game_state.phase == "awaiting_host"
            and game_state.buzzer_state == "LOCKED"
            and game_state.last_answer_result != "correct"
            and game_state.buzzed_player_index is not None
            and any(
                index != game_state.buzzed_player_index
                for index in game_state.eligible_player_indices
            )
        )
    )
    can_close_question = (
        has_question
        and game_state.phase == "awaiting_host"
        and (not is_premia or game_state.premia_resolved)
    )
    close_label = (
        "Next question"
        if game_state.last_answer_result == "no_answer"
        else "Close question"
    )
    if is_premia:
        if game_state.phase == "answering":
            if game_state.premia_player_index is None:
                raise RuntimeError("The Premia timer has no selected player.")
            information = (
                f"{game_state.teams[game_state.premia_player_index].name} "
                "has the Premia question."
            )
        elif game_state.phase == "awaiting_host":
            information = (
                "Premia wager resolved."
                if game_state.premia_resolved
                else "Premia time expired. Award or deduct the wager."
            )
        elif game_state.question_revealed:
            information = "Premia question ready."
        else:
            information = "PREMIA! Select a player and set the wager."
    elif game_state.buzzer_state == "OPEN":
        information = "Buzzer Open"
    elif game_state.last_answer_result == "no_answer":
        information = "No player volunteered"
    elif (
        game_state.phase in {"answering", "awaiting_host"}
        and game_state.buzzed_player_index is not None
    ):
        buzzer_label = (
            "Locked"
            if game_state.buzzer_state == "LOCKED"
            else "Closed"
        )
        information = (
            f"{game_state.teams[game_state.buzzed_player_index].name} "
            f"Takes the question — Buzzer {buzzer_label}"
        )
    elif has_question:
        information = "Buzzer Closed"
    else:
        information = ""

    st.markdown(
        f"""
        <style>
        .st-key-vabanque-question-controls-panel textarea {{
            background: #123bba !important;
            border-color: #07102e !important;
            color: #ffffff !important;
            -webkit-text-fill-color: #ffffff !important;
            font-size: {game_state.host_display_settings.controller_text_font_size_px}px !important;
            font-weight: 900 !important;
            opacity: 1 !important;
        }}
        .st-key-vabanque-question-controls-panel [data-testid="stWidgetLabel"] p {{
            color: #ffffff !important;
            font-size: {controller_text_font_size_px}px !important;
            line-height: 1.2 !important;
            font-weight: 900 !important;
        }}
        .st-key-vabanque-question-controls-panel button,
        .st-key-vabanque-question-controls-panel button p {{
            font-weight: 900 !important;
        }}
        </style>
        """,
        unsafe_allow_html=True,
    )
    with st.container(key="vabanque-question-controls-panel"):
        left_column, right_column = st.columns(2, gap="small")
        with left_column:
            _render_controller_text_area(
                "Question to be read",
                value=(
                    game_state.question_text
                    if has_question
                    and (not is_premia or game_state.question_revealed)
                    else ""
                ),
                key="vabanque-question-to-read",
                height=controller_text_box_height_px,
            )
            _render_controller_text_area(
                "Answer",
                value=(
                    game_state.answer_text
                    if has_question
                    and (not is_premia or game_state.question_revealed)
                    else ""
                ),
                key="vabanque-answer",
                height=controller_text_box_height_px,
            )
            _render_controller_text_area(
                "Information",
                value=information,
                key="vabanque-question-information",
                height=controller_text_box_height_px,
            )
            timer_label = (
                "Time to answer"
                if game_state.phase == "answering"
                else (
                    "Premia question time"
                    if is_premia
                    else "Time to buzzer"
                )
            )
            countdown_deadline = (
                game_state.sound_at
                if game_state.phase in {"buzz_open", "answering"}
                else None
            )
            components.render_phase_timer(
                timer_label,
                countdown_deadline,
                font_size_px=controller_text_font_size_px,
                box_height_px=controller_text_box_height_px,
            )

        with right_column:
            if is_premia:
                if st.button(
                    "Start Premia question time",
                    type="primary",
                    disabled=not can_start_premia_time,
                    use_container_width=True,
                    key="vabanque-start-premia-time",
                ):
                    _run_command(
                        "START_PREMIA_TIME",
                        {},
                        "Premia question time started.",
                    )
                    st.rerun()
            else:
                if st.button(
                    "Open buzzer",
                    type="primary",
                    disabled=not can_open_buzzers,
                    use_container_width=True,
                    key="vabanque-open-buzzers",
                ):
                    _run_command("OPEN_BUZZERS", {}, "Buzzers opened.")
                    st.rerun()

                if st.button(
                    "Chance for remaining Players",
                    disabled=not can_offer_chance,
                    use_container_width=True,
                    key="vabanque-chance-remaining",
                ):
                    _run_command(
                        "CHANCE_REMAINING",
                        {},
                        "Another buzz window opened.",
                    )
                    st.rerun()

                if st.button(
                    "Correct Answer",
                    type="primary",
                    disabled=not can_mark_correct,
                    use_container_width=True,
                    key="vabanque-answer-correct",
                ):
                    _run_command(
                        "MARK_ANSWER_CORRECT",
                        {},
                        "Correct answer confirmed.",
                    )
                    st.rerun()

            if st.button(
                close_label,
                type=(
                    "primary"
                    if close_label == "Next question"
                    else "secondary"
                ),
                disabled=not can_close_question,
                use_container_width=True,
                key="vabanque-close-question",
            ):
                _run_command("CLOSE_QUESTION", {}, "Question closed.")
                st.rerun()
            if is_premia and not game_state.premia_resolved:
                _render_premia_controls(game_state)


def _render_premia_controls(game_state: GameState) -> None:
    question_id = game_state.selected_question_id
    if question_id is None:
        raise RuntimeError("Premia controls require a selected question.")
    if (
        st.session_state.get(_PREMIA_WIDGET_QUESTION_KEY) != question_id
        or game_state.premia_player_index is None
    ):
        st.session_state[_PREMIA_WIDGET_QUESTION_KEY] = question_id
        st.session_state[_PREMIA_WAGER_WIDGET_KEY] = (
            game_state.premia_wager or 0
        )
    elif game_state.premia_wager is not None:
        st.session_state[_PREMIA_WAGER_WIDGET_KEY] = game_state.premia_wager

    player_columns = st.columns(3, gap="small")
    for index, (column, team) in enumerate(
        zip(player_columns, game_state.teams)
    ):
        with column:
            if st.button(
                team.name,
                type=(
                    "primary"
                    if game_state.premia_player_index == index
                    else "secondary"
                ),
                disabled=game_state.question_revealed,
                use_container_width=True,
                key=f"vabanque-premia-player-{index}",
            ):
                st.session_state[_PREMIA_WAGER_WIDGET_KEY] = 0
                _run_command(
                    "SELECT_PREMIA_PLAYER",
                    {"player_index": index},
                    f"{team.name} selected for Premia.",
                )
                st.rerun()

    player_selected = game_state.premia_player_index is not None
    maximum_wager = (
        premia_wager_limit(game_state)
        if player_selected
        else 1
    )
    wager_column, all_in_column = st.columns([2, 1], gap="small")
    with wager_column:
        st.number_input(
            "Award / deduct points",
            min_value=0,
            max_value=maximum_wager,
            step=100,
            key=_PREMIA_WAGER_WIDGET_KEY,
            disabled=not player_selected or game_state.question_revealed,
            on_change=(
                _commit_premia_wager
                if player_selected
                else None
            ),
        )
    wager_value = st.session_state.get(_PREMIA_WAGER_WIDGET_KEY)
    wager_is_valid = (
        isinstance(wager_value, int)
        and not isinstance(wager_value, bool)
        and 1 <= wager_value <= maximum_wager
        and game_state.premia_wager == wager_value
    )
    with all_in_column:
        player_score = (
            game_state.teams[game_state.premia_player_index].score
            if player_selected
            else 0
        )
        minimum_wager = 500 if game_state.current_round == 1 else 1000
        all_in_label = (
            "UBER VA BANQUE"
            if player_selected and player_score < minimum_wager
            else "VA BANQUE!"
        )
        st.button(
            all_in_label,
            type="primary",
            disabled=not player_selected or game_state.question_revealed,
            use_container_width=True,
            key="vabanque-premia-all-in",
            on_click=_set_premia_all_in,
        )

    if player_selected:
        st.caption(
            f"Wager must be between 1 and {maximum_wager:,} points. "
            "A loss may take the player's score below zero."
        )

    if not game_state.question_revealed:
        if st.button(
            "Display Premia Question",
            type="primary",
            disabled=not player_selected or not wager_is_valid,
            use_container_width=True,
            key="vabanque-display-premia-question",
        ):
            _run_command(
                "DISPLAY_PREMIA_QUESTION",
                {},
                "Premia question displayed.",
            )
            st.rerun()

    if (
        game_state.phase in {"answering", "awaiting_host"}
        and game_state.premia_wager is not None
    ):
        award_column, deduct_column = st.columns(2, gap="small")
        with award_column:
            if st.button(
                f"Award {game_state.premia_wager:,}",
                type="primary",
                use_container_width=True,
                key="vabanque-premia-award",
            ):
                _run_command(
                    "RESOLVE_PREMIA",
                    {"result": "award"},
                    f"Awarded {game_state.premia_wager:,} Premia points.",
                )
                st.rerun()
        with deduct_column:
            if st.button(
                f"Deduct {game_state.premia_wager:,}",
                use_container_width=True,
                key="vabanque-premia-deduct",
            ):
                _run_command(
                    "RESOLVE_PREMIA",
                    {"result": "deduct"},
                    f"Deducted {game_state.premia_wager:,} Premia points.",
                )
                st.rerun()


def _commit_premia_wager() -> None:
    wager = st.session_state.get(_PREMIA_WAGER_WIDGET_KEY, 0)
    if isinstance(wager, int) and not isinstance(wager, bool) and wager > 0:
        _run_command(
            "SET_PREMIA_WAGER",
            {"wager": wager},
            f"Premia wager set to {wager:,} points.",
        )


def _set_premia_all_in() -> None:
    receipt = _run_command(
        "SET_PREMIA_WAGER",
        {"all_in": True},
        "VA BANQUE wager set.",
    )
    if receipt is not None and receipt.state.premia_wager is not None:
        st.session_state[_PREMIA_WAGER_WIDGET_KEY] = (
            receipt.state.premia_wager
        )


def _render_controller_text_area(
    label: str,
    *,
    value: str,
    key: str,
    height: int,
) -> None:
    st.session_state[key] = value
    st.text_area(
        label,
        height=height,
        disabled=True,
        key=key,
    )


def _render_saved_category_selection(
    excluded_record_ids: tuple[int, ...] = (),
    *,
    key_prefix: str = "vabanque",
    selection_count: int = 6,
) -> list[dict[str, object]] | None:
    setup_stage = _setup_stage_from_key_prefix(key_prefix)
    st.subheader("Saved Category Inventory")
    try:
        inventory = load_saved_categories()
    except (OSError, sqlite3.Error, ValueError) as error:
        st.error(f"Could not load the saved category inventory: {error}")
        return None

    excluded_ids = set(excluded_record_ids)
    saved_categories = tuple(
        category
        for category in inventory
        if category.record_id not in excluded_ids
    )
    if len(saved_categories) < selection_count:
        inventory_description = (
            "unused " if excluded_record_ids else ""
        )
        st.info(
            f"Save at least {selection_count} "
            f"{inventory_description}categories in Saved Category Inventory "
            f"to continue. Found {len(saved_categories)}."
        )
        return None

    categories_by_id = {
        category.record_id: category for category in saved_categories
    }
    format_category = lambda record_id: (
        f"{categories_by_id[record_id].category} "
        f"({categories_by_id[record_id].level_1_hierarchy}) "
        f"- inventory #{record_id}"
    )
    if selection_count == 1:
        selected_id = st.selectbox(
            "Select a saved category",
            options=tuple(categories_by_id),
            format_func=format_category,
            key=f"{key_prefix}-category-record-id",
            on_change=(
                _invalidate_setup_from if setup_stage is not None else None
            ),
            args=(setup_stage,) if setup_stage is not None else (),
        )
        selected_record_ids = [selected_id]
    else:
        selected_record_ids = st.multiselect(
            f"Select exactly {selection_count} categories",
            options=tuple(categories_by_id),
            format_func=format_category,
            key=f"{key_prefix}-category-record-ids",
            help="Choose the saved categories that will make up this quiz.",
            on_change=(
                _invalidate_setup_from if setup_stage is not None else None
            ),
            args=(setup_stage,) if setup_stage is not None else (),
        )
        if len(selected_record_ids) > selection_count:
            st.warning(f"Select no more than {selection_count} categories.")
        else:
            st.caption(
                f"{len(selected_record_ids)} of {selection_count} "
                "categories selected."
            )
        if len(selected_record_ids) != selection_count:
            return None

    selected_categories = tuple(
        categories_by_id[record_id] for record_id in selected_record_ids
    )
    return [
        {
            "source_record_id": category.record_id,
            "category": category.category,
            "level_1_hierarchy": category.level_1_hierarchy,
            "questions": [
                {
                    "clue": question.clue,
                    "answer": question.answer,
                }
                for question in category.questions
            ],
        }
        for category in selected_categories
    ]


def _render_saved_round_selection(
    excluded_record_ids: tuple[int, ...] = (),
    *,
    key_prefix: str = "vabanque",
) -> list[dict[str, object]] | None:
    setup_stage = _setup_stage_from_key_prefix(key_prefix)
    st.subheader("Saved Rounds Inventory")
    try:
        inventory = load_saved_rounds()
    except (OSError, sqlite3.Error, ValueError) as error:
        st.error(f"Could not load the saved rounds inventory: {error}")
        return None

    excluded_ids = set(excluded_record_ids)
    saved_rounds = tuple(
        round_record
        for round_record in inventory
        if not excluded_ids.intersection(
            _saved_round_category_ids(round_record)
        )
    )
    if not saved_rounds:
        st.info("Save an unused full round in Saved Rounds inventory to continue.")
        return None

    rounds_by_id = {
        round_record.record_id: round_record for round_record in saved_rounds
    }
    selected_round_id = st.selectbox(
        "Select a saved full round",
        options=tuple(rounds_by_id),
        format_func=lambda record_id: (
            f"Full round #{record_id} - "
            f"{rounds_by_id[record_id].saved_at}"
        ),
        key=f"{key_prefix}-saved-round-record-id",
        help="Load all six categories and their five questions from this round.",
        on_change=(
            _invalidate_setup_from if setup_stage is not None else None
        ),
        args=(setup_stage,) if setup_stage is not None else (),
    )
    return _saved_round_payload(rounds_by_id[selected_round_id])


def _render_quiz_category_selection(
    excluded_record_ids: tuple[int, ...] = (),
    *,
    key_prefix: str = "vabanque",
    selection_count: int = 6,
) -> list[dict[str, object]] | None:
    selection_mode = st.radio(
        "Choose how to select quiz categories",
        options=_CATEGORY_SELECTION_MODES,
        key=f"{key_prefix}-selection-mode",
        horizontal=True,
        on_change=(
            _invalidate_setup_from
            if _setup_stage_from_key_prefix(key_prefix) is not None
            else None
        ),
        args=(
            (_setup_stage_from_key_prefix(key_prefix),)
            if _setup_stage_from_key_prefix(key_prefix) is not None
            else ()
        ),
    )
    if selection_count == 1 and selection_mode == "Select whole rounds":
        st.info("Select an individual saved category for the Final.")
        return _render_saved_category_selection(
            excluded_record_ids,
            key_prefix=key_prefix,
            selection_count=1,
        )
    if selection_mode == "Select whole rounds":
        return _render_saved_round_selection(
            excluded_record_ids,
            key_prefix=key_prefix,
        )
    return _render_saved_category_selection(
        excluded_record_ids,
        key_prefix=key_prefix,
        selection_count=selection_count,
    )


def _saved_round_category_ids(round_record: SavedRoundRecord) -> tuple[int, ...]:
    return tuple(
        -(
            (round_record.record_id - 1) * ROUND_CATEGORY_COUNT
            + category_position
        )
        for category_position in range(1, ROUND_CATEGORY_COUNT + 1)
    )


def _setup_stage_from_key_prefix(key_prefix: str) -> str | None:
    marker = "vabanque-setup-"
    if not key_prefix.startswith(marker):
        return None
    return key_prefix[len(marker) :]


def _saved_round_payload(
    round_record: SavedRoundRecord,
) -> list[dict[str, object]]:
    return [
        {
            "source_record_id": source_record_id,
            "category": category.category,
            "level_1_hierarchy": category.level_1_hierarchy,
            "questions": [
                {"clue": question.clue, "answer": question.answer}
                for question in category.questions
            ],
        }
        for source_record_id, category in zip(
            _saved_round_category_ids(round_record),
            round_record.categories,
        )
    ]


def _clear_category_selection_widgets() -> None:
    st.session_state["vabanque-setup-clear-pending"] = True


def _render_game_setup(game_state: GameState) -> None:
    _render_premia_probability_controls(game_state)
    round_1_finalized = bool(
        st.session_state.get(_setup_key("round-1", "finalized"))
    )
    round_2_finalized = bool(
        st.session_state.get(_setup_key("round-2", "finalized"))
    )
    final_finalized = bool(
        st.session_state.get(_setup_key("final", "finalized"))
    )

    with st.expander("Round 1", expanded=False):
        _render_round_setup_container(
            stage="round-1",
            label="Round 1",
            prerequisite_met=True,
            excluded_record_ids=(),
            excluded_root_names=(),
        )

    round_1_finalized = bool(
        st.session_state.get(_setup_key("round-1", "finalized"))
    )
    round_1_payload = st.session_state.get(
        _setup_key("round-1", "payload"),
    )
    round_1_categories = (
        round_1_payload if isinstance(round_1_payload, list) else []
    )
    round_1_record_ids = _payload_record_ids(round_1_categories)
    round_1_root_names = _payload_root_names(round_1_categories)

    with st.expander("Round 2", expanded=False):
        if not round_1_finalized:
            st.info("You must first finalize Round 1.")
        else:
            _render_round_setup_container(
                stage="round-2",
                label="Round 2",
                prerequisite_met=True,
                excluded_record_ids=round_1_record_ids,
                excluded_root_names=round_1_root_names,
            )

    round_2_finalized = bool(
        st.session_state.get(_setup_key("round-2", "finalized"))
    )
    round_2_payload = st.session_state.get(
        _setup_key("round-2", "payload"),
    )
    round_2_categories = (
        round_2_payload if isinstance(round_2_payload, list) else []
    )
    round_2_record_ids = _payload_record_ids(round_2_categories)

    with st.expander("Final", expanded=False):
        if not round_1_finalized or not round_2_finalized:
            st.info("You must first finalize Rounds 1 and 2.")
        else:
            _render_final_setup_container(
                excluded_record_ids=(
                    *round_1_record_ids,
                    *round_2_record_ids,
                ),
            )

    final_finalized = bool(
        st.session_state.get(_setup_key("final", "finalized"))
    )
    final_payload = st.session_state.get(_setup_key("final", "payload"))
    final_question_number = st.session_state.get(
        _setup_key("final", "question-number")
    )
    if (
        not round_1_finalized
        or not round_2_finalized
        or not final_finalized
        or not isinstance(round_1_payload, list)
        or not isinstance(round_2_payload, list)
        or not isinstance(final_payload, list)
        or not isinstance(final_question_number, int)
    ):
        return

    with st.form("vabanque-start-game-form"):
        columns = st.columns(len(PLAYERS))
        name_inputs = []
        for index, (column, default_name) in enumerate(zip(columns, PLAYERS)):
            with column:
                name_inputs.append(
                    st.text_input(
                        f"Team {index + 1}",
                        value=default_name,
                        max_chars=24,
                        key=f"vabanque-team-name-{index}",
                    )
                )
        if st.form_submit_button(
            "Start Quiz",
            type="primary",
            key="vabanque-start-quiz",
        ):
            premia_weights = _current_premia_row_weights()
            if not _premia_weights_total_one(premia_weights):
                st.error(
                    "Validate the Premia probabilities so their total is 100% "
                    "before starting the quiz."
                )
                return
            receipt = _run_command(
                "START_GAME",
                {
                    "team_names": [name.strip() for name in name_inputs],
                    "quiz_categories": round_1_payload,
                    "round_2_categories": round_2_payload,
                    "final_category": final_payload,
                    "final_question_number": final_question_number,
                    "round_2_excludes_roots": bool(
                        st.session_state.get(
                            _setup_key("round-2", "excludes-roots"),
                            False,
                        )
                    ),
                    "premia_row_weights": list(premia_weights),
                },
                "Game started.",
            )
            if receipt is not None:
                _clear_category_selection_widgets()
                st.rerun()


def _setup_key(stage: str, suffix: str) -> str:
    return f"vabanque-setup-{stage}-{suffix}"


def _invalidate_setup_from(stage: str) -> None:
    stages = ("round-1", "round-2", "final")
    start_index = stages.index(stage)
    for current_stage in stages[start_index:]:
        for suffix in (
            "finalized",
            "payload",
            "generated",
            "generated-slots",
            "generation-attempted",
            "generation-failures",
            "generation-failed-level1-ids",
            "generation-failed-slots",
            "candidate",
            "error",
            "warnings",
            "question-number",
            "excludes-roots",
        ):
            st.session_state.pop(_setup_key(current_stage, suffix), None)


def _payload_record_ids(
    categories: list[dict[str, object]],
) -> tuple[int, ...]:
    return tuple(
        record_id
        for category in categories
        if isinstance(category, dict)
        for record_id in (category.get("source_record_id"),)
        if isinstance(record_id, int) and not isinstance(record_id, bool)
    )


def _payload_root_names(
    categories: list[dict[str, object]],
) -> tuple[str, ...]:
    return tuple(
        hierarchy.strip().casefold()
        for category in categories
        if isinstance(category, dict)
        for hierarchy in (category.get("level_1_hierarchy"),)
        if isinstance(hierarchy, str) and hierarchy.strip()
    )


def _render_round_setup_container(
    *,
    stage: str,
    label: str,
    prerequisite_met: bool,
    excluded_record_ids: tuple[int, ...],
    excluded_root_names: tuple[str, ...],
) -> None:
    if not prerequisite_met:
        return
    finalized_key = _setup_key(stage, "finalized")
    source_mode_key = _setup_key(stage, "source-mode")
    source_mode = st.radio(
        "Category source",
        options=("Use already existing categories", "Generate New Categories"),
        key=source_mode_key,
        horizontal=True,
        on_change=_invalidate_setup_from,
        args=(stage,),
    )
    candidate: list[dict[str, object]] | None = None
    if source_mode == "Use already existing categories":
        candidate = _render_quiz_category_selection(
            excluded_record_ids,
            key_prefix=f"vabanque-setup-{stage}",
            selection_count=ROUND_CATEGORY_COUNT,
        )
        candidate_error = (
            _validate_category_payload(candidate, ROUND_CATEGORY_COUNT)
            if candidate is not None
            else None
        )
        if candidate_error:
            st.error(candidate_error)
        if (
            candidate is not None
            and candidate_error is None
            and st.session_state.get(finalized_key)
            and st.session_state.get(_setup_key(stage, "payload"))
            != candidate
        ):
            _invalidate_setup_from(stage)
        if (
            candidate is not None
            and candidate_error is None
            and st.button(
                f"Finalize {label}",
                type="primary",
                key=_setup_key(stage, "finalize-existing"),
                use_container_width=True,
            )
        ):
            st.session_state[_setup_key(stage, "payload")] = candidate
            st.session_state[finalized_key] = True
            st.session_state.pop(_setup_key(stage, "error"), None)
            st.rerun()
    else:
        candidate = _render_generate_round_categories(
            stage=stage,
            label=label,
            excluded_root_names=excluded_root_names,
        )
        generated_payload = st.session_state.get(
            _setup_key(stage, "generated")
        )
        if isinstance(generated_payload, list):
            generated_error = (
                _validate_category_payload(
                    generated_payload,
                    len(generated_payload),
                )
                if generated_payload
                else None
            )
            if generated_error:
                st.error(generated_error)
                return
            if len(generated_payload) == ROUND_CATEGORY_COUNT:
                st.success(
                    "Generated categories are saved in the individual inventory."
                )
                _render_category_preview(generated_payload)
            elif generated_payload:
                missing_count = ROUND_CATEGORY_COUNT - len(generated_payload)
                st.info(
                    f"{len(generated_payload)} of {ROUND_CATEGORY_COUNT} "
                    f"categories are saved in the individual inventory; "
                    f"{missing_count} still need to be generated."
                )
                _render_category_preview(generated_payload)
            else:
                st.info(
                    "No categories were generated yet. Retry the outstanding "
                    "categories above."
                )
            warnings = st.session_state.get(_setup_key(stage, "warnings"))
            if warnings:
                for warning in warnings:
                    st.warning(str(warning))
            failures = st.session_state.get(
                _setup_key(stage, "generation-failures"),
                (),
            )
            for category, message in failures:
                st.error(f"{category}: {message}")
            if len(generated_payload) == ROUND_CATEGORY_COUNT:
                if st.button(
                    f"Finalize {label}",
                    type="primary",
                    key=_setup_key(stage, "finalize-generated"),
                    use_container_width=True,
                ):
                    st.session_state[_setup_key(stage, "payload")] = (
                        generated_payload
                    )
                    st.session_state[finalized_key] = True
                    st.session_state[_setup_key(stage, "excludes-roots")] = (
                        st.session_state.get(
                            _setup_key(stage, "generation-mode")
                        )
                        in {"random", "selected"}
                        and stage == "round-2"
                    )
                    st.rerun()

    error = st.session_state.get(_setup_key(stage, "error"))
    if error:
        st.error(str(error))
    if st.session_state.get(finalized_key):
        st.success(f"{label} finalized.")


def _render_generate_round_categories(
    *,
    stage: str,
    label: str,
    excluded_root_names: tuple[str, ...],
) -> list[dict[str, object]] | None:
    attempted = bool(
        st.session_state.get(_setup_key(stage, "generation-attempted"))
    )
    generation_mode = st.radio(
        "Generation approach",
        options=(
            "Generate Randomly",
            "Generate using Selected Categories From Database",
            "Generate using Customized Categories",
        ),
        key=_setup_key(stage, "generation-mode-label"),
        horizontal=True,
        disabled=attempted,
        on_change=_invalidate_generated_round,
        args=(stage,),
    )
    mode_by_label = {
        "Generate Randomly": "random",
        "Generate using Selected Categories From Database": "selected",
        "Generate using Customized Categories": "custom",
    }
    mode = mode_by_label[generation_mode]
    st.session_state[_setup_key(stage, "generation-mode")] = mode
    try:
        domains = load_domains()
    except (OSError, sqlite3.Error, ValueError) as error:
        st.error(f"Could not load the V2 category database: {error}")
        return None

    if mode == "custom":
        topics = tuple(
            st.text_input(
                f"Category {index}",
                key=_setup_key(stage, f"custom-topic-{index}"),
                max_chars=500,
                placeholder="Enter a category title",
                disabled=attempted,
            )
            for index in range(1, ROUND_CATEGORY_COUNT + 1)
        )
        normalized_topics = tuple(topic.strip().casefold() for topic in topics)
        input_error = (
            "Enter all six unique category titles."
            if any(not topic for topic in topics)
            or any(">" in topic for topic in topics)
            or len(set(normalized_topics)) != ROUND_CATEGORY_COUNT
            else None
        )
        selected_level1_ids: tuple[str, ...] | None = None
        probabilities = ((), ())
    else:
        topics = ()
        input_error = None
        selected_level1_ids, probabilities = (
            _render_round_generation_controls(
                stage=stage,
                domains=domains,
                count=ROUND_CATEGORY_COUNT,
                select_roots=mode == "selected",
                excluded_root_names=(
                    excluded_root_names if stage == "round-2" else ()
                ),
                disabled=attempted,
            )
        )
        if mode == "selected":
            if selected_level1_ids is None:
                input_error = (
                    "Select six distinct eligible Level 1 categories."
                )
        elif mode == "random":
            generated = st.session_state.get(
                _setup_key(stage, "generated"),
                [],
            )
            completed_root_names = {
                str(category.get("level_1_hierarchy", "")).casefold()
                for category in generated
                if isinstance(category, dict)
            }
            required_count = (
                ROUND_CATEGORY_COUNT - len(generated)
                if attempted and isinstance(generated, list)
                else ROUND_CATEGORY_COUNT
            )
            available_root_count = sum(
                domain.hierarchy_level == 1
                and domain.domain_name.casefold()
                not in set(excluded_root_names) | completed_root_names
                for domain in domains
            )
            if available_root_count < required_count:
                input_error = (
                    f"At least {required_count} unused Level 1 categories "
                    "are required to regenerate the outstanding categories."
                )
    reasoning_effort, max_output_tokens = _render_generation_model_controls(
        stage,
    )
    if input_error:
        st.caption(input_error)
    generated = st.session_state.get(_setup_key(stage, "generated"), [])
    can_retry = not attempted or (
        isinstance(generated, list)
        and len(generated) < ROUND_CATEGORY_COUNT
    )
    if can_retry and st.button(
        (
            f"Generate {label} categories"
            if not attempted
            else "Regenerate missing categories"
        ),
        type="primary",
        disabled=bool(input_error),
        key=_setup_key(stage, "generate-round"),
        use_container_width=True,
    ):
        _generate_game_round(
            stage=stage,
            mode=mode,
            domains=domains,
            topics=topics,
            selected_level1_ids=selected_level1_ids,
            excluded_root_names=(
                excluded_root_names if stage == "round-2" else ()
            ),
            level2_probabilities=probabilities[0],
            level3_probabilities=probabilities[1],
            reasoning_effort=reasoning_effort,
            max_output_tokens=max_output_tokens,
            additional=attempted,
        )
        st.rerun()
    error = st.session_state.get(_setup_key(stage, "error"))
    if error:
        st.error(str(error))
    return None


def _invalidate_generated_round(stage: str) -> None:
    _invalidate_setup_from(stage)


def _render_round_generation_controls(
    *,
    stage: str,
    domains: tuple[Domain, ...],
    count: int,
    select_roots: bool,
    excluded_root_names: tuple[str, ...],
    disabled: bool = False,
) -> tuple[
    tuple[str, ...] | None,
    tuple[tuple[float, ...], tuple[float, ...]],
]:
    excluded_names = set(excluded_root_names)
    eligible = tuple(
        domain
        for domain in domains
        if domain.hierarchy_level == 1
        and domain.domain_name.casefold() not in excluded_names
    )
    selected_ids: list[str] = []
    level2: list[float] = []
    level3: list[float] = []
    st.caption("Choose whether each generated category descends to Levels 2 and 3.")
    for index in range(count):
        columns = st.columns((2, 3, 3) if select_roots else (1, 1))
        if select_roots:
            key = _setup_key(stage, f"root-{index}")
            other_selected = {
                st.session_state.get(
                    _setup_key(stage, f"root-{other_index}")
                )
                for other_index in range(count)
                if other_index != index
            }
            available = tuple(
                domain
                for domain in eligible
                if domain.domain_id not in other_selected
            )
            if not available:
                return None, ((), ())
            current = st.session_state.get(key)
            if current not in {domain.domain_id for domain in available}:
                st.session_state[key] = available[0].domain_id
            selected = columns[0].selectbox(
                f"Category {index + 1} — Level 1 category",
                options=tuple(domain.domain_id for domain in available),
                format_func=lambda domain_id, available=available: next(
                    domain.domain_name
                    for domain in available
                    if domain.domain_id == domain_id
                ),
                key=key,
                disabled=disabled,
            )
            selected_ids.append(selected)
            level2_column, level3_column = columns[1], columns[2]
        else:
            level2_column, level3_column = columns
        with level2_column:
            level2.append(
                st.slider(
                    f"Category {index + 1}: Level 2 probability",
                    min_value=0.0,
                    max_value=1.0,
                    value=1.0,
                    step=0.01,
                    key=_setup_key(stage, f"level2-probability-{index}"),
                    disabled=disabled,
                )
            )
        with level3_column:
            level3.append(
                st.slider(
                    f"Category {index + 1}: Level 3 probability",
                    min_value=0.0,
                    max_value=1.0,
                    value=1.0,
                    step=0.01,
                    key=_setup_key(stage, f"level3-probability-{index}"),
                    disabled=disabled,
                )
            )
    selected_root_ids = (
        tuple(selected_ids)
        if select_roots and len(set(selected_ids)) == count
        else None
    )
    return selected_root_ids, (tuple(level2), tuple(level3))


def _render_generation_model_controls(stage: str) -> tuple[str, int]:
    reasoning_effort = st.selectbox(
        "Model reasoning level",
        options=("low", "medium", "high"),
        key=_setup_key(stage, "reasoning-effort"),
    )
    max_output_tokens = st.number_input(
        "Maximum output tokens",
        min_value=100,
        max_value=4000,
        value=2500,
        step=100,
        key=_setup_key(stage, "max-output-tokens"),
    )
    return reasoning_effort, int(max_output_tokens)


def _generate_game_round(
    *,
    stage: str,
    mode: str,
    domains: tuple[Domain, ...],
    topics: tuple[str, ...],
    selected_level1_ids: tuple[str, ...] | None,
    excluded_root_names: tuple[str, ...],
    level2_probabilities: tuple[float, ...],
    level3_probabilities: tuple[float, ...],
    reasoning_effort: str,
    max_output_tokens: int,
    additional: bool = False,
) -> None:
    if not additional:
        _invalidate_setup_from(stage)
    st.session_state[_setup_key(stage, "generation-attempted")] = True
    st.session_state.pop(_setup_key(stage, "error"), None)
    try:
        load_dotenv(PROJECT_DIR.parent / ".env", override=True)
        type_settings, question_settings = (
            vabanque_engine_v2_ui.generation_settings_for_round(
                reasoning_effort,
                max_output_tokens,
            )
        )
        type_api_key = require_api_key(type_settings.model)
        question_api_key = require_api_key(question_settings.model)
        progress = st.empty()

        def set_step(step: str) -> None:
            progress.info(step)

        common = {
            "domains": domains,
            "type_settings": type_settings,
            "question_settings": question_settings,
            "previous_questions_mode": (
                vabanque_engine_v2_ui.generation_previous_questions_mode()
            ),
            "type_prompt_history_path": TYPE_ANSWER_PROMPT_HISTORY_PATH,
            "question_prompt_history_directory": PROJECT_DIR / ".data",
            "type_api_key": type_api_key,
            "question_api_key": question_api_key,
            "set_step": set_step,
        }
        previous_categories = st.session_state.get(
            _setup_key(stage, "generated"),
            [],
        )
        if not isinstance(previous_categories, list):
            previous_categories = []
        previous_slots = st.session_state.get(
            _setup_key(stage, "generated-slots"),
            (),
        )
        if not isinstance(previous_slots, tuple):
            previous_slots = ()
        missing_slots = tuple(
            slot
            for slot in range(ROUND_CATEGORY_COUNT)
            if slot not in previous_slots
        )
        if additional:
            failed_slots = tuple(
                slot
                for slot in st.session_state.get(
                    _setup_key(stage, "generation-failed-slots"),
                    (),
                )
                if slot in missing_slots
            )
            retry_slots = (
                missing_slots
                if mode == "random"
                else failed_slots or missing_slots
            )
        else:
            retry_slots = tuple(range(ROUND_CATEGORY_COUNT))

        existing_root_names = {
            str(category.get("level_1_hierarchy", "")).strip().casefold()
            for category in previous_categories
            if isinstance(category, dict)
        }
        excluded_root_ids = tuple(
            domain.domain_id
            for domain in domains
            if domain.hierarchy_level == 1
            and domain.domain_name.casefold()
            in existing_root_names | set(excluded_root_names)
        )
        with st.spinner(f"Generating {stage.replace('-', ' ')} categories..."):
            if mode == "custom":
                custom_settings = replace(
                    custom_category_ui.generation_settings(reasoning_effort),
                    max_output_tokens=max_output_tokens,
                )
                custom_api_key = require_api_key(custom_settings.model)
                retry_topics = (
                    tuple(topics[slot] for slot in retry_slots)
                    if additional
                    else topics
                )
                result = round_generation.run_suggested_round(
                    **common,
                    topics=retry_topics,
                    custom_category_settings=custom_settings,
                    custom_category_api_key=custom_api_key,
                    topic_slot_indices=(
                        retry_slots if additional else None
                    ),
                )
            else:
                is_selected_retry = (
                    additional
                    and mode == "selected"
                    and st.session_state.get(
                        _setup_key(stage, "generation-failed-level1-ids")
                    )
                )
                if is_selected_retry:
                    retry_selected_ids = tuple(
                        st.session_state[
                            _setup_key(
                                stage,
                                "generation-failed-level1-ids",
                            )
                        ]
                    )
                    retry_slots_for_selection = tuple(
                        st.session_state.get(
                            _setup_key(stage, "generation-failed-slots"),
                            (),
                        )
                    )
                elif additional and mode == "selected":
                    retry_selected_ids = (
                        tuple(
                            selected_level1_ids[slot]
                            for slot in retry_slots
                        )
                        if selected_level1_ids is not None
                        else None
                    )
                    retry_slots_for_selection = retry_slots
                else:
                    retry_selected_ids = selected_level1_ids
                    retry_slots_for_selection = retry_slots
                result = round_generation.run_random_round(
                    **common,
                    level2_probabilities=level2_probabilities,
                    level3_probabilities=level3_probabilities,
                    selected_level1_ids=retry_selected_ids,
                    excluded_level1_ids=(
                        tuple(set(excluded_root_ids))
                        if mode == "random"
                        else tuple(
                            domain.domain_id
                            for domain in domains
                            if domain.hierarchy_level == 1
                            and domain.domain_name.casefold()
                            in set(excluded_root_names)
                        )
                    ),
                    category_count=(
                        len(retry_selected_ids)
                        if retry_selected_ids is not None
                        else len(retry_slots)
                    ),
                    slot_indices=(
                        retry_slots_for_selection
                        if additional
                        else None
                    ),
                )
        new_payloads = [
            _automatic_result_payload(category)
            for category in result.categories
        ]
        categories_by_slot = dict(zip(previous_slots, previous_categories))
        categories_by_slot.update(
            zip(result.category_slots, new_payloads)
        )
        ordered_slots = tuple(sorted(categories_by_slot))
        payload = [categories_by_slot[slot] for slot in ordered_slots]
        st.session_state[_setup_key(stage, "generated")] = payload
        st.session_state[_setup_key(stage, "generated-slots")] = (
            ordered_slots
        )
        st.session_state[_setup_key(stage, "generation-failures")] = (
            result.failures
        )
        st.session_state[
            _setup_key(stage, "generation-failed-level1-ids")
        ] = result.failed_level1_ids
        st.session_state[_setup_key(stage, "generation-failed-slots")] = (
            result.failed_slots
        )
        previous_warnings = st.session_state.get(
            _setup_key(stage, "warnings"),
            (),
        )
        if not isinstance(previous_warnings, (tuple, list)):
            previous_warnings = ()
        st.session_state[_setup_key(stage, "warnings")] = (
            *previous_warnings,
            *result.warnings,
        )
        if len(payload) == ROUND_CATEGORY_COUNT:
            saved_records = load_saved_categories(
                record_ids=tuple(
                    int(category["source_record_id"])
                    for category in payload
                )
            )
            records_by_id = {
                record.record_id: record for record in saved_records
            }
            if len(records_by_id) != ROUND_CATEGORY_COUNT:
                raise ValueError(
                    "Could not reload all generated categories from the "
                    "individual inventory."
                )
            save_round(
                tuple(
                    SavedRoundCategory(
                        category=records_by_id[
                            int(category["source_record_id"])
                        ].category,
                        level_1_hierarchy=records_by_id[
                            int(category["source_record_id"])
                        ].level_1_hierarchy,
                        questions=records_by_id[
                            int(category["source_record_id"])
                        ].questions,
                        token_usage=records_by_id[
                            int(category["source_record_id"])
                        ].token_usage,
                        forbidden_categories=records_by_id[
                            int(category["source_record_id"])
                        ].forbidden_categories,
                    )
                    for category in payload
                )
            )
    except (*AI_API_ERRORS, OSError, sqlite3.Error, ValueError) as error:
        st.session_state[_setup_key(stage, "error")] = str(error)


def _automatic_result_payload(
    result: AutomaticPopulationResult,
) -> dict[str, object]:
    if result.record_id is None:
        raise ValueError(
            "Generated category was not saved in Saved Category Inventory."
        )
    records = load_saved_categories(record_ids=(result.record_id,))
    if len(records) != 1:
        raise ValueError(
            "Generated category could not be reloaded from Saved Category "
            "Inventory."
        )
    record = records[0]
    if len(record.questions) != QUESTIONS_PER_CATEGORY:
        raise ValueError(
            "Generated category must contain exactly five questions."
        )
    return {
        "source_record_id": record.record_id,
        "category": record.category.rsplit(">", 1)[-1].strip(),
        "level_1_hierarchy": record.level_1_hierarchy,
        "questions": [
            {"clue": question.clue, "answer": question.answer}
            for question in record.questions
        ],
    }


def _validate_category_payload(
    categories: list[dict[str, object]],
    expected_count: int,
) -> str | None:
    if len(categories) != expected_count:
        return f"Select or generate exactly {expected_count} categories."
    record_ids: list[int] = []
    for category in categories:
        record_id = category.get("source_record_id")
        name = category.get("category")
        hierarchy = category.get("level_1_hierarchy")
        questions = category.get("questions")
        if (
            isinstance(record_id, bool)
            or not isinstance(record_id, int)
            or record_id == 0
        ):
            return "Every category must have a valid saved inventory record."
        record_ids.append(record_id)
        if (
            not isinstance(name, str)
            or not name.strip()
            or not isinstance(hierarchy, str)
            or not hierarchy.strip()
        ):
            return "Every category must have a name and Level 1 hierarchy."
        if not isinstance(questions, list) or len(questions) != 5:
            return "Every category must contain exactly five questions."
        for question in questions:
            if not isinstance(question, dict):
                return "Every category question must contain a clue and answer."
            clue = question.get("clue")
            answer = question.get("answer")
            if (
                not isinstance(clue, str)
                or not clue.strip()
                or not isinstance(answer, str)
                or not answer.strip()
            ):
                return "Every category question must contain a clue and answer."
    if len(set(record_ids)) != expected_count:
        return "Selected categories must have unique saved inventory records."
    return None


def _render_category_preview(categories: list[dict[str, object]]) -> None:
    for index, category in enumerate(categories, start=1):
        if isinstance(category, dict):
            st.write(
                f"{index}. {category.get('category', 'Unnamed category')} "
                f"({category.get('level_1_hierarchy', '')})"
            )


def _render_final_setup_container(
    *,
    excluded_record_ids: tuple[int, ...],
) -> None:
    stage = "final"
    source_mode = st.radio(
        "Category source",
        options=("Use already existing categories", "Generate New Categories"),
        key=_setup_key(stage, "source-mode"),
        horizontal=True,
        on_change=_invalidate_setup_from,
        args=(stage,),
    )
    candidate: list[dict[str, object]] | None = None
    if source_mode == "Use already existing categories":
        candidate = _render_saved_category_selection(
            excluded_record_ids,
            key_prefix="vabanque-setup-final",
            selection_count=1,
        )
    else:
        candidate = _render_generate_final_category()

    if candidate is None:
        return
    candidate_error = _validate_category_payload(candidate, 1)
    if candidate_error:
        st.error(candidate_error)
        return
    if st.session_state.get(_setup_key(stage, "candidate")) != candidate:
        st.session_state[_setup_key(stage, "candidate")] = candidate
        st.session_state.pop(_setup_key(stage, "question-number"), None)
        st.session_state.pop(_setup_key(stage, "finalized"), None)
        st.session_state.pop(_setup_key(stage, "payload"), None)
    st.write(f"Selected Final category: {candidate[0]['category']}")
    if st.button(
        "Draw Final question",
        type="primary",
        key=_setup_key(stage, "draw-question"),
    ):
        weights = _current_premia_row_weights()
        if not _premia_weights_total_one(weights):
            st.error("Validate the question probabilities before drawing.")
            return
        question_number = random.choices(
            range(1, QUESTIONS_PER_CATEGORY + 1),
            weights=weights,
            k=1,
        )[0]
        st.session_state[_setup_key(stage, "question-number")] = question_number
        st.session_state[_setup_key(stage, "payload")] = candidate
        st.session_state.pop(_setup_key(stage, "finalized"), None)
        st.rerun()
    question_number = st.session_state.get(
        _setup_key(stage, "question-number")
    )
    if isinstance(question_number, int):
        st.success(f"Final question drawn: question {question_number}.")
        if st.button(
            "Finalize Final",
            type="primary",
            key=_setup_key(stage, "finalize"),
            use_container_width=True,
        ):
            st.session_state[_setup_key(stage, "payload")] = candidate
            st.session_state[_setup_key(stage, "finalized")] = True
            st.rerun()


def _render_generate_final_category() -> list[dict[str, object]] | None:
    stage = "final"
    mode_label = st.radio(
        "Generation approach",
        options=(
            "Generate Randomly",
            "Generate using Selected Categories From Database",
            "Generate using Customized Categories",
        ),
        key=_setup_key(stage, "generation-mode-label"),
        horizontal=True,
        on_change=_invalidate_generated_round,
        args=(stage,),
    )
    mode_by_label = {
        "Generate Randomly": "random",
        "Generate using Selected Categories From Database": "selected",
        "Generate using Customized Categories": "custom",
    }
    mode = mode_by_label[mode_label]
    st.session_state[_setup_key(stage, "generation-mode")] = mode
    try:
        domains = load_domains()
    except (OSError, sqlite3.Error, ValueError) as error:
        st.error(f"Could not load the V2 category database: {error}")
        return None
    topics: tuple[str, ...] = ()
    selected_level1_id: str | None = None
    if mode == "custom":
        topic = st.text_input(
            "Customized category",
            key=_setup_key(stage, "custom-topic"),
            max_chars=500,
            placeholder="Enter a category title",
        )
        topics = (topic.strip(),)
        input_error = (
            "Enter a category title before generating."
            if not topic.strip() or ">" in topic
            else None
        )
    elif mode == "selected":
        selected, probabilities = _render_round_generation_controls(
            stage=stage,
            domains=domains,
            count=1,
            select_roots=True,
            excluded_root_names=(),
        )
        selected_level1_id = selected[0] if selected else None
        input_error = None if selected_level1_id else "Select a Level 1 category."
    else:
        probabilities = _render_round_generation_controls(
            stage=stage,
            domains=domains,
            count=1,
            select_roots=False,
            excluded_root_names=(),
        )[1]
        input_error = None
    if mode == "custom":
        probabilities = ((), ())
    reasoning_effort, max_output_tokens = _render_generation_model_controls(
        stage,
    )
    if input_error:
        st.caption(input_error)
    if st.button(
        "Generate Final category",
        type="primary",
        disabled=bool(input_error),
        key=_setup_key(stage, "generate-category"),
        use_container_width=True,
    ):
        _generate_game_final_category(
            domains=domains,
            mode=mode,
            topics=topics,
            selected_level1_id=selected_level1_id,
            level2_probability=probabilities[0][0],
            level3_probability=probabilities[1][0],
            reasoning_effort=reasoning_effort,
            max_output_tokens=max_output_tokens,
        )
        st.rerun()
    error = st.session_state.get(_setup_key(stage, "error"))
    if error:
        st.error(str(error))
    generated = st.session_state.get(_setup_key(stage, "generated"))
    if isinstance(generated, list):
        return generated
    return None


def _generate_game_final_category(
    *,
    domains: tuple[Domain, ...],
    mode: str,
    topics: tuple[str, ...],
    selected_level1_id: str | None,
    level2_probability: float,
    level3_probability: float,
    reasoning_effort: str,
    max_output_tokens: int,
) -> None:
    stage = "final"
    _invalidate_setup_from(stage)
    try:
        load_dotenv(PROJECT_DIR.parent / ".env", override=True)
        type_settings, question_settings = (
            vabanque_engine_v2_ui.generation_settings_for_round(
                reasoning_effort,
                max_output_tokens,
            )
        )
        type_api_key = require_api_key(type_settings.model)
        question_api_key = require_api_key(question_settings.model)
        progress = st.empty()

        def set_step(step: str) -> None:
            progress.info(step)

        with st.spinner("Generating the Final category..."):
            if mode == "custom":
                custom_settings = replace(
                    custom_category_ui.generation_settings(reasoning_effort),
                    max_output_tokens=max_output_tokens,
                )
                result = round_generation.run_suggested_round(
                    domains=domains,
                    topics=topics,
                    custom_category_settings=custom_settings,
                    type_settings=type_settings,
                    question_settings=question_settings,
                    previous_questions_mode=(
                        vabanque_engine_v2_ui.generation_previous_questions_mode()
                    ),
                    type_prompt_history_path=TYPE_ANSWER_PROMPT_HISTORY_PATH,
                    question_prompt_history_directory=PROJECT_DIR / ".data",
                    custom_category_api_key=require_api_key(
                        custom_settings.model
                    ),
                    type_api_key=type_api_key,
                    question_api_key=question_api_key,
                    set_step=set_step,
                )
                if result.failures or len(result.categories) != 1:
                    raise ValueError(
                        "; ".join(
                            message for _, message in result.failures
                        )
                        or "The Final category was not generated."
                    )
                category_result = result.categories[0]
            else:
                category_result = round_generation.run_random_category(
                    domains=domains,
                    level2_probability=level2_probability,
                    level3_probability=level3_probability,
                    type_settings=type_settings,
                    question_settings=question_settings,
                    previous_questions_mode=(
                        vabanque_engine_v2_ui.generation_previous_questions_mode()
                    ),
                    type_prompt_history_path=TYPE_ANSWER_PROMPT_HISTORY_PATH,
                    question_prompt_history_directory=PROJECT_DIR / ".data",
                    type_api_key=type_api_key,
                    question_api_key=question_api_key,
                    set_step=set_step,
                    selected_level1_id=selected_level1_id,
                )
        st.session_state[_setup_key(stage, "generated")] = [
            _automatic_result_payload(category_result)
        ]
        st.session_state.pop(_setup_key(stage, "error"), None)
        st.session_state.pop(_setup_key(stage, "question-number"), None)
        st.session_state.pop(_setup_key(stage, "finalized"), None)
    except (*AI_API_ERRORS, OSError, sqlite3.Error, ValueError) as error:
        st.session_state[_setup_key(stage, "error")] = str(error)


def _premia_slider_key(index: int) -> str:
    return f"vabanque-premia-row-slider-{index}"


def _premia_input_key(index: int) -> str:
    return f"vabanque-premia-row-input-{index}"


def _current_premia_row_weights() -> tuple[float, float, float, float, float]:
    return (
        float(st.session_state[_premia_slider_key(0)]),
        float(st.session_state[_premia_slider_key(1)]),
        float(st.session_state[_premia_slider_key(2)]),
        float(st.session_state[_premia_slider_key(3)]),
        float(st.session_state[_premia_slider_key(4)]),
    )


def _premia_weights_total_one(
    weights: tuple[float, float, float, float, float],
) -> bool:
    return math.isclose(sum(weights), 1.0, rel_tol=0.0, abs_tol=1e-6)


def _rebalance_premia_row_weights(
    weights: tuple[float, float, float, float, float],
) -> tuple[float, float, float, float, float]:
    adjusted = [round(weight, 4) for weight in weights]
    total = sum(adjusted)
    if total > 1:
        excess = round(total - 1, 4)
        for index in sorted(
            range(len(adjusted)),
            key=lambda row_index: adjusted[row_index],
            reverse=True,
        ):
            reduction = min(adjusted[index], excess)
            adjusted[index] = round(adjusted[index] - reduction, 4)
            excess = round(excess - reduction, 4)
            if excess <= 0:
                break
    elif total < 1:
        addition = (1 - total) / 2
        adjusted[2] = round(adjusted[2] + addition, 4)
        adjusted[3] = round(adjusted[3] + addition, 4)
        remainder = round(1 - sum(adjusted), 4)
        adjusted[3] = round(adjusted[3] + remainder, 4)
    return (
        adjusted[0],
        adjusted[1],
        adjusted[2],
        adjusted[3],
        adjusted[4],
    )


def _sync_premia_weight(index: int, source: str) -> None:
    source_key = (
        _premia_slider_key(index)
        if source == "slider"
        else _premia_input_key(index)
    )
    target_key = (
        _premia_input_key(index)
        if source == "slider"
        else _premia_slider_key(index)
    )
    st.session_state[target_key] = st.session_state[source_key]
    st.session_state["vabanque-premia-validation-message"] = None


def _validate_premia_probability_inputs() -> None:
    adjusted = _rebalance_premia_row_weights(
        _current_premia_row_weights()
    )
    for index, value in enumerate(adjusted):
        st.session_state[_premia_slider_key(index)] = value
        st.session_state[_premia_input_key(index)] = value
    st.session_state["vabanque-premia-validation-message"] = (
        "Premia probabilities now total 100%."
    )


def _render_premia_probability_controls(game_state: GameState) -> None:
    for index, weight in enumerate(game_state.premia_row_weights):
        slider_key = _premia_slider_key(index)
        input_key = _premia_input_key(index)
        if slider_key not in st.session_state:
            st.session_state[slider_key] = weight
        if input_key not in st.session_state:
            st.session_state[input_key] = weight

    with st.sidebar:
        with st.container():
            st.markdown("#### PREMIA question probabilities")
            st.caption(
                "Enter proportions from 0 to 1 (for example, 0.45 = 45%). "
                "Validate before starting; any correction is shown in both controls."
            )
            for index in range(len(PREMIA_ROW_DEFAULT_WEIGHTS)):
                slider_column, input_column = st.columns([4, 1])
                with slider_column:
                    st.slider(
                        f"Question {index + 1}/5",
                        min_value=0.0,
                        max_value=1.0,
                        step=0.0001,
                        format="%.4f",
                        key=_premia_slider_key(index),
                        on_change=_sync_premia_weight,
                        args=(index, "slider"),
                    )
                with input_column:
                    st.number_input(
                        "Weight",
                        min_value=0.0,
                        max_value=1.0,
                        step=0.0001,
                        format="%.4f",
                        label_visibility="collapsed",
                        key=_premia_input_key(index),
                        on_change=_sync_premia_weight,
                        args=(index, "input"),
                    )

            weights = _current_premia_row_weights()
            if _premia_weights_total_one(weights):
                st.caption("Total: 100%")
            else:
                st.warning(f"Current total: {sum(weights):.1%}")
            st.button(
                "Validate probabilities",
                key="vabanque-validate-premia-probabilities",
                use_container_width=True,
                on_click=_validate_premia_probability_inputs,
            )
            validation_message = st.session_state.pop(
                "vabanque-premia-validation-message",
                None,
            )
            if validation_message:
                st.success(validation_message)


def _render_finish_round_button(game_state: GameState) -> None:
    st.markdown(
        """
        <style>
        .st-key-vabanque-finish-round-test button {
            background: #123bba !important;
            color: #ffffff !important;
            border: 2px solid #ffd21a !important;
            font-weight: 900 !important;
        }
        .st-key-vabanque-finish-round-test button p {
            color: #ffffff !important;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )
    with st.container(key="vabanque-finish-round-test"):
        if st.button(
            f"Finish Round {game_state.current_round}",
            key=f"vabanque-finish-round-{game_state.current_round}-test",
            help="Testing shortcut: mark all questions in this round as used.",
            use_container_width=True,
        ):
            _run_command(
                "FINISH_ROUND_FOR_TEST",
                {},
                f"Round {game_state.current_round} finished for testing.",
            )
            st.rerun()


def _render_round_transition(game_state: GameState) -> None:
    if game_state.current_round == 1:
        next_command = "GO_TO_ROUND_2"
        button_label = "Go to Round 2"
        feedback = "Round 2 started."
    else:
        next_command = "GO_TO_FINAL"
        button_label = "Go to Final"
        feedback = "Final started."
    if st.button(
        button_label,
        type="primary",
        key=f"vabanque-transition-from-round-{game_state.current_round}",
        use_container_width=True,
    ):
        _run_command(next_command, {}, feedback)
        st.rerun()


def _render_final_host_panel(game_state: GameState) -> None:
    final_category = game_state.final_category
    if final_category is None:
        st.error("The Final category is missing from the current game.")
        return

    if not game_state.final_category_revealed:
        if st.button(
            "Present Final Category",
            type="primary",
            key="vabanque-present-final-category",
            use_container_width=True,
        ):
            _run_command(
                "PRESENT_FINAL_CATEGORY",
                {},
                "Final category presented.",
            )
            st.rerun()
        return

    st.markdown(f"### {final_category.category}")
    if game_state.selected_question_id != FINAL_QUESTION_ID:
        st.caption(
            "Enter a wager for every eligible player before displaying "
            "the Final question."
        )
        if not game_state.eligible_player_indices:
            st.info("No player has a positive balance; no one is eligible for the Final.")
        for index in game_state.eligible_player_indices:
            team = game_state.teams[index]
            key = f"vabanque-final-wager-{index}"
            saved_wager = game_state.final_wagers[index]
            st.session_state[key] = saved_wager or 0
            wager_saved = (
                index in game_state.final_wager_saved_player_indices
            )
            wager_columns = st.columns([3, 1, 1])
            with wager_columns[0]:
                st.number_input(
                    f"{team.name} wager (balance: {team.score:,})",
                    min_value=0,
                    max_value=team.score,
                    step=100,
                    key=key,
                    on_change=_update_final_wager_draft,
                    args=(index,),
                )
            with wager_columns[1]:
                if st.button(
                    "Save wager",
                    type="primary",
                    disabled=wager_saved,
                    key=f"vabanque-final-save-wager-{index}",
                    use_container_width=True,
                ):
                    _commit_final_wager(index)
                    st.rerun()
            with wager_columns[2]:
                st.button(
                    "VA BANQUE",
                    key=f"vabanque-final-all-in-{index}",
                    use_container_width=True,
                    disabled=wager_saved,
                    on_click=_set_final_all_in,
                    args=(index, team.score),
                )
            if wager_saved and saved_wager is not None:
                st.caption(f"Locked wager: {saved_wager:,} points")

        wagers_ready = all(
            game_state.final_wagers[index] is not None
            and index in game_state.final_wager_saved_player_indices
            for index in game_state.eligible_player_indices
        )
        if st.button(
            "Display Final Question",
            type="primary",
            disabled=not wagers_ready,
            key="vabanque-display-final-question",
            use_container_width=True,
        ):
            _run_command(
                "DISPLAY_FINAL_QUESTION",
                {},
                "Final question displayed. The 30-second timer started.",
            )
            st.rerun()
        return

    with st.container(border=True):
        st.text_area(
            "Final question",
            value=game_state.question_text,
            disabled=True,
            key="vabanque-final-question-text",
        )
    with st.container(border=True):
        st.markdown("#### Final answer")
        if game_state.answer_revealed:
            st.success(game_state.answer_text)
        elif game_state.phase == "answering":
            components.render_phase_timer(
                "Final answer time",
                game_state.sound_at,
                font_size_px=game_state.host_display_settings.controller_text_font_size_px,
                box_height_px=60,
            )
        elif game_state.phase == "awaiting_host":
            if st.button(
                "Display Final Answer",
                type="primary",
                key="vabanque-reveal-final-answer",
                use_container_width=True,
            ):
                _run_command(
                    "REVEAL_FINAL_ANSWER",
                    {},
                    "Final answer displayed.",
                )
                st.rerun()

    if not game_state.final_answer_revealed:
        return
    for index in game_state.eligible_player_indices:
        if index in game_state.final_resolved_player_indices:
            wager = game_state.final_wagers[index] or 0
            st.caption(f"{game_state.teams[index].name}: wager resolved ({wager:,}).")
            continue
        wager = game_state.final_wagers[index]
        if wager is None:
            continue
        st.write(
            f"{game_state.teams[index].name} — wager {wager:,} points"
        )
        award_column, deduct_column = st.columns(2)
        with award_column:
            if st.button(
                "Correct — award wager",
                type="primary",
                key=f"vabanque-final-award-{index}",
                use_container_width=True,
            ):
                _run_command(
                    "RESOLVE_FINAL_WAGER",
                    {"player_index": index, "result": "award"},
                    f"Awarded {wager:,} points to {game_state.teams[index].name}.",
                )
                st.rerun()
        with deduct_column:
            if st.button(
                "Incorrect — deduct wager",
                key=f"vabanque-final-deduct-{index}",
                use_container_width=True,
            ):
                _run_command(
                    "RESOLVE_FINAL_WAGER",
                    {"player_index": index, "result": "deduct"},
                    f"Deducted {wager:,} points from {game_state.teams[index].name}.",
                )
                st.rerun()


def _commit_final_wager(player_index: int) -> None:
    wager = st.session_state.get(f"vabanque-final-wager-{player_index}")
    if isinstance(wager, int) and not isinstance(wager, bool):
        _run_command(
            "SET_FINAL_WAGER",
            {"player_index": player_index, "wager": wager},
            f"Final wager saved for {PLAYERS[player_index]}.",
        )


def _update_final_wager_draft(player_index: int) -> None:
    wager = st.session_state.get(f"vabanque-final-wager-{player_index}")
    if isinstance(wager, int) and not isinstance(wager, bool):
        _run_command(
            "UPDATE_FINAL_WAGER_DRAFT",
            {"player_index": player_index, "wager": wager},
            f"Final wager updated for {PLAYERS[player_index]}.",
        )


def _set_final_all_in(player_index: int, score: int) -> None:
    _run_command(
        "SET_FINAL_WAGER",
        {"player_index": player_index, "all_in": True},
        f"Player {player_index + 1} wagered all {score:,} points.",
    )
    st.session_state[f"vabanque-final-wager-{player_index}"] = score


def _render_beginning_game_panel(game_state: GameState) -> None:
    animation_url = escape(
        f"{api_client.DISPLAY_BASE_URL}/display/animation",
        quote=True,
    )
    scoreboard_url = escape(
        f"{api_client.DISPLAY_BASE_URL}/display/scoreboard",
        quote=True,
    )
    with st.expander("Beginning the Game", expanded=False):
        st.markdown(
            """
            <style>
            .vabanque-display-link {
                width: 100%;
                min-height: 3rem;
                display: flex;
                align-items: center;
                justify-content: center;
                padding: 0.65rem 1rem;
                border: 1px solid #123bba;
                border-radius: 0.4rem;
                background: #123bba;
                color: #ffffff !important;
                font-weight: 700;
                text-decoration: none !important;
            }
            </style>
            """,
            unsafe_allow_html=True,
        )
        if game_state.status == "active":
            question_column, animation_column, scoreboard_column = st.columns(
                3,
                gap="small",
            )
            with question_column:
                st.markdown(
                    f'<a class="vabanque-display-link" href="{animation_url}" '
                    'target="_blank" rel="noopener">Open Question Display</a>',
                    unsafe_allow_html=True,
                )
            with animation_column:
                if st.button(
                    "Start Opening Animation",
                    disabled=(
                        game_state.selected_question_id is not None
                        or game_state.board_animation_id is not None
                    ),
                    key="vabanque-start-animation",
                    use_container_width=True,
                ):
                    _run_command(
                        "START_BOARD_ANIMATION",
                        {},
                        "Vabanque animation display started.",
                    )
                    st.rerun()
            with scoreboard_column:
                st.markdown(
                    f'<a class="vabanque-display-link" href="{scoreboard_url}" '
                    'target="_blank" rel="noopener">Open Scoreboard Display</a>',
                    unsafe_allow_html=True,
                )
            _render_animation_font_controls(game_state)
            _render_host_display_controls(game_state)
            return

        question_column, scoreboard_column = st.columns(2, gap="small")
        with question_column:
            st.markdown(
                f'<a class="vabanque-display-link" href="{animation_url}" '
                'target="_blank" rel="noopener">Open Question Display</a>',
                unsafe_allow_html=True,
            )
        with scoreboard_column:
            st.markdown(
                f'<a class="vabanque-display-link" href="{scoreboard_url}" '
                'target="_blank" rel="noopener">Open Scoreboard Display</a>',
                unsafe_allow_html=True,
            )


def _render_premia_info_panel(game_state: GameState) -> None:
    with st.expander("PREMIA - INFO", expanded=False):
        if not game_state.premia_question_ids:
            st.caption("There is no Premia cell in this round.")
            return
        for question_id in game_state.premia_question_ids:
            question = question_for_game_state(game_state, question_id)
            st.write(
                f"Round {question.round_number}: {question.category} — "
                f"{question.label} ({question.points:,} points)"
            )


def _render_score_controls(game_state: GameState) -> None:
    scale = _CONTROLLER_SCALE_PERCENT / 100
    field_height = max(10, round(40 * scale))
    counter_width = max(14, round(34 * scale))
    action_height = max(10, round(40 * scale))
    font_size = max(0.4, 0.9 * scale)
    widget_label_size = max(0.4, 0.85 * scale)
    control_gap = max(0.05, 0.35 * scale)
    number_widgets = (".st-key-vabanque-score-adjustment",)
    number_inputs = ",\n".join(
        f"{selector} input" for selector in number_widgets
    )
    number_counters = ",\n".join(
        f'{selector} [data-testid="stNumberInput"] button'
        for selector in number_widgets
    )
    number_labels = ",\n".join(
        f'{selector} [data-testid="stWidgetLabel"] p'
        for selector in number_widgets
    )
    action_buttons = ",\n".join(
        selector
        for index in range(len(game_state.teams))
        for selector in (
            f".st-key-vabanque-award-{index} button",
            f".st-key-vabanque-deduct-{index} button",
            f".st-key-vabanque-score-edit-{index} button",
            f".st-key-vabanque-score-plus-{index} button",
            f".st-key-vabanque-score-minus-{index} button",
        )
    )
    st.markdown(
        f"""
        <style>
        .st-key-vabanque-score-controls {{
            gap: {control_gap}rem !important;
        }}
        .st-key-vabanque-score-controls [data-testid="stVerticalBlock"],
        .st-key-vabanque-score-controls[data-testid="stVerticalBlock"] {{
            gap: {control_gap}rem !important;
        }}
        .st-key-vabanque-score-controls [data-testid="stHorizontalBlock"] {{
            gap: {control_gap}rem !important;
        }}
        .st-key-vabanque-score-controls h4 {{
            margin: 0 !important;
            font-size: {font_size}rem !important;
        }}
        {number_inputs} {{
            min-height: {field_height}px !important;
            height: {field_height}px !important;
            padding: 0 0.35rem !important;
            font-size: {font_size}rem !important;
        }}
        {number_counters} {{
            min-width: {counter_width}px !important;
            width: {counter_width}px !important;
            min-height: {field_height}px !important;
            height: {field_height}px !important;
            padding: 0 !important;
        }}
        {number_labels} {{
            margin-bottom: 0 !important;
            font-size: {widget_label_size}rem !important;
        }}
        {action_buttons} {{
            min-height: {action_height}px !important;
            height: {action_height}px !important;
            padding: 0 0.35rem !important;
            font-size: {font_size}rem !important;
        }}
        </style>
        """,
        unsafe_allow_html=True,
    )
    with st.container(key="vabanque-score-controls"):
        st.markdown("#### Team scores")
        selected_question = (
            question_for_game_state(
                game_state,
                game_state.selected_question_id,
            )
            if game_state.selected_question_id is not None
            else None
        )
        is_premia_question = game_state.is_premia_question
        question_points = (
            (
                game_state.premia_wager
                if is_premia_question and game_state.premia_wager is not None
                else 0
            )
            if is_premia_question
            else (
                selected_question.points
                if selected_question is not None
                else 100
            )
        )
        points_key = "vabanque-score-adjustment"
        if st.session_state.get(points_key) != question_points:
            st.session_state[points_key] = question_points
        st.number_input(
            "Points to award or deduct",
            min_value=0,
            step=100,
            key=points_key,
            disabled=True,
        )
        columns = st.columns(len(game_state.teams), gap="small")
        for index, (column, team) in enumerate(zip(columns, game_state.teams)):
            with column:
                st.metric(team.name, f"{team.score:,}")
                award_column, deduct_column = st.columns(2, gap="small")
                with award_column:
                    if st.button(
                        "Award",
                        key=f"vabanque-award-{index}",
                        disabled=is_premia_question,
                        use_container_width=True,
                    ):
                        payload = (
                            {
                                "team_index": index,
                                "result": "award",
                            }
                            if selected_question is not None
                            else {
                                "team_index": index,
                                "delta": question_points,
                            }
                        )
                        _run_command(
                            (
                                "SET_QUESTION_SCORE"
                                if selected_question is not None
                                else "ADJUST_SCORE"
                            ),
                            payload,
                            f"Awarded {question_points} points to {team.name}.",
                        )
                        st.rerun()
                with deduct_column:
                    if st.button(
                        "Deduct",
                        key=f"vabanque-deduct-{index}",
                        disabled=is_premia_question,
                        use_container_width=True,
                    ):
                        payload = (
                            {
                                "team_index": index,
                                "result": "deduct",
                            }
                            if selected_question is not None
                            else {
                                "team_index": index,
                                "delta": -question_points,
                            }
                        )
                        _run_command(
                            (
                                "SET_QUESTION_SCORE"
                                if selected_question is not None
                                else "ADJUST_SCORE"
                            ),
                            payload,
                            f"Deducted {question_points} points from {team.name}.",
                        )
                        st.rerun()
                edit_key = f"vabanque-score-edit-open-{index}"
                editing = bool(st.session_state.get(edit_key, False))
                if st.button(
                    "Done" if editing else "Edit",
                    key=f"vabanque-score-edit-{index}",
                    disabled=is_premia_question,
                    use_container_width=True,
                ):
                    st.session_state[edit_key] = not editing
                    st.rerun()
                if editing:
                    plus_column, minus_column = st.columns(2, gap="small")
                    with plus_column:
                        if st.button(
                            "+100",
                            key=f"vabanque-score-plus-{index}",
                            disabled=is_premia_question,
                            use_container_width=True,
                        ):
                            _run_command(
                                "EDIT_TEAM_SCORE",
                                {"team_index": index, "delta": 100},
                                f"Added 100 points to {team.name}.",
                            )
                            st.rerun()
                    with minus_column:
                        if st.button(
                            "-100",
                            key=f"vabanque-score-minus-{index}",
                            disabled=is_premia_question,
                            use_container_width=True,
                        ):
                            _run_command(
                                "EDIT_TEAM_SCORE",
                                {"team_index": index, "delta": -100},
                                f"Removed 100 points from {team.name}.",
                            )
                            st.rerun()


@st.dialog("Score history", width="large")
def _render_score_history_dialog(game_state: GameState) -> None:
    if not game_state.score_history:
        st.info("No score changes have been recorded in this game.")
        return

    headers = st.columns(4)
    for column, label in zip(
        headers,
        ("Question ID", *(team.name for team in game_state.teams)),
    ):
        with column:
            st.markdown(f"**{label}**")

    for change in game_state.score_history:
        row = st.columns(4)
        question_id = change.question_id or "Manual adjustment"
        for column, value in zip(
            row,
            (
                question_id,
                *(
                    f"{change.delta:+,}"
                    if change.team_index == index
                    else "—"
                    for index in range(len(game_state.teams))
                ),
            ),
        ):
            with column:
                st.write(value)


def _select_question(question_id: str) -> None:
    _run_command(
        "SELECT_QUESTION",
        {"question_id": question_id},
        "Question selected.",
    )
    st.rerun()


def _run_command(
    command_type: str,
    payload: dict[str, object],
    confirmation: str,
) -> api_client.CommandReceipt | None:
    try:
        receipt = api_client.send_command(command_type, payload)
    except CommandRejected as error:
        st.session_state["vabanque_command_feedback"] = (
            "warning",
            str(error),
        )
        return None
    except GameAPIError as error:
        st.session_state["vabanque_command_feedback"] = (
            "error",
            str(error),
        )
        return None

    if receipt.duplicate:
        confirmation = "Command was already processed. " + confirmation
    st.session_state["vabanque_command_confirmation"] = confirmation
    return receipt
