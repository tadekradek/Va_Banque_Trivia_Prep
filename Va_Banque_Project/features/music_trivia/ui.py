import os
import random
from pathlib import Path
from typing import Any

import requests
import streamlit as st
from dotenv import load_dotenv
import streamlit.components.v1 as components
from spotipy.exceptions import SpotifyException, SpotifyOauthError

from features.music_trivia.data import (
    Song,
    load_songs,
    matches_artist_guess,
    normalize_answer,
)
from features.music_trivia.spotify import (
    SpotifyTrack,
    SpotifyTrackNotFound,
    begin_login,
    create_spotify_client,
    refresh_token_if_needed,
    search_song,
    take_login_result,
)
from features.study_assistant.context import MAX_MESSAGE_CHARS, build_context
from services.ai import (
    AI_API_ERRORS,
    api_key_env_name,
    create_response,
    response_statistics,
)
from shared.chatbot_instructions import load_chatbot_instructions
from shared.config import DEFAULT_MAX_OUTPUT_TOKENS, PROJECT_DIR
from shared.openai_ui import read_ai_settings, render_openai_settings, render_token_usage


_INSTRUCTIONS_FILE = "music_trivia_quiz_tab_chat_1.txt"
_NOT_FOUND_NOTICE = (
    "Item from database was not found in Spotify - Checking next song"
)
_MAX_CONSECUTIVE_MISSING_TRACKS = 5
_SPOTIFY_PLAYER = components.declare_component(
    "music_trivia_spotify_player",
    path=str(Path(__file__).parent / "spotify_player"),
)


def _render_login() -> None:
    auth_error = st.session_state.pop("music_trivia_auth_error", None)
    if auth_error:
        st.error(auth_error)
    st.info("Connect your Spotify account to begin.")

    state_key = "music_trivia_pending_auth_state"
    if not st.session_state.get(state_key):
        try:
            state, authorize_url, callback_origin = begin_login()
        except (
            OSError,
            ValueError,
            SpotifyOauthError,
            SpotifyException,
            requests.RequestException,
        ) as error:
            st.error(f"Could not prepare Spotify login: {error}")
            return
        st.session_state[state_key] = state
        st.session_state["music_trivia_authorize_url"] = authorize_url
        st.session_state["music_trivia_callback_origin"] = callback_origin

    open_login_popup = st.button(
        "Connect to Spotify",
        key="music_trivia_spotify_connect",
        type="primary",
        use_container_width=True,
    )
    if open_login_popup:
        launch_id = st.session_state.get("music_trivia_login_launch_id", 0) + 1
        st.session_state["music_trivia_login_launch_id"] = launch_id
    else:
        launch_id = st.session_state.get("music_trivia_login_launch_id", 0)

    pending_state = st.session_state[state_key]
    component_value = _SPOTIFY_PLAYER(
        access_token="",
        authorize_url=st.session_state["music_trivia_authorize_url"],
        login_state=pending_state,
        callback_origin=st.session_state["music_trivia_callback_origin"],
        track_uri="",
        open_login_popup=open_login_popup,
        login_launch_id=launch_id,
        key="music_trivia_spotify_player",
    )
    if not isinstance(component_value, dict):
        return
    if (
        component_value.get("popup_blocked")
        and component_value.get("launch_id") == launch_id
        and st.session_state.get("music_trivia_blocked_popup_notice_id")
        != launch_id
    ):
        st.session_state["music_trivia_blocked_popup_notice_id"] = launch_id
        st.error("Allow popups for this app to connect to Spotify.")
        return
    returned_state = component_value.get("state")
    if returned_state != pending_state:
        return

    result = take_login_result(pending_state)
    st.session_state.pop(state_key, None)
    st.session_state.pop("music_trivia_authorize_url", None)
    st.session_state.pop("music_trivia_callback_origin", None)
    if result is None:
        st.session_state["music_trivia_auth_error"] = (
            "Spotify returned to the app without a matching login result. "
            "Please try again."
        )
    else:
        token_info, error = result
        if error:
            st.session_state["music_trivia_auth_error"] = error
        elif token_info is not None:
            st.session_state["music_trivia_token_info"] = token_info
            st.session_state["music_trivia_connected_notice"] = True
            st.session_state.pop("music_trivia_track", None)
            st.session_state.pop("music_trivia_track_position", None)
            st.session_state.pop("music_trivia_track_error", None)
    st.rerun()


