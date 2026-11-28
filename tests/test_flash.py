import hashlib
import json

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


def test_linux_plan_writes_slot_b_and_linuxroot_and_erases_dtbo_b(tmp_path):
    p = flash.plan_linux(GUAC, "S", make_pmos_build(tmp_path))
    assert [w[0] for w in p.writes] == ["boot_b", "linuxroot"]
    assert p.erases == ("dtbo_b",)
    assert p.slot == "b"


@pytest.mark.parametrize("label", ["boot_a", "dtbo_a", "userdata", "system_a"])
def test_linux_writes_cannot_reach_lineage(label):
    with pytest.raises(guard.ProtectedPartition):
        guard.check_linux_write(GUAC, label)


def test_linux_writes_cannot_reach_identity():
    with pytest.raises(guard.ProtectedPartition, match="identity"):
        guard.check_linux_write(GUAC, "modemst1")


class FakeFastboot:
    def __init__(self, unlocked="yes"):
        self.calls, self.unlocked = [], unlocked

    def wait(self, serial):
        self.calls.append(("wait",))

    def getvar(self, serial, name):
        return {"unlocked": self.unlocked, "current-slot": "a"}[name]

    def flash(self, serial, partition, image):
        self.calls.append(("flash", partition))

    def erase(self, serial, partition):
        self.calls.append(("erase", partition))

    def set_active(self, serial, slot):
        self.calls.append(("set_active", slot))

    def reboot(self, serial, target=None):
        self.calls.append(("reboot", target))


class FakePhone:
    serial = "S"

    def _adb(self, *args):
        self.rebooted = args


def test_execute_flashes_then_selects_slot_then_reboots_normally(tmp_path):
    # Not `reboot recovery`: the 7 Pro bootloader accepts it and boots Android.
    p = flash.plan(GUAC, "S", make_build(tmp_path))
    fb = FakeFastboot()
    flash.execute(p, FakePhone(), fb, log=lambda *_: None)
    assert fb.calls == [("wait",)] + [("flash", w[0]) for w in p.writes] + [
        ("set_active", "a"), ("reboot", None)]


def test_linux_execute_erases_after_flashing_then_selects_b(tmp_path):
    p = flash.plan_linux(GUAC, "S", make_pmos_build(tmp_path))
    fb = FakeFastboot()
    flash.execute(p, FakePhone(), fb, log=lambda *_: None)
    assert fb.calls == [("wait",), ("flash", "boot_b"), ("flash", "linuxroot"),
                        ("erase", "dtbo_b"), ("set_active", "b"), ("reboot", None)]


def test_locked_bootloader_stops_before_any_write(tmp_path):
    p = flash.plan(GUAC, "S", make_build(tmp_path))
    fb = FakeFastboot(unlocked="no")
    with pytest.raises(flash.FlashError, match="locked"):
        flash.execute(p, FakePhone(), fb, log=lambda *_: None)
    assert not [c for c in fb.calls if c[0] == "flash"]
