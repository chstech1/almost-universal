"""Read-only page subscriptions. Call on the HA event loop with a verified session."""
from dataclasses import dataclass
from datetime import datetime
from math import isfinite
from struct import Struct, pack
from unicodedata import category

CONTROL = Struct("<BBBBII")
HEADER = Struct("<BBIIIHH")
OPEN, CLOSE, RESYNC = 1, 2, 3
SNAPSHOT, DELTA = 0x21, 0x22
MISSING, BOOL, NUMBER, ENUM, TEMP, TEXT, POSITION = range(7)
EMPTY = (MISSING, b"")
U32_MAX = 0xffffffff
FIELDS = {
    "light_power": ("light", BOOL), "light_brightness": ("light", NUMBER),
    "switch_power": ("switch", BOOL), "fan_power": ("fan", BOOL), "fan_speed": ("fan", NUMBER),
    "cover_position": ("cover", NUMBER), "cover_state": ("cover", ENUM),
    "tv_power": ("media_player", ENUM), "tv_mute": ("media_player", BOOL),
    "tv_volume": ("media_player", NUMBER), "tv_input": ("media_player", TEXT),
    "tv_app": ("media_player", TEXT), "now_playing": ("media_player", TEXT),
    "media_title": ("media_player", TEXT), "media_artist": ("media_player", TEXT),
    "playback_state": ("media_player", ENUM), "media_position": ("media_player", POSITION),
    "room_temperature": ("climate", TEMP), "heat_target": ("climate", TEMP), "cool_target": ("climate", TEMP),
}
PLAYBACK = ("off", "standby", "on", "idle", "buffering", "paused", "playing")
COVER = ("closed", "opening", "open", "closing")
LEVEL = {"light_brightness": ("brightness", 255), "fan_speed": ("percentage", 100),
         "cover_position": ("current_position", 100), "tv_volume": ("volume_level", 1)}
LABEL = {"tv_input": "source", "tv_app": "app_name", "now_playing": "media_title",
         "media_title": "media_title", "media_artist": "media_artist"}


def numeric(value, low, high):
    return type(value) in (int, float) and low <= value <= high and isfinite(value)


def project(kind, state, now, unit):
    """Return the projected wire value and a stable comparison key for change detection."""
    if state is None or state.state in ("unknown", "unavailable"):
        return EMPTY, EMPTY
    status, attrs = state.state, state.attributes
    result = EMPTY
    if kind in ("light_power", "switch_power", "fan_power") and status in ("on", "off"):
        result = BOOL, bytes([status == "on"])
    elif kind == "tv_mute" and type(attrs.get("is_volume_muted")) is bool:
        result = BOOL, bytes([attrs["is_volume_muted"]])
    elif kind == "tv_power" and status in PLAYBACK:
        result = ENUM, bytes([0 if status == "off" else 1 if status == "standby" else 2])
    elif kind in ("playback_state", "cover_state"):
        choices = PLAYBACK if kind == "playback_state" else COVER
        if status in choices:
            result = ENUM, bytes([choices.index(status)])
    elif kind in LEVEL:
        attr, upper = LEVEL[kind]
        value = attrs.get(attr)
        if numeric(value, 0, upper):
            result = NUMBER, pack("<h", round(value * 100 / upper))
    elif kind in LABEL and status not in ("off", "standby"):
        value = attrs.get(LABEL[kind])
        if isinstance(value, str) and (kind in ("tv_input", "tv_app") or status in ("playing", "paused", "buffering")):
            cleaned = "".join(" " if ch.isspace() else ch for ch in value
                              if ch.isspace() or category(ch) not in ("Cc", "Cs"))
            raw = " ".join(cleaned.split()).encode("utf8")[:48].decode("utf8", "ignore").encode("utf8")
            if raw:
                result = TEXT, raw
    elif kind == "media_position" and status in ("playing", "paused", "buffering"):
        pos, duration = attrs.get("media_position"), attrs.get("media_duration")
        if numeric(pos, 0, U32_MAX-1):
            limit = int(duration) if numeric(duration, 0, U32_MAX-1) else U32_MAX
            stamp = attrs.get("media_position_updated_at")
            if isinstance(stamp, str):
                try:
                    stamp = datetime.fromisoformat(stamp)
                except ValueError:
                    stamp = None
            stamp = stamp if isinstance(stamp, datetime) and stamp.utcoffset() is not None else None
            playing = status == "playing"
            age = max(0, (now-stamp).total_seconds()) if playing and stamp else 0
            value = POSITION, pack("<IIB", min(limit, int(pos+age)), limit, playing)
            return value, (POSITION, pos, limit, playing, stamp, attrs.get("media_content_id"))
    elif kind in ("room_temperature", "heat_target", "cool_target"):
        attr = "current_temperature"
        if kind != "room_temperature":
            mode = kind.split("_")[0]
            if status not in (mode, "heat_cool"):
                return EMPTY, EMPTY
            attr = "temperature" if status == mode else ("target_temp_low" if mode == "heat" else "target_temp_high")
        value = attrs.get(attr)
        code = {"°C": 1, "°F": 2}.get(attrs.get("temperature_unit", unit))
        if code and numeric(value, -999.9, 999.9):
            result = TEMP, pack("<Bh", code, round(value*10))
    return result, result


@dataclass(frozen=True)
class Batch:
    scope: tuple
    kind: int
    page: int
    sequence: int
    revision: int
    body: bytes

    def frames(self, cap=244):
        if not 20 <= cap <= 256:
            raise ValueError("record size must be 20 through 256")
        for off in range(0, len(self.body), cap-HEADER.size):
            yield (HEADER.pack(self.kind, self.page, self.sequence, self.revision, self.scope[1], off, len(self.body))
                   + self.body[off:off+cap-HEADER.size])


