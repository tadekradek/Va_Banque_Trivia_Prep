from __future__ import annotations

from base64 import b64encode
from html import escape
from pathlib import Path
import time

import streamlit as st

from features.vabanque_game import api_client, components
from features.vabanque_game.api_client import (
    CommandRejected,
    GameAPIError,
)
from features.vabanque_game.state import GameState, PLAYERS, question_for_id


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

    confirmation = st.session_state.pop(
        "vabanque_command_confirmation",
        None,
    )
    if confirmation:
        st.success(confirmation)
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
    if game_state.status == "not_started":
        _render_game_setup()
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
        return

    board_size_key = "vabanque-board-button-size"
    if board_size_key not in st.session_state:
        st.session_state[board_size_key] = 60
    board_width_key = "vabanque-board-width"
    if board_width_key not in st.session_state:
        st.session_state[board_width_key] = 100
    board_height_key = "vabanque-board-height"
    if board_height_key not in st.session_state:
        st.session_state[board_height_key] = 100
    button_size = st.session_state[board_size_key]
    components.render_question_board(
        game_state,
        _select_question,
        interactive=True,
        compact=True,
        compact_scale=button_size,
        compact_width_scale=st.session_state[board_width_key],
        compact_height_scale=st.session_state[board_height_key],
    )

    if game_state.selected_question_id is not None:
        _render_question_controls(game_state)
    elif not game_state.unused_question_ids:
        st.info("All questions in this round have been used.")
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
    board_setting_columns = st.columns(3, gap="small")
    with board_setting_columns[0]:
        st.slider(
            "Button height (%)",
            min_value=20,
            max_value=100,
            step=5,
            format="%d%%",
            key=board_height_key,
        )
    with board_setting_columns[1]:
        st.slider(
            "Board width (%)",
            min_value=20,
            max_value=100,
            step=5,
            format="%d%%",
            key=board_width_key,
        )
    with board_setting_columns[2]:
        st.slider(
            "Overall controller scale (%)",
            min_value=20,
            max_value=100,
            step=5,
            format="%d%%",
            key=board_size_key,
            help="Scales the board text and score controls while preserving the board layout.",
        )


def _render_game_setup() -> None:
    st.info("Enter the three team names to start a new game.")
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


def _render_question_controls(game_state: GameState) -> None:
    question = question_for_id(game_state.selected_question_id or "")
    st.markdown(
        f"**Selected:** {question.category} — {question.label} "
        f"({question.points} points)"
    )
    st.info(game_state.question_text)

    if game_state.phase in {"buzz_open", "answering", "awaiting_host"}:
        st.success(f"Correct answer: {game_state.answer_text}")

    if game_state.phase == "reading":
        if game_state.question_revealed:
            action_columns = st.columns(2)
            with action_columns[0]:
                if st.button(
                    "Open buzzers for players",
                    type="primary",
                    key="vabanque-open-buzzers",
                ):
                    _run_command("OPEN_BUZZERS", {}, "Buzzers opened.")
                    st.rerun()
            with action_columns[1]:
                if st.button(
                    "Reveal answer",
                    key="vabanque-reveal-answer",
                ):
                    _run_command("REVEAL_ANSWER", {}, "Answer revealed.")
                    st.rerun()
        return

    if game_state.phase == "buzz_open":
        st.info("Buzzers are open. First key press wins.")
        _render_phase_timer("Buzz window closes in", game_state)
        st.caption(
            "Team 1: Left Ctrl · Team 2: Space · Team 3: Numpad Enter"
        )
        return

    if game_state.phase == "answering":
        index = game_state.buzzed_player_index
        if index is None:
            raise RuntimeError("The answering phase has no buzzer team.")
        st.success(f"{game_state.teams[index].name} buzzed in.")
        _render_phase_timer("Answer time closes in", game_state)
        result_columns = st.columns(2)
        with result_columns[0]:
            if st.button(
                "Correct answer / reveal answer",
                type="primary",
                key="vabanque-answer-correct",
                use_container_width=True,
            ):
                _run_command(
                    "MARK_ANSWER_CORRECT",
                    {},
                    "Correct answer confirmed.",
                )
                st.rerun()
        with result_columns[1]:
            if st.button(
                "Chance for remaining teams",
                key="vabanque-chance-remaining",
                use_container_width=True,
            ):
                _run_command(
                    "CHANCE_REMAINING",
                    {},
                    "Another buzz window opened.",
                )
                st.rerun()
        return

    if game_state.phase == "awaiting_host":
        if game_state.last_answer_result == "no_answer":
            st.warning("No player clicked for question.")
            if st.button(
                "Next question",
                type="primary",
                key="vabanque-next-after-no-buzz",
                use_container_width=True,
            ):
                _run_command("CLOSE_QUESTION", {}, "Question closed.")
                st.rerun()
            return
        if game_state.feedback:
            st.warning(game_state.feedback)
        action_columns = st.columns(3)
        with action_columns[0]:
            if not game_state.answer_revealed and st.button(
                "Reveal answer",
                key="vabanque-reveal-answer",
                use_container_width=True,
            ):
                _run_command("REVEAL_ANSWER", {}, "Answer revealed.")
                st.rerun()
        with action_columns[1]:
            if (
                game_state.last_answer_result != "correct"
                and game_state.eligible_player_indices
                and game_state.buzzed_player_index is not None
                and st.button(
                    "Chance for remaining teams",
                    key="vabanque-chance-remaining",
                    use_container_width=True,
                )
            ):
                _run_command(
                    "CHANCE_REMAINING",
                    {},
                    "Another buzz window opened.",
                )
                st.rerun()
        with action_columns[2]:
            if st.button(
                "Close question",
                key="vabanque-close-question",
                use_container_width=True,
            ):
                _run_command(
                    "CLOSE_QUESTION",
                    {},
                    "Question closed.",
                )
                st.rerun()


def _render_phase_timer(label: str, game_state: GameState) -> None:
    if game_state.timer_deadline is None:
        return
    components.render_phase_timer(label, game_state.timer_deadline)
    if game_state.sound_at is not None:
        sound_delay = max(0.0, game_state.sound_at - time.time())
        if sound_delay > 0:
            st.caption(f"Warning sound in {sound_delay:.1f} seconds.")
        else:
            st.caption("Warning sound playing.")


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
