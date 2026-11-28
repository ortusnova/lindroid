"""Thin wrappers over fastboot for one phone, identified by serial."""

from __future__ import annotations

import subprocess
import time


class FastbootError(RuntimeError):
    pass


def _fastboot(serial: str, *args: str, timeout: int = 900) -> str:
    result = subprocess.run(
        ["fastboot", "-s", serial, *args],
        capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=timeout,
    )
    # fastboot reports on stderr even when it succeeds.
    output = (result.stdout + result.stderr).strip()
    if result.returncode != 0:
        raise FastbootError(f"fastboot {' '.join(args)}: {output}")
    return output


def present(serial: str) -> bool:
    out = subprocess.run(["fastboot", "devices"], capture_output=True, text=True).stdout
    return any(line.split()[:1] == [serial] for line in out.splitlines())


def wait(serial: str, seconds: int = 120) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if present(serial):
            return
        time.sleep(2)
    raise FastbootError(f"{serial} did not appear in fastboot within {seconds}s")


def getvar(serial: str, name: str) -> str:
    out = _fastboot(serial, "getvar", name, timeout=30)
    for line in out.splitlines():
        if line.startswith(f"{name}:"):
            return line.split(":", 1)[1].strip()
    raise FastbootError(f"no value for {name} in: {out}")


def flash(serial: str, partition: str, image: str) -> str:
    return _fastboot(serial, "flash", partition, image)


def erase(serial: str, partition: str) -> str:
    return _fastboot(serial, "erase", partition, timeout=120)


def set_active(serial: str, slot: str) -> str:
    return _fastboot(serial, "set_active", slot, timeout=60)


def reboot(serial: str, target: str | None = None) -> str:
    return _fastboot(serial, "reboot", *([target] if target else []), timeout=60)
