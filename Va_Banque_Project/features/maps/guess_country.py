import streamlit as st

from features.maps import quiz_history
from features.maps.country_mosaic import (
    prepare_europe_countries,
    render_country_mosaic,
)
from features.maps.data import get_quiz_countries
from features.maps.quiz_history import CountryQuizHistory
from features.maps.quiz_history_ui import render_history


HISTORY_PATH = quiz_history.HISTORY_PATH
_ACTIVE_CONTINENT_KEY = "maps_guess_country_active_continent"
_CURRENT_QUIZ_ID_KEY = "maps_guess_country_current_quiz_id"
_TARGET_FEATURE_ID_KEY = "maps_guess_country_target_feature_id"
_LAST_EVENT_TOKEN_KEY = "maps_guess_country_last_event_token"
_QUIZ_SESSION_INITIALIZED_KEY = "maps_guess_country_session_initialized"
CONTINENT_SELECTION_KEY = "maps_guess_country_continent"
_QUIZ_STARTED_KEY = "maps_guess_country_started"
_MAP_SCALE_KEY = "maps_guess_country_map_scale"
_MAP_HORIZONTAL_PAN_KEY = "maps_guess_country_map_horizontal_pan"
_MAP_VERTICAL_PAN_KEY = "maps_guess_country_map_vertical_pan"


def _load_quiz_history() -> CountryQuizHistory | None:
    try:
        history = quiz_history.load_quiz_history(HISTORY_PATH)
        if not st.session_state.get(_QUIZ_SESSION_INITIALIZED_KEY, False):
            history = quiz_history.forfeit_active_quiz(HISTORY_PATH)
            st.session_state[_QUIZ_SESSION_INITIALIZED_KEY] = True
    except (OSError, ValueError) as error:
        st.error(f"Could not load country quiz history: {error}")
        return None
    return history


def _start_quiz(
    countries,
    continent: str,
    *,
    reset_map_view: bool = False,
) -> None:
    country_ids = tuple(countries["feature_id"].astype(str))
    try:
        history = quiz_history.start_quiz(
            continent,
            country_ids,
            HISTORY_PATH,
        )
    except (OSError, ValueError) as error:
        st.error(f"Could not start country quiz: {error}")
        return

    quiz_id = history.active_quiz_id
    if quiz_id is None:
        raise ValueError("Starting a country quiz did not create an active quiz.")
    quiz = next(record for record in history.quizzes if record.quiz_id == quiz_id)
    st.session_state[_QUIZ_STARTED_KEY] = True
    st.session_state[_ACTIVE_CONTINENT_KEY] = continent
    st.session_state[_CURRENT_QUIZ_ID_KEY] = quiz_id
    st.session_state[_TARGET_FEATURE_ID_KEY] = quiz.country_order[0]
    if reset_map_view:
        st.session_state[_MAP_SCALE_KEY] = 1.0
        st.session_state[_MAP_HORIZONTAL_PAN_KEY] = 0
        st.session_state[_MAP_VERTICAL_PAN_KEY] = 0
    st.rerun()


