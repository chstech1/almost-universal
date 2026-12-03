"""Exercise draft storage, validation, and preview with isolated Home Assistant state."""

import asyncio
from base64 import b64decode
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import MappingProxyType, SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from homeassistant.components.climate import ClimateEntityFeature
from homeassistant.components.cover import CoverEntityFeature
from homeassistant.components.fan import FanEntityFeature
from homeassistant.components.media_player import MediaPlayerEntityFeature
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Context, HomeAssistant, State
from homeassistant.exceptions import Unauthorized
from homeassistant.helpers.storage import Store
from voluptuous import Invalid

import custom_components.ununiversal_remote as integration
from custom_components.ununiversal_remote.authored_actions import authored_actions
from custom_components.ununiversal_remote.menu import DOMAIN, SAMPLE_MENU
from custom_components.ununiversal_remote.menu_draft import (
    BUILTIN_THEMES, DEFAULT_DRAFT, MAX_LAYOUT, DraftStore, compile_summary, compose_layout, plan_action,
    preview_draft, validate_draft,
)
from custom_components.ununiversal_remote.page_templates import template_page
from custom_components.ununiversal_remote.stock import HANDHELD_SAMPLE, STOCK_HANDHELD_MODE


def action(kind, target, label=None):
    return {**({"label": label} if label else {}), "action": {"kind": kind, "target": target}}


def field(kind, target, label):
    return {"kind": kind, "target": target, "label": label}


def item_draft():
    draft = deepcopy(DEFAULT_DRAFT)
    draft["version"] = 2
    for page in draft["pages"].values():
        page.update(dpad="device" if page.pop("mode") == "device" else "none",
                    layout="tiles", items=[], next_item_id=1)
    return draft


