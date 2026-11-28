"""Back up, mirror and check a phone's device-unique identity partitions.

A backup is a directory:

    phones/<serial>/identity/<stamp>/
        parts/<label>.img
        SHA256SUMS          sha256sum format, paths relative to the backup
        meta.json           codename, serial, source, classes, mirror record

Backups are plain files readable only by the owner. They are kept on this host
and mirrored to a second one; a backup counts as safe only once the mirror's
copy has passed `sha256sum -c` there.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from lindroid import state
from lindroid.devices import Device

DEFAULT_MIRROR = "taichi"


class IdentityError(RuntimeError):
    pass


@dataclass(frozen=True)
class Backup:
    path: Path
    meta: dict
    sums: dict[str, str]  # label -> sha256

    @property
    def mirrored(self) -> bool:
        return bool(self.meta.get("mirror", {}).get("verified_at"))


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def is_blank(path: Path) -> bool:
    with open(path, "rb") as f:
        return all(not any(chunk) for chunk in iter(lambda: f.read(1 << 20), b""))


def store_dir(serial: str) -> Path:
    return state.phone_dir(serial) / "identity"


def _write_sums(root: Path, sums: dict[str, str]) -> None:
    lines = "".join(f"{sha}  parts/{label}.img\n" for label, sha in sorted(sums.items()))
    (root / "SHA256SUMS").write_text(lines)


def _read_sums(root: Path) -> dict[str, str]:
    sums = {}
    for line in (root / "SHA256SUMS").read_text().splitlines():
        sha, rel = line.split(maxsplit=1)
        sums[Path(rel).name.removesuffix(".img")] = sha
    return sums


def _new_dir(serial: str, stamp: str) -> Path:
    root = store_dir(serial) / stamp
    if root.exists():
        raise IdentityError(f"{root} already exists")
    (root / "parts").mkdir(parents=True)
    for p in (root, root.parent, root.parent.parent):
        os.chmod(p, 0o700)
    return root


def _finish(root: Path, sums: dict[str, str], meta: dict) -> Backup:
    for img in (root / "parts").iterdir():
        os.chmod(img, 0o400)
    _write_sums(root, sums)
    (root / "meta.json").write_text(json.dumps(meta, indent=2) + "\n")
    return verify_local(root)


def _meta(device: Device, serial: str, source: str, taken_at: str) -> dict:
    return {
        "codename": device.codename,
        "serial": serial,
        "source": source,
        "taken_at": taken_at,
        "static": device.identity["static"],
        "live": device.identity["live"],
    }


def take(device: Device, phone) -> Backup:
    """Dump every protected partition from a rooted phone. Read-only."""
    phone.require_root()
    labels = sorted(device.protected)
    missing = [label for label in labels if not phone.has_partition(label)]
    if missing:
        raise IdentityError(
            f"{device.codename} profile lists partitions this phone lacks: "
            + ", ".join(missing) + " (fix the profile before any write)"
        )
    now = datetime.now(timezone.utc)
    root = _new_dir(phone.serial, now.strftime("%Y%m%dT%H%M%SZ"))
    sums = {}
    for label in labels:
        dest = root / "parts" / f"{label}.img"
        on_phone = phone.partition_sha256(label)
        phone.pull_partition(label, dest)
        got = sha256_file(dest)
        if got != on_phone:
            raise IdentityError(f"{label}: transfer corrupted ({got} != {on_phone})")
        sums[label] = got
    meta = _meta(device, phone.serial, "adb", now.isoformat(timespec="seconds"))
    meta["build"] = phone.getprop("ro.lineage.version") or phone.getprop("ro.build.id")
    return _finish(root, sums, meta)


def import_dir(device: Device, serial: str, source: Path, taken_at: str) -> Backup:
    """Import protected partitions from an older full backup (parts/<label>.img
    plus SHA256SUMS), checking every file against that backup's own sums."""
    their = _read_sums(source)
    missing = sorted(device.protected - their.keys())
    if missing:
        raise IdentityError(f"{source} lacks protected partitions: {', '.join(missing)}")
    utc = datetime.fromisoformat(taken_at).astimezone(timezone.utc)
    root = _new_dir(serial, utc.strftime("%Y%m%dT%H%M%SZ") + "-imported")
    sums = {}
    for label in sorted(device.protected):
        src = source / "parts" / f"{label}.img"
        if sha256_file(src) != their[label]:
            raise IdentityError(f"{src} does not match its SHA256SUMS")
        shutil.copyfile(src, root / "parts" / f"{label}.img")
        sums[label] = their[label]
    return _finish(root, sums, _meta(device, serial, f"import:{source}", taken_at))


def verify_local(root: Path) -> Backup:
    sums = _read_sums(root)
    for label, sha in sums.items():
        if sha256_file(root / "parts" / f"{label}.img") != sha:
            raise IdentityError(f"{root}: {label}.img does not match SHA256SUMS")
    return Backup(root, json.loads((root / "meta.json").read_text()), sums)


def _run(*cmd: str) -> None:
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise IdentityError(f"{' '.join(cmd)}: {result.stderr.strip()}")


def mirror(backup: Backup, host: str = DEFAULT_MIRROR) -> Backup:
    """Copy a backup to `host` and prove the copy there with sha256sum -c."""
    rel = backup.path.relative_to(state.phone_dir(backup.meta["serial"]).parent.parent)
    remote = f".local/share/lindroid/{rel}"
    _run("ssh", host, f"mkdir -p {remote!s} && chmod 700 .local/share/lindroid")
    _run("rsync", "-a", "--chmod=Du=rwx,Dgo=,Fu=r,Fgo=",
         f"{backup.path}/parts", f"{backup.path}/SHA256SUMS", f"{host}:{remote}/")
    _run("ssh", host, f"cd {remote} && sha256sum --quiet -c SHA256SUMS")
    meta = dict(backup.meta)
    meta["mirror"] = {
        "host": host,
        "path": f"~/{remote}",
        "verified_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    meta_path = backup.path / "meta.json"
    meta_path.write_text(json.dumps(meta, indent=2) + "\n")
    _run("rsync", "-a", "--chmod=Fu=r,Fgo=", str(meta_path), f"{host}:{remote}/")
    return Backup(backup.path, meta, backup.sums)


def backups(serial: str) -> list[Backup]:
    root = store_dir(serial)
    if not root.exists():
        return []
    found = [verify_local(p) for p in sorted(root.iterdir()) if (p / "meta.json").exists()]
    return sorted(found, key=lambda b: b.meta["taken_at"])


def require_safe_backup(serial: str) -> Backup:
    """The gate in front of every write: a locally verified, mirrored backup."""
    safe = [b for b in backups(serial) if b.mirrored]
    if not safe:
        raise IdentityError(
            f"no mirrored identity backup for {serial}: run `lindroid identity backup` first"
        )
    return safe[-1]


def drift(device: Device, phone, reference: Backup) -> tuple[list[str], list[str]]:
    """Compare the phone against a backup. Returns (static changes, live changes)."""
    phone.require_root()
    static, live = [], []
    for label in sorted(device.protected):
        want = reference.sums.get(label)
        if want is None or phone.partition_sha256(label) != want:
            (static if label in device.identity["static"] else live).append(label)
    return static, live
