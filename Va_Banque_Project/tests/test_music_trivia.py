from pathlib import Path

import pytest

from features.music_trivia.data import (
    Song,
    artist_credits,
    load_songs,
    matches_artist_guess,
)
from features.music_trivia.spotify import SpotifyTrackNotFound, search_song
from features.music_trivia import ui as music_trivia_ui
from streamlit.testing.v1 import AppTest
from shared.tabular_database import import_csv


APP_PATH = Path(__file__).resolve().parents[1] / "app.py"


def test_load_songs_and_accept_one_collaborating_artist(tmp_path):
    csv_path = tmp_path / "songs.csv"
    csv_path.write_text(
        "position,artist,name,year\n"
        '1,"Artist One & Artist Two",Song Title,1984\n',
        encoding="utf-8",
    )

    database_path = tmp_path / "songs.sqlite3"
    import_csv(csv_path, database_path)
    songs = load_songs(database_path)

    assert songs == (Song(1, "Artist One & Artist Two", "Song Title", 1984),)
    assert artist_credits((songs[0].artist,)) == ("Artist One", "Artist Two")
    assert matches_artist_guess("artist two", (songs[0].artist,))
    assert not matches_artist_guess("", (songs[0].artist,))


def test_load_songs_rejects_rows_with_extra_columns(tmp_path):
    csv_path = tmp_path / "songs.csv"
    csv_path.write_text(
        "position,artist,name,year\n1,Artist,Song,1984,unexpected\n",
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="does not match its header width"):
        import_csv(csv_path, tmp_path / "songs.sqlite3")


def test_search_song_maps_spotify_track_details():
    response = {
        "tracks": {
            "items": [
                {
                    "uri": "spotify:track:123",
                    "name": "Song Title",
                    "artists": [{"name": "Artist One"}, {"name": "Artist Two"}],
                    "album": {
                        "name": "Album",
                        "release_date": "1984-05-01",
                        "images": [{"url": "https://example.test/cover.jpg"}],
                    },
                    "duration_ms": 180000,
                    "external_urls": {
                        "spotify": "https://open.spotify.com/track/123"
                    },
                }
            ]
        }
    }

    class FakeSpotify:
        def search(self, **kwargs):
            assert kwargs["type"] == "track"
            assert kwargs["limit"] == 1
            return response

    track = search_song(FakeSpotify(), Song(1, "Artist One", "Song Title", 1984))

    assert track.uri == "spotify:track:123"
    assert track.title == "Song Title"
    assert track.artists == ("Artist One", "Artist Two")
    assert track.album == "Album"
    assert track.release_date == "1984-05-01"
    assert track.image_url == "https://example.test/cover.jpg"
    assert track.duration_ms == 180000


def test_search_song_raises_specific_error_when_spotify_has_no_match():
    class EmptySpotify:
        def search(self, **_kwargs):
            return {"tracks": {"items": []}}

    with pytest.raises(SpotifyTrackNotFound):
        search_song(EmptySpotify(), Song(1, "Artist", "Song Title", 1984))


def test_music_trivia_page_requires_spotify_login(monkeypatch):
    monkeypatch.setattr(
        music_trivia_ui,
        "begin_login",
        lambda: (
            "test-state",
            "https://accounts.spotify.com/authorize",
            "http://127.0.0.1:8888",
        ),
    )
    monkeypatch.setattr(
        music_trivia_ui,
        "load_songs",
        lambda: (Song(1, "Artist", "Song", 1984),),
    )

    app = (
        AppTest.from_file(APP_PATH)
        .run()
        .switch_page("pages/music_trivia.py")
        .run()
    )

    assert not app.exception
    assert app.title[0].value == "Music Trivia"
    assert any("Connect your Spotify account" in info.value for info in app.info)
    assert any(button.label == "Connect to Spotify" for button in app.button)
    assert not any(button.label == "Start quiz" for button in app.button)


