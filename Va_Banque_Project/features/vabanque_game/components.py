from __future__ import annotations

from html import escape
import json
from typing import Callable

import streamlit as st
import streamlit.components.v1 as components

from features.vabanque_game.state import (
    CATEGORIES,
    GameState,
    HostDisplaySettings,
    PLAYERS,
    questions_for_game_state,
)


def render_question_board(
    game_state: GameState,
    on_select_question: Callable[[str], None],
    *,
    interactive: bool = True,
    compact: bool = False,
    compact_scale: int = 60,
    compact_width_scale: int = 100,
    compact_height_scale: int = 100,
    full_screen: bool = False,
    host_display_settings: HostDisplaySettings | None = None,
) -> None:
    questions = questions_for_game_state(game_state)
    category_button_selectors = tuple(
        f".st-key-vabanque-category-{category_number} button"
        for category_number in range(1, 7)
    )
    category_selectors = ",\n".join(category_button_selectors)
    category_font_selectors = ",\n".join(
        f"{selector},\n{selector} *"
        for selector in category_button_selectors
    )
    disabled_category_selectors = ",\n".join(
        f"{selector}:disabled" for selector in category_button_selectors
    )
    question_button_selectors = tuple(
        f".st-key-vabanque-question-{question.question_id} button"
        for question in questions
    )
    selectors = ",\n".join(question_button_selectors)
    question_font_selectors = ",\n".join(
        f"{selector},\n{selector} *"
        for selector in question_button_selectors
    )
    hover_selectors = ",\n".join(
        f"{selector}:hover" for selector in question_button_selectors
    )
    disabled_selectors = ",\n".join(
        f"{selector}:disabled" for selector in question_button_selectors
    )
    selected_selector = ""
    if game_state.selected_question_id is not None:
        selected_selector = (
            ".st-key-vabanque-question-"
            f"{game_state.selected_question_id} button"
        )
    if compact:
        display_settings = host_display_settings or HostDisplaySettings()
        width_scale = max(0.2, min(1.0, compact_width_scale / 100))
        compact_category_height = display_settings.category_cell_height_px
        compact_question_height = display_settings.question_cell_height_px
        board_styles = f"""
        <style>
        .st-key-vabanque-controller-board {{
            width: {width_scale * 100:.0f}% !important;
            max-width: 100% !important;
            margin-left: auto !important;
            margin-right: auto !important;
        }}
        .st-key-vabanque-controller-board [data-testid="stHorizontalBlock"] {{
            gap: 0 !important;
        }}
        .st-key-vabanque-controller-board,
        .st-key-vabanque-controller-board [data-testid="stVerticalBlock"] {{
            gap: 0 !important;
            row-gap: 0 !important;
            margin-block: 0 !important;
            padding-block: 0 !important;
        }}
        .st-key-vabanque-controller-board [data-testid="stHorizontalBlock"] {{
            margin-block: 0 !important;
            padding-block: 0 !important;
        }}
        .st-key-vabanque-controller-board [data-testid="stElementContainer"] {{
            margin: 0 !important;
            padding: 0 !important;
        }}
        .st-key-vabanque-controller-board [data-testid="column"] {{
            padding-top: 0 !important;
            padding-bottom: 0 !important;
        }}
        {category_selectors},
        {selectors} {{
            box-sizing: border-box;
            width: 100% !important;
            padding: 0;
            border: 1px solid #07102e;
            border-radius: 0;
            background: #123bba;
            font-weight: 900;
            line-height: 1;
        }}
        {category_selectors} {{
            min-height: {compact_category_height}px !important;
            height: {compact_category_height}px !important;
        }}
        {selectors} {{
            min-height: {compact_question_height}px !important;
            height: {compact_question_height}px !important;
        }}
        {category_selectors} {{
            color: #ffffff;
            font-weight: 900;
            text-align: center;
            text-transform: uppercase;
            align-items: flex-start !important;
            overflow: visible !important;
            white-space: normal !important;
        }}
        {category_font_selectors} {{
            font-size: {display_settings.category_font_size_px}px !important;
            line-height: 1.1 !important;
            overflow: visible !important;
            overflow-wrap: anywhere !important;
            white-space: normal !important;
        }}
        {disabled_category_selectors} {{
            background: #123bba !important;
            color: #ffffff !important;
            opacity: 1 !important;
            cursor: default !important;
        }}
        {selectors} {{
            background: #198754;
            color: #ffd21a;
        }}
        {question_font_selectors} {{
            font-size: {display_settings.question_value_font_size_px}px !important;
            line-height: 1 !important;
        }}
        {hover_selectors} {{
            background: #157347;
        }}
        {selected_selector} {{
            border: 3px solid #ffffff !important;
            background: #e8a400 !important;
            color: #07102e !important;
            box-shadow: 0 0 0 3px #ffd21a;
        }}
        {disabled_selectors} {{
            background: #000000 !important;
            color: #808080 !important;
            opacity: 1 !important;
        }}
        .vabanque-mini-question {{
            min-height: 120px;
            display: flex;
            align-items: center;
            justify-content: center;
            padding: 16px;
            border: 2px solid #e8c34a;
            background: #123bba;
            color: #ffffff;
            font-size: clamp(1.2rem, 2vw, 2rem);
            font-weight: 800;
            text-align: center;
        }}
        </style>
        """
    else:
        board_height = "15vh" if full_screen else "13.2vh"
        block_padding = "0.5vh 0.5vw" if full_screen else "2vh 2vw"
        board_styles = f"""
        <style>
        [data-testid="stSidebar"],
        [data-testid="stSidebarCollapsedControl"],
        [data-testid="stHeader"],
        [data-testid="stToolbar"],
        footer {{
            display: none !important;
        }}
        [data-testid="stAppViewContainer"] {{
            background: #06102c;
        }}
        [data-testid="stMainBlockContainer"] {{
            max-width: 100%;
            padding: {block_padding};
        }}
        {category_selectors},
        {selectors} {{
            min-height: {board_height};
            width: 100%;
            box-sizing: border-box;
            border: 3px solid #07102e;
            border-radius: 0;
            background: #123bba;
            font-weight: 900;
        }}
        {category_selectors} {{
            display: flex;
            align-items: center;
            justify-content: center;
            padding: 6px;
            color: #ffffff;
            font-size: clamp(0.8rem, 1.3vw, 1.35rem);
            text-align: center;
            text-transform: uppercase;
        }}
        {disabled_category_selectors} {{
            background: #123bba !important;
            color: #ffffff !important;
            opacity: 1 !important;
            cursor: default !important;
        }}
        {selectors} {{
            background: #198754;
            color: #ffd21a;
            font-size: clamp(2rem, 4vw, 4.5rem);
        }}
        {hover_selectors} {{
            border-color: #e8dfc7;
            background: #157347;
            color: #ffe66c;
        }}
        {disabled_selectors} {{
            background: #000000;
            color: #808080;
            opacity: 1;
        }}
        .vabanque-question-overlay {{
            position: fixed;
            inset: 0;
            z-index: 2147483000;
            width: 100vw;
            height: 100vh;
            display: flex;
            align-items: center;
            justify-content: center;
            box-sizing: border-box;
            padding: 7vw;
            border: 12px solid #07102e;
            background: #123bba;
            color: #ffffff;
            font-size: clamp(2rem, 6vw, 6rem);
            font-weight: 800;
            line-height: 1.15;
            text-align: center;
            transform-origin: center;
        }}
        .vabanque-question-overlay.is-animating {{
            animation: vabanque-question-expand 1400ms
                cubic-bezier(0.2, 0.75, 0.25, 1) both;
        }}
        @keyframes vabanque-question-expand {{
            from {{
                transform: scale(0.005);
                border-radius: 50%;
            }}
            to {{
                transform: scale(1);
                border-radius: 0;
            }}
        }}
        </style>
        """
    st.markdown(board_styles, unsafe_allow_html=True)
    with st.container(key="vabanque-controller-board"):
        _render_board_contents(
            game_state,
            on_select_question,
            interactive=interactive,
        )


