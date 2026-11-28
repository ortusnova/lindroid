"""Flash a LineageOS build to its slot, behind the identity gate and guard."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from lindroid import builds, guard, identity
from lindroid.devices import Device


class FlashError(RuntimeError):
    pass


@dataclass(frozen=True)
class Plan:
    serial: str
    slot: str
    writes: tuple[tuple[str, Path], ...]  # (partition, image)
    build: dict


def plan(device: Device, serial: str, build_dir: Path) -> Plan:
    """Everything that must hold before the phone leaves Android. Read-only."""
    builds.verify(build_dir)
    props = json.loads((build_dir / "build.json").read_text())
    want_type = "userdebug" if device.lineage.get("developer") else "user"
    if props["ro.build.type"] != want_type:
        raise FlashError(f"{build_dir.name} is a {props['ro.build.type']} build; "
                         f"{device.codename} takes {want_type}")
    slot = device.lineage["slot"]
    writes = []
    for name in device.lineage["images"]:
        image = build_dir / f"{name}.img"
        if not image.is_file():
            raise FlashError(f"{image} missing")
        partition = f"{name}_{slot}"
        guard.check_slot_write(device, partition, slot)
        writes.append((partition, image))
    return Plan(serial, slot, tuple(writes), props)


@dataclass(frozen=True)
class LinuxPlan:
    serial: str
    slot: str
    writes: tuple[tuple[str, Path], ...]
    erases: tuple[str, ...]
    build: dict


def plan_linux(device: Device, serial: str, build_dir: Path) -> LinuxPlan:
    """postmarketOS: boot image to the Linux slot, rootfs to its partition."""
    builds.verify(build_dir)
    props = json.loads((build_dir / "build.json").read_text())
    slot, rootfs = device.linux["slot"], device.linux["rootfs_partition"]
    writes = ((f"boot_{slot}", build_dir / "boot.img"), (rootfs, build_dir / "linuxroot.img"))
    erases = tuple(f"{name}_{slot}" for name in device.linux.get("erase", []))
    for label, image in writes:
        if not image.is_file():
            raise FlashError(f"{image} missing")
        guard.check_linux_write(device, label)
    for label in erases:
        guard.check_linux_write(device, label)
    return LinuxPlan(serial, slot, writes, erases, props)


def gate(device: Device, phone) -> identity.Backup:
    """Refuse unless a mirrored backup exists and no static identity changed."""
    reference = identity.require_safe_backup(phone.serial)
    static, _live = identity.drift(device, phone, reference)
    if static:
        raise FlashError(f"static identity partitions changed since {reference.path.name}: "
                         f"{', '.join(static)}; restore before flashing anything")
    return reference


def execute(p: Plan, phone, fastboot, log=print) -> None:
    """Reboot to the bootloader, flash the plan, select its slot, reboot.

    Ends with a normal reboot. The OnePlus 7 Pro bootloader accepts
    `fastboot reboot recovery` and then boots Android anyway (2026-11-28), so
    recovery is reached from Android with `adb reboot recovery` instead.
    """
    phone._adb("reboot", "bootloader")
    fastboot.wait(p.serial)
    if fastboot.getvar(p.serial, "unlocked") != "yes":
        raise FlashError("bootloader is locked")
    log(f"bootloader up; current slot {fastboot.getvar(p.serial, 'current-slot')}")
    for partition, image in p.writes:
        log(f"flashing {partition} <- {image.name}")
        fastboot.flash(p.serial, partition, str(image))
    for partition in getattr(p, "erases", ()):
        log(f"erasing {partition}")
        fastboot.erase(p.serial, partition)
    fastboot.set_active(p.serial, p.slot)
    log(f"slot {p.slot} active; rebooting")
    fastboot.reboot(p.serial)