def _get_access_token() -> str | None:
    token_info = st.session_state.get("music_trivia_token_info")
    if token_info is None:
        return None
    if not isinstance(token_info, dict):
        st.session_state.pop("music_trivia_token_info", None)
        st.error("Stored Spotify login data is invalid. Please log in again.")
        return None
    try:
        refreshed = refresh_token_if_needed(token_info)
    except (
        OSError,
        ValueError,
        SpotifyOauthError,
        SpotifyException,
        requests.RequestException,
    ) as error:
        st.session_state.pop("music_trivia_token_info", None)
        st.session_state["music_trivia_auth_error"] = (
            f"Spotify login could not be refreshed: {error}"
        )
        return None
    access_token = refreshed.get("access_token")
    if not isinstance(access_token, str) or not access_token:
        st.session_state.pop("music_trivia_token_info", None)
        st.session_state["music_trivia_auth_error"] = (
            "Spotify did not provide an access token. Please log in again."
        )
        return None
    st.session_state["music_trivia_token_info"] = refreshed
    return access_token


def _start_quiz(songs: tuple[Song, ...]) -> None:
    deck = random.sample(list(songs), len(songs))
    st.session_state["music_trivia_song_deck"] = deck
    st.session_state["music_trivia_song_index"] = 0
    st.session_state["music_trivia_round_id"] = 1
    st.session_state["music_trivia_consecutive_missing_tracks"] = 0
    st.session_state["music_trivia_skip_limit_reached"] = False
    _select_song(deck[0])


def _select_song(song: Song) -> None:
    st.session_state["music_trivia_current_song"] = song
    st.session_state["music_trivia_revealed"] = False
    round_id = st.session_state.get("music_trivia_round_id", 1)
    for suffix in (
        "title_solved",
        "artist_solved",
        "title_feedback",
        "artist_feedback",
    ):
        st.session_state.pop(f"music_trivia_{round_id}_{suffix}", None)
    st.session_state.pop("music_trivia_track", None)
    st.session_state.pop("music_trivia_track_position", None)
    st.session_state.pop("music_trivia_track_not_found", None)
    st.session_state.pop("music_trivia_track_error", None)


def _next_song(songs: tuple[Song, ...]) -> None:
    deck = st.session_state.get("music_trivia_song_deck", [])
    next_index = st.session_state.get("music_trivia_song_index", -1) + 1
    if next_index >= len(deck):
        deck = random.sample(list(songs), len(songs))
        next_index = 0
        st.session_state["music_trivia_song_deck"] = deck
    st.session_state["music_trivia_song_index"] = next_index
    st.session_state["music_trivia_round_id"] = (
        st.session_state.get("music_trivia_round_id", 0) + 1
    )
    _select_song(deck[next_index])


def _load_current_track(song: Song, access_token: str) -> SpotifyTrack | None:
    if st.session_state.get("music_trivia_track_position") == song.position:
        track = st.session_state.get("music_trivia_track")
        return track if isinstance(track, SpotifyTrack) else None
    try:
        client = create_spotify_client(access_token)
        track = search_song(client, song)
    except SpotifyTrackNotFound:
        st.session_state["music_trivia_track_position"] = song.position
        st.session_state["music_trivia_track_not_found"] = True
        return None
    except (
        OSError,
        ValueError,
        SpotifyException,
        SpotifyOauthError,
        requests.RequestException,
    ) as error:
        st.session_state["music_trivia_track_position"] = song.position
        st.session_state["music_trivia_track_error"] = str(error)
        return None
    st.session_state["music_trivia_track"] = track
    st.session_state["music_trivia_track_position"] = song.position
    st.session_state["music_trivia_consecutive_missing_tracks"] = 0
    st.session_state["music_trivia_skip_limit_reached"] = False
    st.session_state.pop("music_trivia_track_error", None)
    return track


def _check_title_answer(song: Song, round_id: int) -> None:
    item_key = f"music_trivia_{round_id}"
    is_correct = (
        normalize_answer(
            st.session_state.get(f"{item_key}_title_input", "")
        )
        == normalize_answer(song.title)
    )
    if is_correct:
        st.session_state[f"{item_key}_title_input"] = song.title
        st.session_state[f"{item_key}_title_solved"] = True
        st.toast("Correct", icon="✅", duration=3)
    else:
        st.toast("Incorrect", icon="❌", duration=3)


