from __future__ import annotations

from base64 import b64encode
from html import escape
import math
from pathlib import Path
import sqlite3

import streamlit as st

from features.vabanque_game import api_client, components
from features.vabanque_game.api_client import (
    CommandRejected,
    GameAPIError,
)
from features.vabanque_engine.saved_categories import load_saved_categories
from features.vabanque_engine_v2.config import ROUND_CATEGORY_COUNT
from features.vabanque_engine_v2.saved_rounds import (
    SavedRoundRecord,
    load_saved_rounds,
)
from features.vabanque_game.state import (
    HOST_DISPLAY_SIZE_STEP_PX,
    ANIMATION_FONT_SIZE_REFERENCE_WIDTH_PX,
    ANIMATION_FONT_SIZE_STEP_PX,
    GameState,
    PLAYERS,
    PREMIA_ROW_DEFAULT_WEIGHTS,
    animation_font_size_bounds,
    host_display_size_bounds,
    premia_wager_limit,
    question_for_game_state,
)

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
_CATEGORY_SELECTION_MODE_KEY = "vabanque-category-selection-mode"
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
            and game_state.premia_question_id is not None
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
    ):
        _render_next_round_setup(game_state)

    _render_score_controls(game_state)

    revert_column, history_column, reset_column, finish_column = st.columns(4)
    with revert_column:
        if st.button(
            "Revert",
            disabled=(
                not game_state.score_history
                or (
                    game_state.is_premia_question
                    and not game_state.premia_resolved
                )
            ),
            key="vabanque-revert-score",
            use_container_width=True,
        ):
            _run_command("REVERT_SCORE", {}, "Last score change reverted.")
            st.rerun()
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
                st.session_state.pop(f"vabanque-score-edit-open-{index}", None)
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

    st.subheader(f"Round {game_state.current_round}")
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
) -> list[dict[str, object]] | None:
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
    if len(saved_categories) < 6:
        inventory_description = (
            "unused " if excluded_record_ids else ""
        )
        st.info(
            "Save at least six "
            f"{inventory_description}categories in Saved Category Inventory "
            f"to continue. Found {len(saved_categories)}."
        )
        return None

    categories_by_id = {
        category.record_id: category for category in saved_categories
    }
    selected_record_ids = st.multiselect(
        "Select exactly 6 categories",
        options=tuple(categories_by_id),
        format_func=lambda record_id: (
            f"{categories_by_id[record_id].category} "
            f"({categories_by_id[record_id].level_1_hierarchy}) "
            f"- inventory #{record_id}"
        ),
        key="vabanque-selected-category-record-ids",
        help="Choose the six saved categories that will make up this quiz.",
    )
    if len(selected_record_ids) > 6:
        st.warning("Select no more than six saved categories.")
    else:
        st.caption(f"{len(selected_record_ids)} of 6 categories selected.")
    if len(selected_record_ids) != 6:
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
) -> list[dict[str, object]] | None:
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
        key=_SAVED_ROUND_SELECT_KEY,
        help="Load all six categories and their five questions from this round.",
    )
    return _saved_round_payload(rounds_by_id[selected_round_id])


def _render_quiz_category_selection(
    excluded_record_ids: tuple[int, ...] = (),
) -> list[dict[str, object]] | None:
    selection_mode = st.radio(
        "Choose how to select quiz categories",
        options=_CATEGORY_SELECTION_MODES,
        key=_CATEGORY_SELECTION_MODE_KEY,
        horizontal=True,
    )
    if selection_mode == "Select whole rounds":
        return _render_saved_round_selection(excluded_record_ids)
    return _render_saved_category_selection(excluded_record_ids)


def _saved_round_category_ids(round_record: SavedRoundRecord) -> tuple[int, ...]:
    return tuple(
        -(
            (round_record.record_id - 1) * ROUND_CATEGORY_COUNT
            + category_position
        )
        for category_position in range(1, ROUND_CATEGORY_COUNT + 1)
    )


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
    for key in ("vabanque-selected-category-record-ids", _SAVED_ROUND_SELECT_KEY):
        st.session_state.pop(key, None)


def _render_game_setup(game_state: GameState) -> None:
    _render_premia_probability_controls(game_state)
    selected_categories = _render_quiz_category_selection()
    if selected_categories is None:
        return

    with st.form("vabanque-start-game-form"):
        columns = st.columns(len(PLAYERS))
        name_inputs = []
        for index, (column, default_name) in enumerate(
            zip(columns, PLAYERS)
        ):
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
                    "team_names": [
                        name.strip() for name in name_inputs
                    ],
                    "quiz_categories": selected_categories,
                    "premia_row_weights": list(premia_weights),
                },
                "Game started.",
            )
            if receipt is not None:
                _clear_category_selection_widgets()
                st.rerun()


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


def _render_next_round_setup(game_state: GameState) -> None:
    st.subheader(f"Round {game_state.current_round} complete")
    st.caption("Choose six categories not used in previous rounds.")
    selected_categories = _render_quiz_category_selection(
        game_state.used_category_record_ids,
    )
    if selected_categories is None:
        return
    if st.button(
        "Start next round",
        type="primary",
        key="vabanque-start-next-round",
    ):
        receipt = _run_command(
            "CHANGE_ROUND",
            {"quiz_categories": selected_categories},
            "Next round started.",
        )
        if receipt is not None:
            _clear_category_selection_widgets()
            st.rerun()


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
        if game_state.premia_question_id is None:
            st.caption("There is no Premia cell in this round.")
            return
        question = question_for_game_state(
            game_state,
            game_state.premia_question_id,
        )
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
