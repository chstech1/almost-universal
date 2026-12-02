"""Offline two-core interop. The ARM relay runs continuously during each round trip."""
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from select import select
from struct import pack, unpack
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
import runpy
import shutil
import subprocess
import sys
import unittest

from build_offline import HERE, PROOF, ROOT, STOCK, PIN, build

sys.path.insert(0, str(PROOF))
import office_qemu
import test_climate_lifetime as lifetime
import normal_parser

NONCE = bytes(range(1, 17))
NEXT = NONCE[:-1] + b'\xf0'
ART = ROOT / "artifacts/universal-remote"
RECEIPT = "<16sIHBBh"


@contextmanager
def arm_process(elf):
    args = ["qemu-system-arm", "-M", "mps2-an385", "-cpu", "cortex-m3", "-display", "none",
            "-monitor", "none", "-serial", "none", "-chardev", "stdio,id=io,signal=off",
            "-semihosting-config", "enable=on,target=native,chardev=io", "-kernel", elf]
    with subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
        def step(op, args=b""):
            message = op.encode() + args
            if len(message) > 96:
                raise ValueError("fixture message too large")
            proc.stdin.write(message.ljust(96, b"\0"))
            proc.stdin.flush()
            if not select([proc.stdout], [], [], 5)[0]:
                raise TimeoutError(f"No ARM response to {op}")
            response = proc.stdout.read(40)
            if len(response) != 40:
                raise RuntimeError(f"Short ARM observation: {response!r}")
            return response[0], response[1], response[4:4+response[2]]
        try:
            yield step
            proc.stdin.write(b"Q" + bytes(95))
            proc.stdin.flush()
            if proc.wait(timeout=3):
                raise RuntimeError("ARM simulator failed")
        finally:
            proc.kill()