def _render_board_contents(
    game_state: GameState,
    on_select_question: Callable[[str], None],
    *,
    interactive: bool,
) -> None:
    category_columns = st.columns(6, gap=None)
    categories = (
        tuple(category.category for category in game_state.quiz_categories)
        if game_state.quiz_categories
        else CATEGORIES
    )
    for category_number, (column, category) in enumerate(
        zip(category_columns, categories),
        start=1,
    ):
        with column:
            st.button(
                category,
                key=f"vabanque-category-{category_number}",
                disabled=True,
                use_container_width=True,
            )

    used_question_ids = set(game_state.used_question_ids)
    for question_number in range(1, 6):
        question_columns = st.columns(6, gap=None)
        row_questions = tuple(
            question
            for question in questions_for_game_state(game_state)
            if question.question_number == question_number
        )
        for column, question in zip(question_columns, row_questions):
            with column:
                used = question.question_id in used_question_ids
                if st.button(
                    "" if used else str(question.points),
                    key=f"vabanque-question-{question.question_id}",
                    disabled=(
                        used
                        or not game_state.started
                        or not interactive
                        or game_state.selected_question_id is not None
                    ),
                    use_container_width=True,
                ):
                    on_select_question(question.question_id)


def render_scoreboard(
    game_state: GameState,
    full_screen: bool = False,
) -> None:
    panel_height = "96vh" if full_screen else "78vh"
    score_size = "9vw" if full_screen else "6vw"
    name_size = "4vw" if full_screen else "3vw"
    padding = "1vh 1vw" if full_screen else "2vh 2vw"
    st.markdown(
        f"""
        <style>
        [data-testid="stSidebar"],
        [data-testid="stSidebarCollapsedControl"],
        [data-testid="stHeader"],
        [data-testid="stToolbar"],
        footer {{
            display: none !important;
        }}
        [data-testid="stAppViewContainer"] {{
            background: #080b14;
        }}
        [data-testid="stMainBlockContainer"] {{
            width: 100%;
            max-width: 100%;
            min-height: 100vh;
            padding: {padding};
        }}
        .vabanque-player-panel {{
            height: {panel_height};
            display: grid;
            grid-template-rows: 1fr 10px 1fr;
            box-sizing: border-box;
            overflow: hidden;
            border: 10px solid #e8dfc7;
            border-radius: 14px;
            background: #123bba;
            color: #ffffff;
            text-align: center;
            box-shadow: 0 0 0 5px #17191f;
        }}
        .vabanque-player-score,
        .vabanque-player-name {{
            display: flex;
            align-items: center;
            justify-content: center;
            padding: 12px;
            overflow-wrap: anywhere;
            font-weight: 800;
        }}
        .vabanque-player-score {{
            font-size: clamp(2.5rem, {score_size}, 7rem);
        }}
        .vabanque-player-divider {{
            background: #111111;
            box-shadow: 0 3px 8px #000000a0;
        }}
        .vabanque-player-name {{
            font-size: clamp(1.5rem, {name_size}, 3.5rem);
        }}
        </style>
        """,
        unsafe_allow_html=True,
    )
    columns = st.columns(len(PLAYERS), gap="small")
    for column, player_name, score in zip(
        columns,
        game_state.player_names,
        game_state.scores,
    ):
        with column:
            st.markdown(
                f"""
                <div class="vabanque-player-panel">
                  <div class="vabanque-player-score">{score:,}</div>
                  <div class="vabanque-player-divider"></div>
                  <div class="vabanque-player-name">
                    {escape(player_name)}
                  </div>
                </div>
                """,
                unsafe_allow_html=True,
            )


