"""Where the phone is, and how to move it, as measured on the OnePlus 7 Pro.

Adapted from the OnePlus 6T's device.sh. Its rules hold here too: always wait
for the TARGET state rather than concluding anything from the old one still
being visible, and say plainly when hands are the only route.

Measured on guacamole (2026-11-28):
- `adb reboot recovery` from Android reaches Lineage recovery (root adb);
- `fastboot reboot recovery` from the bootloader is accepted and ignored: it
  boots Android;
- `adb reboot fastboot` reaches fastbootd, the userspace fastboot inside
  recovery, which sets slots through the boot HAL;
- the bootloader's own fastboot wedged after a large sparse flash and an
  `erase`: still enumerated, answering nothing, until Power + Volume Up.
"""

from __future__ import annotations

import subprocess
import time


class HandsRequired(RuntimeError):
    """No software route; the message says what to press."""


class DeviceError(RuntimeError):
    pass


FORCE_RESTART = "hold Power + Volume Up for about 10 seconds until it restarts"


def _out(cmd, timeout=15) -> str:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                           stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return "TIMEOUT"
    return (r.stdout + r.stderr).strip()


def state(serial: str) -> str:
    """android, recovery, sideload, fastbootd, bootloader, wedged or absent."""
    adb = _out(["adb", "-s", serial, "get-state"])
    if adb in ("device", "recovery", "sideload"):
        return "android" if adb == "device" else adb
    for line in _out(["fastboot", "devices"]).splitlines():
        fields = line.split()
        if fields[:1] == [serial]:
            if fields[1:2] == ["fastbootd"]:
                return "fastbootd"
            reply = _out(["fastboot", "-s", serial, "getvar", "is-userspace"], timeout=10)
            if reply == "TIMEOUT":
                return "wedged"
            return "fastbootd" if "is-userspace: yes" in reply else "bootloader"
    return "absent"


def wait_for(serial: str, want: str, seconds: int, log=print) -> None:
    deadline = time.monotonic() + seconds
    last = None
    while time.monotonic() < deadline:
        now = state(serial)
        if now == want:
            if want == "android" and _out(["adb", "-s", serial, "shell", "getprop sys.boot_completed"]) != "1":
                time.sleep(3)
                continue
            log(f"  phone is in {want}")
            return
        if now == "wedged":
            raise HandsRequired(f"the bootloader stopped answering; {FORCE_RESTART}")
        if now != last:
            log(f"  waiting for {want} (now {now})")
            last = now
        time.sleep(3)
    raise DeviceError(f"{serial} did not reach {want} within {seconds}s (now {state(serial)})")


def goto(serial: str, want: str, log=print) -> None:
    now = state(serial)
    if now == want:
        return
    adb = ["adb", "-s", serial]
    fb = ["fastboot", "-s", serial]
    if now == "wedged":
        raise HandsRequired(f"the bootloader stopped answering; {FORCE_RESTART}")
    if now == "absent":
        raise HandsRequired("the phone is not visible over USB; plug it in and power it on")
    route = {
        ("android", "recovery"): (adb + ["reboot", "recovery"], 240),
        ("android", "fastbootd"): (adb + ["reboot", "fastboot"], 240),
        ("android", "bootloader"): (adb + ["reboot", "bootloader"], 120),
        ("recovery", "android"): (adb + ["reboot"], 600),
        ("recovery", "fastbootd"): (adb + ["reboot", "fastboot"], 120),
        ("recovery", "bootloader"): (adb + ["reboot", "bootloader"], 120),
        ("fastbootd", "android"): (fb + ["reboot"], 600),
        ("fastbootd", "recovery"): (fb + ["reboot", "recovery"], 240),
        ("bootloader", "android"): (fb + ["reboot"], 600),
    }.get((now, want))
    if route is None:
        # The bootloader cannot reach recovery or fastbootd itself; go
        # through Android, which can.
        if now == "bootloader" and want in ("recovery", "fastbootd"):
            goto(serial, "android", log)
            return goto(serial, want, log)
        raise DeviceError(f"no route from {now} to {want}")
    command, seconds = route
    log(f"  {now} -> {want}")
    # Bounded: the 6T's bootloader sometimes rebooted without answering, and
    # fastboot then waited forever on a USB read. The outcome is observed by
    # wait_for, not by the command's exit status.
    _out(command, timeout=60)
    wait_for(serial, want, seconds, log)


def reboot(serial: str, log=print) -> None:
    """Reboot from fastbootd into whatever slot is active, without waiting."""
    if state(serial) != "fastbootd":
        raise DeviceError("reboot() is for leaving fastbootd")
    _out(["fastboot", "-s", serial, "reboot"], timeout=60)
    log("  rebooting into the active slot")


def set_active(serial: str, slot: str, log=print) -> None:
    """Select a slot through fastbootd (the boot HAL), never the bootloader."""
    goto(serial, "fastbootd", log)
    # Not checked with getvar current-slot: in fastbootd that is the slot
    # recovery booted from, not the newly selected one.
    reply = _out(["fastboot", "-s", serial, "set_active", slot], timeout=60)
    if "OKAY" not in reply:
        raise DeviceError(f"set_active {slot} failed: {reply}")
    log(f"  active slot set to {slot}")