def _render_quiz(history: CountryQuizHistory) -> None:
    quiz_id = st.session_state.get(_CURRENT_QUIZ_ID_KEY)
    if not isinstance(quiz_id, str):
        quiz_id = history.active_quiz_id
        st.session_state[_CURRENT_QUIZ_ID_KEY] = quiz_id
    quiz = next(
        (record for record in history.quizzes if record.quiz_id == quiz_id),
        None,
    )
    if quiz is None or quiz.status == "forfeited":
        st.session_state[_QUIZ_STARTED_KEY] = False
        st.session_state[_CURRENT_QUIZ_ID_KEY] = None
        st.rerun()
        return
    if quiz.status == "active" and history.active_quiz_id != quiz.quiz_id:
        st.error("The active country quiz is inconsistent with its history.")
        return

    continent = quiz.continent
    try:
        countries = prepare_europe_countries(
            get_quiz_countries(continent)
        )
    except (OSError, ValueError) as error:
        st.error(f"Could not load {continent} country polygons: {error}")
        return
    if countries.empty:
        st.info(f"No {continent} country polygons are available.")
        return

    country_ids = set(countries["feature_id"].astype(str))
    missing_ids = set(quiz.country_order) - country_ids
    if missing_ids:
        st.error(
            "The country quiz references countries missing from the map: "
            + ", ".join(sorted(missing_ids))
        )
        return

    total = len(quiz.country_order)
    is_complete = quiz.status == "completed"
    target_feature_id = (
        None if is_complete else quiz.country_order[quiz.current_index]
    )
    st.session_state[_ACTIVE_CONTINENT_KEY] = continent
    st.session_state[_TARGET_FEATURE_ID_KEY] = target_feature_id
    target_country_name = "Quiz complete"
    if target_feature_id is not None:
        target_country_name = str(
            countries.loc[
                countries["feature_id"].eq(target_feature_id),
                "name_pl",
            ].iloc[0]
        )

    st.session_state.setdefault(_MAP_SCALE_KEY, 1.0)
    st.session_state.setdefault(_MAP_HORIZONTAL_PAN_KEY, 0)
    st.session_state.setdefault(_MAP_VERTICAL_PAN_KEY, 0)

    map_event = render_country_mosaic(
        countries,
        target_feature_id,
        target_country_name,
        quiz.current_index,
        total,
        is_complete,
        key=f"maps-country-mosaic-{continent.casefold().replace(' ', '-')}",
        scale=float(st.session_state[_MAP_SCALE_KEY]),
        horizontal_pan=int(st.session_state[_MAP_HORIZONTAL_PAN_KEY]),
        vertical_pan=int(st.session_state[_MAP_VERTICAL_PAN_KEY]),
    )

    state_changed = False
    if map_event is not None:
        event_token = map_event["event_token"]
        if event_token == st.session_state.get(_LAST_EVENT_TOKEN_KEY):
            return

        updated_view = (
            (_MAP_SCALE_KEY, map_event["scale"]),
            (_MAP_HORIZONTAL_PAN_KEY, map_event["horizontal_pan"]),
            (_MAP_VERTICAL_PAN_KEY, map_event["vertical_pan"]),
        )
        for state_key, value in updated_view:
            if st.session_state.get(state_key) != value:
                st.session_state[state_key] = value
                state_changed = True

        event_type = map_event["event_type"]
        if event_type == "close":
            try:
                quiz_history.forfeit_active_quiz(HISTORY_PATH)
            except (OSError, ValueError) as error:
                st.error(f"Could not close the country quiz: {error}")
            else:
                st.session_state[_LAST_EVENT_TOKEN_KEY] = event_token
                st.session_state[_QUIZ_STARTED_KEY] = False
                st.session_state[_CURRENT_QUIZ_ID_KEY] = None
                st.rerun()

        if event_type == "restart":
            if not is_complete:
                st.error("The country quiz can only restart after completion.")
                st.session_state[_LAST_EVENT_TOKEN_KEY] = event_token
                return
            st.session_state[_LAST_EVENT_TOKEN_KEY] = event_token
            _start_quiz(countries, continent)

        if event_type in {"correct", "incorrect"}:
            guessed_country_id = map_event["feature_id"]
            is_correct_guess = guessed_country_id == target_feature_id
            if is_complete or (event_type == "correct") != is_correct_guess:
                st.error("The country map returned an inconsistent guess.")
                st.session_state[_LAST_EVENT_TOKEN_KEY] = event_token
                return
            try:
                updated_history = quiz_history.record_guess(
                    quiz.quiz_id,
                    guessed_country_id,
                    HISTORY_PATH,
                )
            except (OSError, ValueError) as error:
                st.error(f"Could not save the country guess: {error}")
            else:
                st.session_state[_LAST_EVENT_TOKEN_KEY] = event_token
                updated_quiz = next(
                    record
                    for record in updated_history.quizzes
                    if record.quiz_id == quiz.quiz_id
                )
                st.session_state[_TARGET_FEATURE_ID_KEY] = (
                    None
                    if updated_quiz.status == "completed"
                    else updated_quiz.country_order[updated_quiz.current_index]
                )
                st.rerun()

        st.session_state[_LAST_EVENT_TOKEN_KEY] = event_token

    if state_changed:
        st.rerun()


def render() -> None:
    history = _load_quiz_history()
    if history is None:
        return

    render_history(
        history,
        HISTORY_PATH,
        key_prefix="maps-country",
        expander_label="Country quiz history",
    )

    if st.session_state.get(_QUIZ_STARTED_KEY, False):
        _render_quiz(history)
        return

    st.subheader("Guess Country")
    st.caption(
        "Choose Europe and start the quiz. Use the map's Full screen button "
        "for a monitor-sized view."
    )
    continent = st.selectbox(
        "Continent",
        ("Europe",),
        key=CONTINENT_SELECTION_KEY,
    )
    if st.button(
        "Start quiz",
        type="primary",
        key="maps_guess_country_start",
    ):
        try:
            countries = prepare_europe_countries(
                get_quiz_countries(continent)
            )
        except (OSError, ValueError) as error:
            st.error(f"Could not load {continent} country polygons: {error}")
        else:
            if countries.empty:
                st.info(f"No {continent} country polygons are available.")
            else:
                _start_quiz(countries, continent, reset_map_view=True)
