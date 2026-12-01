import hashlib
import json
import struct

import pytest

from lindroid import devices, flash, guard

GUAC = devices.load("guacamole")


def make_build(tmp_path, build_type="userdebug", names=("boot", "dtbo", "vbmeta", "system", "vendor")):
    d = tmp_path / "build"
    d.mkdir()
    lines = []
    for n in names:
        data = n.encode()
        (d / f"{n}.img").write_bytes(data)
        lines.append(f"{hashlib.sha256(data).hexdigest()}  {n}.img\n")
    (d / "SHA256SUMS").write_text("".join(lines))
    (d / "build.json").write_text(json.dumps({"ro.build.type": build_type}))
    return d


def test_plan_writes_only_lineage_slot_os_partitions(tmp_path):
    p = flash.plan(GUAC, "S", make_build(tmp_path))
    assert [w[0] for w in p.writes] == ["boot_a", "dtbo_a", "vbmeta_a", "system_a", "vendor_a"]
    assert p.slot == "a"


def test_user_build_is_refused_on_a_developer_phone(tmp_path):
    with pytest.raises(flash.FlashError, match="takes userdebug"):
        flash.plan(GUAC, "S", make_build(tmp_path, build_type="user"))


def test_hotdog_plan_writes_unslotted_super(tmp_path):
    """super is one physical partition (no super_a/super_b), so the plan must
    not put a slot suffix on it."""
    hotdog = devices.load("hotdog")
    p = flash.plan(hotdog, "S", make_build(tmp_path, names=hotdog.lineage["images"]))
    assert [w[0] for w in p.writes] == ["boot_a", "dtbo_a", "vbmeta_a", "super"]


def test_corrupt_image_is_refused(tmp_path):
    d = make_build(tmp_path)
    (d / "system.img").write_bytes(b"bitrot")
    with pytest.raises(Exception, match="checksums"):
        flash.plan(GUAC, "S", d)


def test_other_slot_write_is_refused():
    with pytest.raises(guard.ProtectedPartition, match="not on slot a"):
        guard.check_slot_write(GUAC, "boot_b", "a")


def test_identity_partition_is_refused_even_on_the_right_slot():
    with pytest.raises(guard.ProtectedPartition, match="identity"):
        guard.check_slot_write(GUAC, "persist", "a")


def make_pmos_build(tmp_path):
    d = tmp_path / "pmos"
    d.mkdir()
    lines = []
    for n in ("boot", "linuxroot"):
        (d / f"{n}.img").write_bytes(n.encode())
        lines.append(f"{hashlib.sha256(n.encode()).hexdigest()}  {n}.img\n")
    (d / "SHA256SUMS").write_text("".join(lines))
    (d / "build.json").write_text(json.dumps({"distro": "postmarketos"}))
    return d


def test_linux_plan_writes_slot_b_and_linuxroot_and_zeroes_dtbo_b(tmp_path):
    p = flash.plan_linux(GUAC, "S", make_pmos_build(tmp_path))
    assert [w[0] for w in p.writes] == ["boot_b", "linuxroot"]
    assert p.zero_fills == ("dtbo_b",)
    assert p.slot == "b"


@pytest.mark.parametrize("label", ["boot_a", "dtbo_a", "userdata", "system_a"])
def test_linux_writes_cannot_reach_lineage(label):
    with pytest.raises(guard.ProtectedPartition):
        guard.check_linux_write(GUAC, label)


def test_linux_writes_cannot_reach_identity():
    with pytest.raises(guard.ProtectedPartition, match="identity"):
        guard.check_linux_write(GUAC, "modemst1")


class FakeRecovery:
    def __init__(self, log):
        self.log = log

    def require(self):
        self.log.append(("require",))

    def write_image(self, label, image, log=None):
        self.log.append(("image", label))

    def write_sparse(self, label, image, log=None):
        self.log.append(("sparse", label))

    def zero(self, label, log=None):
        self.log.append(("zero", label))


class FakeDevice:
    def __init__(self, log):
        self.log = log

    def goto(self, serial, state, log=None):
        self.log.append(("goto", state))

    def set_active(self, serial, slot, log=None):
        self.log.append(("set_active", slot))

    def reboot(self, serial, log=None):
        self.log.append(("reboot",))


def run(p):
    calls = []
    flash.execute(p, FakeRecovery(calls), FakeDevice(calls), log=lambda *_: None)
    return calls


def sparse_file(path):
    path.write_bytes(struct.pack("<I", 0xED26FF3A) + bytes(24))


def test_lineage_writes_happen_in_recovery_then_slot_a_then_android(tmp_path):
    d = make_build(tmp_path)
    sparse_file(d / "system.img")
    calls = run(flash.Plan("S", "a", tuple((f"{n}_a", d / f"{n}.img") for n in
                                           ("boot", "system")), {}))
    assert calls == [("goto", "recovery"), ("require",), ("image", "boot_a"),
                     ("sparse", "system_a"), ("set_active", "a"), ("goto", "android")]


def test_linux_never_touches_the_bootloader_and_zeroes_on_the_phone(tmp_path):
    p = flash.plan_linux(GUAC, "S", make_pmos_build(tmp_path))
    calls = run(p)
    assert calls == [("goto", "recovery"), ("require",), ("image", "boot_b"),
                     ("image", "linuxroot"), ("zero", "dtbo_b"), ("set_active", "b"), ("reboot",)]
