from __future__ import annotations

from dataclasses import replace
import json
from pathlib import Path
import sqlite3
import time
from types import SimpleNamespace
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
    game_state_from_dict,
    game_state_to_dict,
    initial_game_state,
)


HOST_TOKEN = "test-host-token"


def _start_game_payload(
    team_names: tuple[str, str, str] = ("One", "Two", "Three"),
    *,
    first_record_id: int = 1,
    category_prefix: str = "Saved Category",
    clue_prefix: str = "Clue",
    answer_prefix: str = "Answer",
) -> dict[str, object]:
    return {
        "team_names": list(team_names),
        "quiz_categories": [
            {
                "source_record_id": first_record_id + category_number - 1,
                "category": f"{category_prefix} {category_number}",
                "level_1_hierarchy": f"Test hierarchy {category_number}",
                "questions": [
                    {
                        "clue": (
                            f"{clue_prefix} {category_number} question "
                            f"{question_number}"
                        ),
                        "answer": (
                            f"{answer_prefix} {category_number} question "
                            f"{question_number}"
                        ),
                    }
                    for question_number in range(1, 6)
                ],
            }
            for category_number in range(1, 7)
        ],
    }


def _saved_category_records(count: int = 6) -> tuple[SimpleNamespace, ...]:
    return tuple(
        SimpleNamespace(
            record_id=category_number,
            category=f"Inventory Category {category_number}",
            level_1_hierarchy="Test hierarchy",
            questions=tuple(
                SimpleNamespace(
                    clue=f"Inventory clue {category_number}-{question_number}",
                    answer=f"Inventory answer {category_number}-{question_number}",
                )
                for question_number in range(1, 6)
            ),
        )
        for category_number in range(1, count + 1)
    )


def _host_headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {HOST_TOKEN}"}


