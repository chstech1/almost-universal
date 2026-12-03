"""Queue saved send-only firmware builds and supervise one DSP deployment."""

from asyncio import Lock, sleep, timeout
from contextlib import asynccontextmanager
from dataclasses import asdict, replace
from hashlib import sha256
import json
import logging
from pathlib import Path
import re
from secrets import token_hex
from time import time
from zipfile import BadZipFile

from bleak.exc import BleakError
from homeassistant.helpers.storage import Store

from .authored_actions import AuthoredActionsPin, authored_actions
from .firmware_transfer import check_proxy, deploy_dsp, firmware_proxies, proxy_name, recovery_address
from .menu import CONTROLS, DOMAIN
from .menu_draft import _page_bindings, compile_summary, expanded_favorites
from .ota_protocol import STOCK_V48_SHA256, OtaError, load_package
from .stock import AUTHORED_BUTTONS, StockRemote

LOGGER = logging.getLogger(__name__)
SHARE = Path("/share/almost-universal")
TRANSFER_LOCK = f"{DOMAIN}.bluetooth_deployment"
ADDRESS = re.compile(r"(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}")


def _check_layout(draft, flow):
    """Check the native navigation constraints before queuing a compiler job."""
    pages = expanded_favorites(draft)["pages"]
    destinations = {draft["entry"]}
    for route in flow["routes"]:
        if not route["reachable"] or not route.get("active", True) or route["destination"] == route["source"]:
            continue
        source, destination = pages[str(route["source"])], route["destination"]
        if destination in destinations:
            return f"{pages[str(destination)]['title']} must have a single forward route. Use Back to return."
        destinations.add(destination)
        if "button" in route and source.get("dpad") == "cursor" and len(source["items"]) > 1:
            return f"Use a screen item to open a page from {source['title']}."
    for page_id in flow["reachable"]:
        page = pages[str(page_id)]
        if page.get("layout") == "tiles" and len(page["items"]) > 4 + bool(page.get("favorites_row")):
            return f"{page['title']} supports four tiles. Use a list for more items."
        if page.get("dpad") == "cursor" and not page["items"]:
            return f"Add a screen item on {page['title']} or change its D-pad role."
        for gesture, control, active in _page_bindings(page):
            if not active or "button" not in gesture:
                continue
            button = gesture["button"]
            if "action" in control and CONTROLS.index(button) + 1 not in AUTHORED_BUTTONS:
                return f"{page['title']} assigns a command to a reserved key. Use A, B, C or a device key."
            if ("link" in control or "back" in control) and button not in (*CONTROLS[:4], "back"):
                return f"{page['title']} assigns navigation to a device key. Use a screen item, soft key, or Back."
    return None