class DraftValidation(unittest.TestCase):
    def test_physical_music_and_favorites_share_the_same_signed_commands(self):
        media = MediaPlayerEntityFeature
        player = State("media_player.room", "playing", {"supported_features":
            media.PLAY | media.PAUSE | media.NEXT_TRACK | media.PREVIOUS_TRACK | media.VOLUME_STEP | media.VOLUME_MUTE})
        page = template_page("music", {"player": player.entity_id}, lambda _: player, physical=True)
        self.assertEqual({key: page["controls"][key]["action"]["kind"] for key in
                          ("left", "right", "ok", "volume_up", "mute")},
                         {"left": "media_previous", "right": "media_next", "ok": "media_play_pause",
                          "volume_up": "volume_up", "mute": "mute_toggle"})
        self.assertEqual(page["fields"], {})
        page["controls"]["ok"]["color"] = "#348AD4"
        draft = item_draft()
        draft["version"] = 5
        draft["pages"]["2"] = page
        draft["pages"]["1"].update(dpad="cursor", controls={}, next_item_id=5, items=[
            {"id": 1, "label": "Music", "link": 2}, {"id": 2, "label": "Lights", "link": 3},
            {"id": 3, "label": "Temp", "link": 4}, {"id": 4, "label": "Other"},
        ])
        draft["favorites_enabled"] = True
        draft["favorites"] = ["2:ok", "2:left", "2:right", "2:volume_up", "2:mute", "2:none"]
        saved = validate_draft(draft)
        flow, layout = compile_summary(saved)
        package = json.loads(layout)
        self.assertEqual(len(package["pages"]["1"]["items"]), 5)
        favorites = package["pages"]["255"]
        self.assertEqual((favorites["layout"], len(favorites["items"])), ("list", 5))
        self.assertEqual(favorites["items"][0]["color"], "#348ad4")
        actions = authored_actions(saved, flow["reachable"])
        self.assertEqual(actions[(0x11, 255, 1)], actions[(0x12, 2, 11)])
        self.assertEqual(actions[(0x11, 255, 5)], actions[(0x12, 2, 15)])
        self.assertNotIn(player.entity_id.encode(), layout)

    def test_themes_compile_only_referenced_palettes_and_leave_legacy_bytes_exact(self):
        draft = item_draft()
        draft["version"] = 3
        draft["pages"]["5"] = {"title": "Unreachable", "layout": "tiles", "dpad": "none",
                               "items": [], "next_item_id": 1}
        draft["next_page_id"] = 6
        original = compose_layout(validate_draft(draft))
        draft["version"] = 4
        draft["themes"] = {
            "custom-1": deepcopy(BUILTIN_THEMES["forest"]),
            "custom-2": deepcopy(BUILTIN_THEMES["paper"]),
        }
        draft["pages"]["5"]["theme"] = "custom-2"
        summary, layout = compile_summary(validate_draft(draft))
        self.assertEqual(summary["layout_version"], 3)
        self.assertEqual(layout, original)
        draft["pages"]["2"]["theme"] = draft["pages"]["3"]["theme"] = "glacier"
        draft["default_theme"] = "custom-1"
        draft["themes"]["custom-1"]["colors"]["focus"] = "#A0D689"
        canonical = validate_draft(draft)
        self.assertEqual(validate_draft(json.loads(json.dumps(canonical))), canonical)
        exported = compose_layout(canonical)
        package = json.loads(exported)
        self.assertEqual(package["version"], 4)
        self.assertEqual(package["entry"], 1)
        self.assertEqual(set(package["pages"]), {"1", "2", "3", "4"})
        self.assertNotIn("theme", package["pages"]["1"])
        self.assertEqual(package["pages"]["2"]["theme"], "glacier")
        self.assertEqual(package["pages"]["3"]["theme"], "glacier")
        self.assertEqual(package["default_theme"], "custom-1")
        self.assertEqual(package["themes"], {
            "glacier": BUILTIN_THEMES["glacier"]["colors"], "custom-1": BUILTIN_THEMES["forest"]["colors"],
        })
        draft["themes"]["custom-1"]["name"] = "New name"
        self.assertEqual(compose_layout(validate_draft(draft)), exported)
        draft["themes"]["custom-1"]["colors"]["line"] = "#405040"
        self.assertNotEqual(compose_layout(validate_draft(draft)), exported)

    def test_unknown_themes_and_unreadable_or_invalid_palettes_are_rejected(self):
        draft = item_draft()
        draft["version"] = 4
        draft["themes"] = {f"custom-{i}": deepcopy(theme)
                           for i, theme in enumerate(BUILTIN_THEMES.values(), 1)}
        self.assertEqual(len(validate_draft(draft)["themes"]), 10)
        draft["pages"]["1"]["theme"] = ["glacier"]
        with self.assertRaisesRegex(ValueError, "unknown theme"):
            validate_draft(draft)
        draft["pages"]["1"]["theme"] = "custom-1"
        palette = draft["themes"]["custom-1"]["colors"]
        for color, error in (("red", "opaque hex"), ("#121716", "contrast")):
            palette["text"] = color
            with self.assertRaisesRegex(ValueError, error):
                validate_draft(draft)

    def test_flow_positions_are_optional_and_bounded_to_existing_pages(self):
        draft = deepcopy(DEFAULT_DRAFT)
        original = validate_draft(draft)
        self.assertEqual(validate_draft({**draft, "flow_positions": {}}), original)
        draft["flow_positions"] = {"1": {"x": 0, "y": 4096}, "3": {"x": 91, "y": 420}}
        self.assertEqual(validate_draft(draft)["flow_positions"], draft["flow_positions"])
        self.assertEqual(compose_layout(validate_draft(draft)), compose_layout(original))
        for positions in (
            None, [], {"8": {"x": 0, "y": 0}}, {"1": {"x": 0}}, {"1": {"x": -1, "y": 0}},
            {"1": {"x": 0, "y": 4097}}, {"1": {"x": 0.5, "y": 0}},
            {"1": {"x": False, "y": 0}}, {"1": {"x": 0, "y": "0"}},
            {"1": {"x": 0, "y": 0, "zoom": 1}},
        ):
            with self.subTest(positions=positions), self.assertRaises(ValueError):
                validate_draft({**draft, "flow_positions": positions})

    def test_v3_icons_project_stable_ids_and_keep_legacy_packages_exact(self):
        self.assertEqual(sha256(compose_layout(validate_draft(DEFAULT_DRAFT))).hexdigest(),
                         "6007b13e1f4855edf3af552edef6fd4825378e05e6fd873609b3bfe7f4f4b4ff")
        candidate = item_draft()
        self.assertEqual(sha256(compose_layout(validate_draft(candidate))).hexdigest(),
                         "a67bb879114f3b087f0942833b0b19ddce1eb71dfbb531e6a57e13227dab3098")
        page = candidate["pages"]["1"]
        page.update(icon="house", presentation="climate", dpad="cursor", next_item_id=2,
                    items=[{"id": 1, "label": "Adjust", "icon": "future-icon", **action("heat_up", "climate.fixture")}])
        page["controls"]["soft_1"]["icon"] = "tv"
        page["fields"] = {"1": {**field("room_temperature", "climate.fixture", "Room"), "icon": "thermometer"}}
        with self.assertRaises(ValueError):
            validate_draft(candidate)
        candidate["version"] = 3
        canonical = validate_draft(candidate)
        layout = compose_layout(canonical)
        home = json.loads(layout)["pages"]["1"]
        self.assertEqual((home["icon"], home["presentation"]), ("house", "climate"))
        self.assertEqual(home["items"][0], {"id": 1, "label": "Adjust", "icon": "future-icon", "action": True})
        self.assertEqual(home["fields"]["1"]["icon"], "thermometer")
        self.assertEqual(home["controls"]["soft_1"]["icon"], "tv")
        self.assertNotIn(b"climate.fixture", layout)
        self.assertNotIn(b"paths", layout)
        for icon in ("https://example.test/x.svg", "<svg>", "Too-long-" * 5, 12):
            page["icon"] = icon
            with self.assertRaisesRegex(ValueError, "icon ID"):
                validate_draft(candidate)
        page["icon"] = "house"
        page["presentation"] = "legacy"
        with self.assertRaisesRegex(ValueError, "unknown template"):
            validate_draft(candidate)

    def test_canonical_projection_contains_no_binding_and_keeps_layout_digest(self):
        raw = deepcopy(DEFAULT_DRAFT)
        raw["pages"]["2"]["controls"]["soft_1"] = action("script", "script.tv_power", "Power")
        raw["pages"]["2"]["fields"] = {"1": field("tv_power", "media_player.tv", "TV")}
        draft = validate_draft(raw)
        layout = compose_layout(draft)
        projected = json.loads(layout)
        self.assertEqual(projected["pages"]["2"]["controls"]["soft_1"], {"label": "Power", "action": True})
        self.assertEqual(projected["pages"]["2"]["fields"]["1"], {"label": "TV", "kind": "tv_power"})
        self.assertNotIn("next_page_id", projected)
        self.assertNotIn(b"script.", layout)
        self.assertNotIn(b"media_player.", layout)
        raw["pages"]["2"]["controls"]["soft_1"]["action"] = {"kind": "automation", "target": "automation.other"}
        raw["pages"]["2"]["fields"]["1"]["target"] = "media_player.alt_tv"
        raw["pages"] = dict(reversed(list(raw["pages"].items())))
        self.assertEqual(compose_layout(validate_draft(raw)), layout)
        raw["pages"]["2"]["title"] = "Theater"
        self.assertNotEqual(compose_layout(validate_draft(raw)), layout)

    def test_bad_versions_stale_links_slots_and_utf8_are_rejected(self):
        for updates in ({"version": True}, {"version": 2}, {"entry": 9}, {"entry": True}, {"next_page_id": 4},
                        {"extra": "unknown"}, {"pages": {}}, {"pages": {"01": {}}}):
            with self.subTest(updates=updates), self.assertRaises(ValueError):
                validate_draft({**DEFAULT_DRAFT, **updates})
        for bad in (
            {"title": "é" * 13}, {"title": "bad\nname"}, {"title": "bad\u202Ename"},
            {"controls": {"soft_1": {"label": "Invalid", "link": 256}}},
            {"controls": {"soft_1": {"label": "Multiple", "link": 2, "back": True}}},
            {"controls": {"left": {"link": 2}}}, {"controls": {"soft_5": {"label": "Invalid"}}},
            {"controls": {"soft_1": action("automation", "script.wrong", "Power")}},
            {"fields": {"5": field("room_temperature", "climate.home", "Room")}},
            {"fields": {"1": field("cover_position", "fan.office", "Blind")}},
        ):
            raw = deepcopy(DEFAULT_DRAFT)
            raw["pages"]["1"].update(bad)
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                validate_draft(raw)
        for key in ("on", "off", "wheel"):
            raw = deepcopy(DEFAULT_DRAFT)
            raw["pages"]["2"]["controls"][key] = action("script", "script.power")
            with self.assertRaises(ValueError):
                validate_draft(raw)

    def test_projection_size_cap(self):
        page = validate_draft(DEFAULT_DRAFT)["pages"]["2"]
        page["controls"] = {key: action("script", "script.power", "a" * 16)
                            for key in integration.DEVICE_KEYS}
        page["fields"] = {str(i): field("room_temperature", "climate.home", "a" * 16) for i in range(1, 5)}
        raw = {**DEFAULT_DRAFT, "entry": 1, "next_page_id": 17,
               "pages": {str(i): {**page, "controls": {**page["controls"], "soft_1": {
                   "label": "Next", "link": i % 16 + 1,
               }}} for i in range(1, 17)}}
        with self.assertRaisesRegex(ValueError, "8 KiB"):
            compose_layout(validate_draft(raw))

    def test_v2_requires_stable_bounded_items_and_one_behavior(self):
        draft = item_draft()
        home = draft["pages"]["1"]
        home.update(dpad="cursor", next_item_id=9)
        home["items"] = [{"id": 8, "label": "TV", "link": 2}, {"id": 4, "label": "Back", "back": True}]
        self.assertEqual([item["id"] for item in validate_draft(draft)["pages"]["1"]["items"]], [8, 4])
        for invalid in (
            {"next_item_id": 8}, {"dpad": "menu"}, {"layout": "grid"},
            {"items": [*home["items"], home["items"][0]]},
            {"items": [{"id": True, "label": "TV"}]},
            {"items": [{"id": 1, "label": "TV", "link": 2, "back": True}]},
            {"items": [{"id": 1, "label": "é" * 9}]},
            {"items": [{"id": i, "label": "Tile"} for i in range(1, 10)], "next_item_id": 10},
            {"controls": {"wheel": action("script", "script.fixture")}},
        ):
            candidate = deepcopy(draft)
            candidate["pages"]["1"].update(invalid)
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                validate_draft(candidate)

    def test_model_keeps_old_activation_on_partial_or_corrupt_transfer(self):
        # A host-side model of the receiver boundary. No production sync handler exists.
        first = validate_draft(DEFAULT_DRAFT)
        updated = deepcopy(first)
        updated["pages"]["2"]["controls"]["soft_1"] = action("script", "script.first_power", "Power")
        updated = validate_draft(updated)
        old_layout, payload = compose_layout(first), compose_layout(updated)

        class Receiver:
            active = (1, old_layout)

            def commit(self, generation, chunks, expected):
                data = b"".join(chunks)
                if (generation <= self.active[0] or len(data) > MAX_LAYOUT
                        or sha256(data).hexdigest() != expected or data != payload):
                    return False
                self.active = generation, data
                return True

        receiver = Receiver()
        digest = sha256(payload).hexdigest()
        self.assertFalse(receiver.commit(2, [payload[:-1]], digest))
        self.assertFalse(receiver.commit(2, [payload[:-2], b"xx"], digest))
        self.assertEqual(receiver.active, (1, old_layout))
        self.assertTrue(receiver.commit(2, [payload[:80], payload[80:]], digest))
        self.assertEqual(receiver.active, (2, payload))
        self.assertFalse(receiver.commit(1, [payload], digest))

        # An action-only edit uses the same bytes and a different activation. One
        # press ID may be processed once in that activation, with no queued replay.
        updated["pages"]["2"]["controls"]["soft_1"]["action"]["target"] = "script.other_power"
        self.assertEqual(compose_layout(updated), payload)
        self.assertTrue(receiver.commit(3, [payload], digest))
        seen, calls = set(), []
        for generation, press_id in ((2, 10), (3, 10), (3, 10), (2, 11)):
            if generation == receiver.active[0] and press_id not in seen:
                seen.add(press_id)
                calls.append(updated["pages"]["2"]["controls"]["soft_1"]["action"]["target"])
        self.assertEqual(calls, ["script.other_power"])