@contextmanager
def display_process(work):
    seed = work/"interactive-input"
    seed.write_bytes(bytes(55) + bytes((5,255)))
    args = ["qemu-system-xtensa", "-M", "sim", "-cpu", "de212", "-m", "16M", "-display", "none",
            "-monitor", "none", "-serial", "none", "-semihosting",
            "-device", "loader,file=render-test.elf,cpu-num=0",
            "-device", "loader,file=interactive-input,addr=0x600d0000,force-raw=on"]
    with subprocess.Popen(args, cwd=work, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
        def step(op, nonce=NONCE, visit=0, logical=b""):
            proc.stdin.write(lifetime.step(op,nonce,visit,logical))
            proc.stdin.flush()
            if not select([proc.stdout], [], [], 5)[0]:
                raise TimeoutError(f"No DSP response to {op}")
            return lifetime.TRACE.unpack(proc.stdout.read(lifetime.TRACE.size))
        try:
            yield step
            proc.stdin.write(lifetime.step("Q"))
            proc.stdin.flush()
            if proc.wait(timeout=3):
                raise RuntimeError("DSP simulator failed")
        finally:
            proc.kill()


def configure(arm, nonce=NONCE, generation=12, boot=3, flags=15):
    arm("S", bytes([17, 2, flags]) + pack("<II", generation, boot) + nonce)


def view(arm, instance, visit):
    arm("V", bytes(3) + pack("<II", instance, visit))


def event(arm, op, number, *, old=False):
    return arm(op, bytes([0, int(old), 0]) + pack("<I", number))


def capture(arm, data, offset, total, *, slot=0, peer=17, index=2, gen=12, auth=True, length=None,
            activation=NONCE, visit=1):
    meta = bytes([slot, 0, int(auth), offset, total, len(data) if length is None else length, 0,
                  peer, index]) + pack("<I", gen) + bytes(2)
    return arm("F", (meta+data).ljust(51, b"\0")+activation+pack("<I",visit))[0]


class RelayTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.elf = build()
        scratch = TemporaryDirectory(prefix="climate-interop-OFFLINE-")
        cls.addClassCleanup(scratch.cleanup)
        cls.work = Path(scratch.name)
        # Both staged provider files start as new files. Apply just those files in scratch.
        filters = ["--include=custom_components/ununiversal_remote/"+name
                   for name in ("view_state.py", "state_protocol.py")]
        for suffix, digest in [
            ("state", "2d609c58414073679bd9b5fa028bf0075939af36db61f37478c818d32a0cf336"),
            ("state-provider", "7061cc554a6e0d59960f327915d0ecd1205c954711a180daf8578a0347ebd8ee")]:
            source = ART / f"handheld-{suffix}-0.1.3.OFFLINE.patch"
            assert sha256(source.read_bytes()).hexdigest() == digest
            subprocess.run(["git", "apply", "--whitespace=nowarn", *filters, source], cwd=cls.work, check=True)
        sys.path.insert(0, str(cls.work / "custom_components"))
        from ununiversal_remote import state_protocol, view_state
        cls.provider, cls.wire = view_state, state_protocol

        copy = cls.work / PROOF.relative_to(ROOT)
        shutil.copytree(PROOF, copy, ignore=shutil.ignore_patterns("__pycache__"))
        fence_patch = ART / "offline-followup-2026-11-21/climate/climate-fence.patch"
        assert sha256(fence_patch.read_bytes()).hexdigest() == "cd6d83024f03f7b40c5bcbb1619e6bd17f26b3fab2b667ee3b067393007511e6"
        subprocess.run(["git", "apply", fence_patch], cwd=cls.work, check=True)
        for dep in ("renderer.c", "climate_lifetime_probe.h", "test_climate_lifetime.py"):
            assert (copy/dep).read_bytes() != (PROOF/dep).read_bytes()
        subprocess.run(["git", "apply", HERE/"offline-fixtures.patch"], cwd=cls.work, check=True)
        with patch.object(office_qemu, "HERE", copy):
            office_qemu.build(cls.work, compact_header=True)
        # Scratch-only stock reference. The second test adapter never enters this build.
        (copy.parent / "ARM.bin").symlink_to(STOCK)
        helper = Path("analysis/universal-remote/v46-custom-fw/prototype/arm-board/build.py")
        (cls.work/helper).parent.mkdir(parents=True)
        (cls.work/helper).symlink_to(ROOT/helper)
        runpy.run_path(str(copy/"normal_parser.py"))["build"](cls.work)

    def begin(self, arm, *, instance=1, visit=1, dsp=None):
        view(arm, instance, 0)
        ok, _, assigned = event(arm, "O", instance)
        self.assertEqual((ok, assigned), (1, pack("<I", visit)))
        self.assertEqual(event(arm, "H", visit)[0], 0)
        if dsp is not None:
            self.assertEqual(dsp("O", NONCE, visit)[:4], (1,0,0,0))
            self.assertEqual(dsp("G", NONCE, visit)[:4], (1,0,0,0))
        view(arm, instance, visit)
        ok, _, control = event(arm, "H", visit)
        self.assertEqual((ok, self.wire.decode_view_control(control)), (1, (self.wire.OPEN, 4, visit)))
        self.assertEqual(event(arm, "H", visit)[0], 0)
        return control

    def setup_link(self, arm, dsp=None):
        configure(arm)
        self.assertEqual(arm("E")[0], 1)
        if dsp is not None:
            self.assertEqual(dsp("B", NONCE)[:4], (1,0,0,0))
        return self.begin(arm, dsp=dsp)

    def project(self, control, measured, unit):
        _, page, visit = self.wire.decode_view_control(control)
        reads = []
        def read(entity):
            reads.append(entity)
            return SimpleNamespace(state="heat", attributes={"current_temperature": measured,
                                   "temperature_unit": unit, "temperature": 75})
        field = self.provider.Field(1, "climate.home", "temperature", "current_temperature",
                                    unit_attribute="temperature_unit")
        registry = self.provider.ViewState({4: [field]}, read)
        self.assertTrue(registry.open(page, visit))
        self.assertFalse(reads)
        logical = self.wire.encode_update(registry.take(0))
        self.assertEqual(reads, ["climate.home"])
        self.assertIsNone(registry.take(1))
        return logical

    def admit(self, arm, logical, nonce=NONCE, gen=12, visit=1, body_nonce=None):
        body = (nonce if body_nonce is None else body_nonce)+logical
        self.assertEqual(capture(arm, body[:20], 0, len(body), gen=gen, activation=nonce, visit=visit), 1)
        self.assertEqual(arm("C")[:2], (1, 3))
        self.assertEqual(capture(arm, body[20:], 20, len(body), gen=gen, activation=nonce, visit=visit), 1)
        return arm("C")[:2]

    def dsp(self, logical, visit, nonce=NONCE, cut=None):
        step = lifetime.step
        steps = [step("B", nonce), step("O", nonce, visit), step("G", nonce, visit),
                 step("F", nonce, visit, logical)]
        if cut == "mid-setter":
            steps.append(step("I", nonce, visit))
        steps.append(step("P", nonce, visit))
        if cut == "before-commit":
            steps.append(step("V", nonce, visit))
        steps.append(step("K", nonce, visit))
        data = bytes(55)+bytes((5, len(steps)))+b"".join(steps)
        result = office_qemu.run_display(self.work, data, capture=True)
        rows = list(lifetime.TRACE.iter_unpack(result.stdout))
        self.assertEqual(len(rows), len(steps))
        self.assertTrue(all(row[1:4] == (0, 0, 0) for row in rows[:-1]))
        ok, applied, vw, fw, *rest = rows[-1]
        labels = tuple(word.split(b"\0", 1)[0].decode() for word in rest[-2:])
        if cut:
            self.assertEqual((ok, applied, vw, fw, labels), (0, 0, 0, 0, ("", "")))
            return None
        self.assertEqual((ok, applied, vw, fw), (1, 1, 1, 1))
        return pack(RECEIPT, *rest[:6]), labels

    def test_two_core_provider_round_trip(self):
        for value, unit, golden, expected in [
            (68, "°F", (2, 680), ("68.0°F", "")), (21.5, "°C", (1, 215), ("21.5°C", "")),
            (-0.5, "°C", (1, -5), ("-0.5°C", "")), (None, "°F", (0, 0), ("--", "No reading yet"))]:
            with self.subTest(value=value), arm_process(self.elf) as arm, display_process(self.work) as dsp:
                logical = self.project(self.setup_link(arm,dsp), value, unit)
                self.assertEqual(logical, lifetime.snapshot(1, *golden))
                self.assertEqual(normal_parser.replay(self.work, "stock", logical, 1), ((1, 5, 0), b"", 0))
                self.assertEqual(self.admit(arm, logical), (2, 4))
                self.assertEqual(arm("A", bytes([26,0,0])+bytes(26))[0], 0)
                ok, phase, sent = arm("D", b"\1")
                self.assertEqual((ok, phase, sent), (1, 5, logical))
                self.assertEqual(dsp("F", NONCE, 1, sent)[:4], (1,0,0,0))
                self.assertEqual(dsp("P", NONCE, 1)[:4], (1,0,0,0))
                row = dsp("K", NONCE, 1)
                self.assertEqual(row[:4], (1,1,1,1))
                receipt = pack(RECEIPT, *row[4:10])
                labels = tuple(word.split(b"\0", 1)[0].decode() for word in row[-2:])
                self.assertEqual(labels, expected)
                self.assertEqual(unpack(RECEIPT, receipt), (NONCE,1,0,bool(golden[0]),*golden))
                for index in (15,16,20,22,23,24,25):
                    bad = bytearray(receipt)
                    bad[index] ^= 1
                    self.assertEqual(arm("A", bytes([26,0,0])+bad)[0], 0)
                for n in (25,27):
                    self.assertEqual(arm("A", bytes([n,0,0])+receipt)[0], 0)
                self.assertEqual(arm("A", bytes([26,0,0])+receipt), (1,6,receipt))
                self.assertEqual(arm("A", bytes([26,0,0])+receipt)[0], 0)
                self.assertEqual(arm("D", b"\1")[0], 0)

    def test_ingress_and_framing(self):
        frame = lifetime.snapshot(1, 1, 215)
        body = NONCE+frame
        for offset, part in ((0, body[:20]), (20, body[20:])):
            with arm_process(self.elf) as arm:
                self.setup_link(arm)
                for kwargs in (dict(peer=2), dict(index=1), dict(gen=11), dict(auth=False)):
                    self.assertEqual(capture(arm, part, offset, len(body), **kwargs), 0)
                    self.assertEqual(arm("C")[0], 0)
                for off, total, n in [(0,35,1), (0,34,35), (34,34,1), (0,34,0), (255,34,1)]:
                    self.assertFalse(capture(arm, b"", off, total, length=n))
                self.assertEqual(self.admit(arm, frame), (2,4))
        for first, next_offset, total in [(0,0,34),(0,21,34),(1,20,34),(0,20,31)]:
            with arm_process(self.elf) as arm:
                self.setup_link(arm)
                self.assertTrue(capture(arm, body[:20], first, 34))
                status = arm("C")[0]
                if first:
                    self.assertEqual(status,0)
                else:
                    self.assertEqual(status,1)
                    self.assertTrue(capture(arm, b"x", next_offset,total))
                    self.assertEqual(arm("C")[0],0)
                self.assertFalse(arm("D", b"\1")[0])
        for index in (0, 2, 3, 4, 5, 6, 10, 12, 13, 14, 15, 17):
            with self.subTest(index=index), arm_process(self.elf) as arm:
                self.setup_link(arm)
                bad = bytearray(frame)
                bad[index] ^= 0x40
                self.assertEqual(self.admit(arm, bad), (0,1))
        with arm_process(self.elf) as arm:
            self.setup_link(arm)
            self.assertEqual(self.admit(arm, frame, body_nonce=NEXT), (0,1))

    def test_revocation_and_reused_visit(self):
        for boundary in ("back", "reconnect", "dsp-reset", "arm-session-reset"):
            with self.subTest(boundary=boundary), arm_process(self.elf) as arm:
                self.setup_link(arm)
                body = NONCE+lifetime.snapshot(1,2,680)
                self.assertTrue(capture(arm, body[20:],20,len(body),slot=1))
                arm("Y")
                if boundary == "back":
                    self.assertTrue(event(arm,"X",1)[0])
                    self.begin(arm,instance=2,visit=2)
                    nonce, visit, gen = NONCE,2,12
                else:
                    gen = 13 if boundary=="reconnect" else 12
                    boot = 4 if boundary=="dsp-reset" else 3
                    if boundary=="arm-session-reset":
                        arm("R")
                        self.assertFalse(arm("E")[0])
                    configure(arm,NEXT,gen,boot)
                    self.assertTrue(arm("E")[0])
                    self.begin(arm)
                    nonce, visit = NEXT,1
                self.assertFalse(event(arm,"X",1,old=True)[0])
                # Even an otherwise verified tail arriving NOW can name the retired
                # transaction. Sampling only the current view would misattribute it.
                self.assertFalse(capture(arm,body[20:],20,len(body),gen=gen,
                                         activation=NONCE,visit=1))
                self.assertFalse(capture(arm,body[20:],20,len(body),gen=gen,
                                         activation=nonce,visit=visit+1))
                fresh = nonce + lifetime.snapshot(visit,2,680)
                self.assertTrue(capture(arm,fresh[:20],0,len(fresh),gen=gen,activation=nonce,visit=visit))
                self.assertEqual(arm("C")[0],1)
                # The retired tail has the expected offset and identical reading bytes.
                self.assertEqual(arm("C", b"\1")[:2],(0,3))
                self.assertTrue(capture(arm,fresh[20:],20,len(fresh),gen=gen,activation=nonce,visit=visit))
                self.assertEqual(arm("C")[:2],(2,4))
                ok, _, sent = arm("D", b"\1")
                self.assertTrue(ok)
                receipt, _ = self.dsp(sent,visit,nonce)
                stale = pack(RECEIPT,NONCE,1,0,1,2,680)
                self.assertFalse(arm("A", bytes([26,1,0])+stale)[0])
                self.assertEqual(arm("A",bytes([26,0,0])+receipt),(1,6,receipt))

    def test_capability_deadline_and_commit_fence(self):
        frame = lifetime.snapshot(1,1,215)
        for flag in (1,2,4,8):
            with arm_process(self.elf) as arm:
                configure(arm,flags=15^flag)
                self.assertFalse(arm("E")[0])
                self.setup_link(arm)
                self.assertEqual(self.admit(arm,frame),(2,4))
                configure(arm,flags=15^flag)
                self.assertFalse(arm("D",b"\1")[0])
        for elapsed in (4999,5000):
            with arm_process(self.elf) as arm:
                arm("T",bytes(3)+pack("<I",0xfffffff0))
                self.setup_link(arm)
                self.assertEqual(self.admit(arm,frame),(2,4))
                arm("T",bytes(3)+pack("<I",(0xfffffff0+elapsed)&0xffffffff))
                self.assertEqual(arm("D",b"\1")[0], int(elapsed<5000))
        with arm_process(self.elf) as arm:
            self.setup_link(arm)
            self.assertEqual(self.admit(arm,frame),(2,4))
            self.assertFalse(arm("D")[0])  # Conditional queue copy refused.
            self.assertFalse(arm("D",b"\1")[0])
        for cut in ("mid-setter","before-commit"):
            with arm_process(self.elf) as arm:
                self.setup_link(arm)
                self.assertEqual(self.admit(arm,frame),(2,4))
                _,_,sent=arm("D",b"\1")
                self.assertIsNone(self.dsp(sent,1,cut=cut))
                view(arm,1,0)
                self.assertFalse(arm("A",bytes([26,0,0])+pack(RECEIPT,NONCE,1,0,1,1,215))[0])

    def test_duplicate_open_and_single_slot(self):
        with arm_process(self.elf) as arm:
            self.setup_link(arm)
            self.assertFalse(event(arm,"O",1)[0])
            frame = lifetime.snapshot(1,1,-5)
            self.assertEqual(self.admit(arm,frame),(2,4))
            other = NONCE+lifetime.snapshot(1,2,680)
            self.assertFalse(capture(arm,other,0,len(other)))
            self.assertEqual(arm("D",b"\1"),(1,5,frame))
            self.assertFalse(arm("D",b"\1")[0])
            self.assertTrue(event(arm,"X",1)[0])
            view(arm,1,0)
            self.assertFalse(event(arm,"O",1)[0])
            self.begin(arm,instance=2,visit=2)

    def test_fence_negative_control(self):
        # Deliberately keep the DSP unaware of revoke. Observe a stale simulated
        # publication even though the real ARM module rejects its exact receipt.
        with arm_process(self.elf) as arm, display_process(self.work) as dsp:
            logical = self.project(self.setup_link(arm,dsp), 68, "°F")
            self.assertEqual(self.admit(arm,logical),(2,4))
            self.assertEqual(arm("D",b"\1"),(1,5,logical))
            self.assertEqual(dsp("F",NONCE,1,logical)[:4],(1,0,0,0))
            self.assertEqual(dsp("P",NONCE,1)[:4],(1,0,0,0))
            arm("R")
            row = dsp("K",NONCE,1)
            self.assertEqual(row[:4],(1,1,1,1))
            self.assertEqual(row[-2].split(b"\0",1)[0].decode(),"68.0°F")
            self.assertEqual(arm("A",bytes([26,0,0])+pack(RECEIPT,*row[4:10])),(0,0,b""))

    @classmethod
    def tearDownClass(cls):
        if sha256(STOCK.read_bytes()).hexdigest() != PIN:
            raise AssertionError("Reference ARM changed")

if __name__ == "__main__":
    unittest.main(verbosity=2)
