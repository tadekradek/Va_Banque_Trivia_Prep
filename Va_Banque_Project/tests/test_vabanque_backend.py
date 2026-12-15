from __future__ import annotations

from dataclasses import replace
import json
from pathlib import Path
import sqlite3
import time
from uuid import uuid4
import asyncio

from fastapi.testclient import TestClient
import pytest
from streamlit.testing.v1 import AppTest

from features.vabanque_game import api as game_api
from features.vabanque_game import components, ui
from features.vabanque_game.api_client import CommandReceipt
from features.vabanque_game.commands import (
    InvalidGameCommand,
    transition_game_state,
)
from features.vabanque_game.game_service import GameService
from features.vabanque_game.repository import SQLiteGameRepository
from features.vabanque_game.state import (
    initial_game_state,
)


HOST_TOKEN = "test-host-token"


def _host_headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {HOST_TOKEN}"}


def test_repository_persists_changes_and_deduplicates_commands(tmp_path):
    database_path = tmp_path / "vabanque.sqlite3"
    repository = SQLiteGameRepository(database_path)
    repository.initialize()

    started = repository.apply_command(
        "start-game",
        "START_GAME",
        {"team_names": ["North", "South", "West"]},
    )
    assert started.state.status == "active"

    score_update = repository.apply_command(
        "adjust-score-1",
        "ADJUST_SCORE",
        {"team_index": 1, "delta": 300},
    )
    duplicate = repository.apply_command(
        "adjust-score-1",
        "ADJUST_SCORE",
        {"team_index": 1, "delta": 300},
    )

    assert score_update.state.scores == (0, 300, 0)
    assert duplicate.duplicate
    assert duplicate.state.scores == (0, 300, 0)
    assert duplicate.state.state_version == score_update.state.state_version
    assert SQLiteGameRepository(database_path).load_state().scores == (0, 300, 0)


def test_repository_migrates_existing_sqlite_game_state(tmp_path):
    database_path = tmp_path / "legacy-game.sqlite3"
    with sqlite3.connect(database_path) as connection:
        connection.execute(
            """
            CREATE TABLE game_state (
                id INTEGER PRIMARY KEY,
                started INTEGER NOT NULL,
                scores_json TEXT NOT NULL,
                used_question_ids_json TEXT NOT NULL,
                active_question_id TEXT,
                phase TEXT NOT NULL,
                eligible_player_indices_json TEXT NOT NULL,
                buzzed_player_index INTEGER,
                timer_deadline REAL,
                feedback TEXT NOT NULL,
                player_names_json TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            INSERT INTO game_state VALUES (
                1, 1, ?, ?, NULL, 'ready', '[0,1,2]', NULL, NULL, '', ?
            )
            """,
            (
                json.dumps([100, 200, 300]),
                json.dumps(["category_1_question_1"]),
                json.dumps(["North", "South", "West"]),
            ),
        )

    migrated = SQLiteGameRepository(database_path).initialize()

    assert migrated.status == "active"
    assert migrated.player_names == ("North", "South", "West")
    assert migrated.scores == (100, 200, 300)
    assert migrated.used_question_ids == ("round_1_category_1_question_1",)
    with sqlite3.connect(database_path) as connection:
        table_names = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
    assert "game_state" in table_names
    assert "game_state_legacy" not in table_names


def test_round_reuse_generates_distinct_question_ids():
    game_state = initial_game_state()
    game_state = replace(
        game_state,
        status="active",
        current_round=2,
    )

    transition = transition_game_state(
        game_state,
        "SELECT_QUESTION",
        {"question_id": "round_2_category_1_question_1"},
    )

    assert transition is not None
    selected_state, event_type = transition
    assert event_type == "QUESTION_SELECTED"
    assert selected_state.current_round == 2
    assert selected_state.selected_question_id == "round_2_category_1_question_1"


