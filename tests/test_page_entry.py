"""Verify the proposed draft entry report without connecting to a handset."""

import asyncio
from contextlib import nullcontext
from copy import deepcopy
from hashlib import sha256
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock

from homeassistant.core import HomeAssistant

from custom_components.ununiversal_remote.menu_draft import (
    DEFAULT_DRAFT, compose_layout, preview_draft, validate_draft,
)
from custom_components.ununiversal_remote.page_entry import ENTRY, PREFIX, PageEntrySession
from custom_components.ununiversal_remote.remote import Remote
from custom_components.ununiversal_remote.stock import STOCK_HANDHELD_MODE

ACTION = {"kind": "script", "target": "script.fixture_action"}


def draft_with_action():
    draft = deepcopy(DEFAULT_DRAFT)
    draft["pages"]["2"]["on_entry"] = ACTION.copy()
    return draft


def digest(draft):
    return sha256(compose_layout(validate_draft(draft))).hexdigest()


def report(sequence=1, *, page=2, cause=1, generation=3):
    return PREFIX + ENTRY.pack(page, cause, generation, sequence)


class DraftEntry(unittest.IsolatedAsyncioTestCase):
    def test_action_is_host_only_and_preview_requires_an_explicit_link(self):
        draft = draft_with_action()
        self.assertEqual(digest(draft), digest(DEFAULT_DRAFT))
        self.assertNotIn(b"on_entry", compose_layout(validate_draft(draft)))
        state = SimpleNamespace(state="off", attributes={})
        def preview(page, key):
            return preview_draft(validate_draft(draft), page, key, lambda _: state, "°F")
        self.assertEqual(preview(1, "soft_1")["entry_action"]["target"], ACTION["target"])
        self.assertIsNone(preview(2, None)["entry_action"])
        self.assertIsNone(preview(2, "soft_4")["entry_action"])
        draft["pages"]["2"]["controls"]["soft_1"] = {"label": "TV", "link": 2}
        self.assertIsNone(preview(2, "soft_1")["entry_action"])
        draft["pages"]["2"]["on_entry"] = {"kind": "heat_up", "target": "climate.home"}
        with self.assertRaisesRegex(ValueError, "unknown kind"):
            validate_draft(draft)

    async def test_exact_page_cause_generation_sequence_and_link_required(self):
        draft, link = draft_with_action(), object()
        draft["pages"]["5"] = {"title": "Orphan", "mode": "menu", "controls": {}, "on_entry": ACTION}
        draft["next_page_id"] = 6
        effect = AsyncMock()
        saved = {"draft": draft, "revision": 1}
        session = PageEntrySession(link, saved, 3, digest(draft), lambda active: active is link, effect,
                                   locked_snapshot=lambda: nullcontext(saved))
        for frame in (report(0), report(page=250), report(page=5), report(cause=0), report(generation=2),
                      report()[:-1], report()[:7] + b"\x02" + report()[8:]):
            self.assertFalse(await session.receive(link, frame))
        self.assertFalse(await session.receive(object(), report()))
        self.assertTrue(await session.receive(link, report(page=1)))
        effect.assert_not_awaited()
        self.assertFalse(await session.receive(link, report()))
        self.assertTrue(await session.receive(link, report(2)))
        self.assertFalse(await session.receive(link, report(2)))
        self.assertTrue(await session.receive(link, report(3)))
        self.assertEqual(effect.await_count, 2)
        effect.assert_awaited_with(ACTION)

    def make_remote(self, link):
        home = TemporaryDirectory()
        self.addCleanup(home.cleanup)
        remote = Remote(HomeAssistant(home.name), SimpleNamespace(
            entry_id="draft-entry-fixture", data={"remote_id": "fixture"},
            options={"ble_mode": STOCK_HANDHELD_MODE, "ble_address": "AA:BB:CC:DD:EE:FF"},
        ))
        remote.ble = SimpleNamespace(active=link)
        remote.ble.is_active = lambda candidate: candidate is not None and candidate is remote.ble.active
        return remote

    async def test_replacement_requires_new_ack_and_disposes_queued_action(self):
        draft, link = draft_with_action(), object()
        remote = self.make_remote(link)
        revision = (await remote.drafts.save(draft, 0))["revision"]
        started, release = asyncio.Event(), asyncio.Event()

        async def handler(_):
            started.set()
            await release.wait()

        remote._run_effect = AsyncMock(side_effect=handler)
        preceding = await remote.make_page_entry_session(link, revision, 3, digest(draft))
        async with asyncio.timeout(2):
            active = asyncio.create_task(preceding.receive(link, report()))
            await started.wait()
            queued = asyncio.create_task(preceding.receive(link, report(2)))
            await asyncio.sleep(0)
            with self.assertRaisesRegex(ValueError, "newer acknowledged"):
                await remote.make_page_entry_session(link, revision, 3, digest(draft))
            with self.assertRaisesRegex(ValueError, "acknowledged draft"):
                await remote.make_page_entry_session(link, revision, 4, "0" * 64)
            latest = await remote.make_page_entry_session(link, revision, 4, digest(draft))
            release.set()
            self.assertTrue(await active)
            self.assertFalse(await queued)
            self.assertFalse(await latest.receive(link, report(3)))
            self.assertTrue(await latest.receive(link, report(generation=4)))
        self.assertEqual(remote._run_effect.await_count, 2)

    async def test_binding_only_save_retires_ack_and_queued_entry(self):
        link = object()
        remote = self.make_remote(link)
        draft = draft_with_action()
        saved = await remote.drafts.save(draft, 0)
        layout = digest(draft)
        started, release = asyncio.Event(), asyncio.Event()
        calls = []

        async def run_original(call):
            calls.append(call.service)
            started.set()
            await release.wait()

        async def run_new(call):
            calls.append(call.service)

        remote.hass.states.async_set("script.fixture_action", "off")
        remote.hass.states.async_set("script.fixture_new", "off")
        remote.hass.services.async_register("script", "fixture_action", run_original)
        remote.hass.services.async_register("script", "fixture_new", run_new)

        first = await remote.make_page_entry_session(link, saved["revision"], 3, layout)
        self.assertEqual(remote.authored_status(saved["revision"])["acknowledged_revision"], saved["revision"])
        async with asyncio.timeout(2):
            active = asyncio.create_task(first.receive(link, report()))
            await started.wait()
            queued = asyncio.create_task(first.receive(link, report(2)))
            await asyncio.sleep(0)
            updated = deepcopy(saved["draft"])
            updated["pages"]["2"]["on_entry"]["target"] = "script.fixture_new"
            latest = await remote.drafts.save(updated, saved["revision"])
            self.assertEqual(digest(latest["draft"]), layout)
            self.assertIsNone(remote.authored_status(latest["revision"])["acknowledged_revision"])
            with self.assertRaisesRegex(ValueError, "current saved draft"):
                await remote.make_page_entry_session(link, saved["revision"], 4, layout)
            with self.assertRaisesRegex(ValueError, "newer acknowledged"):
                await remote.make_page_entry_session(link, latest["revision"], 3, layout)
            new = await remote.make_page_entry_session(link, latest["revision"], 4, layout)
            self.assertFalse(await new.receive(link, report(3)))
            release.set()
            self.assertTrue(await active)
            self.assertFalse(await queued)
            self.assertTrue(await new.receive(link, report(generation=4)))
        self.assertEqual(calls, ["fixture_action", "fixture_new"])

    async def test_ack_and_queued_entry_cannot_cross_a_reconnect(self):
        old, new = object(), object()
        remote = self.make_remote(old)
        draft = draft_with_action()
        revision = (await remote.drafts.save(draft, 0))["revision"]
        layout = digest(draft)
        started, release = asyncio.Event(), asyncio.Event()

        async def handler(_):
            started.set()
            await release.wait()

        remote._run_effect = AsyncMock(side_effect=handler)
        first = await remote.make_page_entry_session(old, revision, 3, layout)
        async with asyncio.timeout(2):
            active = asyncio.create_task(first.receive(old, report()))
            await started.wait()
            queued = asyncio.create_task(first.receive(old, report(2)))
            await asyncio.sleep(0)
            async with remote.drafts.locked_snapshot():
                ack = asyncio.create_task(remote.make_page_entry_session(old, revision, 4, layout))
                await asyncio.sleep(0)
                self.assertFalse(ack.done())
                remote.ble.active = new
            self.assertIsNone(await ack)
            connected = remote.authored_status(revision)
            self.assertTrue(connected["connected"])
            self.assertIsNone(connected["acknowledged_revision"])
            latest = await remote.make_page_entry_session(new, revision, 3, layout)
            self.assertFalse(await latest.receive(old, report()))
            release.set()
            self.assertTrue(await active)
            self.assertFalse(await queued)
            self.assertTrue(await latest.receive(new, report()))
        self.assertEqual(remote._run_effect.await_count, 2)
