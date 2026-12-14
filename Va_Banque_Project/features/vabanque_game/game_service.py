from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
import time
from typing import Any

from features.vabanque_game.repository import (
    CommandResult,
    GameRepository,
)
from features.vabanque_game.state import GameState


EventPublisher = Callable[[dict[str, Any]], Awaitable[None]]


class GameService:
    def __init__(
        self,
        repository: GameRepository,
        publish_event: EventPublisher,
    ) -> None:
        self.repository = repository
        self.publish_event = publish_event
        self._command_lock = asyncio.Lock()
        self._timer_task: asyncio.Task[None] | None = None

    async def initialize(self, app_run_id: str | None = None) -> GameState:
        game_state = self.repository.initialize(app_run_id)
        self._schedule_timer(game_state)
        return game_state

    async def load_state(self) -> GameState:
        return self.repository.load_state()

    async def execute(
        self,
        command_id: str,
        command_type: str,
        payload: dict[str, Any],
    ) -> CommandResult:
        async with self._command_lock:
            result = self.repository.apply_command(
                command_id,
                command_type,
                payload,
            )
            if result.event is not None and not result.duplicate:
                await self.publish_event(result.event.to_dict())
            self._schedule_timer(result.state)
            return result

    async def shutdown(self) -> None:
        timer_task = self._timer_task
        self._timer_task = None
        if timer_task is not None:
            timer_task.cancel()
            try:
                await timer_task
            except asyncio.CancelledError:
                pass

    def _schedule_timer(self, game_state: GameState) -> None:
        current_task = asyncio.current_task()
        if self._timer_task is not None and self._timer_task is not current_task:
            self._timer_task.cancel()
            self._timer_task = None

        if (
            game_state.timer_deadline is None
            or game_state.sound_event_id is None
        ):
            return
        self._timer_task = asyncio.create_task(
            self._expire_timer(
                game_state.timer_deadline,
                game_state.sound_event_id,
            )
        )

    async def _expire_timer(
        self,
        deadline: float,
        sound_event_id: str,
    ) -> None:
        try:
            await asyncio.sleep(max(0.0, deadline - time.time()))
        except asyncio.CancelledError:
            return
        await self.execute(
            f"timer:{sound_event_id}",
            "TIMER_EXPIRED",
            {"sound_event_id": sound_event_id},
        )