def test_repository_persists_changes_and_deduplicates_commands(tmp_path):
    database_path = tmp_path / "vabanque.sqlite3"
    repository = SQLiteGameRepository(database_path)
    repository.initialize()

    started = repository.apply_command(
        "start-game",
        "START_GAME",
        _start_game_payload(("North", "South", "West")),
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
    persisted = SQLiteGameRepository(database_path).load_state()
    assert persisted.scores == (0, 300, 0)
    assert persisted.quiz_categories == started.state.quiz_categories


def test_new_games_receive_distinct_ids_and_persist_them():
    first, first_event = transition_game_state(
        initial_game_state(),
        "START_GAME",
        _start_game_payload(),
    )
    assert first_event == "GAME_STARTED"
    assert first.game_id is not None
    assert game_state_from_dict(game_state_to_dict(first)) == first

    reset, _ = transition_game_state(first, "RESET_GAME", {})
    assert reset.game_id is None
    second, _ = transition_game_state(
        reset,
        "START_GAME",
        _start_game_payload(),
    )
    assert second.game_id is not None
    assert second.game_id != first.game_id

    legacy_payload = game_state_to_dict(initial_game_state())
    legacy_payload.pop("game_id")
    legacy_payload.pop("quiz_categories")
    legacy_payload.pop("used_category_record_ids")
    assert game_state_from_dict(legacy_payload).game_id is None


def test_board_animation_can_be_started_once_before_question_selection():
    started, _ = transition_game_state(
        initial_game_state(),
        "START_GAME",
        _start_game_payload(),
    )

    animated, event_type = transition_game_state(
        started,
        "START_BOARD_ANIMATION",
        {},
    )

    assert event_type == "BOARD_ANIMATION_STARTED"
    assert animated.board_animation_id is not None
    with pytest.raises(InvalidGameCommand):
        transition_game_state(
            animated,
            "START_BOARD_ANIMATION",
            {},
        )


def test_game_uses_selected_inventory_clues_and_answers():
    started, _ = transition_game_state(
        initial_game_state(),
        "START_GAME",
        _start_game_payload(),
    )
    assert tuple(
        category.category for category in started.quiz_categories
    ) == tuple(f"Saved Category {number}" for number in range(1, 7))
    assert game_state_from_dict(game_state_to_dict(started)) == started

    selected, event_type = transition_game_state(
        started,
        "SELECT_QUESTION",
        {"question_id": "round_1_category_4_question_3"},
    )
    assert event_type == "QUESTION_SELECTED"
    assert selected.selected_category == "Saved Category 4"
    assert selected.question_text == "Clue 4 question 3"
    assert selected.answer_text == "Answer 4 question 3"
    selected_question = game_state_to_dict(selected)["selected_question"]
    assert selected_question["category"] == "Saved Category 4"


def test_start_game_requires_six_saved_categories():
    with pytest.raises(InvalidGameCommand, match="exactly six"):
        transition_game_state(
            initial_game_state(),
            "START_GAME",
            {"team_names": ["One", "Two", "Three"]},
        )

    payload = _start_game_payload()
    payload["quiz_categories"] = payload["quiz_categories"][:-1]
    with pytest.raises(InvalidGameCommand, match="exactly six"):
        transition_game_state(
            initial_game_state(),
            "START_GAME",
            payload,
        )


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


def test_round_question_ids_remain_distinct_for_legacy_state():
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


def test_next_round_requires_six_categories_not_used_before():
    started, _ = transition_game_state(
        initial_game_state(),
        "START_GAME",
        _start_game_payload(),
    )
    completed_round = replace(
        started,
        used_question_ids=tuple(
            f"round_1_category_{category}_question_{question}"
            for category in range(1, 7)
            for question in range(1, 6)
        ),
    )

    with pytest.raises(InvalidGameCommand, match="not used in previous rounds"):
        transition_game_state(
            completed_round,
            "CHANGE_ROUND",
            {"quiz_categories": _start_game_payload()["quiz_categories"]},
        )

    round_two_payload = _start_game_payload(
        first_record_id=7,
        category_prefix="Round Two Category",
        clue_prefix="Round Two clue",
        answer_prefix="Round Two answer",
    )
    next_round, event_type = transition_game_state(
        completed_round,
        "CHANGE_ROUND",
        {"quiz_categories": round_two_payload["quiz_categories"]},
    )
    assert event_type == "ROUND_CHANGED"
    assert next_round.current_round == 2
    assert tuple(
        category.source_record_id for category in next_round.quiz_categories
    ) == (7, 8, 9, 10, 11, 12)
    assert next_round.used_category_record_ids == tuple(range(1, 13))

    selected, _ = transition_game_state(
        next_round,
        "SELECT_QUESTION",
        {"question_id": "round_2_category_1_question_1"},
    )
    assert selected.selected_category == "Round Two Category 1"
    assert selected.question_text == "Round Two clue 1 question 1"
    assert selected.answer_text == "Round Two answer 1 question 1"


def test_buzzer_rules_allow_only_one_player_and_close_correct_answers(tmp_path):
    repository = SQLiteGameRepository(tmp_path / "buzzer-game.sqlite3")
    repository.initialize()
    repository.apply_command(
        "start",
        "START_GAME",
        _start_game_payload(),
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
        _start_game_payload(),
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
                ("START_GAME", _start_game_payload(), "GAME_STARTED"),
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
                assert "<h1>Va banque!</h1>" in question_page.text
                assert (
                    'id="question-board" class="question-board hidden"'
                    in question_page.text
                )
                assert "display.js?v=21" in question_page.text
                assert 'id="answer-text"' not in question_page.text
                assert 'id="board-intro"' not in question_page.text
                assert question_page.headers["cache-control"] == "no-store"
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
                        "payload": _start_game_payload(("A", "B", "C")),
                    },
                )
                assert started.status_code == 200
                assert started.json()["event"]["type"] == "GAME_STARTED"
                question_started = question_socket.receive_json()
                assert question_started["type"] == "GAME_STARTED"
                public_state = question_started["payload"]["state"]
                assert "answer_text" not in public_state
                assert public_state["question_text"] == ""
                assert all(
                    "questions" not in category
                    for category in public_state["quiz_categories"]
                )
                assert score_socket.receive_json()["type"] == "GAME_STARTED"

                animation_started = client.post(
                    "/api/commands",
                    headers=_host_headers(),
                    json={
                        "command_id": str(uuid4()),
                        "type": "START_BOARD_ANIMATION",
                        "payload": {},
                    },
                )
                assert animation_started.status_code == 200
                assert (
                    animation_started.json()["event"]["type"]
                    == "BOARD_ANIMATION_STARTED"
                )
                assert (
                    animation_started.json()["state"]["board_animation_id"]
                )
                assert (
                    question_socket.receive_json()["type"]
                    == "BOARD_ANIMATION_STARTED"
                )
                assert (
                    score_socket.receive_json()["type"]
                    == "BOARD_ANIMATION_STARTED"
                )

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
                public_state = question_event["payload"]["state"]
                assert public_state["question_revealed"] is True
                assert public_state["question_text"] == (
                    "Clue 2 question 3"
                )
                assert "answer_text" not in public_state
                assert "answer_text" not in public_state["selected_question"]
                assert "Answer 2 question 3" not in json.dumps(public_state)
                assert started.json()["state"]["quiz_categories"][1][
                    "questions"
                ][2]["answer"] == "Answer 2 question 3"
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


