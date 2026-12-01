"""Flash a LineageOS build to its slot, behind the identity gate and guard."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from lindroid import builds, guard, identity, sparse
from lindroid.devices import Device


class FlashError(RuntimeError):
    pass


@dataclass(frozen=True)
class Plan:
    serial: str
    slot: str
    writes: tuple[tuple[str, Path], ...]  # (partition, image)
    build: dict
    kernel_version: str | None = None  # release string inside boot.img


def plan(device: Device, serial: str, build_dir: Path) -> Plan:
    """Everything that must hold before the phone leaves Android. Read-only."""
    builds.verify(build_dir)
    props = json.loads((build_dir / "build.json").read_text())
    want_type = "userdebug" if device.lineage.get("developer") else "user"
    if props["ro.build.type"] != want_type:
        raise FlashError(f"{build_dir.name} is a {props['ro.build.type']} build; "
                         f"{device.codename} takes {want_type}")
    slot = device.lineage["slot"]
    unslotted = set(device.lineage.get("unslotted_images", []))
    writes = []
    for name in device.lineage["images"]:
        image = build_dir / f"{name}.img"
        if not image.is_file():
            raise FlashError(f"{image} missing")
        partition = name if name in unslotted else f"{name}_{slot}"
        guard.check_slot_write(device, partition, slot)
        writes.append((partition, image))
    return Plan(serial, slot, tuple(writes), props,
                builds.boot_kernel_version(build_dir / "boot.img"))


@dataclass(frozen=True)
class LinuxPlan:
    serial: str
    slot: str
    writes: tuple[tuple[str, Path], ...]
    zero_fills: tuple[str, ...]  # partitions zeroed on the phone, then read back
    build: dict


def plan_linux(device: Device, serial: str, build_dir: Path) -> LinuxPlan:
    """postmarketOS: boot image to the Linux slot, rootfs to its partition."""
    builds.verify(build_dir)
    props = json.loads((build_dir / "build.json").read_text())
    slot, rootfs = device.linux["slot"], device.linux["rootfs_partition"]
    writes = ((f"boot_{slot}", build_dir / "boot.img"), (rootfs, build_dir / "linuxroot.img"))
    for label, image in writes:
        if not image.is_file():
            raise FlashError(f"{image} missing")
        guard.check_linux_write(device, label)
    fills = []
    for name in device.linux.get("erase", []):
        label = f"{name}_{slot}"
        guard.check_linux_write(device, label)
        fills.append(label)
    return LinuxPlan(serial, slot, writes, tuple(fills), props)


def gate(device: Device, phone) -> identity.Backup:
    """Refuse unless a mirrored backup exists and no static identity changed."""
    reference = identity.require_safe_backup(phone.serial)
    static, _live = identity.drift(device, phone, reference)
    if static:
        raise FlashError(f"static identity partitions changed since {reference.path.name}: "
                         f"{', '.join(static)}; restore before flashing anything")
    return reference


def execute(p, rec, device, log=print) -> None:
    """Write the plan from recovery, prove every write, select the slot, boot.

    Writes go through `rec` (lindroid.recovery.Recovery) in Lineage recovery,
    never through the bootloader's fastboot: on 2026-11-28 the 7 Pro
    bootloader wedged after a large sparse flash and an `erase`, as the 6T's
    did, and the 6T's fastboot once reported OKAY for a linuxroot that read
    back corrupt. Every write is hashed back before anything reboots, and the
    slot is selected through fastbootd (the boot HAL), a small command.
    """
    device.goto(p.serial, "recovery", log)
    rec.require()
    for partition, image in p.writes:
        log(f"writing {partition} <- {image.name}")
        if sparse.is_sparse(image):
            rec.write_sparse(partition, image, log)
        else:
            rec.write_image(partition, image, log)
    for partition in getattr(p, "zero_fills", ()):
        log(f"zeroing {partition}")
        rec.zero(partition, log)
    device.set_active(p.serial, p.slot, log)
    log(f"slot {p.slot} active; booting it")
    if isinstance(p, Plan):
        device.goto(p.serial, "android", log)  # LineageOS: wait for adb and boot_completed
    else:
        device.reboot(p.serial, log)  # Linux has no adb; it is checked over ssh
