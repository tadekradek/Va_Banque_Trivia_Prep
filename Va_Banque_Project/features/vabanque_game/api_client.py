from __future__ import annotations

from dataclasses import dataclass
import os
from typing import Any
from uuid import uuid4

import requests

from features.vabanque_game.state import GameState, game_state_from_dict


API_BASE_URL = os.getenv(
    "VABANQUE_API_URL",
    "http://127.0.0.1:8765",
).rstrip("/")
HOST_TOKEN = os.getenv("VABANQUE_HOST_TOKEN", "")
DISPLAY_BASE_URL = os.getenv(
    "VABANQUE_DISPLAY_BASE_URL",
    "http://localhost:8765",
).rstrip("/")
REQUEST_TIMEOUT_SECONDS = 2.0


class GameAPIError(RuntimeError):
    pass


class CommandRejected(GameAPIError):
    pass


class BackendUnavailable(GameAPIError):
    pass


@dataclass(frozen=True)
class CommandReceipt:
    state: GameState
    event_type: str | None
    duplicate: bool


def load_game_state() -> GameState:
    response = _request("GET", "/api/state")
    return _state_from_response(response)


def send_command(
    command_type: str,
    payload: dict[str, Any] | None = None,
) -> CommandReceipt:
    command_id = str(uuid4())
    body = {
        "command_id": command_id,
        "type": command_type,
        "payload": payload or {},
    }
    response: dict[str, Any] | None = None
    last_error: BackendUnavailable | None = None
    for attempt in range(2):
        try:
            response = _request("POST", "/api/commands", json=body)
            break
        except BackendUnavailable as error:
            last_error = error
            if attempt == 1:
                raise BackendUnavailable(
                    "The game backend did not confirm the command."
                ) from error
    if response is None:
        raise GameAPIError("The game backend returned no command response.") from last_error

    if not bool(response.get("accepted")):
        raise CommandRejected("The backend rejected the command as outdated.")
    event = response.get("event")
    event_type = (
        str(event["type"])
        if isinstance(event, dict) and event.get("type") is not None
        else None
    )
    return CommandReceipt(
        state=_state_from_response(response.get("state")),
        event_type=event_type,
        duplicate=bool(response.get("duplicate")),
    )


def _request(
    method: str,
    path: str,
    *,
    json: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if not HOST_TOKEN:
        raise GameAPIError(
            "The host token is unavailable. Restart the app with app_run.py."
        )
    try:
        response = requests.request(
            method,
            f"{API_BASE_URL}{path}",
            headers={"Authorization": f"Bearer {HOST_TOKEN}"},
            json=json,
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
    except requests.RequestException as error:
        raise BackendUnavailable(
            f"Could not connect to the Vabanque backend at {API_BASE_URL}."
        ) from error
    if response.status_code == 409:
        detail = _response_detail(response)
        raise CommandRejected(detail)
    if not response.ok:
        detail = _response_detail(response)
        raise GameAPIError(
            f"Vabanque backend returned HTTP {response.status_code}: {detail}"
        )
    try:
        result = response.json()
    except requests.JSONDecodeError as error:
        raise GameAPIError("The Vabanque backend returned invalid JSON.") from error
    if not isinstance(result, dict):
        raise GameAPIError("The Vabanque backend response must be an object.")
    return result


def _response_detail(response: requests.Response) -> str:
    try:
        body = response.json()
    except requests.JSONDecodeError:
        return response.text or "No error details were returned."
    if isinstance(body, dict) and body.get("detail") is not None:
        return str(body["detail"])
    return response.text or "No error details were returned."


def _state_from_response(value: Any) -> GameState:
    if not isinstance(value, dict):
        raise GameAPIError("The Vabanque backend returned no game state.")
    try:
        return game_state_from_dict(value)
    except (KeyError, TypeError, ValueError) as error:
        raise GameAPIError("The Vabanque backend returned invalid game state.") from error
