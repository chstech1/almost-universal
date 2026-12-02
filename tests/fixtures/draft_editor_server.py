"""Serve the real draft panel against an isolated HA core over a loopback test bridge."""

import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory
from types import MappingProxyType, SimpleNamespace

from aiohttp import web
from homeassistant.components.climate import ClimateEntityFeature
from homeassistant.components.fan import FanEntityFeature
from homeassistant.components.media_player import MediaPlayerEntityFeature
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Context, HomeAssistant

import custom_components.ununiversal_remote as integration
from custom_components.ununiversal_remote.menu import DOMAIN
from custom_components.ununiversal_remote.remote import Remote
from custom_components.ununiversal_remote.stock import STOCK_HANDHELD_MODE

INDEX = """<!doctype html>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Remote Menus offline fixture</title>
<script type="module" src="__VERSIONED_PANEL__"></script>
<style>body { margin: 0; background: #f2f3f0; }</style>
<almost-universal-panel></almost-universal-panel>
<script type="module">
  await customElements.whenDefined("almost-universal-panel");
  const states = await (await fetch("/fixture/states")).json();
  const session = crypto.randomUUID();
  document.querySelector("almost-universal-panel").hass = {
    states,
    async callWS(message) {
      const response = await fetch("/fixture/ws", {
        method: "POST", headers: {"Content-Type": "application/json", "X-Fixture-Session": session},
        body: JSON.stringify(message),
      });
      const result = await response.json();
      if (result.error) throw new Error(result.message);
      return result;
    },
  };
</script>
""".replace("__VERSIONED_PANEL__", f"{integration.MODULE_URL}?v={integration.EDITOR_VERSION}")