def test_animation_display_route_and_websocket_commands(monkeypatch, tmp_path):
    repository = SQLiteGameRepository(tmp_path / "animation-game.sqlite3")
    service = GameService(repository, game_api.connections.publish)
    monkeypatch.setattr(game_api, "repository", repository)
    monkeypatch.setattr(game_api, "game_service", service)
    monkeypatch.setenv("VABANQUE_HOST_TOKEN", HOST_TOKEN)
    monkeypatch.delenv("VABANQUE_APP_RUN_ID", raising=False)

    with TestClient(game_api.app) as client:
        animation_page = client.get("/display/animation")
        assert animation_page.status_code == 200
        assert animation_page.headers["cache-control"] == "no-store"
        assert "<title>Vabanque Animation Display</title>" in animation_page.text
        assert 'data-display="animation"' in animation_page.text
        assert "<h1>VA BANQUE!</h1>" in animation_page.text
        assert 'id="board-intro"' in animation_page.text
        assert 'id="board-intro-current"' in animation_page.text
        assert 'id="board-intro-next"' in animation_page.text
        assert 'id="selected-question"' in animation_page.text
        assert 'id="question-text"' in animation_page.text
        assert 'id="selected-category"' not in animation_page.text
        assert 'id="selected-label"' not in animation_page.text
        assert 'id="answer-text"' not in animation_page.text
        assert "display.css?v=20" in animation_page.text
        assert "display.js?v=21" in animation_page.text

        with client.websocket_connect("/ws/animation") as animation_socket:
            assert animation_socket.receive_json()["type"] == "STATE_SYNC"

            started = client.post(
                "/api/commands",
                headers=_host_headers(),
                json={
                    "command_id": str(uuid4()),
                    "type": "START_GAME",
                    "payload": _start_game_payload(),
                },
            )
            assert started.status_code == 200
            assert animation_socket.receive_json()["type"] == "GAME_STARTED"

            animation_started = client.post(
                "/api/commands",
                headers=_host_headers(),
                json={
                    "command_id": str(uuid4()),
                    "type": "START_BOARD_ANIMATION",
                    "payload": {},
                },
            )
            assert animation_started.status_code == 200
            assert (
                animation_started.json()["event"]["type"]
                == "BOARD_ANIMATION_STARTED"
            )
            assert (
                animation_socket.receive_json()["type"]
                == "BOARD_ANIMATION_STARTED"
            )

            selected = client.post(
                "/api/commands",
                headers=_host_headers(),
                json={
                    "command_id": str(uuid4()),
                    "type": "SELECT_QUESTION",
                    "payload": {
                        "question_id": "round_1_category_2_question_1",
                    },
                },
            )
            assert selected.status_code == 200
            selected_event = animation_socket.receive_json()
            assert selected_event["type"] == "QUESTION_SELECTED"
            selected_state = selected_event["payload"]["state"]
            assert (
                selected_state["selected_question_id"]
                == "round_1_category_2_question_1"
            )
            assert selected_state["selected_question"] is not None


