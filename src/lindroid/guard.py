"""The write guard. Every lindroid write to a phone must pass through here.

Device-unique partitions cannot be regenerated once lost: the 6T's keystore
was zeroed by an MSM/EDL factory package that programs it from an empty file.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

from lindroid.devices import Device


class ProtectedPartition(PermissionError):
    pass


def check_write(device: Device, label: str) -> None:
    if label in device.protected:
        raise ProtectedPartition(
            f"refusing to write {label!r}: it is a protected identity partition "
            f"of {device.codename}"
        )


def check_writes(device: Device, labels) -> None:
    hits = sorted(set(labels) & device.protected)
    if hits:
        raise ProtectedPartition(
            f"refusing to write protected identity partitions of {device.codename}: "
            + ", ".join(hits)
        )


def check_slot_write(device: Device, label: str, slot: str) -> None:
    """A dual-boot write must stay on its OS's slot: LineageOS on one slot
    must never write the other OS's slot. Images the profile lists as
    unslotted (hotdog's super, shared by both slots) are exempt from the
    suffix rule but still cannot be protected partitions."""
    check_write(device, label)
    if label in device.lineage.get("unslotted_images", []):
        return
    if not label.endswith(f"_{slot}"):
        raise ProtectedPartition(f"refusing to write {label!r}: not on slot {slot}")


def check_linux_write(device: Device, label: str) -> None:
    """Linux writes stay on the Linux slot or its root partition."""
    check_write(device, label)
    slot, rootfs = device.linux["slot"], device.linux["rootfs_partition"]
    if label != rootfs and not label.endswith(f"_{slot}"):
        raise ProtectedPartition(f"refusing to write {label!r}: not on slot {slot} or {rootfs}")


def edl_package_writes(rawprogram: Path) -> list[str]:
    """Labels an EDL rawprogram*.xml programs or erases, in file order."""
    root = ET.parse(rawprogram).getroot()
    return [el.get("label", "") for el in root if el.tag in ("program", "erase")]


def check_edl_package(device: Device, package_dir: Path) -> None:
    """Refuse an EDL/MSM package that would touch any protected partition.

    Any <program> entry counts, with or without a source file: a missing or
    empty source is exactly how the 6T keystore was zeroed.
    """
    labels = []
    for xml in sorted(package_dir.glob("rawprogram*.xml")):
        labels += edl_package_writes(xml)
    check_writes(device, labels)