async def main():
    with TemporaryDirectory() as root:
        hass = HomeAssistant(root)
        entry = ConfigEntry(
            title="Draft fixture", domain=DOMAIN, version=1, minor_version=1, source="user",
            entry_id="draft_fixture", unique_id=None, discovery_keys=MappingProxyType({}), subentries_data=(),
            data={"remote_id": "draft_fixture"}, options={"ble_mode": STOCK_HANDHELD_MODE, "mqtt_enabled": False},
        )
        remote = Remote(hass, entry)
        await remote.start()
        hass.data[DOMAIN] = remote
        hass.states.async_set("fan.office", "on", {
            "friendly_name": "Office Fan", "percentage": 35, "supported_features": 57,
        })
        hass.states.async_set("climate.office", "heat_cool", {
            "friendly_name": "Office Thermostat", "current_temperature": 66, "min_temp": 50, "max_temp": 90,
            "target_temp_low": 68, "target_temp_high": 72, "target_temp_step": .5,
            "supported_features": 2, "temperature_unit": "°F", "hvac_modes": ["off", "heat_cool"],
        })
        hass.states.async_set("climate.missing_targets", "heat_cool", {
            "friendly_name": "Thermostat with missing targets", "current_temperature": 66,
            "min_temp": 50, "max_temp": 90, "target_temp_low": None, "target_temp_high": None,
            "target_temp_step": .5, "supported_features": ClimateEntityFeature.TARGET_TEMPERATURE_RANGE,
            "temperature_unit": "°F", "hvac_modes": ["off", "heat_cool"],
        })
        for entity_id, status, name, attrs in (
            ("climate.heat_limit", "heat", "Heating at limit", {"hvac_modes": ["off", "heat"], "temperature": 22, "max_temp": 22}),
            ("climate.cool_only", "cool", "Cooling only", {"hvac_modes": ["off", "cool"], "temperature": 24}),
            ("climate.off", "off", "Thermostat off", {"hvac_modes": ["off", "heat", "cool"], "temperature": 22}),
            ("climate.offline", "unavailable", "Thermostat offline", {"hvac_modes": ["off", "heat"], "temperature": 22}),
        ):
            hass.states.async_set(entity_id, status, {"friendly_name": name, "current_temperature": 22.5, "min_temp": 16,
                "max_temp": 30, "target_temp_step": .5, "supported_features": ClimateEntityFeature.TARGET_TEMPERATURE,
                "temperature_unit": "°C", **attrs})
        hass.states.async_set("fan.basic", "off", {
            "friendly_name": "Power-only Fan", "supported_features": FanEntityFeature.TURN_ON | FanEntityFeature.TURN_OFF,
        })
        hass.states.async_set("fan.offline", "unavailable", {
            "friendly_name": "Unavailable Fan", "supported_features": 57,
        })
        hass.states.async_set("remote.apple_tv", "on", {"friendly_name": "Apple TV"})
        hass.states.async_set("media_player.avr", "on", {
            "friendly_name": "AV Receiver", "volume_level": .34, "is_volume_muted": False, "supported_features": 1032,
        })
        hass.states.async_set("media_player.display", "on", {
            "friendly_name": "Living Room Display", "source": "HDMI", "supported_features": 384,
        })
        hass.states.async_set("media_player.display_limited", "off", {
            "friendly_name": "Power-only TV", "device_class": "tv", "supported_features": MediaPlayerEntityFeature.TURN_ON,
        })
        hass.states.async_set("media_player.display_offline", "unavailable", {
            "friendly_name": "Unavailable TV", "device_class": "tv", "supported_features": 384,
        })
        hass.states.async_set("media_player.music", "playing", {
            "friendly_name": "Music Player", "media_title": "The Quiet Hours: A Window Over The Water",
            "supported_features": (MediaPlayerEntityFeature.PLAY | MediaPlayerEntityFeature.PAUSE
                                   | MediaPlayerEntityFeature.NEXT_TRACK | MediaPlayerEntityFeature.PREVIOUS_TRACK),
        })
        hass.states.async_set("media_player.music_idle", "idle", {
            "friendly_name": "Play-only Music Player", "supported_features": MediaPlayerEntityFeature.PLAY,
        })
        hass.states.async_set("media_player.music_offline", "unavailable", {
            "friendly_name": "Unavailable Music Player",
            "supported_features": MediaPlayerEntityFeature.PLAY | MediaPlayerEntityFeature.PAUSE,
        })
        hass.states.async_set("script.activity_power", "off", {"friendly_name": "Watch TV Power"})
        hass.states.async_set("automation.watch_tv", "on", {"friendly_name": "Start Watch TV"})
        hass.states.async_set("input_select.activity", "Idle", {
            "friendly_name": "Activity helper", "options": ["Idle", "Movie", "Music"],
        })
        hass.states.async_set("input_select.audio", "Quiet", {
            "friendly_name": "Audio helper", "options": ["Quiet", "Normal"],
        })
        calls, sessions = [], {}
        faults = set()
        handheld_case = None

        async def service(call):
            calls.append({"service": f"{call.domain}.{call.service}", "data": dict(call.data)})
            state = hass.states.get(call.data.get("entity_id", ""))
            if call.domain == "script":
                for target in ("media_player.display", "media_player.avr"):
                    await hass.services.async_call("media_player", "turn_on", target={"entity_id": target}, blocking=True)
            elif call.domain == "climate":
                hass.states.async_set(state.entity_id, state.state, {**state.attributes, **{
                    key: call.data[key] for key in ("target_temp_low", "target_temp_high", "temperature") if key in call.data
                }})
            elif call.domain == "media_player":
                status = {"turn_on": "on", "turn_off": "off", "media_play": "playing",
                          "media_pause": "paused"}.get(call.service, state.state)
                attrs = dict(state.attributes)
                if call.service in ("volume_up", "volume_down"):
                    delta = .05 if call.service == "volume_up" else -.05
                    attrs["volume_level"] = round(max(0, min(1, attrs["volume_level"] + delta)), 2)
                elif call.service == "volume_mute":
                    attrs["is_volume_muted"] = call.data["is_volume_muted"]
                hass.states.async_set(state.entity_id, status, attrs)
            elif call.domain == "fan":
                attrs = dict(state.attributes)
                status = state.state
                if call.service in ("increase_speed", "decrease_speed"):
                    delta = 10 if call.service == "increase_speed" else -10
                    attrs["percentage"] = max(0, min(100, attrs["percentage"] + delta))
                else:
                    status = {"turn_on": "on", "turn_off": "off", "toggle": "off" if status == "on" else "on"}[call.service]
                hass.states.async_set(state.entity_id, status, attrs)
            elif call.domain == "input_select":
                hass.states.async_set(state.entity_id, call.data["option"], state.attributes)

        for domain, names in {
            "script": ("activity_power",), "automation": ("trigger",), "climate": ("set_temperature",),
            "media_player": ("turn_on", "turn_off", "media_play", "media_pause", "media_next_track", "media_previous_track",
                             "volume_up", "volume_down", "volume_mute"),
            "fan": ("toggle", "turn_on", "turn_off", "increase_speed", "decrease_speed"), "remote": ("send_command",),
            "input_select": ("select_option",),
        }.items():
            for name in names:
                hass.services.async_register(domain, name, service)
        handlers = {name: getattr(integration, name) for name in
                    ("draft_get", "draft_save", "draft_validate", "draft_preview", "draft_compile",
                     "draft_template", "draft_test_mode", "draft_test_press")}
        handlers["get"] = integration.get_menu
        handlers["save"] = integration.save_menu

        async def dispatch(request):
            payload = await request.json()
            command = payload.pop("type").removeprefix(f"{DOMAIN}/")
            if "readout" in faults and command == "draft_preview" and "readouts" in payload:
                return web.json_response({"error": "fixture_offline", "message": "Fixture readouts unavailable."})
            if "template" in faults and command == "draft_template":
                return web.json_response({"error": "fixture_offline", "message": "Fixture template unavailable."})
            response = asyncio.get_running_loop().create_future()
            subscriptions = sessions.setdefault(request.headers.get("X-Fixture-Session", ""), {})
            conn = SimpleNamespace(user=SimpleNamespace(is_admin=True),
                                   subscriptions=subscriptions, context=lambda _: Context(),
                                   send_result=lambda _, data: response.set_result(data),
                                   send_error=lambda _, code, msg: response.set_result({"error": code, "message": msg}))
            handler = handlers[command]
            message = {"id": 1, "type": f"{DOMAIN}/{command}", **payload}
            handler(hass, conn, handler._ws_schema(message) if handler._ws_schema else message)
            result = await asyncio.wait_for(response, 7)
            if command == "draft_get" and handheld_case and "handheld" in result:
                ready = handheld_case == "ready"
                result["handheld"] = {
                    "paired_address": "AA:BB:CC:DD:EE:FF",
                    "connected": handheld_case != "disconnected",
                    "acknowledged_revision": result["revision"] if ready else None,
                    "pinned_revision": result["revision"] if ready else None,
                    "dispatch_enabled": ready,
                    "dispatch_ready": ready,
                }
            return web.json_response(result)

        async def index(_):
            return web.Response(text=INDEX, content_type="text/html")

        async def states(_):
            return web.json_response({
                state.entity_id: {"entity_id": state.entity_id, "state": state.state,
                                  "attributes": dict(state.attributes)}
                for state in hass.states.async_all()
            })

        async def observed_calls(_):
            return web.json_response(calls)

        async def simulate_fault(request):
            fault = request.match_info["fault"]
            if request.match_info["state"] == "on":
                faults.add(fault)
            else:
                faults.discard(fault)
            return web.json_response({f"{fault}_fault": fault in faults})

        async def simulate_handheld(request):
            nonlocal handheld_case
            handheld_case = request.match_info["case"]
            saved = await remote.drafts.load()
            if saved["revision"] == 0:
                await remote.drafts.save(saved["draft"], 0)
            return web.json_response({"handheld_case": handheld_case})

        app = web.Application(client_max_size=65536)
        app.router.add_get("/", index)
        app.router.add_get("/fixture/states", states)
        app.router.add_get("/fixture/calls", observed_calls)
        app.router.add_post("/fixture/{fault:readout|template}-fault/{state:on|off}", simulate_fault)
        app.router.add_post("/fixture/handheld/{case:disconnected|needs-enable|ready}", simulate_handheld)
        app.router.add_post("/fixture/ws", dispatch)
        app.router.add_static("/ununiversal_remote/", Path(integration.__file__).parent)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        print(f"http://{runner.addresses[0][0]}:{runner.addresses[0][1]}/", flush=True)
        try:
            await asyncio.Event().wait()
        finally:
            await runner.cleanup()
            await remote.stop()


if __name__ == "__main__":
    asyncio.run(main())
