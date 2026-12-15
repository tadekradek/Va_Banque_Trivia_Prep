from __future__ import annotations

from base64 import b64encode
from html import escape
from pathlib import Path

import streamlit as st

from features.vabanque_game import api_client, components
from features.vabanque_game.api_client import (
    CommandRejected,
    GameAPIError,
)
from features.vabanque_game.state import (
    GameState,
    PLAYERS,
    question_for_id,
    questions_for_round,
)


_SOUND_PATH = (
    Path(__file__).resolve().parent
    / "assets"
    / "jeopardy_error_sound.mp3"
)


@st.cache_data(show_spinner=False)
def _sound_data_uri() -> str:
    encoded_sound = b64encode(_SOUND_PATH.read_bytes()).decode("ascii")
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

    _render_controller(game_state)
    sound_data_uri = (
        _sound_data_uri() if game_state.sound_event_id is not None else ""
    )
    components.render_sound_player(game_state, sound_data_uri)
    components.render_keyboard_buzzers(game_state, _submit_buzz)
    components.render_controller_event_bridge(
        game_state.state_version,
        api_client.DISPLAY_BASE_URL,
    )


def _render_controller(game_state: GameState) -> None:
    button_size = _controller_scale_value()
    if game_state.status == "not_started":
        _render_game_setup()
        _render_controller_scale_control()
        return

    if game_state.status == "finished":
        st.subheader("Final scores")
        score_columns = st.columns(len(game_state.teams))
        for column, team in zip(score_columns, game_state.teams):
            with column:
                st.metric(team.name, f"{team.score:,}")
        if st.button("Start a new game", type="primary"):
            _run_command("RESET_GAME", {}, "New game setup opened.")
            for index in range(len(PLAYERS)):
                st.session_state.pop(f"vabanque-team-name-{index}", None)
            st.rerun()
        _render_screen_links()
        _render_display_controls(game_state)
        _render_controller_scale_control()
        return

    components.render_question_board(
        game_state,
        _select_question,
        interactive=True,
        compact=True,
        compact_scale=button_size,
    )

    _render_question_controls_panel(game_state)
    if (
        game_state.selected_question_id is None
        and not game_state.unused_question_ids
    ):
        if st.button("Start next round", type="primary"):
            _run_command("CHANGE_ROUND", {}, "Next round started.")
            st.rerun()

    _render_score_controls(game_state, button_size)

    finish_column, reset_column = st.columns(2)
    with finish_column:
        if st.button(
            "End game",
            disabled=game_state.selected_question_id is not None,
            key="vabanque-finish-game",
        ):
            _run_command("FINISH_GAME", {}, "Game finished.")
            st.rerun()
    with reset_column:
        if st.button("Reset game and scores", key="vabanque-reset-game"):
            _run_command("RESET_GAME", {}, "Game reset.")
            for index in range(len(PLAYERS)):
                st.session_state.pop(f"vabanque-score-{index}", None)
                st.session_state.pop(f"vabanque-team-name-{index}", None)
            st.rerun()

    _render_screen_links()
    _render_display_controls(game_state)
    st.subheader(f"Round {game_state.current_round}")
    _render_controller_scale_control()


def _controller_scale_value() -> int:
    state_key = "vabanque-controller-scale"
    widget_key = "vabanque-controller-scale-slider"
    if state_key not in st.session_state:
        previous_size = st.session_state.get("vabanque-board-button-size", 60)
        if (
            isinstance(previous_size, bool)
            or not isinstance(previous_size, int)
            or not 20 <= previous_size <= 100
            or previous_size % 5 != 0
        ):
            previous_size = 60
        st.session_state[state_key] = previous_size
    if st.session_state.get(widget_key) != st.session_state[state_key]:
        st.session_state[widget_key] = st.session_state[state_key]
    return int(st.session_state[state_key])


def _render_controller_scale_control() -> None:
    state_key = "vabanque-controller-scale"
    widget_key = "vabanque-controller-scale-slider"
    _controller_scale_value()
    st.slider(
        "Overall controller scale (%)",
        min_value=20,
        max_value=100,
        step=5,
        format="%d%%",
        key=widget_key,
        on_change=_save_controller_scale,
        args=(state_key, widget_key),
        help="Scales the board text and score controls while preserving the board layout.",
    )