def test_buzzer_rules_allow_only_one_player_and_close_correct_answers(tmp_path):
    repository = SQLiteGameRepository(tmp_path / "buzzer-game.sqlite3")
    repository.initialize()
    repository.apply_command(
        "start",
        "START_GAME",
        {"team_names": ["One", "Two", "Three"]},
    )
    repository.apply_command(
        "select",
        "SELECT_QUESTION",
        {"question_id": "round_1_category_1_question_1"},
    )
    opened = repository.apply_command(
        "open-buzzers",
        "OPEN_BUZZERS",
        {},
        now=1000,
    )
    assert opened.state.phase == "buzz_open"

    first_buzz = repository.apply_command(
        "first-buzz",
        "SUBMIT_BUZZ",
        {"player_index": 0},
        now=1001,
    )
    assert first_buzz.state.phase == "answering"
    assert first_buzz.state.eligible_player_indices == (1, 2)

    with pytest.raises(InvalidGameCommand):
        repository.apply_command(
            "second-buzz-too-early",
            "SUBMIT_BUZZ",
            {"player_index": 1},
            now=1002,
        )

    repository.apply_command(
        "correct",
        "MARK_ANSWER_CORRECT",
        {},
        now=1003,
    )
    closed = repository.apply_command(
        "close",
        "CLOSE_QUESTION",
        {},
        now=1004,
    )
    assert closed.state.phase == "ready"
    assert closed.state.question_history[-1].result == "correct"
    assert "round_1_category_1_question_1" in closed.state.used_question_ids


def test_backend_timer_expires_and_publishes_without_streamlit_polling(tmp_path):
    repository = SQLiteGameRepository(tmp_path / "timer-game.sqlite3")
    repository.initialize()
    repository.apply_command(
        "start",
        "START_GAME",
        {"team_names": ["One", "Two", "Three"]},
    )
    repository.apply_command(
        "select",
        "SELECT_QUESTION",
        {"question_id": "round_1_category_1_question_1"},
    )
    repository.apply_command(
        "open-buzzers",
        "OPEN_BUZZERS",
        {},
        now=time.time() - 10,
    )

    events: list[dict[str, object]] = []

    async def publish(event: dict[str, object]) -> None:
        events.append(event)

    service = GameService(repository, publish)

    async def expire() -> None:
        await service.initialize()
        await asyncio.sleep(0.05)
        await service.shutdown()

    asyncio.run(expire())

    assert repository.load_state().phase == "awaiting_host"
    assert events[-1]["type"] == "BUZZ_WINDOW_CLOSED"
    assert repository.load_state().last_answer_result == "no_answer"
    assert repository.load_state().feedback == "No player clicked for question."


def test_controller_websocket_accepts_buzz_and_broadcasts_state(
    monkeypatch,
    tmp_path,
):
    repository = SQLiteGameRepository(tmp_path / "controller-buzzer.sqlite3")
    service = GameService(repository, game_api.connections.publish)
    monkeypatch.setattr(game_api, "repository", repository)
    monkeypatch.setattr(game_api, "game_service", service)
    monkeypatch.setenv("VABANQUE_HOST_TOKEN", HOST_TOKEN)
    monkeypatch.delenv("VABANQUE_APP_RUN_ID", raising=False)

    with TestClient(game_api.app) as client:
        with client.websocket_connect("/ws/controller") as controller_socket:
            sync_event = controller_socket.receive_json()
            assert sync_event["type"] == "STATE_SYNC"

            for command_type, payload, expected_event in (
                ("START_GAME", {"team_names": ["One", "Two", "Three"]}, "GAME_STARTED"),
                (
                    "SELECT_QUESTION",
                    {"question_id": "round_1_category_1_question_1"},
                    "QUESTION_SELECTED",
                ),
                ("OPEN_BUZZERS", {}, "BUZZERS_OPENED"),
            ):
                response = client.post(
                    "/api/commands",
                    headers=_host_headers(),
                    json={
                        "command_id": str(uuid4()),
                        "type": command_type,
                        "payload": payload,
                    },
                )
                assert response.status_code == 200
                assert controller_socket.receive_json()["type"] == expected_event

            controller_socket.send_json(
                {"type": "BUZZ", "player_index": 1}
            )
            buzz_event = controller_socket.receive_json()

            assert buzz_event["type"] == "PLAYER_BUZZED"
            assert buzz_event["payload"]["state"]["buzzed_player_index"] == 1


