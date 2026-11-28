import hashlib
import json

import pytest

from lindroid import devices, identity

GUAC = devices.load("guacamole")


@pytest.fixture(autouse=True)
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))


class FakePhone:
    serial = "SERIAL1"

    def __init__(self, labels=None, root=True):
        names = sorted(labels if labels is not None else GUAC.protected)
        self.parts = {n: hashlib.sha256(n.encode()).digest() * 4 for n in names}
        self.parts["keystore"] = bytes(128) if "keystore" in self.parts else None
        self.root = root
        self.corrupt = set()

    def require_root(self):
        if not self.root:
            raise PermissionError("not root")

    def has_partition(self, label):
        return label in self.parts

    def partition_sha256(self, label):
        return hashlib.sha256(self.parts[label]).hexdigest()

    def pull_partition(self, label, dest):
        data = self.parts[label]
        if label in self.corrupt:
            data = data[:-1] + b"X"
        dest.write_bytes(data)

    def getprop(self, name):
        return "24.0-test"


def test_backup_saves_every_protected_partition_with_sums():
    backup = identity.take(GUAC, FakePhone())
    assert set(backup.sums) == GUAC.protected
    assert identity.is_blank(backup.path / "parts" / "keystore.img")
    assert (backup.path.stat().st_mode & 0o777) == 0o700


def test_corrupted_transfer_is_detected():
    phone = FakePhone()
    phone.corrupt.add("persist")
    with pytest.raises(identity.IdentityError, match="persist: transfer corrupted"):
        identity.take(GUAC, phone)


def test_profile_naming_a_missing_partition_fails_before_any_dump():
    phone = FakePhone(labels=GUAC.protected - {"fsg"})
    with pytest.raises(identity.IdentityError, match="fsg"):
        identity.take(GUAC, phone)
    assert identity.backups(phone.serial) == []


def test_unmirrored_backup_does_not_open_the_write_gate():
    identity.take(GUAC, FakePhone())
    with pytest.raises(identity.IdentityError, match="no mirrored identity backup"):
        identity.require_safe_backup("SERIAL1")


def test_mirrored_backup_opens_the_write_gate():
    backup = identity.take(GUAC, FakePhone())
    meta = dict(backup.meta, mirror={"host": "taichi", "verified_at": "2026-11-28T00:00:00"})
    (backup.path / "meta.json").write_text(json.dumps(meta))
    assert identity.require_safe_backup("SERIAL1").path == backup.path


def test_tampered_local_backup_is_rejected():
    backup = identity.take(GUAC, FakePhone())
    img = backup.path / "parts" / "persist.img"
    img.chmod(0o600)
    img.write_bytes(b"tampered")
    with pytest.raises(identity.IdentityError, match="persist.img"):
        identity.backups("SERIAL1")


def test_drift_separates_static_damage_from_live_changes():
    phone = FakePhone()
    backup = identity.take(GUAC, phone)
    phone.parts["modemst1"] += b"runtime write"
    phone.parts["keystore"] = b"\xff" * 128
    static, live = identity.drift(GUAC, phone, backup)
    assert static == ["keystore"]
    assert live == ["modemst1"]


def test_import_checks_files_against_the_old_backups_sums(tmp_path):
    src = tmp_path / "old"
    (src / "parts").mkdir(parents=True)
    lines = []
    for label in sorted(GUAC.protected | {"boot_a"}):
        data = label.encode()
        (src / "parts" / f"{label}.img").write_bytes(data)
        lines.append(f"{hashlib.sha256(data).hexdigest()}  parts/{label}.img\n")
    (src / "SHA256SUMS").write_text("".join(lines))

    backup = identity.import_dir(GUAC, "SERIAL1", src, "2026-11-25T12:15:00-07:00")
    assert set(backup.sums) == GUAC.protected  # boot_a is not identity

    (src / "parts" / "keystore.img").write_bytes(b"bitrot")
    with pytest.raises(identity.IdentityError, match="keystore.img does not match"):
        identity.import_dir(GUAC, "SERIAL2", src, "2026-11-25T12:15:00-07:00")