def _render_question_controls_panel(game_state: GameState) -> None:
    has_question = game_state.selected_question_id is not None
    available_questions = questions_for_round(game_state.current_round)
    placeholder_question = next(
        (
            question
            for question in available_questions
            if question.question_id not in game_state.used_question_ids
        ),
        available_questions[0],
    )
    panel_question = (
        question_for_id(game_state.selected_question_id)
        if has_question
        else placeholder_question
    )
    can_open_buzzers = (
        has_question
        and game_state.phase == "reading"
        and game_state.question_revealed
    )
    if (
        game_state.phase == "answering"
        and game_state.buzzed_player_index is None
    ):
        raise RuntimeError("The answering phase has no buzzer team.")
    can_mark_correct = has_question and game_state.phase == "answering"
    can_offer_chance = has_question and (
        game_state.phase == "answering"
        or (
            game_state.phase == "awaiting_host"
            and game_state.last_answer_result != "correct"
            and bool(game_state.eligible_player_indices)
            and game_state.buzzed_player_index is not None
        )
    )
    can_close_question = (
        has_question and game_state.phase == "awaiting_host"
    )
    close_label = (
        "Next question"
        if game_state.last_answer_result == "no_answer"
        else "Close question"
    )
    if game_state.phase == "buzz_open":
        information = "Buzzer Open"
    elif game_state.last_answer_result == "no_answer":
        information = "No player volunteered"
    elif (
        game_state.phase in {"answering", "awaiting_host"}
        and game_state.buzzed_player_index is not None
    ):
        information = (
            f"Player {game_state.buzzed_player_index + 1} "
            "Takes the question"
        )
    else:
        information = ""

    st.markdown(
        """
        <style>
        .st-key-vabanque-question-controls-panel textarea {
            background: #123bba !important;
            border-color: #07102e !important;
            color: #ffffff !important;
            -webkit-text-fill-color: #ffffff !important;
            font-weight: 900 !important;
            opacity: 1 !important;
        }
        .st-key-vabanque-question-controls-panel [data-testid="stWidgetLabel"] p {
            color: #ffffff !important;
            font-weight: 900 !important;
        }
        .st-key-vabanque-question-controls-panel button,
        .st-key-vabanque-question-controls-panel button p {
            font-weight: 900 !important;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )
    with st.container(key="vabanque-question-controls-panel"):
        question_row = st.columns(2, gap="small")
        with question_row[0]:
            _render_controller_text_area(
                "Question to be read",
                value=(
                    game_state.question_text
                    if has_question
                    else panel_question.question_text
                ),
                key="vabanque-question-to-read",
                height=120,
            )
        with question_row[1]:
            timer_label = (
                "Time to answer"
                if game_state.phase == "answering"
                else "Time to buzzer"
            )
            countdown_deadline = (
                game_state.sound_at
                if game_state.phase in {"buzz_open", "answering"}
                else None
            )
            components.render_phase_timer(
                timer_label,
                countdown_deadline,
            )

        answer_row = st.columns(2, gap="small")
        with answer_row[0]:
            _render_controller_text_area(
                "Answer",
                value=(
                    game_state.answer_text
                    if has_question
                    else panel_question.answer_text
                ),
                key="vabanque-answer",
                height=120,
            )
        with answer_row[1]:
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

        buzzer_row = st.columns(2, gap="small")
        with buzzer_row[0]:
            if st.button(
                "Open Buzzers for Players",
                type="primary",
                disabled=not can_open_buzzers,
                use_container_width=True,
                key="vabanque-open-buzzers",
            ):
                _run_command("OPEN_BUZZERS", {}, "Buzzers opened.")
                st.rerun()
        with buzzer_row[1]:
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

        finish_row = st.columns(2, gap="small")
        with finish_row[0]:
            _render_controller_text_area(
                "Information",
                value=information,
                key="vabanque-question-information",
                height=80,
            )
        with finish_row[1]:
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


def _save_controller_scale(state_key: str, widget_key: str) -> None:
    st.session_state[state_key] = st.session_state[widget_key]


def _render_game_setup() -> None:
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
        if st.form_submit_button("Start game", type="primary"):
            receipt = _run_command(
                "START_GAME",
                {
                    "team_names": [
                        name.strip() for name in name_inputs
                    ],
                },
                "Game started.",
            )
            if receipt is not None:
                st.rerun()


def _render_screen_links() -> None:
    question_url = escape(
        f"{api_client.DISPLAY_BASE_URL}/display/question",
        quote=True,
    )
    scoreboard_url = escape(
        f"{api_client.DISPLAY_BASE_URL}/display/scoreboard",
        quote=True,
    )
    st.markdown(
        f"""
        <style>
        .vabanque-display-links {{
            display: flex;
            flex-wrap: wrap;
            gap: 0.75rem;
            margin: 0.75rem 0 1rem;
        }}
        .vabanque-display-link {{
            display: inline-block;
            padding: 0.65rem 1rem;
            border: 1px solid #123bba;
            border-radius: 0.4rem;
            background: #123bba;
            color: #ffffff !important;
            font-weight: 700;
            text-decoration: none !important;
        }}
        </style>
        <div class="vabanque-display-links">
          <a class="vabanque-display-link" href="{question_url}"
             target="_blank" rel="noopener">Open Question Display</a>
          <a class="vabanque-display-link" href="{scoreboard_url}"
             target="_blank" rel="noopener">Open Scoreboard Display</a>
        </div>
        """,
        unsafe_allow_html=True,
    )


def _render_display_controls(game_state: GameState) -> None:
    columns = st.columns(2)
    modes = (
        (
            "question",
            game_state.question_display_full_screen,
            "Question Display",
        ),
        (
            "scoreboard",
            game_state.scoreboard_display_full_screen,
            "Scoreboard Display",
        ),
    )
    for column, (display, full_screen, label) in zip(columns, modes):
        with column:
            button_label = (
                f"Exit {label} Full Screen"
                if full_screen
                else f"Enter {label} Full Screen"
            )
            if st.button(
                button_label,
                key=f"vabanque-fullscreen-{display}",
                use_container_width=True,
            ):
                _run_command(
                    "SET_DISPLAY_MODE",
                    {
                        "display": display,
                        "full_screen": not full_screen,
                    },
                    f"{label} display mode updated.",
                )
                st.rerun()


def _render_score_controls(game_state: GameState, control_scale: int) -> None:
    scale = max(0.2, min(1.0, control_scale / 100))
    field_height = max(10, round(40 * scale))
    counter_width = max(14, round(34 * scale))
    action_height = max(10, round(40 * scale))
    font_size = max(0.4, 0.9 * scale)
    widget_label_size = max(0.4, 0.85 * scale)
    control_gap = max(0.05, 0.35 * scale)
    number_widgets = (
        ".st-key-vabanque-score-adjustment",
        *(
            f".st-key-vabanque-score-{index}"
            for index in range(len(game_state.teams))
        ),
    )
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
        adjustment = st.number_input(
            "Points to award or deduct",
            min_value=1,
            value=100,
            step=100,
            key="vabanque-score-adjustment",
        )
        columns = st.columns(len(game_state.teams), gap="small")
        for index, (column, team) in enumerate(zip(columns, game_state.teams)):
            with column:
                score_key = f"vabanque-score-{index}"
                if (
                    score_key not in st.session_state
                    or st.session_state[score_key] != team.score
                ):
                    st.session_state[score_key] = team.score
                st.number_input(
                    team.name,
                    key=score_key,
                    step=100,
                    on_change=_set_score,
                    args=(index, score_key),
                )
                award_column, deduct_column = st.columns(2, gap="small")
                with award_column:
                    if st.button(
                        "Award",
                        key=f"vabanque-award-{index}",
                        use_container_width=True,
                    ):
                        _run_command(
                            "ADJUST_SCORE",
                            {"team_index": index, "delta": int(adjustment)},
                            f"Awarded {int(adjustment)} points to {team.name}.",
                        )
                        st.rerun()
                with deduct_column:
                    if st.button(
                        "Deduct",
                        key=f"vabanque-deduct-{index}",
                        use_container_width=True,
                    ):
                        _run_command(
                            "ADJUST_SCORE",
                            {"team_index": index, "delta": -int(adjustment)},
                            f"Deducted {int(adjustment)} points from {team.name}.",
                        )
                        st.rerun()


def _set_score(team_index: int, widget_key: str) -> None:
    score = st.session_state.get(widget_key)
    if isinstance(score, int) and not isinstance(score, bool):
        _run_command(
            "UPDATE_SCORE",
            {"team_index": team_index, "score": score},
            "Team score updated.",
        )


def _select_question(question_id: str) -> None:
    _run_command(
        "SELECT_QUESTION",
        {"question_id": question_id},
        "Question selected.",
    )
    st.rerun()


def _submit_buzz(player_index: int) -> bool:
    return _run_command(
        "SUBMIT_BUZZ",
        {"player_index": player_index},
        f"Team {player_index + 1} buzzed in.",
    ) is not None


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
