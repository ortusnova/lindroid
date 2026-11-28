"""Find phones attached to this host over adb and fastboot."""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass


@dataclass(frozen=True)
class Attached:
    serial: str
    mode: str  # adb state ("device", "recovery", "sideload", ...) or "fastboot"
    codename: str | None


def parse_adb_devices(output: str) -> list[Attached]:
    found = []
    for line in output.splitlines()[1:]:
        fields = line.split()
        if len(fields) < 2:
            continue
        serial, state = fields[0], fields[1]
        props = dict(f.split(":", 1) for f in fields[2:] if ":" in f)
        found.append(Attached(serial, state, props.get("device")))
    return found


def parse_fastboot_devices(output: str) -> list[Attached]:
    # fastboot cannot tell guacamole from hotdog (both report msmnile), so the
    # codename stays unknown here rather than guessed.
    return [
        Attached(fields[0], "fastboot", None)
        for fields in (line.split() for line in output.splitlines())
        if len(fields) >= 2 and fields[1] == "fastboot"
    ]


def _run(*cmd: str) -> str:
    if shutil.which(cmd[0]) is None:
        return ""
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
    return result.stdout


# adb's "device:" field is ro.product.device, which OnePlus device trees
# override with a marketing name (guacamole reports "OnePlus7Pro"). Only
# ro.lineage.device reliably carries the codename.
def resolve_codename(phone: Attached, run=_run) -> Attached:
    if phone.mode not in ("device", "recovery"):
        return phone
    codename = run("adb", "-s", phone.serial, "shell", "getprop", "ro.lineage.device").strip()
    return Attached(phone.serial, phone.mode, codename or phone.codename)


def attached() -> list[Attached]:
    adb = [resolve_codename(p) for p in parse_adb_devices(_run("adb", "devices", "-l"))]
    return adb + parse_fastboot_devices(_run("fastboot", "devices"))
