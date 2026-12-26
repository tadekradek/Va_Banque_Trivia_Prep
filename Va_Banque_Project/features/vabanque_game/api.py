from __future__ import annotations

from contextlib import asynccontextmanager
import logging
import os
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException, WebSocket
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from starlette.websockets import WebSocketDisconnect

from features.vabanque_game.commands import InvalidGameCommand
from features.vabanque_game.game_service import GameService
from features.vabanque_game.repository import (
    GameEvent,
    SQLiteGameRepository,
)
from features.vabanque_game.state import game_state_to_dict
from shared.config import PROJECT_DIR


LOGGER = logging.getLogger(__name__)
FEATURE_DIR = Path(__file__).resolve().parent
DISPLAY_DIR = FEATURE_DIR / "displays"
load_dotenv(PROJECT_DIR / ".env")
load_dotenv(PROJECT_DIR.parent / ".env")


def _websocket_safe_state(state: dict[str, Any]) -> dict[str, Any]:
    safe_state = dict(state)
    safe_state.pop("answer_text", None)
    safe_state["answer_revealed"] = False
    if not safe_state.get("question_revealed"):
        safe_state["question_text"] = ""

    selected_question = safe_state.get("selected_question")
    if isinstance(selected_question, dict):
        selected_question = dict(selected_question)
        selected_question.pop("answer_text", None)
        selected_question.pop("question_text", None)
        safe_state["selected_question"] = selected_question

    for key in ("quiz_categories", "round_2_categories"):
        categories = safe_state.get(key)
        if isinstance(categories, list):
            safe_state[key] = [
                {
                    field: value
                    for field, value in category.items()
                    if field != "questions"
                }
                if isinstance(category, dict)
                else category
                for category in categories
            ]
    final_category = safe_state.get("final_category")
    if isinstance(final_category, dict):
        safe_state["final_category"] = {
            key: value
            for key, value in final_category.items()
            if key != "questions"
        }
    return safe_state


class HostCommand(BaseModel):
    model_config = ConfigDict(extra="forbid")

    command_id: UUID = Field(default_factory=uuid4)
    type: str
    payload: dict[str, Any] = Field(default_factory=dict)


class DisplayConnections:
    def __init__(self) -> None:
        self._connections: dict[str, set[WebSocket]] = {
            "question": set(),
            "scoreboard": set(),
            "animation": set(),
            "controller": set(),
        }

    async def connect(self, display: str, websocket: WebSocket) -> None:
        await websocket.accept()
        self._connections[display].add(websocket)
        game_state = await game_service.load_state()
        sync_event = GameEvent(
            event_id=uuid4().hex,
            state_version=game_state.state_version,
            event_type="STATE_SYNC",
            command_id=None,
            payload={
                "state": _websocket_safe_state(
                    game_state_to_dict(game_state)
                )
            },
        )
        try:
            await websocket.send_json(sync_event.to_dict())
        except (WebSocketDisconnect, RuntimeError, OSError):
            self.disconnect(display, websocket)

    def disconnect(self, display: str, websocket: WebSocket) -> None:
        self._connections[display].discard(websocket)

    async def publish(self, event: dict[str, Any]) -> None:
        event_payload = event.get("payload")
        event_state = (
            event_payload.get("state")
            if isinstance(event_payload, dict)
            else None
        )
        websocket_event = event
        if isinstance(event_state, dict):
            websocket_event = {
                **event,
                "payload": {
                    **event_payload,
                    "state": _websocket_safe_state(event_state),
                },
            }

        for display, connections in self._connections.items():
            for websocket in tuple(connections):
                try:
                    await websocket.send_json(websocket_event)
                except (WebSocketDisconnect, RuntimeError, OSError) as error:
                    self.disconnect(display, websocket)
                    LOGGER.info("Removed disconnected %s display: %s", display, error)


connections = DisplayConnections()
repository = SQLiteGameRepository()
game_service = GameService(repository, connections.publish)


@asynccontextmanager
async def lifespan(_: FastAPI):
    await game_service.initialize(os.getenv("VABANQUE_APP_RUN_ID"))
    try:
        yield
    finally:
        await game_service.shutdown()


app = FastAPI(title="Vabanque Game API", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=DISPLAY_DIR), name="static")


def require_host(authorization: str | None = Header(default=None)) -> None:
    expected_token = os.getenv("VABANQUE_HOST_TOKEN", "")
    if not expected_token:
        raise HTTPException(
            status_code=503,
            detail="The host API token has not been configured.",
        )
    if authorization != f"Bearer {expected_token}":
        raise HTTPException(status_code=401, detail="Host authorization required.")


@app.get("/", include_in_schema=False)
async def root() -> RedirectResponse:
    return RedirectResponse("/display/question")


@app.get("/health")
async def health() -> dict[str, str]:
    return {
        "status": "ok",
        "app_run_id": os.getenv("VABANQUE_APP_RUN_ID", ""),
    }


@app.get("/api/state", dependencies=[Depends(require_host)])
async def get_state() -> dict[str, Any]:
    return game_state_to_dict(await game_service.load_state())


@app.post("/api/commands", dependencies=[Depends(require_host)])
async def execute_command(command: HostCommand) -> dict[str, Any]:
    try:
        result = await game_service.execute(
            str(command.command_id),
            command.type,
            command.payload,
        )
    except InvalidGameCommand as error:
        raise HTTPException(status_code=409, detail=str(error)) from error

    return {
        "accepted": result.event is not None or result.duplicate,
        "duplicate": result.duplicate,
        "event": result.event.to_dict() if result.event else None,
        "state": game_state_to_dict(result.state),
    }


@app.get("/display/question", response_class=FileResponse)
async def question_display() -> FileResponse:
    return FileResponse(
        DISPLAY_DIR / "question.html",
        headers={"Cache-Control": "no-store"},
    )


@app.get("/display/scoreboard", response_class=FileResponse)
async def scoreboard_display() -> FileResponse:
    return FileResponse(DISPLAY_DIR / "scoreboard.html")


@app.get("/display/animation", response_class=FileResponse)
async def animation_display() -> FileResponse:
    return FileResponse(
        DISPLAY_DIR / "animation.html",
        headers={"Cache-Control": "no-store"},
    )


@app.websocket("/ws/{display}")
async def display_websocket(websocket: WebSocket, display: str) -> None:
    if display not in {"question", "scoreboard", "animation", "controller"}:
        await websocket.close(code=1008, reason="Unknown Vabanque display.")
        return
    await connections.connect(display, websocket)
    try:
        while True:
            try:
                message = await websocket.receive_json()
            except ValueError:
                await websocket.close(
                    code=1003,
                    reason="Buzzer input must contain valid JSON.",
                )
                return
            if display in {"scoreboard", "animation"}:
                await websocket.close(
                    code=1008,
                    reason="This Vabanque display is read-only.",
                )
                return
            if (
                not isinstance(message, dict)
                or message.get("type") != "buzz"
                or not isinstance(message.get("key"), str)
            ):
                await websocket.close(
                    code=1008,
                    reason="Only valid buzzer input is accepted.",
                )
                return
            try:
                await game_service.execute(
                    uuid4().hex,
                    "SUBMIT_BUZZ",
                    {"key": message["key"]},
                )
            except InvalidGameCommand as error:
                await websocket.send_json(
                    {"type": "BUZZ_REJECTED", "reason": str(error)}
                )
    except WebSocketDisconnect:
        pass
    finally:
        connections.disconnect(display, websocket)
