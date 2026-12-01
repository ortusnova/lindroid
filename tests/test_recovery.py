import hashlib
import re
import struct

import pytest

from lindroid import recovery, sparse

B = sparse.BLOCK


class FakePhone(recovery.Recovery):
    """An in-memory partition that understands the writer's commands.

    `discard_garbage` makes discarded blocks read back non-zero, as some
    storage does; `corrupt_at` flips a byte after writes land there.
    """

    def __init__(self, size, discard_garbage=False, corrupt_at=None):
        super().__init__("FAKE")
        self.dev = bytearray(b"\x5a" * size)
        self.discard_garbage = discard_garbage
        self.corrupt_at = corrupt_at
        self.streams = 0

    def shell(self, command, timeout=600):
        out = []
        for cmd in [c.strip() for c in command.split(";") if c.strip()]:
            out.append(self._one(cmd))
        return "\n".join(o for o in out if o)

    def _one(self, cmd):
        if cmd == "sync":
            return ""
        if cmd.startswith("blockdev --getsize64"):
            return str(len(self.dev))
        if cmd.startswith("blkdiscard"):
            self.dev[:] = (b"\x77" if self.discard_garbage else b"\0") * len(self.dev)
            return ""
        m = re.fullmatch(r"dd if=/dev/zero of=\S+ bs=4096 seek=(\d+) count=(\d+) conv=notrunc 2>/dev/null", cmd)
        if m:
            s, c = int(m[1]) * B, int(m[2]) * B
            self.dev[s:s + c] = bytes(c)
            return ""
        m = re.fullmatch(r"dd if=\S+ bs=4096 skip=(\d+) count=(\d+) 2>/dev/null \| sha256sum", cmd)
        if m:
            s, c = int(m[1]) * B, int(m[2]) * B
            return hashlib.sha256(self.dev[s:s + c]).hexdigest() + "  -"
        raise AssertionError(f"unexpected command: {cmd}")

    def exec_in(self, command, chunks, timeout=1800):
        m = re.fullmatch(r"dd of=\S+ bs=4096 seek=(\d+) conv=notrunc 2>/dev/null", command)
        assert m, command
        pos = int(m[1]) * B
        for data in chunks:
            self.dev[pos:pos + len(data)] = data
            pos += len(data)
        self.streams += 1
        if self.corrupt_at is not None and self.corrupt_at < pos:
            self.dev[self.corrupt_at] ^= 0xFF
            self.corrupt_at = None


def chunk(kind, blocks, body=b""):
    return struct.pack("<2H2I", kind, 0, blocks, 12 + len(body)) + body


class FakeGate:
    """Just enough of Recovery.shell to drive require()."""

    def __init__(self, uid="0", bootmode="recovery", by_name=True, missing=()):
        self.uid, self.bootmode, self.by_name = uid, bootmode, by_name
        self.missing = set(missing)

    def shell(self, command, timeout=600):
        if command == "id -u":
            return self.uid
        if command == "getprop ro.bootmode":
            return self.bootmode
        if command.startswith("ls /dev/block/by-name"):
            return "ok" if self.by_name else ""
        for tool in ("dd", "sha256sum", "head", "blockdev", "blkdiscard"):
            if f"command -v {tool}" in command:
                return "missing" if tool in self.missing else "ok"
        raise AssertionError(f"unexpected command: {command}")


@pytest.mark.parametrize("bootmode", ["recovery", "fastboot", "unknown"])
def test_require_accepts_a_ram_booted_recovery(bootmode):
    # `fastboot boot recovery.img` leaves ro.bootmode at "fastboot"; the gate
    # must judge root and the by-name tree, not that property.
    recovery.Recovery.require(FakeGate(bootmode=bootmode))


def test_require_rejects_a_booted_android():
    with pytest.raises(recovery.RecoveryError, match="not a recovery"):
        recovery.Recovery.require(FakeGate(bootmode="normal"))


def test_require_rejects_a_non_root_shell():
    with pytest.raises(recovery.RecoveryError, match="not root"):
        recovery.Recovery.require(FakeGate(uid="2000"))


def test_require_rejects_a_phone_without_by_name():
    with pytest.raises(recovery.RecoveryError, match="by-name"):
        recovery.Recovery.require(FakeGate(by_name=False))


def test_require_reports_missing_tools():
    with pytest.raises(recovery.RecoveryError, match="lacks blkdiscard"):
        recovery.Recovery.require(FakeGate(missing={"blkdiscard"}))


def make_image(tmp_path):
    a = bytes(range(256)) * (2 * B // 256)
    b = b"\x11" * B
    chunks = [chunk(sparse.RAW, 2, a), chunk(sparse.FILL, 5, bytes(4)),
              chunk(sparse.RAW, 1, b), chunk(sparse.FILL, 2, b"\x01\x02\x03\x04")]
    head = struct.pack("<I4H4I", sparse.MAGIC, 1, 0, 28, 12, B, 10, len(chunks), 0)
    p = tmp_path / "root.simg"
    p.write_bytes(head + b"".join(chunks))
    expected = a + bytes(5 * B) + b + b"\x01\x02\x03\x04" * (2 * B // 4)
    return p, expected


def test_sparse_write_reproduces_the_expanded_image(tmp_path):
    p, expected = make_image(tmp_path)
    phone = FakePhone(10 * B)
    phone.write_sparse("linuxroot", p, log=lambda *_: None)
    assert bytes(phone.dev) == expected
    assert phone.streams == 3  # two RAW extents and one non-zero FILL; zero FILL not sent


def test_garbage_after_discard_is_zero_filled_on_the_phone(tmp_path):
    p, expected = make_image(tmp_path)
    phone = FakePhone(10 * B, discard_garbage=True)
    phone.write_sparse("linuxroot", p, log=lambda *_: None)
    assert bytes(phone.dev) == expected


def test_a_bad_extent_fails_before_any_reboot(tmp_path):
    p, _ = make_image(tmp_path)
    phone = FakePhone(10 * B, corrupt_at=B + 7)
    with pytest.raises(recovery.RecoveryError, match="1 of 3 extents read back wrong"):
        phone.write_sparse("linuxroot", p, log=lambda *_: None)


def test_image_that_does_not_fill_the_partition_is_refused(tmp_path):
    p, _ = make_image(tmp_path)
    with pytest.raises(recovery.RecoveryError, match="expands to"):
        FakePhone(12 * B).write_sparse("linuxroot", p, log=lambda *_: None)