def test_fastapi_initial_sync_commands_and_broadcast(monkeypatch, tmp_path):
    repository = SQLiteGameRepository(tmp_path / "api-game.sqlite3")
    service = GameService(repository, game_api.connections.publish)
    monkeypatch.setattr(game_api, "repository", repository)
    monkeypatch.setattr(game_api, "game_service", service)
    monkeypatch.setenv("VABANQUE_HOST_TOKEN", HOST_TOKEN)
    monkeypatch.delenv("VABANQUE_APP_RUN_ID", raising=False)

    with TestClient(game_api.app) as client:
        with client.websocket_connect("/ws/question") as question_socket:
            question_sync = question_socket.receive_json()
            assert question_sync["type"] == "STATE_SYNC"
            assert question_sync["payload"]["state"]["state_version"] == 0

            with client.websocket_connect("/ws/scoreboard") as score_socket:
                score_sync = score_socket.receive_json()
                assert score_sync["type"] == "STATE_SYNC"
                question_page = client.get("/display/question")
                scoreboard_page = client.get("/display/scoreboard")
                display_script = client.get("/static/display.js")
                assert question_page.status_code == 200
                assert scoreboard_page.status_code == 200
                assert "welcome-screen" in question_page.text
                assert "team-scores" in scoreboard_page.text
                assert "new WebSocket" in display_script.text
                assert 'id="fullscreen-toggle"' in question_page.text
                assert 'id="fullscreen-toggle"' in scoreboard_page.text

                started = client.post(
                    "/api/commands",
                    headers=_host_headers(),
                    json={
                        "command_id": str(uuid4()),
                        "type": "START_GAME",
                        "payload": {"team_names": ["A", "B", "C"]},
                    },
                )
                assert started.status_code == 200
                assert started.json()["event"]["type"] == "GAME_STARTED"
                assert question_socket.receive_json()["type"] == "GAME_STARTED"
                assert score_socket.receive_json()["type"] == "GAME_STARTED"

                selected = client.post(
                    "/api/commands",
                    headers=_host_headers(),
                    json={
                        "command_id": str(uuid4()),
                        "type": "SELECT_QUESTION",
                        "payload": {
                            "question_id": "round_1_category_2_question_3"
                        },
                    },
                )
                assert selected.status_code == 200
                question_event = question_socket.receive_json()
                assert question_event["type"] == "QUESTION_SELECTED"
                assert (
                    question_event["payload"]["state"]["question_revealed"]
                    is True
                )
                assert score_socket.receive_json()["type"] == "QUESTION_SELECTED"

                opened = client.post(
                    "/api/commands",
                    headers=_host_headers(),
                    json={
                        "command_id": str(uuid4()),
                        "type": "OPEN_BUZZERS",
                        "payload": {},
                    },
                )
                assert opened.status_code == 200
                assert question_socket.receive_json()["type"] == "BUZZERS_OPENED"
                assert score_socket.receive_json()["type"] == "BUZZERS_OPENED"

                question_socket.send_json(
                    {"type": "BUZZ", "player_index": 0}
                )
                buzz_event = question_socket.receive_json()
                assert buzz_event["type"] == "PLAYER_BUZZED"
                assert buzz_event["payload"]["state"]["buzzed_player_index"] == 0
                assert score_socket.receive_json()["type"] == "PLAYER_BUZZED"

                score_command_id = str(uuid4())
                updated_score = client.post(
                    "/api/commands",
                    headers=_host_headers(),
                    json={
                        "command_id": score_command_id,
                        "type": "ADJUST_SCORE",
                        "payload": {"team_index": 0, "delta": 250},
                    },
                )
                assert updated_score.status_code == 200
                assert updated_score.json()["event"]["type"] == "SCORE_UPDATED"
                score_event = score_socket.receive_json()
                assert score_event["type"] == "SCORE_UPDATED"
                assert score_event["payload"]["state"]["teams"][0]["score"] == 250
                repeated_score = client.post(
                    "/api/commands",
                    headers=_host_headers(),
                    json={
                        "command_id": score_command_id,
                        "type": "ADJUST_SCORE",
                        "payload": {"team_index": 0, "delta": 250},
                    },
                )
                assert repeated_score.json()["duplicate"] is True
                assert repeated_score.json()["state"]["teams"][0]["score"] == 250

                unauthorized = client.post(
                    "/api/commands",
                    json={
                        "command_id": str(uuid4()),
                        "type": "REVEAL_QUESTION",
                        "payload": {},
                    },
                )
                assert unauthorized.status_code == 401