def render_controller_event_bridge(
    state_version: int,
    api_base_url: str,
) -> None:
    st.markdown(
        """
        <style>
        .st-key-vabanque-event-sync {
            position: fixed !important;
            left: -10000px !important;
            top: 0 !important;
            width: 1px !important;
            height: 1px !important;
            overflow: hidden !important;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )
    st.button("Receive game event", key="vabanque-event-sync")
    api_base = json.dumps(api_base_url)
    rendered_version = int(state_version)
    components.html(
        f"""
        <script>
        const pageWindow = window.parent;
        const pageDocument = pageWindow.document;
        const apiUrl = new URL({api_base});
        const socketProtocol = apiUrl.protocol === "https:" ? "wss:" : "ws:";
        const socketUrl =
          socketProtocol + "//" + apiUrl.host + "/ws/controller";
        const previousWheelHandler =
          pageWindow.__vabanqueCtrlWheelHandler;
        if (previousWheelHandler) {{
          pageWindow.removeEventListener(
            "wheel",
            previousWheelHandler,
            true
          );
          pageDocument.removeEventListener(
            "wheel",
            previousWheelHandler,
            true
          );
        }}
        pageWindow.__vabanqueCtrlWheelHandler = (event) => {{
          if (!event.ctrlKey) return;
          event.preventDefault();
          event.stopPropagation();
        }};
        pageWindow.addEventListener(
          "wheel",
          pageWindow.__vabanqueCtrlWheelHandler,
          {{ capture: true, passive: false }}
        );
        const previousBuzzHandler = pageWindow.__vabanqueBuzzHandler;
        if (previousBuzzHandler) {{
          pageWindow.removeEventListener(
            "keydown",
            previousBuzzHandler,
            true
          );
          pageDocument.removeEventListener(
            "keydown",
            previousBuzzHandler,
            true
          );
        }}
        pageWindow.__vabanqueRenderedVersion = Math.max(
          pageWindow.__vabanqueRenderedVersion || 0,
          {rendered_version}
        );

        const bridgeVersion = 2;
        const existingSocket = pageWindow.__vabanqueControllerSocket;
        const configureSocket = (socket) => {{
          socket.onopen = () => {{
            pageWindow.__vabanqueControllerReconnectDelay = 250;
          }};
          socket.onmessage = (message) => {{
            let event;
            try {{
              event = JSON.parse(message.data);
            }} catch (error) {{
              console.error("Invalid controller event:", error);
              socket.close(1002, "Invalid event JSON");
              return;
            }}
            if (event && event.type === "BUZZ_REJECTED") {{
              console.info("Buzz rejected:", event.reason);
              return;
            }}
            if (
              !event ||
              typeof event.event_id !== "string" ||
              !Number.isInteger(event.state_version) ||
              !event.payload ||
              !event.payload.state
            ) {{
              console.error("Ignoring invalid controller event:", event);
              return;
            }}
            const observedVersion =
              pageWindow.__vabanqueObservedVersion || 0;
            if (event.state_version <= observedVersion) return;
            pageWindow.__vabanqueObservedVersion = event.state_version;
            pageWindow.setTimeout(() => {{
              if (
                event.state_version <=
                (pageWindow.__vabanqueRenderedVersion || 0)
              ) return;
              const button = pageWindow.document.querySelector(
                ".st-key-vabanque-event-sync button"
              );
              if (button && !button.disabled) button.click();
            }}, 100);
          }};
          socket.onclose = () => {{
            if (pageWindow.__vabanqueControllerSocket !== socket) return;
            const delay =
              pageWindow.__vabanqueControllerReconnectDelay || 250;
            pageWindow.__vabanqueControllerReconnectDelay =
              Math.min(delay * 2, 5000);
            pageWindow.setTimeout(connect, delay);
          }};
          socket.onerror = () => socket.close();
          socket.__vabanqueBridgeVersion = bridgeVersion;
        }};
        const connect = () => {{
          const socket = new pageWindow.WebSocket(socketUrl);
          pageWindow.__vabanqueControllerSocket = socket;
          configureSocket(socket);
        }};

        if (
          !existingSocket ||
          existingSocket.readyState >= pageWindow.WebSocket.CLOSING ||
          pageWindow.__vabanqueControllerSocketUrl !== socketUrl ||
          existingSocket.__vabanqueBridgeVersion !== bridgeVersion
        ) {{
          if (existingSocket) existingSocket.close();
          pageWindow.__vabanqueControllerSocketUrl = socketUrl;
          pageWindow.__vabanqueControllerReconnectDelay = 250;
          connect();
        }} else {{
          configureSocket(existingSocket);
        }}

        const buzzerKeyCodes = new Set([
          "ControlLeft",
          "Space",
          "NumpadEnter",
        ]);
        if (pageWindow.__vabanqueBuzzerKeyHandler) {{
          pageWindow.removeEventListener(
            "keydown",
            pageWindow.__vabanqueBuzzerKeyHandler,
            true
          );
          pageDocument.removeEventListener(
            "keydown",
            pageWindow.__vabanqueBuzzerKeyHandler,
            true
          );
        }}
        pageWindow.__vabanqueBuzzerKeyHandler = (event) => {{
          const isBuzzerKey = buzzerKeyCodes.has(event.code);
          const isEnterKey =
            event.code === "Enter" || event.key === "Enter";
          if (!isBuzzerKey && !isEnterKey) return;
          event.preventDefault();
          event.stopPropagation();
          if (!isBuzzerKey || event.repeat) return;

          const socket = pageWindow.__vabanqueControllerSocket;
          if (
            socket &&
            socket.readyState === pageWindow.WebSocket.OPEN
          ) {{
            socket.send(JSON.stringify({{
              type: "buzz",
              key: event.code,
            }}));
          }}
        }};
        pageWindow.addEventListener(
          "keydown",
          pageWindow.__vabanqueBuzzerKeyHandler,
          true
        );
        </script>
        """,
        height=0,
    )


def render_phase_timer(
    label: str,
    deadline: float | None,
    *,
    font_size_px: int = 16,
    box_height_px: int = 60,
) -> None:
    label_height_px = round(font_size_px * 1.2)
    components.html(
        f"""
        <style>
          html, body {{ margin:0; padding:0; }}
        </style>
        <div style="
          box-sizing:border-box;
          width:100%;
          display:flex;
          flex-direction:column;
          gap:3px;
          font-family:sans-serif;
          font-weight:900;
        ">
          <strong style="
            color:#ffffff;
            font-size:{font_size_px}px;
            font-weight:900;
            line-height:1.2;
          ">{escape(label)}</strong>
          <div style="
            box-sizing:border-box;
            height:{box_height_px}px;
            min-height:{box_height_px}px;
            padding:4px 10px;
            border:1px solid #07102e;
            border-radius:0.25rem;
            background:#123bba;
            color:#ffffff;
            display:flex;
            align-items:center;
            justify-content:flex-start;
            line-height:1;
          ">
            <strong id="vabanque-countdown" style="
              color:#ffffff;
              font-size:{font_size_px}px;
              font-weight:900;
              line-height:1;
            "></strong>
          </div>
        </div>
        <script>
        const deadlineSeconds = {json.dumps(deadline)};
        const deadline =
          deadlineSeconds === null ? null : deadlineSeconds * 1000;
        const output = document.getElementById("vabanque-countdown");
        let timer = null;
        const update = () => {{
          if (deadline === null) {{
            output.textContent = "";
            return;
          }}
          const remaining = Math.max(0, deadline - Date.now()) / 1000;
          output.textContent = remaining.toFixed(1) + " seconds";
          if (remaining === 0 && timer !== null) {{
            window.clearInterval(timer);
          }}
        }};
        update();
        if (deadline !== null) timer = window.setInterval(update, 100);
        </script>
        """,
        height=box_height_px + label_height_px + 3,
    )


def render_sound_player(
    game_state: GameState,
    sound_data_uri: str,
    premia_sound_data_uri: str = "",
) -> None:
    event_id = game_state.sound_event_id
    sound_at = game_state.sound_at
    premia_question_ids = game_state.premia_question_ids
    premia_button_selector = (
        ", ".join(
            f".st-key-vabanque-question-{question_id} button"
            for question_id in premia_question_ids
        )
        if (
            game_state.status == "active"
            and premia_question_ids
            and game_state.selected_question_id is None
        )
        else ""
    )
    components.html(
        f"""
        <script>
        const pageWindow = window.parent;
        const pageDocument = pageWindow.document;
        const eventId = {json.dumps(event_id)};
        const soundData = {json.dumps(sound_data_uri)};
        const soundAt = {json.dumps(sound_at)};
        const isPremiaSound = {json.dumps(game_state.sound_kind == "premia")};
        const gameId = {json.dumps(game_state.game_id)};
        const selectedQuestionId = {json.dumps(game_state.selected_question_id)};
        const premiaPlaybackKey = JSON.stringify([gameId, selectedQuestionId]);
        const premiaQuestionIds = {json.dumps(premia_question_ids)};
        const premiaButtonSelector = {json.dumps(premia_button_selector)};
        const premiaSoundData = {json.dumps(premia_sound_data_uri)};
        let premiaAudio = pageWindow.__vabanquePremiaAudio;
        if (
          premiaSoundData &&
          (!premiaAudio || pageWindow.__vabanquePremiaAudioData !== premiaSoundData)
        ) {{
          premiaAudio = new pageWindow.Audio(premiaSoundData);
          premiaAudio.preload = "auto";
          premiaAudio.load();
          pageWindow.__vabanquePremiaAudio = premiaAudio;
          pageWindow.__vabanquePremiaAudioData = premiaSoundData;
        }}

        const previousPremiaClickHandler =
          pageWindow.__vabanquePremiaClickHandler;
        if (previousPremiaClickHandler) {{
          pageDocument.removeEventListener(
            "click",
            previousPremiaClickHandler,
            true
          );
        }}
        pageWindow.__vabanquePremiaClickHandler = null;

        const reportPlaybackFailure = (playback) => {{
          if (playback && playback.catch) {{
            playback.catch((error) => {{
              pageDocument.documentElement.dataset.vabanqueAudioError =
                String(error);
              console.error("Could not start the Vabanque sound:", error);
            }});
          }}
        }};

        if (premiaButtonSelector && premiaAudio) {{
          const premiaClickHandler = (event) => {{
            const eventTarget = event.target;
            const target = eventTarget instanceof pageWindow.Element
              ? eventTarget
              : eventTarget && eventTarget.parentElement;
            const button = target
              ? target.closest(premiaButtonSelector)
              : null;
            if (!button || button.disabled) return;
            const clickedQuestionId = premiaQuestionIds.find((questionId) =>
              button.closest(".st-key-vabanque-question-" + questionId)
            );
            if (!clickedQuestionId) return;
            const clickedPremiaPlaybackKey =
              JSON.stringify([gameId, clickedQuestionId]);
            const existingPendingSound =
              pageWindow.__vabanquePremiaPendingSound;
            const currentSound = pageWindow.__vabanqueGameSound;
            if (
              existingPendingSound &&
              existingPendingSound.premiaPlaybackKey ===
                clickedPremiaPlaybackKey
            ) return;
            if (
              currentSound &&
              currentSound.premiaPlaybackKey === clickedPremiaPlaybackKey &&
              currentSound.played
            ) return;
            if (currentSound) {{
              pageWindow.clearTimeout(currentSound.timeout);
              currentSound.audio.pause();
            }}
            premiaAudio.currentTime = 0;
            premiaAudio.loop = false;
            premiaAudio.muted = false;
            const pendingSound = {{
              eventId: null,
              audio: premiaAudio,
              timeout: null,
              played: true,
              premiaPlaybackKey: clickedPremiaPlaybackKey
            }};
            pageWindow.__vabanquePremiaPendingSound = pendingSound;
            pageWindow.__vabanqueGameSound = pendingSound;
            reportPlaybackFailure(premiaAudio.play());
          }};
          pageDocument.addEventListener("click", premiaClickHandler, true);
          pageWindow.__vabanquePremiaClickHandler = premiaClickHandler;
        }}

        const existing = pageWindow.__vabanqueGameSound;
        const stopExistingSound = () => {{
          if (!existing) return;
          pageWindow.clearTimeout(existing.timeout);
          existing.audio.pause();
        }};

        if (
          eventId &&
          isPremiaSound &&
          existing &&
          existing.premiaPlaybackKey === premiaPlaybackKey
        ) {{
          existing.eventId = eventId;
          pageWindow.__vabanqueGameSound = existing;
          pageWindow.__vabanquePremiaPendingSound = null;
        }} else if (!eventId || (!isPremiaSound && soundAt === null)) {{
          const premiaPlaybackAlreadyStarted =
            existing &&
            existing.premiaPlaybackKey === premiaPlaybackKey &&
            existing.played;
          if (!premiaPlaybackAlreadyStarted) {{
            stopExistingSound();
            pageWindow.__vabanqueGameSound = null;
            pageWindow.__vabanquePremiaPendingSound = null;
          }}
        }} else if (!existing || existing.eventId !== eventId) {{
          stopExistingSound();
          const audio = new pageWindow.Audio(soundData);
          audio.preload = "auto";
          audio.loop = !isPremiaSound;
          audio.muted = !isPremiaSound;
          const soundState = {{
            eventId: eventId,
            audio: audio,
            timeout: null,
            played: isPremiaSound,
            premiaPlaybackKey: isPremiaSound ? premiaPlaybackKey : null
          }};
          pageWindow.__vabanqueGameSound = soundState;
          const playback = audio.play();
          if (!isPremiaSound) {{
            soundState.timeout = pageWindow.setTimeout(() => {{
              if (pageWindow.__vabanqueGameSound !== soundState) return;
              audio.loop = false;
              audio.currentTime = 0;
              audio.muted = false;
              soundState.played = true;
            }}, Math.max(0, soundAt * 1000 - Date.now()));
          }}
          reportPlaybackFailure(playback);
        }}
        </script>
        """,
        height=0,
    )