class FirmwareJobs:
    """Keep build metadata and command authorization in Home Assistant storage."""

    def __init__(self, remote):
        self.remote = remote
        self.store = Store(remote.hass, 1, f"{DOMAIN}.{remote.entry.entry_id}.firmware",
                           private=True, atomic_writes=True)
        self.releases_store = Store(remote.hass, 1, f"{DOMAIN}.{remote.entry.entry_id}.releases",
                                    private=True, atomic_writes=True)
        self.releases = None
        self.job = None
        self.deploying = False
        self.closed = False
        self.progress = ""
        self.lock = Lock()

    @asynccontextmanager
    async def _transfer(self):
        lock = self.remote.hass.data.setdefault(TRANSFER_LOCK, Lock())
        if lock.locked():
            self._report("Waiting for the other remote’s Bluetooth update")
        async with lock:
            yield

    async def _record_release(self, job, saved, context):
        release = {"job": {**job}, "saved": saved, "verified_at": time(),
                   "user_id": getattr(context, "user_id", None)}
        current = self.releases.get("installed")
        if current and current["job"]["id"] != job["id"]:
            self.releases["previous"] = current
        self.releases["installed"] = release
        await self.releases_store.async_save(self.releases)

    def _release_status(self):
        return {
            "installed_revision": (self.releases.get("installed") or {}).get("saved", {}).get("revision"),
            "rollback_revision": (self.releases.get("previous") or {}).get("saved", {}).get("revision"),
            "history": self.releases.get("history", []),
        }

    async def _log_transfer(self, job, operation):
        history = self.releases.get("history", [])
        progress = self.progress
        history.insert(0, {"operation": operation, "when": time(), "revision": job["pin"]["revision"],
                           "state": job.get("deployment"), "detail": job.get("deployment_detail") or progress,
                           "adapter": job.get("proxy_source")})
        self.releases["history"] = history[:12]
        await self.releases_store.async_save(self.releases)

    def _read_queue(self, job, check_stock=False):
        try:
            online = time() - (SHARE / "worker-v2").stat().st_mtime < 15
        except FileNotFoundError:
            online = False
        stock = (SHARE / "stock.zip").is_file()
        if stock and check_stock:
            try:
                stock = load_package(SHARE / "stock.zip")[0] == STOCK_V48_SHA256
            except (OSError, OtaError, BadZipFile):
                stock = False
        result = {}
        if job:
            try:
                result = json.loads((SHARE / "jobs" / job["id"] / "result.json").read_bytes())
            except FileNotFoundError:
                pass
            if result.get("status", "queued") in ("queued", "building") and job["expires"] < time():
                result = {"status": "failed", "detail": "The build timed out. Check the compiler app and retry."}
        return online, stock, result

    def _enqueue(self, job, layout, pin):
        folder = SHARE / "jobs" / job["id"]
        folder.mkdir(parents=True)
        (folder / "layout.json").write_bytes(layout)
        (folder / "pin.json").write_text(json.dumps(pin), encoding="utf-8")
        request = folder / "request.tmp"
        request.write_text(json.dumps({"expires": job["expires"]}), encoding="utf-8")
        request.replace(folder / "request.json")

    def _verified_dsp(self, job, result, pin):
        if (result.get("layout_sha256"), result.get("tag")) != (pin.layout_sha256, pin.tag.hex()):
            raise OtaError("The compiler result does not match this saved draft build.")
        try:
            if load_package(SHARE / "stock.zip")[0] != STOCK_V48_SHA256:
                raise OtaError("The original v4.8 stock ZIP is required before deploying.")
            digest, images = load_package(SHARE / "jobs" / job["id"] / "firmware.zip")
        except BadZipFile as error:
            raise OtaError("The built firmware archive is invalid.") from error
        if digest != result["sha256"] or set(images) != {"DSP.bin"}:
            raise OtaError("The build artifact did not match its verified checksum.")
        dsp = images["DSP.bin"]
        if len(dsp) != 458_540 or sha256(dsp).hexdigest() != result["dsp_sha256"]:
            raise OtaError("The DSP did not match its verified length and checksum.")
        return dsp

    async def _queue_build(self, saved, ble, *, source=None):
        flow, layout = compile_summary(saved["draft"])
        if reason := flow["blocked_reason"] or _check_layout(saved["draft"], flow):
            raise ValueError(reason)
        actions = authored_actions(saved["draft"], flow["reachable"])
        if not actions:
            raise ValueError("Add a supported Home Assistant command to the saved layout before building.")
        pin = AuthoredActionsPin(ble.address.casefold(), ble.manufacturer_id.hex(), saved["revision"],
                                 flow["layout_sha256"], token_hex(32), "")
        pin = replace(pin, fingerprint=pin.sign(actions))
        job = {"id": token_hex(16), "expires": time() + 300, "pin": asdict(pin)}
        if source:
            job["proxy_source"] = source
        projected = {"tag": pin.tag.hex(), "layout_sha256": pin.layout_sha256, "slots": sorted(actions)}
        await self.remote.hass.async_add_executor_job(self._enqueue, job, layout, projected)
        self.job = job
        await self.store.async_save(job)
        return job, pin

    async def handle(self, operation, message, context):
        remote = self.remote
        if self.closed or remote.hass.is_stopping:
            raise ValueError("Home Assistant is closing the firmware workspace.")
        ble = remote.ble
        if not isinstance(ble, StockRemote) or not ADDRESS.fullmatch(ble.address):
            if operation == "status":
                return {"status": "unavailable", "detail": "Configure the v4.8 stock handheld over Bluetooth."}
            raise ValueError("Configure the v4.8 stock handheld over Bluetooth first.")
        if self.deploying:
            if operation == "status":
                return {"status": "deploying", "detail": self.progress}
            raise ValueError("Wait for the current Bluetooth deployment to finish.")
        async with self.lock:
            if self.job is None:
                self.job = await self.store.async_load() or {}
            if self.deploying:
                if operation == "status":
                    return {"status": "deploying", "detail": self.progress}
                raise ValueError("Wait for the current Bluetooth deployment to finish.")
            if self.releases is None:
                self.releases = await self.releases_store.async_load() or {}
            job = self.job
            hass = remote.hass
            online, stock, result = await hass.async_add_executor_job(self._read_queue, job, operation in ("build", "update", "preflight"))
            saved = await remote.drafts.load()
            revision = saved["revision"]
            status = result.get("status", "queued" if job else "idle")
            source = message.get("proxy_source", self.releases.get("proxy_source"))
            if operation == "set_proxy":
                if source:
                    proxy_name(hass, source)
                self.releases["proxy_source"] = source
                await self.releases_store.async_save(self.releases)
            if "installed" not in self.releases and job.get("deployment") == "returned":
                try:
                    old_pin = AuthoredActionsPin.parse(job["pin"])
                    if (old_pin.address == ble.address.casefold()
                            and old_pin.manufacturer_id == ble.manufacturer_id.hex()):
                        old_pin.actions(saved)
                        await self._record_release(job, saved, None)
                except ValueError:
                    pass
            if operation == "preflight":
                flow, _ = compile_summary(saved["draft"])
                issues = []
                if not online:
                    issues.append("Start the firmware compiler app.")
                if not stock:
                    issues.append("Supply the exact stock v4.8 ZIP.")
                if reason := flow["blocked_reason"] or _check_layout(saved["draft"], flow):
                    issues.append(reason)
                if not revision:
                    issues.append("Save a draft before updating the remote.")
                if not flow["blocked_reason"] and not authored_actions(saved["draft"], flow["reachable"]):
                    issues.append("Add a supported command before building.")
                if source:
                    try:
                        proxy_name(hass, source)
                    except ValueError as error:
                        issues.append(str(error))
                return {"ready": not issues, "issues": issues, "reachable_pages": len(flow["reachable"]),
                        "layout_bytes": flow["bytes"], "connected": ble.is_active(ble.active),
                        "worker_online": online, "stock_present": stock}
            if operation == "rollback":
                previous = self.releases.get("previous")
                if not previous:
                    raise ValueError("No earlier verified firmware is available for this remote.")
                prior_job = {**previous["job"]}
                prior_pin = AuthoredActionsPin.parse(prior_job["pin"])
                if (prior_pin.address != ble.address.casefold()
                        or prior_pin.manufacturer_id != ble.manufacturer_id.hex()):
                    raise ValueError("The earlier firmware belongs to a different remote.")
                previous_saved = previous["saved"]
                prior_pin.actions(previous_saved)
                _, _, prior_result = await hass.async_add_executor_job(self._read_queue, prior_job)
                if prior_result.get("status") != "ready":
                    raise ValueError("The earlier verified firmware artifact is unavailable.")
                dsp = await hass.async_add_executor_job(self._verified_dsp, prior_job, prior_result, prior_pin)
                adapter = proxy_name(hass, source) if source else None
                self.deploying = True
                self.progress = f"Preparing verified firmware revision {prior_pin.revision}"
                try:
                    remote.entry.async_create_background_task(
                        hass, self._deploy(ble, recovery_address(ble.address), prior_pin, dsp, prior_job, source,
                                           adapter, context, rollback_saved=previous_saved),
                        "Almost Universal firmware rollback")
                except BaseException:
                    self.deploying = False
                    raise
                return {"status": "deploying", "detail": self.progress}

            if operation == "check_proxy":
                if not source:
                    raise ValueError("Select an ESPHome proxy to check.")
                recovery = (self._recovery_address(message, ble) if message.get("recovery_address")
                            else recovery_address(ble.address))
                proxy_name(hass, source)
                self.deploying = True
                self.progress = "Checking the remote over the selected proxy"
                try:
                    async with self._transfer():
                        await ble.stop()
                        detail = await check_proxy(hass, ble.address, recovery, ble.manufacturer_id, source)
                finally:
                    try:
                        if not hass.is_stopping:
                            ble.start(ble.bluetooth)
                    finally:
                        self.deploying = False
                return {"proxy_check": detail}
            if operation in ("build", "update"):
                if not online:
                    raise ValueError("Start Almost Universal Firmware Compiler 0.1.2.")
                if not stock:
                    raise ValueError("Supply the exact stock v4.8 ZIP.")
                if status in ("queued", "building"):
                    raise ValueError("A saved draft is already building.")
                if revision < 1 or revision != message.get("revision"):
                    raise ValueError("Save or reload the draft before building its firmware.")
                adapter = proxy_name(hass, source) if operation == "update" and source else None
                job, pin = await self._queue_build(saved, ble, source=source)
                if operation == "update":
                    self.deploying = True
                    self.progress = f"Building firmware from saved draft revision {revision}"
                    try:
                        remote.entry.async_create_background_task(
                            hass, self._update(ble, pin, job, source, adapter, context),
                            "Almost Universal firmware update")
                    except BaseException:
                        self.deploying = False
                        raise
                    return {"status": "deploying", "detail": self.progress}
                status, result = "queued", {"detail": "Saved draft queued for compilation"}
            if job:
                pin = AuthoredActionsPin.parse(job["pin"])
                current = (pin.revision == revision and pin.address == ble.address.casefold()
                           and pin.manufacturer_id == ble.manufacturer_id.hex())
                deployment = job.get("deployment")
                if operation in ("deploy", "enable"):
                    if not current or status != "ready" or revision != message.get("revision"):
                        raise ValueError("Build firmware from the current saved draft first.")
                    if not message.get("confirmed"):
                        raise ValueError("Confirm the handset is showing its normal menu first.")
                if operation == "deploy":
                    recovery = self._recovery_address(message, ble)
                    adapter = proxy_name(hass, source) if source else None
                    if self.closed or hass.is_stopping:
                        raise ValueError("Home Assistant is closing the firmware workspace.")
                    self.deploying = True
                    self.progress = "Verifying the built firmware and preparing Bluetooth"
                    try:
                        dsp = await hass.async_add_executor_job(self._verified_dsp, job, result, pin)
                        job["deployment"] = "interrupted"
                        job.pop("deployment_detail", None)
                        job["recovery_address"] = recovery
                        await self.store.async_save(job)
                        remote.entry.async_create_background_task(
                            hass, self._deploy(ble, recovery, pin, dsp, job, source, adapter),
                            "Almost Universal DSP deployment")
                    except BaseException:
                        self.deploying = False
                        raise
                    return {"status": "deploying", "detail": self.progress}
                if operation == "enable":
                    if deployment != "returned":
                        raise ValueError("A successful Bluetooth return is required before enabling commands.")
                    await remote.handheld_actions("enable", context, job["pin"])
                if not current and status == "ready":
                    status, result = "stale", {"detail": "The saved draft or paired handheld changed. Build again."}
            elif operation in ("deploy", "enable"):
                raise ValueError("Build the saved draft first.")
            return {"status": status, "detail": result.get("detail"), "worker_online": online, "stock_present": stock,
                    "revision": revision, "built_revision": job.get("pin", {}).get("revision"),
                    "dsp_sha256": result.get("dsp_sha256"), "recovery_address": job.get("recovery_address"),
                    "deployment": job.get("deployment"), "deployment_detail": job.get("deployment_detail"),
                    "proxies": firmware_proxies(hass),
                    "proxy_source": self.releases.get("proxy_source", job.get("proxy_source")),
                    "enabled": remote.authored_status(revision)["dispatch_ready"], **self._release_status()}

    @staticmethod
    def _recovery_address(message, ble):
        recovery = message.get("recovery_address", "").strip().upper()
        if not ADDRESS.fullmatch(recovery) or recovery.casefold() == ble.address.casefold():
            raise ValueError("Enter the verified recovery Bluetooth address of this handheld.")
        return recovery

    def _report(self, message):
        self.progress = message

    async def _update(self, ble, pin, job, source, adapter, context):
        hass = self.remote.hass
        try:
            while True:
                _, _, result = await hass.async_add_executor_job(self._read_queue, job)
                status = result.get("status", "queued")
                if status == "ready":
                    break
                if status not in ("queued", "building"):
                    raise OtaError(result.get("detail", "The firmware compiler did not finish."))
                await sleep(1)
            dsp = await hass.async_add_executor_job(self._verified_dsp, job, result, pin)
            recovery = recovery_address(ble.address)
            job.update(deployment="interrupted", recovery_address=recovery)
            await self.store.async_save(job)
            await self._deploy(ble, recovery, pin, dsp, job, source, adapter, context)
        except (OSError, KeyError, ValueError, OtaError) as error:
            job.update(deployment="failed", deployment_detail=str(error))
            await self.store.async_save(job)
            await self._log_transfer(job, "update")
        finally:
            self.deploying = False

    async def _deploy(self, ble, recovery, pin, dsp, job, source, adapter, context=None, *, rollback_saved=None):
        remote = self.remote
        detached = False
        if source:
            job["proxy_source"] = source
        else:
            job.pop("proxy_source", None)

        def report(message):
            self._report(f"{adapter} · {message}" if adapter else message)

        try:
            async with self._transfer(), remote.drafts.locked_snapshot() as editable:
                saved = rollback_saved if rollback_saved is not None else editable
                pin.actions(saved)
                detached = True
                await ble.stop()
                returned = await deploy_dsp(remote.hass, ble.address, recovery, ble.manufacturer_id,
                                            dsp, report, source, before_handoff=remote._prepare_handoff)
            job["deployment"] = "returned" if returned else "awaiting_remote"
            job["deployment_detail"] = ("DSP checksum verified and normal Bluetooth returned." if returned else
                                        "DSP checksum verified. Normal Bluetooth did not return in three minutes.")
            if returned:
                await self._record_release(job, saved, context)
            if returned and context is not None and not remote.hass.is_stopping:
                detached = False
                ble.start(ble.bluetooth)
                report("Reconnecting the remote and enabling draft commands")
                try:
                    async with timeout(30):
                        while not ble.is_active(ble.active):
                            await sleep(0.25)
                    await remote.handheld_actions("enable", context, job["pin"], firmware_update=True, installed=saved)
                except (TimeoutError, ValueError) as error:
                    job["deployment_detail"] += " " + (str(error) or "Draft commands did not reconnect.")
        except (OSError, ValueError, OtaError, BleakError, TimeoutError) as error:
            job["deployment"] = "failed"
            job["deployment_detail"] = str(error) or "Bluetooth did not answer in time."
        finally:
            if adapter and job.get("deployment_detail"):
                job["deployment_detail"] = f"{adapter} · {job['deployment_detail']}"
            try:
                if detached and not remote.hass.is_stopping:
                    ble.start(ble.bluetooth)
                if rollback_saved is None:
                    await self.store.async_save(job)
                await self._log_transfer(job, "rollback" if rollback_saved is not None else "update")
            finally:
                self.deploying = False
                LOGGER.info("Send-only firmware deployment finished with state %s", job["deployment"])