def test_controller_board_sends_unique_question_id_and_highlights_tile(
    monkeypatch,
):
    initial_state = replace(initial_game_state(), status="active")
    state_box = [initial_state]
    sent_commands: list[tuple[str, dict[str, object]]] = []

    def fake_send_command(
        command_type: str,
        payload: dict[str, object] | None = None,
    ) -> CommandReceipt:
        command_payload = payload or {}
        sent_commands.append((command_type, command_payload))
        transition = transition_game_state(
            state_box[0],
            command_type,
            command_payload,
        )
        if transition is not None:
            state_box[0] = replace(
                transition[0],
                state_version=state_box[0].state_version + 1,
            )
        return CommandReceipt(state_box[0], command_type, False)

    monkeypatch.setattr(ui.api_client, "load_game_state", lambda: state_box[0])
    monkeypatch.setattr(ui.api_client, "send_command", fake_send_command)
    monkeypatch.setattr(components, "render_sound_player", lambda *_args: None)
    monkeypatch.setattr(
        components,
        "render_controller_event_bridge",
        lambda *_args: None,
    )

    page_path = Path(__file__).resolve().parents[1] / "pages" / "vabanque_game.py"
    app = AppTest.from_file(page_path).run()
    assert not app.exception
    assert len(app.info) == 0
    panel_text_areas = {
        text_area.label: text_area for text_area in app.text_area
    }
    assert {
        "Question to be read",
        "Answer",
        "Information",
    }.issubset(panel_text_areas)
    assert panel_text_areas["Question to be read"].value == (
        "Question Category 1 100"
    )
    assert panel_text_areas["Answer"].value == "Answer Category 1 100"
    panel_buttons = {
        button.key: button
        for button in app.button
        if button.key in {
            "vabanque-open-buzzers",
            "vabanque-answer-correct",
            "vabanque-chance-remaining",
            "vabanque-close-question",
        }
    }
    assert len(panel_buttons) == 4
    assert all(button.disabled for button in panel_buttons.values())

    scale_slider = next(
        slider
        for slider in app.slider
        if slider.key == "vabanque-controller-scale-slider"
    )
    scale_slider.set_value(85).run()

    question_buttons = [
        button
        for button in app.button
        if button.key and button.key.startswith("vabanque-question-")
    ]
    assert len(question_buttons) == 30
    assert all(not button.disabled for button in question_buttons)

    target_id = "round_1_category_2_question_4"
    target_button = next(
        button
        for button in question_buttons
        if button.key == f"vabanque-question-{target_id}"
    )
    target_button.click().run()

    assert sent_commands[-1] == (
        "SELECT_QUESTION",
        {"question_id": target_id},
    )
    assert state_box[0].selected_question_id == target_id
    panel_text_areas = {
        text_area.label: text_area for text_area in app.text_area
    }
    assert panel_text_areas["Question to be read"].value == (
        "Question Category 2 400"
    )
    assert panel_text_areas["Answer"].value == "Answer Category 2 400"

    next(
        button
        for button in app.button
        if button.key == "vabanque-open-buzzers"
    ).click().run()
    assert state_box[0].phase == "buzz_open"
    panel_text_areas = {
        text_area.label: text_area for text_area in app.text_area
    }
    assert panel_text_areas["Information"].value == "Buzzer Open"

    next(
        button
        for button in app.button
        if button.key == "vabanque-buzzer-player-0"
    ).click().run()
    assert state_box[0].phase == "answering"
    panel_text_areas = {
        text_area.label: text_area for text_area in app.text_area
    }
    assert panel_text_areas["Information"].value == (
        "Player 1 Takes the question"
    )
    panel_buttons = {
        button.key: button
        for button in app.button
        if button.key in {
            "vabanque-open-buzzers",
            "vabanque-answer-correct",
            "vabanque-chance-remaining",
            "vabanque-close-question",
        }
    }
    assert panel_buttons["vabanque-open-buzzers"].disabled
    assert not panel_buttons["vabanque-answer-correct"].disabled
    scale_slider = next(
        slider
        for slider in app.slider
        if slider.key == "vabanque-controller-scale-slider"
    )
    assert scale_slider.value == 85
    assert any(
        f".st-key-vabanque-question-{target_id} button" in markdown.value
        for markdown in app.markdown
    )

    reset_button = next(
        button
        for button in app.button
        if button.key == "vabanque-reset-game"
    )
    reset_button.click().run()
    scale_slider = next(
        slider
        for slider in app.slider
        if slider.key == "vabanque-controller-scale-slider"
    )
    assert scale_slider.value == 85

    start_button = next(
        button
        for button in app.button
        if button.label == "Start game"
    )
    start_button.click().run()
    scale_slider = next(
        slider
        for slider in app.slider
        if slider.key == "vabanque-controller-scale-slider"
    )
    assert scale_slider.value == 85