def test_game_setup_requires_six_inventory_categories_before_starting(
    monkeypatch,
):
    saved_categories = _saved_category_records(12)
    state_box = [initial_game_state()]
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
            state_box[0] = transition[0]
        return CommandReceipt(state_box[0], command_type, False)

    monkeypatch.setattr(ui, "load_saved_categories", lambda: saved_categories)
    monkeypatch.setattr(ui.api_client, "load_game_state", lambda: state_box[0])
    monkeypatch.setattr(ui.api_client, "send_command", fake_send_command)
    monkeypatch.setattr(components, "render_sound_player", lambda *_args: None)
    monkeypatch.setattr(components, "render_keyboard_buzzers", lambda *_args: None)
    monkeypatch.setattr(
        components,
        "render_controller_event_bridge",
        lambda *_args: None,
    )

    page_path = Path(__file__).resolve().parents[1] / "pages" / "vabanque_game.py"
    app = AppTest.from_file(page_path).run()
    assert not app.exception
    assert not any(button.label == "Start Quiz" for button in app.button)

    category_picker = app.multiselect[0]
    category_picker.set_value([1, 2, 3, 4, 5]).run()
    assert not app.exception
    assert not any(button.label == "Start Quiz" for button in app.button)

    app.multiselect[0].set_value([1, 2, 3, 4, 5, 6, 7]).run()
    assert not app.exception
    assert not any(button.label == "Start Quiz" for button in app.button)

    app.multiselect[0].set_value([1, 2, 3, 4, 5, 6]).run()
    assert not app.exception
    start_button = next(
        button
        for button in app.button
        if button.key == "vabanque-start-quiz"
    )
    start_button.click().run()

    assert not app.exception
    assert sent_commands[-1][0] == "START_GAME"
    quiz_categories = sent_commands[-1][1]["quiz_categories"]
    assert len(quiz_categories) == 6
    assert quiz_categories[0]["questions"][0] == {
        "clue": "Inventory clue 1-1",
        "answer": "Inventory answer 1-1",
    }
    assert state_box[0].status == "active"
    assert [
        button.label
        for button in app.button
        if button.key and button.key.startswith("vabanque-category-")
    ] == [f"Inventory Category {number}" for number in range(1, 7)]

    state_box[0] = replace(
        state_box[0],
        used_question_ids=tuple(
            f"round_1_category_{category}_question_{question}"
            for category in range(1, 7)
            for question in range(1, 6)
        ),
    )
    app.run()
    assert tuple(app.multiselect[0].options) == tuple(
        f"Inventory Category {number} (Test hierarchy) - inventory #{number}"
        for number in range(7, 13)
    )
    assert not any(
        button.key == "vabanque-start-next-round" for button in app.button
    )

    app.multiselect[0].set_value([7, 8, 9, 10, 11, 12]).run()
    next_round_button = next(
        button
        for button in app.button
        if button.key == "vabanque-start-next-round"
    )
    next_round_button.click().run()
    assert state_box[0].current_round == 2
    assert tuple(
        category.source_record_id for category in state_box[0].quiz_categories
    ) == (7, 8, 9, 10, 11, 12)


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
    monkeypatch.setattr(
        ui,
        "load_saved_categories",
        lambda: _saved_category_records(),
    )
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

    assert app.multiselect[0].label == "Select exactly 6 categories"
    assert not any(button.label == "Start Quiz" for button in app.button)
    scale_slider = next(
        slider
        for slider in app.slider
        if slider.key == "vabanque-controller-scale-slider"
    )
    assert scale_slider.value == 85