class DraftIntegration(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.hass = HomeAssistant(directory.name)
        self.entry = ConfigEntry(
            title="Draft fixture", domain=DOMAIN, version=1, minor_version=1, source="user",
            entry_id="draft_fixture", unique_id=None, discovery_keys=MappingProxyType({}), subentries_data=(),
            data={"remote_id": "draft_fixture"},
            options={"ble_mode": STOCK_HANDHELD_MODE, "mqtt_enabled": False},
        )
        tv = deepcopy(HANDHELD_SAMPLE)
        tv["screens"]["tv"]["buttons"]["volume_up"] = {"effect": {"kind": "script", "target": "script.live_tv"}}
        self.base = {"menu": SAMPLE_MENU, "stock_menus": {STOCK_HANDHELD_MODE: tv}, "revision": 7}
        await Store(self.hass, 1, f"{DOMAIN}.{self.entry.entry_id}").async_save(self.base)
        for obj, name in ((integration.panel_custom, "async_register_panel"),
                          (integration.frontend, "async_remove_panel")):
            mock = patch.object(obj, name, return_value=None)
            mock.start()
            self.addCleanup(mock.stop)
        await integration.async_setup_entry(self.hass, self.entry)
        self.addAsyncCleanup(integration.async_unload_entry, self.hass, self.entry)
        self.remote = self.entry.runtime_data

    async def ws(self, command, user=True, subscriptions=None, **payload):
        result = asyncio.get_running_loop().create_future()
        conn = SimpleNamespace(user=SimpleNamespace(is_admin=user),
                               subscriptions=subscriptions if subscriptions is not None else {},
                               context=lambda _: Context(user_id="fixture-admin"),
                               send_result=lambda _, data: result.set_result(data),
                               send_error=lambda _, code, reason: result.set_result({"error": code, "message": reason}))
        handler = getattr(integration, command)
        message = {"id": 1, "type": f"{DOMAIN}/{command}", **payload}
        handler(self.hass, conn, handler._ws_schema(message) if handler._ws_schema else message)
        return await asyncio.wait_for(result, 7)

    async def test_flow_positions_reload_without_affecting_routes_or_older_saved_menu(self):
        draft = item_draft()
        draft["pages"]["2"]["controls"]["soft_3"] = {"label": "Return", "link": draft["entry"]}
        original = await self.ws("draft_compile", draft=draft, export=True)
        draft["flow_positions"] = {"1": {"x": 600, "y": 28}, "2": {"x": 95, "y": 485}}
        with_positions = await self.ws("draft_compile", draft=draft, export=True)
        self.assertEqual(with_positions, original)
        draft["pages"]["1"]["title"] = "Office"
        saved = await self.ws("draft_save", draft=draft, revision=0)
        reloaded = await DraftStore(self.hass, self.entry.entry_id).load()
        self.assertEqual(reloaded, saved)
        self.assertEqual(reloaded["draft"]["flow_positions"], draft["flow_positions"])
        stored = await self.remote.drafts._store.async_load()
        self.assertNotIn("flow_positions", stored["draft"])
        self.assertEqual(stored["flow_positions"], draft["flow_positions"])
        renamed = await self.ws("draft_compile", draft=reloaded["draft"], export=True)
        self.assertEqual(renamed["routes"], original["routes"])
        self.assertNotEqual(renamed["layout_sha256"], original["layout_sha256"])
        package = json.loads(b64decode(renamed["package"]))
        self.assertEqual(package["entry"], 1)
        self.assertEqual(package["pages"]["1"]["title"], "Office")
        self.assertEqual(package["pages"]["2"]["controls"]["soft_3"]["link"], 1)
        self.assertEqual(await self.remote.store.async_load(), self.base)

    async def test_theme_storage_keeps_a_legacy_readable_menu(self):
        draft = item_draft()
        draft["version"] = 4
        draft["pages"]["1"]["theme"] = "paper"
        draft["themes"] = {"custom-1": deepcopy(BUILTIN_THEMES["deep-ocean"])}
        draft["default_theme"] = "custom-1"
        draft["flow_positions"] = {"1": {"x": 28, "y": 42}}
        saved = await self.ws("draft_save", draft=draft, revision=0)
        reloaded = await DraftStore(self.hass, self.entry.entry_id).load()
        self.assertEqual(reloaded, saved)
        self.assertEqual(saved["draft"], validate_draft(draft))
        stored = await self.remote.drafts._store.async_load()
        self.assertEqual(stored["draft"]["version"], 3)
        self.assertNotIn("theme", stored["draft"]["pages"]["1"])
        self.assertNotIn("default_theme", stored["draft"])
        self.assertNotIn("themes", stored["draft"])
        self.assertEqual(stored["theme_settings"]["pages"], {"1": "paper"})
        self.assertEqual(stored["draft"], validate_draft(stored["draft"]))
        self.assertEqual(await self.remote.store.async_load(), self.base)

    async def test_flow_projects_cycles_reachable_pages_and_blocks_unresolved_routes(self):
        draft = deepcopy(DEFAULT_DRAFT)
        draft["pages"]["2"]["controls"]["soft_1"] = {"label": "Home", "link": 1}
        draft["pages"].update({
            "5": {"title": "Private orphan", "mode": "menu", "controls": {
                "soft_1": {"label": "Cycle", "link": 6},
                "soft_2": {"label": "Broken", "link": 99},
                "soft_3": action("script", "script.private_orphan", "Orphan action"),
            }, "on_entry": {"kind": "script", "target": "script.private_orphan"}},
            "6": {"title": "Unfinished", "mode": "menu", "controls": {
                "soft_1": {"label": "Cycle", "link": 5}, "soft_2": {"label": "Later", "link": None},
            }},
        })
        draft["next_page_id"] = 7
        baseline = await self.ws("draft_compile", draft=draft, export=True)
        self.assertEqual(baseline["reachable"], [1, 2, 3, 4])
        self.assertEqual(baseline["omitted"], [5, 6])
        self.assertEqual({route["status"] for route in baseline["routes"]}, {"linked", "broken", "unassigned"})
        self.assertFalse(any(route["button"] == "soft_4" for route in baseline["routes"]))
        device = b64decode(baseline["package"], validate=True)
        self.assertEqual(len(device), baseline["bytes"])
        self.assertEqual(sha256(device).hexdigest(), baseline["layout_sha256"])
        self.assertEqual(list(json.loads(device)["pages"]), ["1", "2", "3", "4"])
        self.assertNotIn(b"Orphan", device)
        self.assertNotIn(b"private_orphan", device)
        imported = await self.ws("draft_validate", draft=json.loads(json.dumps(draft)))
        await self.ws("draft_save", draft=imported["draft"], revision=0)
        saved = await self.ws("draft_get")
        self.assertEqual(saved["draft"], imported["draft"])
        self.assertEqual(saved["revision"], 1)
        self.assertIsNone((await self.ws("draft_preview", draft=draft, page_id=6, button_id="soft_2"))["entry_action"])

        draft["entry"] = 5
        blocked = await self.ws("draft_compile", draft=draft, export=True)
        self.assertEqual(blocked["reachable"], [5, 6])
        self.assertEqual(blocked["omitted"], [1, 2, 3, 4])
        self.assertIsNone(blocked["bytes"])
        self.assertNotIn("package", blocked)
        self.assertIn("unresolved", blocked["blocked_reason"])
        await self.ws("draft_save", draft=draft, revision=1)
        del draft["pages"]["5"]["controls"]["soft_2"]
        draft["pages"]["6"]["controls"]["soft_2"]["link"] = 6
        ready = await self.ws("draft_compile", draft=draft, export=True)
        self.assertEqual(set(json.loads(b64decode(ready["package"]))["pages"]), {"5", "6"})
        self.assertEqual(ready["sync"], "unavailable")
        self.assertEqual(self.remote.revision, 7)

    async def test_v2_route_export_excludes_inactive_routes_and_orphan_cycle(self):
        draft = item_draft()
        home = draft["pages"]["1"]
        home.update(dpad="cursor", layout="list", next_item_id=4, items=[
            {"id": 2, "label": "Alternate TV", "link": 2},
            {"id": 1, "label": "Fan", **action("fan", "fan.fixture")},
            {"id": 3, "label": "Back", "back": True},
        ])
        home["controls"] = {"ok": {"link": None}, "left": {"link": 3},
                            "home": {"link": 4}, "volume_up": action("volume_up", "media_player.sound")}
        draft["pages"]["2"]["controls"]["soft_1"] = {"label": "Forward", "link": 1}
        draft["pages"]["3"]["controls"]["soft_1"] = {"label": "Cycle", "link": 5}
        draft["pages"]["5"] = {**draft["pages"]["3"], "title": "Orphan",
                               "controls": {"soft_1": {"label": "Cycle", "link": 3}}}
        draft["next_page_id"] = 6
        result = await self.ws("draft_compile", draft=draft, export=True)
        self.assertEqual((result["layout_version"], result["reachable"], result["omitted"], result["sync"]),
                         (2, [1, 2, 4], [3, 5], "unavailable"))
        self.assertTrue(any(route.get("item") == 2 and route["active"] and route["status"] == "linked"
                            for route in result["routes"]))
        self.assertTrue(any(route.get("button") == "ok" and not route["active"] and route["status"] == "unassigned"
                            for route in result["routes"]))
        exported = b64decode(result["package"], validate=True)
        self.assertEqual(sha256(exported).hexdigest(), result["layout_sha256"])
        self.assertNotIn(b"fan.fixture", exported)
        self.assertNotIn(b"media_player.sound", exported)
        self.assertNotIn(b"next_item_id", exported)
        pages = json.loads(exported)["pages"]
        self.assertEqual(list(pages), ["1", "2", "4"])
        self.assertEqual(pages["1"]["items"], [
            {"id": 2, "label": "Alternate TV", "link": 2},
            {"id": 1, "label": "Fan", "action": True},
            {"id": 3, "label": "Back", "back": True},
        ])
        self.assertEqual(pages["1"]["controls"], {"home": {"link": 4}, "volume_up": {"action": True}})
        saved = await self.ws("draft_save", draft=draft, revision=0)
        self.assertEqual((await self.ws("draft_get"))["draft"], saved["draft"])
        self.assertEqual(await self.remote.store.async_load(), self.base)
        home["dpad"] = "device"
        blocked = await self.ws("draft_compile", draft=draft, export=True)
        self.assertEqual(blocked["reachable"], [1, 3, 4, 5])
        self.assertIn("unresolved", blocked["blocked_reason"])
        home["controls"]["ok"]["link"] = 2
        switched = await self.ws("draft_compile", draft=draft, export=True)
        projected = json.loads(b64decode(switched["package"]))["pages"]["1"]
        self.assertEqual(projected["items"][0], {"id": 2, "label": "Alternate TV"})

    async def test_cursor_item_and_device_ok_are_exclusive_in_preview_and_armed_test(self):
        draft = item_draft()
        home = draft["pages"]["1"]
        home.update(dpad="cursor", next_item_id=4, items=[
            {"id": 1, "label": "TV", "link": 2},
            {"id": 2, "label": "Switch", **action("switch", "switch.fixture")},
            {"id": 3, "label": "Back", "back": True},
        ])
        home["controls"]["ok"] = action("remote_select", "remote.fixture")
        home["controls"]["back"] = action("remote_menu", "remote.fixture")
        draft["pages"]["2"]["on_entry"] = {"kind": "script", "target": "script.fixture"}
        self.hass.states.async_set("switch.fixture", "on")
        self.hass.states.async_set("remote.fixture", "on")
        self.hass.states.async_set("script.fixture", "off")
        calls = []

        async def capture(call):
            calls.append((call.domain, call.service, dict(call.data)))

        self.hass.services.async_register("switch", "toggle", capture)
        self.hass.services.async_register("remote", "send_command", capture)
        subscriptions = {}
        token = (await self.ws("draft_test_mode", subscriptions=subscriptions, armed=True))["token"]

        async def preview(**gesture):
            return await self.ws("draft_preview", draft=draft, page_id=1, **gesture)

        async def press(press_id, **gesture):
            return await self.ws("draft_test_press", subscriptions=subscriptions, draft=draft, page_id=1,
                                 press_id=press_id, token=token, **gesture)

        route = await preview(item_id=1)
        self.assertEqual((route["link"], route["entry_action"]["target"]), (2, "script.fixture"))
        self.assertEqual((await preview(item_id=2))["action"]["target"], "switch.fixture")
        self.assertTrue((await preview(item_id=3))["back"])
        self.assertIsNone((await preview(button_id="ok"))["action"])
        self.assertFalse((await preview(button_id="back"))["back"])
        self.assertEqual((await preview(button_id="back"))["action"]["target"], "remote.fixture")
        rejected = ({"button_id": "ok"}, {"item_id": 1}, {"item_id": 99}, {"item_id": True}, {"item_id": 3})
        for press_id, gesture in enumerate(rejected, 1):
            self.assertEqual((await press(press_id, **gesture))["error"], "invalid_draft")
        self.assertEqual(calls, [])
        self.assertEqual((await press(6, item_id=2))["status"], "pending")
        self.assertEqual((await press(6, item_id=2))["status"], "busy")
        home["dpad"] = "device"
        self.assertEqual((await press(7, item_id=2))["error"], "invalid_draft")
        self.assertEqual((await press(8, button_id="ok"))["status"], "success")
        self.assertEqual(calls, [
            ("switch", "toggle", {"entity_id": "switch.fixture"}),
            ("remote", "send_command", {"entity_id": "remote.fixture", "command": ["select"]}),
        ])

    async def test_saved_readouts_are_ignored_by_both_preview_endpoints(self):
        draft = deepcopy(DEFAULT_DRAFT)
        draft["pages"]["4"]["fields"] = {"1": field("room_temperature", "climate.example", "Room")}
        with patch.object(type(self.hass.states), "get", side_effect=AssertionError("Preview read HA state")):
            result = await self.ws("draft_preview", draft=draft, page_id=4)
            self.assertNotIn("fields", result)
            fixed = await self.ws("preview", menu=self.remote.editor_menu, screen_id="climate")
            self.assertEqual(fixed["screen"]["text"], self.remote.editor_menu["screens"]["climate"]["text"])
        with self.assertRaises(Invalid):
            await self.ws("draft_preview", draft=draft, page_id=4, readouts=draft["pages"]["4"]["fields"])
        with self.assertRaises(Unauthorized):
            await self.ws("draft_preview", user=False, draft=draft, page_id=4)

    async def test_visual_templates_choose_supported_controls_and_independent_roles(self):
        entities = {
            "climate.ranged": ("heat_cool", {"supported_features": ClimateEntityFeature.TARGET_TEMPERATURE_RANGE,
                                            "hvac_modes": ["off", "heat_cool"]}),
            "climate.heat": ("heat", {"supported_features": ClimateEntityFeature.TARGET_TEMPERATURE,
                                      "hvac_modes": ["off", "heat"]}),
            "fan.fixture": ("on", {"supported_features": FanEntityFeature.SET_SPEED | FanEntityFeature.TURN_OFF}),
            "fan.basic": ("off", {"supported_features": FanEntityFeature.TURN_ON | FanEntityFeature.TURN_OFF}),
            "media_player.display": ("on", {"supported_features": MediaPlayerEntityFeature.TURN_ON, "device_class": "tv"}),
            "media_player.avr": ("on", {"supported_features": MediaPlayerEntityFeature.VOLUME_STEP}),
            "media_player.player": ("idle", {"supported_features": MediaPlayerEntityFeature.PLAY}),
            "media_player.skip_only": ("idle", {"supported_features": MediaPlayerEntityFeature.NEXT_TRACK}),
            "remote.fixture": ("on", {}),
        }
        for entity, (state, attrs) in entities.items():
            self.hass.states.async_set(entity, state, attrs)
        schema = (await self.ws("draft_get"))["schema"]
        icons = {icon["id"] for icon in schema["icons"]}
        self.assertEqual(len(icons), 52)
        for template, roles, dpad, kinds in (
            ("climate", {"climate": "climate.ranged"}, "cursor", ["heat_down", "heat_up", "cool_down", "cool_up"]),
            ("climate", {"climate": "climate.heat"}, "cursor", ["heat_down", "heat_up"]),
            ("fan", {"fan": "fan.fixture"}, "cursor", ["fan_off", "fan_speed_down", "fan_speed_up"]),
            ("fan", {"fan": "fan.basic"}, "cursor", ["fan"]),
            ("music", {"player": "media_player.player", "volume": "media_player.avr"}, "cursor",
             ["media_play", "volume_down", "volume_up"]),
            ("music", {"player": "media_player.skip_only"}, "none", []),
            ("tv", {"display": "media_player.display", "remote": "remote.fixture", "volume": "media_player.avr"},
             "device", []),
        ):
            with self.subTest(template=template, roles=roles):
                page = await self.ws("draft_template", template=template, entities=roles, interactive=True)
                self.assertEqual((page["presentation"], page["dpad"]), (template, dpad))
                self.assertEqual([item["action"]["kind"] for item in page["items"]], kinds)
                self.assertEqual(page["fields"], {})
                for placement in [page, *page["items"], *page["controls"].values()]:
                    if "icon" in placement:
                        self.assertIn(placement["icon"], icons)
                candidate = item_draft()
                candidate["version"] = 3
                candidate["pages"]["1"] = page
                self.assertEqual(validate_draft(candidate)["pages"]["1"], page)
                if template == "tv":
                    self.assertNotIn("soft_2", page["controls"])
                    self.assertEqual([page["controls"][key]["action"]["target"] for key in ("soft_1", "ok", "volume_up")],
                                     ["media_player.display", "remote.fixture", "media_player.avr"])
        rejected = await self.ws("draft_template", template="tv", interactive=True,
                                 entities={"display": "media_player.display", "remote": "media_player.skip_only"})
        self.assertEqual(rejected["error"], "invalid_template")

    async def test_visual_climate_plans_and_one_armed_step_report_confirmed_target(self):
        target = "climate.fixture"
        attrs = {"supported_features": ClimateEntityFeature.TARGET_TEMPERATURE_RANGE, "temperature_unit": "°F",
                 "hvac_modes": ["off", "heat_cool"], "target_temp_step": .5, "current_temperature": 66,
                 "min_temp": 50, "max_temp": 90, "target_temp_low": 68, "target_temp_high": 69}
        self.hass.states.async_set(target, "heat_cool", attrs)
        page = await self.ws("draft_template", template="climate", entities={"climate": target}, interactive=True)
        candidate = item_draft()
        candidate["version"] = 3
        candidate["pages"]["1"] = page
        calls = []

        async def set_temperature(call):
            calls.append(dict(call.data))
            self.hass.states.async_set(target, "heat_cool",
                                       {**attrs, "target_temp_low": call.data["target_temp_low"]})

        self.hass.services.async_register("climate", "set_temperature", set_temperature)
        sim = await self.ws("draft_preview", draft=candidate, page_id=1, item_id=2)
        self.assertEqual(sim["action"]["target"], target)
        self.assertNotIn("proposed", sim["action"])
        self.assertEqual(calls, [])
        session = {}
        token = (await self.ws("draft_test_mode", subscriptions=session, armed=True))["token"]
        payload = dict(subscriptions=session, draft=candidate, page_id=1, token=token, item_id=2)
        result = await self.ws("draft_test_press", **payload, press_id=1)
        self.assertEqual((result["status"], result["readback"]), ("success", "68.5°F"))
        self.assertEqual((await self.ws("draft_test_press", **payload, press_id=1))["status"], "busy")
        self.assertEqual((await self.ws("draft_test_press", **payload, press_id=2))["status"], "limit")
        self.assertEqual(len(calls), 1)
        self.assertEqual((calls[0]["target_temp_low"], calls[0]["target_temp_high"]), (68.5, 69))
        self.hass.states.async_set(target, "unavailable", attrs)
        self.assertEqual(await self.ws("draft_preview", draft=candidate, page_id=1, item_id=2), sim)
        self.assertEqual(await self.remote.store.async_load(), self.base)

    async def test_templates_filter_features_and_keep_independent_roles(self):
        states = {
            "climate.range": ("heat_cool", {"supported_features": 2, "hvac_modes": ["heat_cool"]}),
            "climate.heat": ("off", {"supported_features": 1, "hvac_modes": ["off", "heat"]}),
            "climate.basic": ("off", {"supported_features": 0}),
            "fan.office": ("on", {"supported_features": 49}),
            "fan.basic": ("off", {"supported_features": 32}),
            "media_player.screen": ("on", {"supported_features": 384, "source": "HDMI"}),
            "remote.box": ("on", {}),
            "media_player.sound": ("on", {"supported_features": 1032}),
            "media_player.music": ("playing", {"supported_features": 16385}),
            "script.devices": ("off", {}),
            "automation.setup": ("on", {}),
        }
        for entity, (state, attrs) in states.items():
            self.hass.states.async_set(entity, state, attrs)

        async def template(kind, **entities):
            return await self.ws("draft_template", template=kind, entities=entities)

        def binding(page, key):
            return page["controls"][key]["action"]

        blank = await template("blank")
        self.assertEqual((blank["mode"], blank["controls"], blank["fields"]), ("menu", {}, {}))
        climate = await template("climate", climate="climate.range")
        self.assertEqual(climate["fields"], {})
        self.assertEqual({binding(climate, key)["kind"] for key in ("up", "down", "left", "right")},
                         {"heat_up", "heat_down", "cool_up", "cool_down"})
        heat = await template("climate", climate="climate.heat")
        self.assertEqual(heat["fields"], {})
        self.assertNotIn("right", heat["controls"])
        basic = await template("climate", climate="climate.basic")
        self.assertEqual(basic["controls"], {"soft_4": {"label": "Back", "back": True}})
        fan = await template("fan", fan="fan.office")
        self.assertEqual(fan["fields"], {})
        self.assertEqual(binding(fan, "soft_3")["kind"], "fan_speed_up")
        basic = await template("fan", fan="fan.basic")
        self.assertEqual(binding(basic, "soft_1")["kind"], "fan_on")
        self.assertNotIn("soft_3", basic["controls"])
        tv = await template("tv", display="media_player.screen", remote="remote.box",
                            volume="media_player.sound", power="script.devices", setup="automation.setup")
        self.assertEqual(tv["on_entry"], {"kind": "automation", "target": "automation.setup"})
        self.assertEqual(binding(tv, "soft_1")["target"], "script.devices")
        self.assertEqual(binding(tv, "soft_2")["target"], "media_player.screen")
        self.assertEqual(binding(tv, "ok")["target"], "remote.box")
        self.assertEqual(binding(tv, "volume_up")["target"], "media_player.sound")
        self.assertEqual(binding(tv, "mute")["kind"], "mute_toggle")
        player = await template("tv", display="media_player.screen", remote="media_player.music")
        self.assertEqual(binding(player, "ok")["kind"], "media_play")
        self.assertNotIn("volume_up", player["controls"])
        music = await template("music", player="media_player.music", volume="media_player.sound")
        self.assertEqual(binding(music, "soft_2")["target"], "media_player.music")
        self.assertEqual(binding(music, "volume_down")["target"], "media_player.sound")
        for kind, choices in (("tv", {"display": "remote.box"}), ("music", {"player": "media_player.screen"}),
                              ("tv", {"display": "media_player.screen", "volume": "media_player.music"}),
                              ("fan", {}), ("blank", {"power": "script.devices"})):
            self.assertEqual((await template(kind, **choices))["error"], "invalid_template")

    async def test_native_feature_flags_enable_office_templates_and_fan_speed_test(self):
        fan = "fan.office"
        flags = FanEntityFeature.SET_SPEED | FanEntityFeature.TURN_ON | FanEntityFeature.TURN_OFF
        self.hass.states.async_set(fan, "on", {"supported_features": flags, "percentage": 1})
        self.assertIs(type(self.hass.states.get(fan).attributes["supported_features"]), FanEntityFeature)
        fan_page = await self.ws("draft_template", template="fan", entities={"fan": fan})
        self.assertEqual(fan_page["fields"], {})
        self.assertEqual(fan_page["controls"]["soft_3"]["action"]["kind"], "fan_speed_up")

        self.hass.states.async_set("media_player.display", "on", {"device_class": "tv"})
        self.hass.states.async_set("media_player.office", "playing", {
            "supported_features": MediaPlayerEntityFeature.PLAY | MediaPlayerEntityFeature.VOLUME_SET,
        })
        tv = await self.ws("draft_template", template="tv", entities={
            "display": "media_player.display", "volume": "media_player.office",
        })
        self.assertIn("volume_up", tv["controls"])
        music = await self.ws("draft_template", template="music", entities={"player": "media_player.office"})
        self.assertEqual(music["controls"]["soft_1"]["action"]["kind"], "media_play")
        self.hass.states.async_set("climate.office", "heat_cool", {
            "supported_features": ClimateEntityFeature.TARGET_TEMPERATURE_RANGE,
        })
        climate = await self.ws("draft_template", template="climate", entities={"climate": "climate.office"})
        self.assertEqual(climate["fields"], {})
        self.hass.states.async_set("cover.office", "open", {"supported_features": CoverEntityFeature.CLOSE})
        cover = plan_action({"kind": "close_cover", "target": "cover.office"}, self.hass.states.get("cover.office"), "°F")
        self.assertEqual(cover["status"], "preview")
        self.hass.states.async_set("fan.invalid", "on", {"supported_features": True})
        invalid = plan_action({"kind": "fan_speed_up", "target": "fan.invalid"}, self.hass.states.get("fan.invalid"), "°F")
        self.assertEqual(invalid["status"], "unsupported")

        calls = []

        async def adjust(call):
            calls.append(call.service)
            self.assertEqual(call.data["entity_id"], fan)
            state = self.hass.states.get(fan)
            step = 1 if call.service == "increase_speed" else -1
            self.hass.states.async_set(fan, "on", {**state.attributes, "percentage": state.attributes["percentage"] + step})

        for name in ("increase_speed", "decrease_speed"):
            self.hass.services.async_register("fan", name, adjust)

        draft = deepcopy(DEFAULT_DRAFT)
        draft["pages"]["3"] = fan_page
        simulation = await self.ws("draft_preview", draft=draft, page_id=3, button_id="soft_3")
        self.assertEqual((simulation["action"]["status"], calls), ("preview", []))
        self.assertNotIn("fields", simulation)
        session = {}
        token = (await self.ws("draft_test_mode", subscriptions=session, armed=True))["token"]
        for press, key, reported in [(1, "soft_3", "2%"), (2, "soft_2", "1%")]:
            result = await self.ws("draft_test_press", subscriptions=session, draft=draft, page_id=3,
                                   press_id=press, token=token, button_id=key)
            self.assertEqual((result["status"], result["readback"]), ("success", reported))
        self.assertEqual(calls, ["increase_speed", "decrease_speed"])
        self.assertEqual(self.hass.states.get(fan).state, "on")

    async def test_live_test_explicit_press_entry_disarm_and_isolated_scope(self):
        draft = deepcopy(DEFAULT_DRAFT)
        draft["pages"]["2"]["controls"]["soft_1"] = action("script", "script.fixture_run", "Run")
        draft["pages"]["2"]["controls"]["soft_2"] = action("switch", "switch.missing", "Missing")
        draft["pages"]["2"]["controls"]["soft_3"] = action("volume_up", "media_player.avr", "Volume")
        draft["pages"]["2"]["on_entry"] = {"kind": "automation", "target": "automation.fixture_entry"}
        events, subscriptions = [], {}

        async def record(call):
            events.append((call.service, dict(call.data), call.context.user_id))
            if call.service == "fixture_run":
                for target in ("media_player.tv", "media_player.avr"):
                    await self.hass.services.async_call("media_player", "turn_on", {"entity_id": target},
                                                        context=call.context, blocking=True)

        self.hass.states.async_set("script.fixture_run", "off")
        self.hass.states.async_set("automation.fixture_entry", "on")
        self.hass.states.async_set("media_player.avr", "on", {"supported_features": 1024, "volume_level": .25})
        for domain, service in (("script", "fixture_run"), ("automation", "trigger"),
                                ("media_player", "turn_on"), ("media_player", "volume_up")):
            self.hass.services.async_register(domain, service, record)

        with self.assertRaises(Unauthorized):
            await self.ws("draft_test_mode", user=False, subscriptions=subscriptions, armed=True)
        token = (await self.ws("draft_test_mode", subscriptions=subscriptions, armed=True))["token"]

        async def test_press(press_id, page_id=2, link=subscriptions, **gesture):
            return await self.ws("draft_test_press", subscriptions=link, draft=draft, page_id=page_id,
                                 token=token, press_id=press_id, **gesture)

        await self.ws("draft_preview", draft=draft, page_id=2)
        await self.ws("draft_preview", draft=draft, page_id=1, button_id="soft_1")
        await self.ws("draft_preview", draft=draft, page_id=2, button_id="soft_4")
        await self.ws("draft_preview", draft=draft, page_id=2, button_id="soft_1")
        await self.ws("draft_preview", draft=draft, page_id=2, entry=True)
        self.assertEqual((await test_press(1))["error"], "invalid_draft")
        self.assertEqual((await test_press(2, page_id=1, button_id="soft_1"))["error"], "invalid_draft")
        self.assertEqual((await test_press(3, button_id="soft_4"))["error"], "invalid_draft")
        self.assertEqual((await test_press(4, link={}, button_id="soft_1"))["status"], "disarmed")
        self.assertEqual((await test_press(4, button_id="soft_2"))["status"], "unavailable")
        self.assertEqual(events, [])
        self.assertEqual((await test_press(5, button_id="soft_1"))["status"], "success")
        self.assertEqual([event[:2] for event in events], [
            ("fixture_run", {}), ("turn_on", {"entity_id": "media_player.tv"}), ("turn_on", {"entity_id": "media_player.avr"}),
        ])
        self.assertTrue(all(event[2] == "fixture-admin" for event in events))
        self.assertEqual((await test_press(5, button_id="soft_1"))["status"], "busy")
        self.assertEqual((await test_press(6, entry=True))["status"], "success")
        self.assertEqual(events[-1][:2], ("trigger", {"entity_id": "automation.fixture_entry", "skip_condition": False}))
        pending = await test_press(7, button_id="soft_3")
        self.assertEqual((pending["status"], pending["readback"]), ("pending", "25%"))
        self.hass.services.async_remove("media_player", "volume_up")
        self.assertEqual((await test_press(8, button_id="soft_3"))["status"], "failed")
        await self.ws("draft_test_mode", subscriptions=subscriptions, armed=False)
        self.assertEqual((await test_press(9, entry=True))["status"], "disarmed")
        self.assertEqual(len(events), 5)
        self.assertEqual((await self.ws("draft_get"))["revision"], 0)
        self.assertEqual(self.remote.revision, 7)

    async def test_live_temperature_confirms_real_readback_and_revokes_queued_press(self):
        draft = deepcopy(DEFAULT_DRAFT)
        draft["pages"]["4"]["controls"]["soft_1"] = action("heat_up", "climate.test_range", "Heat +")
        attrs = {"temperature_unit": "°F", "current_temperature": 63, "target_temp_low": 67,
                 "target_temp_high": 74, "min_temp": 50, "max_temp": 90, "target_temp_step": .5,
                 "supported_features": 2}
        self.hass.states.async_set("climate.test_range", "heat_cool", attrs)
        applied = []

        async def report(call):
            new = {key: call.data[key] for key in ("target_temp_low", "target_temp_high")}
            applied.append(new)
            self.hass.states.async_set("climate.test_range", "heat_cool", {**attrs, **new})

        self.hass.services.async_register("climate", "set_temperature", report)
        session = {}
        token = (await self.ws("draft_test_mode", subscriptions=session, armed=True))["token"]

        async def press(press_id):
            return await self.ws("draft_test_press", subscriptions=session, draft=draft, page_id=4,
                                 token=token, press_id=press_id, button_id="soft_1")

        result = await press(1)
        self.assertEqual((result["status"], result["readback"]), ("success", "67.5°F"))
        self.assertEqual(applied, [{"target_temp_low": 67.5, "target_temp_high": 74}])
        async with self.remote.effect_lock:
            deferred = asyncio.create_task(press(2))
            async with asyncio.timeout(1):
                while not session[integration.DRAFT_TEST].busy:
                    await asyncio.sleep(0)
            # The real WebSocket close invokes all connection subscription cleanup callbacks.
            session.pop(integration.DRAFT_TEST)()
        self.assertEqual((await deferred)["status"], "disarmed")
        self.assertEqual(len(applied), 1)

    async def test_input_select_round_trips_and_live_test_uses_exact_current_options(self):
        target, primary, alternate = "input_select.activity", " Movie ", "Music 🎵"
        draft = item_draft()
        binding = action("input_select", target, "Activity")
        binding["action"].update(primary=primary, alternate=alternate)
        draft["pages"]["2"]["controls"]["soft_1"] = binding
        with self.assertRaisesRegex(ValueError, "primary option"):
            invalid = deepcopy(draft)
            del invalid["pages"]["2"]["controls"]["soft_1"]["action"]["primary"]
            validate_draft(invalid)
        with self.assertRaisesRegex(ValueError, "input_select entity"):
            invalid = deepcopy(draft)
            invalid["pages"]["2"]["controls"]["soft_1"]["action"]["target"] = "select.activity"
            validate_draft(invalid)
        saved = await self.ws("draft_save", draft=draft, revision=0)
        self.assertEqual(await DraftStore(self.hass, self.entry.entry_id).load(), saved)
        self.assertEqual(saved["draft"]["pages"]["2"]["controls"]["soft_1"], binding)
        exported = compose_layout(saved["draft"])
        self.assertIs(json.loads(exported)["pages"]["2"]["controls"]["soft_1"]["action"], True)
        for private_value in (target, primary, alternate):
            self.assertNotIn(private_value.encode(), exported)

        options = {"options": [primary, alternate, "Other"]}
        self.hass.states.async_set(target, "Other", options)
        calls = []

        async def select(call):
            self.assertEqual(call.data["entity_id"], target)
            value = call.data["option"]
            calls.append(value)
            self.hass.states.async_set(target, value, self.hass.states.get(target).attributes)

        self.hass.services.async_register("input_select", "select_option", select)
        gesture = {"page_id": 2, "button_id": "soft_1"}
        preview = await self.ws("draft_preview", draft=draft, **gesture)
        self.assertEqual(preview["action"]["target"], target)
        self.assertNotIn("data", preview["action"])
        self.assertEqual(calls, [])
        subscriptions = {}
        token = (await self.ws("draft_test_mode", armed=True, subscriptions=subscriptions))["token"]

        async def press(press_id):
            return await self.ws("draft_test_press", draft=draft, token=token, press_id=press_id,
                                 subscriptions=subscriptions, **gesture)

        for press_id, expected in enumerate((primary, alternate, primary), 1):
            result = await press(press_id)
            self.assertEqual((result["status"], result["readback"]), ("success", expected))
        self.hass.states.async_set(target, primary, {"options": [primary]})
        self.assertEqual((await press(4))["status"], "unsupported")
        del binding["action"]["alternate"]
        for press_id in (5, 6):
            self.assertEqual((await press(press_id))["readback"], primary)
        self.hass.states.async_set(target, "Other", {"options": ["Other"]})
        self.assertEqual((await press(7))["status"], "unsupported")
        self.assertEqual(calls, [primary, alternate, primary, primary, primary])

    async def test_create_link_preview_validate_save_reopen_and_keep_014_bindings(self):
        first = await self.ws("draft_get")
        self.assertEqual((first["revision"], first["sync"]), (0, "unavailable"))
        draft = first["draft"]
        draft["pages"]["5"] = {"title": "Office fan", "mode": "device", "controls": {
            "soft_1": action("fan", "fan.office", "Toggle"),
            "soft_4": {"label": "Back", "back": True},
        }, "fields": {"1": field("fan_speed", "fan.office", "Speed")}}
        draft["next_page_id"] = 6
        draft["pages"]["1"]["controls"]["soft_4"] = {"label": "Fan", "link": 5}
        self.hass.states.async_set("fan.office", "on", {"percentage": 35, "supported_features": 57})
        with patch.object(type(self.hass.services), "async_call", new_callable=AsyncMock) as call:
            home = await self.ws("draft_preview", draft=draft, page_id=1, button_id="soft_4")
            fan = await self.ws("draft_preview", draft=draft, page_id=5, button_id="soft_1")
            back = await self.ws("draft_preview", draft=draft, page_id=5, button_id="soft_4")
            self.assertEqual((home["link"], back["back"]), (5, True))
            self.assertNotIn("fields", fan)
            self.assertEqual(fan["action"]["target"], "fan.office")
            call.assert_not_awaited()
        imported = await self.ws("draft_validate", draft=json.loads(json.dumps(draft)))
        saved = await self.ws("draft_save", draft=imported["draft"], revision=0)
        reopened = await DraftStore(self.hass, self.entry.entry_id).load()
        self.assertEqual(reopened, saved)
        self.assertEqual(saved["revision"], 1)
        self.assertEqual(self.remote.configuration()["revision"], 7)
        self.assertEqual(self.remote.editor_menu["screens"]["tv"]["buttons"]["volume_up"]["effect"]["target"],
                         "script.live_tv")
        self.assertEqual(await self.remote.store.async_load(), self.base)
        with self.assertRaises(Unauthorized):
            await self.ws("draft_get", user=False)

    async def test_bad_or_interrupted_save_leaves_prior_file_and_detects_stale(self):
        store = self.remote.drafts
        original = validate_draft(DEFAULT_DRAFT)
        await store.save(original, 0)
        path = Path(store._store.path)
        stored = path.read_bytes()
        altered = deepcopy(original)
        altered["pages"]["1"]["title"] = "Weekend"
        invalid = {**altered, "entry": 99}
        result = await self.ws("draft_save", draft=invalid, revision=1)
        self.assertEqual(result["error"], "invalid_draft")
        # Simulate Storage swallowing a low-level write failure.
        with patch.object(store._store, "async_save", return_value=None):
            with self.assertRaisesRegex(ValueError, "could not save"):
                await store.save(altered, 1)
        self.assertEqual(path.read_bytes(), stored)
        self.assertEqual((await store.load())["revision"], 1)
        results = await asyncio.gather(store.save(altered, 1), store.save(altered, 1), return_exceptions=True)
        self.assertEqual(sum(isinstance(item, ValueError) for item in results), 1)
        self.assertEqual((await store.load())["revision"], 2)

    async def test_cancelled_client_retains_lock_until_durable_save(self):
        store = self.remote.drafts
        started, proceed = asyncio.Event(), asyncio.Event()
        real_save = store._store.async_save

        async def delayed(data):
            started.set()
            await proceed.wait()
            await real_save(data)

        with patch.object(store._store, "async_save", side_effect=delayed):
            update = asyncio.create_task(store.save(DEFAULT_DRAFT, 0))
            await started.wait()
            update.cancel()
            second = asyncio.create_task(store.save(DEFAULT_DRAFT, 0))
            await asyncio.sleep(0)
            self.assertFalse(second.done())
            proceed.set()
            with self.assertRaises(asyncio.CancelledError):
                await update
            with self.assertRaisesRegex(ValueError, "another tab"):
                await second
        self.assertEqual((await store.load())["revision"], 1)

    async def test_static_preview_and_per_button_tv_routing(self):
        raw = deepcopy(DEFAULT_DRAFT)
        raw["pages"]["2"]["controls"].update({
            "left": action("remote_left", "remote.apple_tv"),
            "ok": action("remote_select", "remote.apple_tv"),
            "volume_up": action("volume_up", "media_player.avr"),
            "mute": action("mute_toggle", "media_player.avr"),
            "soft_1": action("script", "script.room_power", "Power"),
            "soft_2": action("automation", "automation.watch_tv", "Watch"),
        })
        raw["pages"]["2"]["fields"] = {
            "1": field("tv_volume", "media_player.avr", "Volume"),
            "2": field("tv_input", "media_player.vizio", "Input"),
            "3": field("now_playing", "media_player.apple_tv", "Playing"),
            "4": field("tv_app", "media_player.vizio", "App"),
        }
        raw["pages"]["3"]["fields"] = {
            "1": field("light_power", "light.office", "Lights"),
            "2": field("cover_position", "cover.office", "Blinds"),
        }
        raw["pages"]["3"]["controls"]["soft_1"] = action("stop_cover", "cover.office", "Stop")
        states = self.hass.states
        states.async_set("remote.apple_tv", "on")
        states.async_set("script.room_power", "off")
        states.async_set("automation.watch_tv", "on")
        states.async_set("media_player.avr", "on", {
            "volume_level": .34, "is_volume_muted": True, "supported_features": 1024 | 8,
        })
        states.async_set("media_player.vizio", "on", {"source": "HDMI 1", "app_name": "WatchFree"})
        states.async_set("media_player.apple_tv", "playing", {
            "media_title": "Example film", "entity_picture": "/api/media_player_proxy/private",
        })
        states.async_set("light.office", "off")
        states.async_set("cover.office", "open", {"current_position": 45, "supported_features": 7})
        draft = validate_draft(raw)
        with patch.object(type(self.hass.services), "async_call", new_callable=AsyncMock) as call:
            observed = await self.ws("draft_preview", draft=draft, page_id=2)
            self.assertNotIn("fields", observed)
            self.assertNotIn("Example film", json.dumps(observed))
            self.assertNotIn("entity_picture", json.dumps(observed))
            self.assertNotIn("/api/", json.dumps(observed))
            operations = {
                "left": ("remote.send_command", "remote.apple_tv", {"command": ["left"]}),
                "ok": ("remote.send_command", "remote.apple_tv", {"command": ["select"]}),
                "volume_up": ("media_player.volume_up", "media_player.avr", {}),
                "mute": ("media_player.volume_mute", "media_player.avr", {"is_volume_muted": False}),
                "soft_1": ("script.turn_on", "script.room_power", {}),
                "soft_2": ("automation.trigger", "automation.watch_tv", {"skip_condition": False}),
            }
            for button, expected in operations.items():
                effect = (await self.ws("draft_preview", draft=draft, page_id=2, button_id=button))["action"]
                self.assertEqual(effect["target"], expected[1])
                self.assertNotIn("data", effect)
                binding = draft["pages"]["2"]["controls"][button]["action"]
                planned = plan_action(binding, states.get(effect["target"]), "°F")
                self.assertEqual((planned["service"], planned["target"], planned["data"]), expected)
            room = await self.ws("draft_preview", draft=draft, page_id=3, button_id="soft_1")
            self.assertNotIn("fields", room)
            self.assertEqual(room["action"]["status"], "preview")
            call.assert_not_awaited()
        states.async_set("media_player.avr", "unavailable")
        states.async_set("cover.office", "closed", {"current_position": 101})
        self.assertNotIn("fields", preview_draft(draft, 3, None))
        self.assertEqual(preview_draft(draft, 2, "volume_up")["action"]["status"], "preview")
        states.async_set("media_player.avr", "on", {"volume_level": .34, "supported_features": 4})
        self.assertEqual(preview_draft(draft, 2, "volume_up")["action"]["status"], "preview")
        states.async_set("fan.office", "on", {"supported_features": 32})
        fan = plan_action({"kind": "fan", "target": "fan.office"}, states.get("fan.office"), "°F")
        self.assertEqual(fan["status"], "unsupported")

    async def test_climate_preview_is_read_only_and_existing_effect_waits_for_confirmation(self):
        raw = deepcopy(DEFAULT_DRAFT)
        page = raw["pages"]["4"]
        for key, kind, label in (("soft_1", "heat_up", "Warmer"), ("soft_2", "heat_down", "Cooler"),
                                 ("soft_3", "cool_down", "Lower cool")):
            page["controls"][key] = action(kind, "climate.home", label)
        page["fields"] = {"1": field("room_temperature", "climate.home", "Room"),
                          "2": field("heat_target", "climate.home", "Heat"),
                          "3": field("cool_target", "climate.home", "Cool")}
        draft = validate_draft(raw)
        attrs = {"temperature_unit": "°F", "min_temp": 50, "max_temp": 90, "target_temp_step": .5,
                 "current_temperature": 66, "target_temp_low": 68, "target_temp_high": 70,
                 "supported_features": 2}
        self.hass.states.async_set("climate.home", "heat_cool", attrs)
        with patch.object(type(self.hass.services), "async_call", new_callable=AsyncMock) as call:
            result = await self.ws("draft_preview", draft=draft, page_id=4, button_id="soft_1")
            self.assertNotIn("fields", result)
            self.assertEqual(result["action"]["target"], "climate.home")
            self.assertNotIn("proposed", result["action"])
            expected = {"target_temp_low": 68.5, "target_temp_high": 70}
            lowered = (await self.ws("draft_preview", draft=draft, page_id=4, button_id="soft_2"))["action"]
            self.assertNotIn("proposed", lowered)
            self.assertNotEqual(lowered["label"], result["action"]["label"])
            self.assertEqual(self.hass.states.get("climate.home").attributes["target_temp_low"], 68)
            call.assert_not_awaited()
        for updated, status in (({**attrs, "supported_features": 0}, "unsupported"),
                                ({**attrs, "temperature_unit": "K"}, "unsupported"),
                                ({**attrs, "target_temp_low": 69.5}, "limit"),
                                ({**attrs, "target_temp_low": 99}, "unavailable")):
            self.hass.states.async_set("climate.home", "heat_cool", updated)
            planned = plan_action(page["controls"]["soft_1"]["action"], self.hass.states.get("climate.home"), "°F")
            self.assertEqual(planned["status"], status)

        # The production legacy executor shares temperature_change and waits on
        # confirmed HA state. Exercise it only against this fake local service.
        self.hass.states.async_set("climate.home", "heat_cool", attrs)
        called = asyncio.Event()

        async def fake_service(*args, **kwargs):
            called.set()

        with patch.object(type(self.hass.services), "async_call", new=AsyncMock(side_effect=fake_service)) as call:
            effect = asyncio.create_task(self.remote._run_effect({"kind": "heat_up", "target": "climate.home"}))
            await asyncio.wait_for(called.wait(), 1)
            call.assert_awaited_once_with("climate", "set_temperature", expected,
                                          target={"entity_id": "climate.home"}, blocking=True)
            self.hass.states.async_set("climate.home", "heat_cool", {**attrs, "current_temperature": 66.5})
            await asyncio.sleep(0)
            self.assertFalse(effect.done())
            self.hass.states.async_set("climate.home", "heat_cool", {**attrs, **expected})
            await asyncio.wait_for(effect, 1)