def _check_artist_answer(song: Song, round_id: int) -> None:
    item_key = f"music_trivia_{round_id}"
    is_correct = matches_artist_guess(
        st.session_state.get(f"{item_key}_artist_input", ""),
        (song.artist,),
    )
    if is_correct:
        st.session_state[f"{item_key}_artist_input"] = song.artist
        st.session_state[f"{item_key}_artist_solved"] = True
        st.toast("Correct", icon="✅", duration=3)
    else:
        st.toast("Incorrect", icon="❌", duration=3)


def _reveal_answers() -> None:
    st.session_state["music_trivia_revealed"] = True


def _render_guessing(song: Song, track: SpotifyTrack | None, round_id: int) -> bool:
    item_key = f"music_trivia_{round_id}"
    is_revealed = st.session_state.get("music_trivia_revealed", False)
    title_solved = st.session_state.get(f"{item_key}_title_solved", False)
    artist_solved = st.session_state.get(f"{item_key}_artist_solved", False)
    title_locked = is_revealed or title_solved
    artist_locked = is_revealed or artist_solved
    correct_title = track.title if is_revealed and track else song.title
    correct_artist = (
        ", ".join(track.artists)
        if is_revealed and track
        else song.artist
    )
    title_input_key = f"{item_key}_title_input"
    artist_input_key = f"{item_key}_artist_input"
    if title_locked:
        st.session_state[title_input_key] = correct_title
    else:
        st.session_state.setdefault(title_input_key, "")
    if artist_locked:
        st.session_state[artist_input_key] = correct_artist
    else:
        st.session_state.setdefault(artist_input_key, "")

    if title_locked or artist_locked:
        st.markdown(
            """
            <style>
            [class*="st-key-music_trivia_"][class*="_correct_answer"] input {
                background-color: #1DB954 !important;
                color: #000000 !important;
                font-weight: 700 !important;
                opacity: 1 !important;
                -webkit-text-fill-color: #000000 !important;
            }
            </style>
            """,
            unsafe_allow_html=True,
        )

    st.subheader("Guess the song")
    st.markdown("**Song title**")
    with st.container(
        key=(
            f"{item_key}_title_correct_answer"
            if title_locked
            else f"{item_key}_title_answer"
        )
    ):
        st.text_input(
            "Song title",
            key=title_input_key,
            placeholder="Song title",
            disabled=title_locked,
            label_visibility="collapsed",
        )
    if not title_locked:
        st.button(
            "Check title",
            key=f"{item_key}_check_title",
            on_click=_check_title_answer,
            args=(song, round_id),
            use_container_width=True,
        )

    st.markdown("**Artist**")
    with st.container(
        key=(
            f"{item_key}_artist_correct_answer"
            if artist_locked
            else f"{item_key}_artist_answer"
        )
    ):
        st.text_input(
            "Artist",
            key=artist_input_key,
            placeholder="Artist name",
            disabled=artist_locked,
            label_visibility="collapsed",
        )
    if not artist_locked:
        st.button(
            "Check artist",
            key=f"{item_key}_check_artist",
            on_click=_check_artist_answer,
            args=(song, round_id),
            use_container_width=True,
        )

    answers_complete = is_revealed or (title_solved and artist_solved)
    if not is_revealed and not answers_complete:
        if st.button(
            "Reveal",
            key=f"{item_key}_reveal",
            use_container_width=True,
            on_click=_reveal_answers,
        ):
            is_revealed = True
            answers_complete = True
    return answers_complete


def _render_revealed_details(track: SpotifyTrack | None) -> None:
    with st.container(key="music_trivia_revealed_details"):
        st.markdown(
            """
            <style>
            .st-key-music_trivia_revealed_details [data-testid="stMarkdownContainer"],
            .st-key-music_trivia_revealed_details [data-testid="stCaptionContainer"] {
                text-align: right;
            }
            .st-key-music_trivia_revealed_details img {
                display: block;
                margin-left: auto;
            }
            .st-key-music_trivia_revealed_details [data-testid="stLinkButton"] {
                display: flex;
                justify-content: flex-end;
            }
            .st-key-music_trivia_revealed_details [data-testid="stLinkButton"] a {
                border-color: #1DB954 !important;
                background-color: #1DB954 !important;
                color: #000000 !important;
            }
            .st-key-music_trivia_revealed_details [data-testid="stLinkButton"] a:hover {
                border-color: #1ED760 !important;
                background-color: #1ED760 !important;
                color: #000000 !important;
            }
            </style>
            """,
            unsafe_allow_html=True,
        )
        if track is None:
            st.caption("Spotify album, release year, and artwork are unavailable.")
            return

        st.write(f"**Album:** {track.album}")
        release_year = track.release_date[:4]
        if not release_year.isdigit():
            release_year = "Unknown"
        st.write(f"**Year of release:** {release_year}")
        if track.image_url:
            st.image(track.image_url, width=260)
        if track.spotify_url:
            st.link_button("Open in Spotify", track.spotify_url)