def test_music_quiz_checks_title_and_artist_independently(monkeypatch):
    song = Song(1, "Artist One & Artist Two", "Song Title", 1984)
    toast_messages = []
    monkeypatch.setattr(music_trivia_ui, "load_songs", lambda: (song,))
    monkeypatch.setattr(music_trivia_ui, "_get_access_token", lambda: "token")
    monkeypatch.setattr(music_trivia_ui, "_load_current_track", lambda *_args: None)
    monkeypatch.setattr(music_trivia_ui, "_SPOTIFY_PLAYER", lambda **_kwargs: None)
    monkeypatch.setattr(
        music_trivia_ui.st,
        "toast",
        lambda message, **kwargs: toast_messages.append((message, kwargs)),
    )

    app = (
        AppTest.from_file(APP_PATH)
        .run()
        .switch_page("pages/music_trivia.py")
        .run()
    )
    app.session_state["music_trivia_current_song"] = song
    app.session_state["music_trivia_song_deck"] = [song]
    app.session_state["music_trivia_song_index"] = 0
    app.session_state["music_trivia_round_id"] = 1
    app.run()

    assert not app.exception
    assert not app.title
    assert any(button.label == "Check title" for button in app.button)
    assert any(button.label == "Check artist" for button in app.button)

    app.session_state["music_trivia_1_title_input"] = "Wrong title"
    app.run()
    next(button for button in app.button if button.label == "Check title").click().run()

    assert app.session_state.get("music_trivia_1_title_solved") is not True
    assert toast_messages[-1] == (
        "Incorrect",
        {"icon": "❌", "duration": 3},
    )

    app.session_state["music_trivia_1_title_input"] = " song title "
    app.run()
    next(button for button in app.button if button.label == "Check title").click().run()

    assert app.session_state["music_trivia_1_title_solved"] is True
    assert app.session_state.get("music_trivia_1_artist_solved") is not True
    assert not any(button.label == "Check title" for button in app.button)
    assert any(button.label == "Check artist" for button in app.button)
    assert any(
        text_input.value == "Song Title" and text_input.disabled
        for text_input in app.text_input
    )
    assert app.session_state["music_trivia_1_title_input"] == "Song Title"
    assert toast_messages[-1] == (
        "Correct",
        {"icon": "✅", "duration": 3},
    )

    app.session_state["music_trivia_1_artist_input"] = "Artist Two"
    app.run()
    next(button for button in app.button if button.label == "Check artist").click().run()

    assert app.session_state["music_trivia_1_artist_solved"] is True
    assert any(button.label == "Next song →" for button in app.button)
    assert any(
        text_input.value == "Artist One & Artist Two" and text_input.disabled
        for text_input in app.text_input
    )
    assert app.session_state["music_trivia_1_artist_input"] == (
        "Artist One & Artist Two"
    )
    assert toast_messages[-1] == (
        "Correct",
        {"icon": "✅", "duration": 3},
    )


def test_revealing_answers_populates_and_locks_both_inputs(monkeypatch):
    song = Song(1, "Artist", "Song Title", 1984)
    monkeypatch.setattr(music_trivia_ui, "load_songs", lambda: (song,))
    monkeypatch.setattr(music_trivia_ui, "_get_access_token", lambda: "token")
    monkeypatch.setattr(music_trivia_ui, "_load_current_track", lambda *_args: None)
    monkeypatch.setattr(music_trivia_ui, "_SPOTIFY_PLAYER", lambda **_kwargs: None)

    app = (
        AppTest.from_file(APP_PATH)
        .run()
        .switch_page("pages/music_trivia.py")
        .run()
    )
    app.session_state["music_trivia_current_song"] = song
    app.session_state["music_trivia_song_deck"] = [song]
    app.session_state["music_trivia_song_index"] = 0
    app.session_state["music_trivia_round_id"] = 1
    app.run()

    next(button for button in app.button if button.label == "Reveal").click().run()

    assert app.session_state["music_trivia_revealed"] is True
    assert app.session_state["music_trivia_1_title_input"] == "Song Title"
    assert app.session_state["music_trivia_1_artist_input"] == "Artist"
    assert any(
        text_input.value == "Song Title" and text_input.disabled
        for text_input in app.text_input
    )
    assert any(
        text_input.value == "Artist" and text_input.disabled
        for text_input in app.text_input
    )


def test_missing_spotify_tracks_skip_without_item_details(monkeypatch):
    songs = tuple(
        Song(position, f"Artist {position}", f"Private title {position}", 1980)
        for position in range(1, 6)
    )
    toast_messages = []
    monkeypatch.setattr(music_trivia_ui, "load_songs", lambda: songs)
    monkeypatch.setattr(music_trivia_ui, "_get_access_token", lambda: "token")
    monkeypatch.setattr(
        music_trivia_ui,
        "_load_current_track",
        lambda *_args: (
            music_trivia_ui.st.session_state.__setitem__(
                "music_trivia_track_not_found",
                True,
            )
            or None
        ),
    )
    monkeypatch.setattr(music_trivia_ui, "_SPOTIFY_PLAYER", lambda **_kwargs: None)
    monkeypatch.setattr(
        music_trivia_ui.st,
        "toast",
        lambda message, **kwargs: toast_messages.append((message, kwargs)),
    )

    app = (
        AppTest.from_file(APP_PATH)
        .run()
        .switch_page("pages/music_trivia.py")
        .run()
    )
    app.session_state["music_trivia_current_song"] = songs[0]
    app.session_state["music_trivia_song_deck"] = list(songs)
    app.session_state["music_trivia_song_index"] = 0
    app.session_state["music_trivia_round_id"] = 1
    app.run()

    assert not app.exception
    assert app.session_state["music_trivia_song_index"] == 4
    assert app.session_state["music_trivia_skip_limit_reached"] is True
    assert toast_messages
    assert all(
        message == music_trivia_ui._NOT_FOUND_NOTICE
        and kwargs["duration"] == 2
        for message, kwargs in toast_messages
    )
    assert all("Private title" not in message for message, _kwargs in toast_messages)
