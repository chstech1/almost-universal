"""Isolated host dispatcher for a proposed draft page-entry report."""

import asyncio
from hashlib import sha256
import logging
from struct import Struct

from homeassistant.exceptions import HomeAssistantError

from .menu_draft import compose_layout, describe_flow, validate_draft

PREFIX = b"\x7e\0\0\0UR\x01\x10"
ENTRY = Struct("<BBII")
EXPLICIT_OPEN = 1
MAX_PENDING = 16

LOGGER = logging.getLogger(__name__)


class PageEntrySession:
    """One acknowledged draft on one verified connection activation."""

    def __init__(self, activation, saved, generation, layout_sha256, is_active, run_effect, *, locked_snapshot):
        draft = validate_draft(saved["draft"])
        flow = describe_flow(draft)
        if (type(generation) is not int or not 1 <= generation <= 0xFFFFFFFF
                or sha256(compose_layout(draft, flow)).hexdigest() != layout_sha256):
            raise ValueError("Page entry requires an acknowledged draft generation and layout.")
        self.activation = activation
        self.revision = saved["revision"]
        self.generation = generation
        self._locked_snapshot = locked_snapshot
        self._pages = {str(page): draft["pages"][str(page)] for page in flow["reachable"]}
        self._is_active = is_active
        self._run_effect = run_effect
        self._last_sequence = 0
        self._closed = False
        self._pending = 0
        self._dispatch = asyncio.Lock()

    def close(self):
        self._closed = True

    @property
    def active(self):
        return not self._closed and self._is_active(self.activation)

    async def receive(self, activation, payload):
        if (activation is not self.activation or not self.active or not isinstance(payload, (bytes, bytearray))
                or len(payload) != len(PREFIX) + ENTRY.size or not payload.startswith(PREFIX)):
            return False
        page, cause, generation, sequence = ENTRY.unpack_from(payload, len(PREFIX))
        screen = self._pages.get(str(page))
        if (screen is None or cause != EXPLICIT_OPEN or generation != self.generation
                or sequence <= self._last_sequence):
            return False
        self._last_sequence = sequence
        if (action := screen.get("on_entry")) is None:
            return True
        if self._pending >= MAX_PENDING:
            return False
        self._pending += 1
        try:
            async with self._dispatch:
                if not self.active:
                    return False
                try:
                    async with self._locked_snapshot() as saved:
                        if saved["revision"] != self.revision:
                            return False
                    if not self.active:
                        return False
                    await self._run_effect(action)
                except (HomeAssistantError, OSError, ValueError, TimeoutError) as error:
                    LOGGER.warning("Remote page-entry action failed: %s", error)
                    return False
                return True
        finally:
            self._pending -= 1