def _render_song_chat(
    song: Song,
    track: SpotifyTrack | None,
    revealed: bool,
) -> None:
    try:
        default_instructions = load_chatbot_instructions(_INSTRUCTIONS_FILE)
    except (OSError, ValueError) as error:
        st.error(f"Could not load chatbot instructions: {error}")
        return

    spotify_reference = ""
    if track:
        spotify_reference = (
            f"\nSpotify match: {track.title} by {', '.join(track.artists)}; "
            f"album {track.album}; release date {track.release_date}."
        )
    default_context = (
        "Music trivia reference (private ground truth):\n"
        f"- CSV song title: {song.title}\n"
        f"- CSV artist credit: {song.artist}\n"
        f"- CSV release year: {song.year}"
        f"{spotify_reference}"
    )
    chat_key = f"music_trivia_chat_{song.position}"
    messages: list[dict[str, Any]] = st.session_state.setdefault(chat_key, [])

    def render_chat(max_tokens: int) -> str | None:
        st.subheader("Ask about this song")
        st.caption(
            "Before revealing the answer, the assistant can only provide "
            "non-identifying hints."
            if not revealed
            else "The assistant can now discuss the song and its artists."
        )
        for message in messages:
            with st.chat_message(message["role"]):
                st.write(message["content"])
                usage = message.get("usage")
                if isinstance(usage, dict):
                    render_token_usage(
                        input_tokens=usage.get("input_tokens"),
                        output_tokens=usage.get("output_tokens"),
                        output_token_limit=usage.get(
                            "output_token_limit",
                            max_tokens,
                        ),
                        reasoning_tokens=usage.get("reasoning_tokens"),
                        model=(
                            usage.get("model")
                            if isinstance(usage.get("model"), str)
                            else None
                        ),
                        cached_input_tokens=usage.get(
                            "cached_input_tokens"
                        ),
                        cache_write_tokens=usage.get("cache_write_tokens"),
                    )

        question = st.chat_input(
            "Ask for a hint" if not revealed else "Ask about the song",
            key=f"{chat_key}_input",
            max_chars=MAX_MESSAGE_CHARS,
        )
        if st.button("Clear conversation", key=f"{chat_key}_clear"):
            messages.clear()
            st.rerun()
        return question

    (
        model,
        max_tokens,
        reasoning_effort,
        verbosity,
        instructions,
        context_message,
        question,
    ) = render_openai_settings(
        key_prefix=chat_key,
        default_instructions=default_instructions,
        default_context=default_context,
        render_chat=render_chat,
        default_max_output_tokens=DEFAULT_MAX_OUTPUT_TOKENS,
    )
    if not question or not question.strip():
        return

    question = question.strip()
    load_dotenv(PROJECT_DIR.parent / ".env", override=True)
    ai = read_ai_settings(chat_key)
    key_name = api_key_env_name(model)
    api_key = os.getenv(key_name, "").strip()
    if not api_key:
        st.error(f"{key_name} is missing. Add it to the repository .env file.")
        return

    with st.spinner("Contacting model..."):
        try:
            response = create_response(
                api_key=api_key,
                model=model,
                instructions=instructions.strip(),
                input=[
                    {
                        "role": "user",
                        "content": (
                            "Quiz state: the answer has "
                            f"{'been revealed' if revealed else 'not been revealed'}."
                        ),
                    },
                    *(
                        [{"role": "user", "content": context_message}]
                        if context_message.strip()
                        else []
                    ),
                    *build_context(messages, question, max_turns=ai.history_turns),
                ],
                max_output_tokens=max_tokens,
                reasoning_effort=reasoning_effort,
                verbosity=verbosity,
                thinking_enabled=ai.thinking_enabled,
                prompt_cache_mode=ai.prompt_cache_mode,
            )
        except AI_API_ERRORS as error:
            st.error(f"Model request failed: {error}")
            return

    stats = response_statistics(response)
    render_token_usage(
        input_tokens=stats["input_tokens"],
        output_tokens=stats["output_tokens"],
        output_token_limit=max_tokens,
        reasoning_tokens=stats["reasoning_tokens"],
        model=model,
        cached_input_tokens=stats["cached_input_tokens"],
        cache_write_tokens=stats["cache_write_tokens"],
    )
    if stats["status"] != "completed":
        st.error(
            f"Response was not completed: {stats['status']}; "
            f"reason: {stats['incomplete_reason'] or 'unavailable'}."
        )
        return
    answer = response.output_text.strip()
    if not answer:
        st.error("The model returned no text. Try another question or token limit.")
        return

    messages.extend(
        [
            {"role": "user", "content": question},
            {
                "role": "assistant",
                "content": answer,
                "usage": {
                    "model": model,
                    **stats,
                    "output_token_limit": max_tokens,
                },
            },
        ]
    )
    st.rerun()


