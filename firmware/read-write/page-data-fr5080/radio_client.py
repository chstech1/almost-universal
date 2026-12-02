"""Authenticated FR5080 carrier for the existing HA PageProvider and artwork sender."""
from struct import pack, unpack_from
from zlib import crc32


def _uuid(n):
    return f"13f700{n:02x}-7e61-4c69-9a28-9d39a8d01001"


class PageRadio:
    """One bound client per enrolled activation. Calls run serially on the HA event loop."""
    def __init__(self, client, nonce, limit, artwork):
        self.client = client
        self.nonce = nonce
        self.limit = limit
        self.artwork = artwork
        self.batch = None
        self.frames = None
        self.next_frame = None

    @classmethod
    async def open(cls, client, *, max_value):
        caps = bytes(await client.read_gatt_char(_uuid(0x21)))
        if len(caps) != 20 or caps[0] != 2 or not caps[1] & 1 or not any(caps[4:]):
            raise ValueError("page service has no active enrolled session")
        limit = min(max_value-20, int.from_bytes(caps[2:4],"little"), 256)
        if limit < 20:
            raise ValueError("ATT record capacity is too small")
        return cls(client, caps[4:], limit, bool(caps[1]&2))

    async def pending(self):
        raw = bytes(await self.client.read_gatt_char(_uuid(0x25)))
        if not raw:
            return None
        if len(raw)<25 or raw[:16] != self.nonce:
            raise ConnectionError("page activation changed")
        serial, visit, kind = unpack_from("<IIB",raw,16)
        if not serial or not visit or (kind,len(raw)-25) not in ((4,12),(3,20)):
            raise ValueError("invalid DSP return record")
        return serial, visit, kind, raw[25:]

    async def confirm(self, serial):
        await self.client.write_gatt_char(_uuid(0x26),self.nonce+pack("<I",serial),response=True)

    async def state(self, visit, frame):
        if not 18<len(frame)<=self.limit or int.from_bytes(frame[10:14],"little")!=visit:
            raise ValueError("invalid page record")
        await self.client.write_gatt_char(_uuid(0x22),self.nonce+pack("<I",visit)+frame,response=True)
        receipt = bytes(await self.client.read_gatt_char(_uuid(0x27)))
        if len(receipt)!=27 or receipt[:16]!=self.nonce:
            raise ConnectionError("page activation changed")
        if receipt[16:26] != pack("<I",visit)+frame[2:6]+frame[14:16] or receipt[26]>1:
            raise ValueError("unexpected page admission receipt")
        return bool(receipt[26])

    async def artwork_record(self, visit, kind, record):
        if not self.artwork or not visit or not (
                kind==1 and len(record)==12 or kind==2 and 8<len(record)<=self.limit):
            raise ValueError("invalid artwork record")
        await self.client.write_gatt_char(_uuid(0x23 if kind==1 else 0x24),
                                          self.nonce+pack("<I",visit)+record,response=kind==1)

    async def flush(self, provider, monotonic, now):
        """Send one state's next fragment. A busy ARM slot retains the same fragment."""
        batch = provider.offer(monotonic, now)
        if batch is not self.batch:
            self.batch = batch
            self.frames = batch.frames(self.limit) if batch else iter(())
            self.next_frame = next(self.frames, None)
        if batch is None or self.next_frame is None:
            return False
        owner, visit = batch.scope
        if owner != self.nonce:
            raise ConnectionError("page provider belongs to another activation")
        if not await self.state(visit, self.next_frame):
            return False
        self.next_frame = next(self.frames, None)
        return self.next_frame is None and provider.sent(batch, monotonic)

    async def artwork_credit(self, visit, transfer, data, status):
        """Answer one DSP request or cumulative credit for a bound packed image."""
        if not self.artwork or not isinstance(data, bytes) or len(status) != 20:
            raise ValueError("invalid artwork status or asset")
        ident, start, end, total, cap, phase, options = unpack_from("<IIIIHBB", status)
        window = options & 15
        if (not visit or not ident or ident != transfer or total != len(data) or
                options >> 4 != 1 or total != 12416 or window > 8 or not 20 <= cap <= self.limit or
                not 0 <= start <= end <= total):
            raise ValueError("artwork status does not match the active asset")
        stride = cap - 8
        if phase == 1 and start == end == 0:
            await self.artwork_record(visit, 1, pack("<III", ident, total, crc32(data)))
            return 0
        if phase == 3 and start == end == total:
            return 0
        if phase == 4:
            raise OSError("DSP rejected artwork")
        # The DSP can reduce its window after issuing credit. Honor the earlier
        # grant up to the protocol's eight-record ceiling.
        if (phase != 2 or start % stride or (end != total and end % stride) or
                end - start > 8 * stride):
            raise ValueError("invalid artwork credit range")
        count = 0
        for pos in range(start, end, stride):
            await self.artwork_record(visit, 2, pack("<II", ident, pos) + data[pos:pos+stride])
            count += 1
        return count
