import asyncio
from typing import Optional, Set
from loguru import logger
from fastapi import WebSocket


class OrbStateBroadcaster:
    def __init__(self):
        self._clients: Set[WebSocket] = set()
        self._current_state: str = 'idle'
        self._loop: Optional[asyncio.AbstractEventLoop] = None

    def set_event_loop(self, loop: Optional[asyncio.AbstractEventLoop]) -> None:
        """Captures the main FastAPI event loop so worker threads can safely broadcast orb states."""
        self._loop = loop

    def register(self, ws: WebSocket):
        self._clients.add(ws)
        if self._loop is None:
            try:
                self._loop = asyncio.get_running_loop()
            except RuntimeError:
                pass
        logger.debug(f"OrbState: Client registered. Total: {len(self._clients)}")
    
    def unregister(self, ws: WebSocket):
        self._clients.discard(ws)
        logger.debug(f"OrbState: Client unregistered. Total: {len(self._clients)}")
    
    async def emit(self, state: str):
        self._current_state = state
        dead = set()
        for ws in list(self._clients):
            try:
                await ws.send_json({"type": "orb_state", "state": state})
            except Exception:
                dead.add(ws)
        self._clients -= dead

    def set_state(self, state: str):
        """Thread-safe synchronous helper to update current_state and broadcast onto the FastAPI loop."""
        self._current_state = state
        target_loop = self._loop
        if target_loop and target_loop.is_running():
            try:
                running_loop = asyncio.get_running_loop()
            except RuntimeError:
                running_loop = None

            if running_loop is target_loop:
                target_loop.create_task(self.emit(state))
            else:
                asyncio.run_coroutine_threadsafe(self.emit(state), target_loop)
            return

        try:
            loop = asyncio.get_running_loop()
            if loop.is_running():
                loop.create_task(self.emit(state))
        except RuntimeError:
            pass
    
    @property
    def current_state(self) -> str:
        return self._current_state

orb_broadcaster = OrbStateBroadcaster()