def _render_authenticated_player(
    access_token: str,
    track: SpotifyTrack | None,
) -> None:
    _SPOTIFY_PLAYER(
        access_token=access_token,
        authorize_url="",
        login_state="",
        callback_origin="",
        track_uri=track.uri if track else "",
        open_login_popup=False,
        login_launch_id=0,
        key="music_trivia_spotify_player",
    )


def _advance_after_missing_track(songs: tuple[Song, ...]) -> None:
    if not st.session_state.pop("music_trivia_track_not_found", False):
        return

    consecutive_misses = (
        st.session_state.get("music_trivia_consecutive_missing_tracks", 0) + 1
    )
    st.session_state["music_trivia_consecutive_missing_tracks"] = consecutive_misses
    if consecutive_misses >= _MAX_CONSECUTIVE_MISSING_TRACKS:
        st.session_state["music_trivia_skip_limit_reached"] = True
        st.toast(_NOT_FOUND_NOTICE, duration=2)
        return

    st.session_state["music_trivia_skip_notice"] = True
    _next_song(songs)
    st.rerun()


def render() -> None:
    try:
        songs = load_songs()
    except (OSError, ValueError) as error:
        st.error(f"Could not load the music trivia database: {error}")
        return

    access_token = _get_access_token()
    if access_token is None:
        st.title("Music Trivia")
        _render_login()
        return
    if st.session_state.pop("music_trivia_connected_notice", False):
        st.markdown(
            """
            <style>
            [data-testid="stToast"] {
                background: #35c76f !important;
                border: 2px solid #111111 !important;
                border-radius: 12px !important;
                color: #111111 !important;
            }
            [data-testid="stToast"] * {
                color: #111111 !important;
            }
            </style>
            """,
            unsafe_allow_html=True,
        )
        st.toast(
            "Spotify Account successfully connected!",
            icon="✅",
            duration=3,
        )

    song = st.session_state.get("music_trivia_current_song")
    if not isinstance(song, Song):
        st.title("Music Trivia")
        if st.button("Start quiz", key="music_trivia_start_quiz"):
            _start_quiz(songs)
            st.rerun()
        return

    round_id = int(st.session_state.get("music_trivia_round_id", 1))
    if st.session_state.pop("music_trivia_skip_notice", False):
        st.toast(_NOT_FOUND_NOTICE, duration=2)

    track = _load_current_track(song, access_token)
    _advance_after_missing_track(songs)
    if track is None:
        track_error = st.session_state.get("music_trivia_track_error")
        if track_error:
            st.warning(f"Spotify search failed: {track_error}")

    item_key = f"music_trivia_stage_{round_id}"
    with st.container(key=item_key):
        player_column, answer_column = st.columns([800, 420], gap="medium")
        with player_column:
            _render_authenticated_player(access_token, track)

        with answer_column:
            answers_complete = _render_guessing(song, track, round_id)
            skip_limit_reached = st.session_state.get(
                "music_trivia_skip_limit_reached",
                False,
            )
            if skip_limit_reached:
                st.warning(
                    "Spotify could not find a playable song after several "
                    "attempts. You can try the next song manually."
                )
            if answers_complete or skip_limit_reached:
                if st.button(
                    "Next song →",
                    key=f"music_trivia_next_{round_id}",
                    type="primary",
                    use_container_width=True,
                ):
                    if skip_limit_reached:
                        st.session_state[
                            "music_trivia_consecutive_missing_tracks"
                        ] = 0
                        st.session_state["music_trivia_skip_limit_reached"] = False
                    _next_song(songs)
                    st.rerun()

        if answers_complete:
            with player_column:
                _render_revealed_details(track)

    _render_song_chat(song, track, answers_complete)