class PageProvider:
    """One instance per authenticated activation. A close permanently retires that visit."""
    def __init__(self, owner, revision, pages, get_state, listen, is_current, unit=None):
        self.owner, self.revision = owner, revision
        self.get_state, self.listen, self.is_current, self.unit = get_state, listen, is_current, unit
        self.pages = {}
        for page, fields in pages.items():
            slots = {}
            for key, binding in fields.items():
                slot, kind, target = int(key), binding["kind"], binding["target"]
                if slot in slots or not 1 <= slot <= 8 or kind not in FIELDS or not isinstance(target, str) or not target.startswith(FIELDS[kind][0]+"."):
                    raise ValueError("invalid configured page binding")
                slots[slot] = (kind, target)
            if slots:
                self.pages[int(page)] = dict(sorted(slots.items()))
        self.highest = 0
        self.retired = False
        self.unsubscribe = None
        self.close()

    def close(self):
        if self.unsubscribe:
            self.unsubscribe()
        self.unsubscribe = None
        self.scope = self.pending = None
        self.dirty = set()
        self.keys = {}
        self.sequence = 0
        self.full = True
        self.next_due = 0

    def ready(self):
        if self.retired or not self.is_current(self.owner):
            self.retired = True
            self.close()
            return False
        return True

    def control(self, owner, source_visit, raw):
        if not self.ready() or owner != self.owner or len(raw) != CONTROL.size:
            return False
        version, op, page, mask, rev, visit = CONTROL.unpack(raw)
        if (version != 2 or rev != self.revision or not visit or visit != source_visit or
                page not in self.pages or visit < self.highest or op not in (OPEN, CLOSE, RESYNC)):
            return False
        all_slots = self.pages[page]
        if not mask or mask & ~sum(1 << (i-1) for i in all_slots):
            return False
        same = self.scope == (owner, visit) and (page, mask) == (self.page, self.mask)
        if op == CLOSE:
            if visit == self.highest and not same:
                return False
            self.close()
            self.highest = visit
            return True
        if op == RESYNC and same:
            # Retire any partially transmitted sequence and start a fresh full batch.
            self.pending = None
            self.full = True
            return True
        if visit == self.highest:
            return same
        # A resync for a fresh visit also recovers a lost opening request.
        self.close()
        self.highest = visit
        self.scope, self.page, self.mask = (owner, visit), page, mask
        self.slots = {i: v for i, v in all_slots.items() if mask & (1 << (i-1))}
        entities = frozenset(entity for _, entity in self.slots.values())
        scope = self.scope
        def changed(entity):
            if self.scope == scope and entity in entities:
                self.dirty.add(entity)
        self.unsubscribe = self.listen(entities, changed)
        return True

    def offer(self, monotonic, now):
        """Call on open, resync, or a flush tick. Retry the same batch on a busy output."""
        if not self.ready() or not self.scope:
            return None
        if self.pending:
            return self.pending[0]
        if not self.full and (not self.dirty or monotonic < self.next_due):
            return None
        sampled, keys, body = {}, {}, bytearray()
        for slot, (kind, entity) in self.slots.items():
            if not self.full and entity not in self.dirty:
                continue
            if entity not in sampled:
                sampled[entity] = self.get_state(entity)
            (t, value), key = project(kind, sampled[entity], now, self.unit)
            keys[slot] = key
            if self.full or self.keys.get(slot) != key:
                body.extend(bytes([slot, t, len(value)]) + value)
        self.dirty.clear()
        if not body:
            return None
        if self.sequence == U32_MAX:
            self.close()
            raise OverflowError("open a fresh page visit")
        self.sequence += 1
        batch = Batch(self.scope, SNAPSHOT if self.full else DELTA, self.page, self.sequence,
                      self.revision, bytes(body))
        self.pending = batch, keys
        self.full = False
        return batch

    def sent(self, batch, monotonic):
        if not self.ready() or not self.pending or self.pending[0] is not batch:
            return False
        self.keys.update(self.pending[1])
        self.pending = None
        self.next_due = monotonic + .250
        return True


class PageSender:
    """Pump one batch into a bounded, ordered, session-bound record transport."""
    def __init__(self, provider, cap, enqueue):
        if not 20 <= cap <= 256:
            raise ValueError("invalid negotiated record size")
        self.provider, self.cap, self.enqueue = provider, cap, enqueue
        self.batch = self.frame = self.records = None

    def pump(self, monotonic, now):
        batch = self.provider.offer(monotonic, now)
        if batch is not self.batch:
            self.batch = batch
            self.records = batch.frames(self.cap) if batch else iter(())
            self.frame = next(self.records, None)
        if batch is None:
            return False
        while self.frame is not None:
            if not self.enqueue(batch.scope, self.frame):
                return False
            self.frame = next(self.records, None)
        return self.provider.sent(batch, monotonic)


def from_hass(hass, owner, revision, draft, is_current):
    """Create on HA's event loop. The carrier owns flush scheduling and grant retirement."""
    from homeassistant.core import callback
    from homeassistant.helpers.event import async_track_state_change_event

    def listen(entities, changed):
        @callback
        def on_event(event):
            changed(event.data["entity_id"])
        return async_track_state_change_event(hass, tuple(entities), on_event)

    pages = {page: entry.get("fields", {}) for page, entry in draft["pages"].items()}
    return PageProvider(owner, revision, pages, hass.states.get, listen, is_current,
                        hass.config.units.temperature_unit)
