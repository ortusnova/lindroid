"""Read and check a GPT against a device profile's dual-boot layout rules."""

from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass

HEADER = struct.Struct("<8sIIIIQQQQ16sQIII")
SIGNATURE = b"EFI PART"


class GptError(ValueError):
    pass


@dataclass(frozen=True)
class Partition:
    name: str
    first: int
    last: int

    @property
    def sectors(self) -> int:
        return self.last - self.first + 1


@dataclass(frozen=True)
class Table:
    current_lba: int
    backup_lba: int
    first_usable: int
    last_usable: int
    entries_lba: int
    entries_raw: bytes
    partitions: tuple[Partition, ...]

    def get(self, name: str) -> Partition:
        for p in self.partitions:
            if p.name == name:
                return p
        raise GptError(f"no partition named {name!r}")


def parse_header(sector: bytes) -> tuple:
    if len(sector) < HEADER.size:
        raise GptError("header sector is truncated")
    fields = HEADER.unpack_from(sector)
    sig, _rev, size, crc = fields[:4]
    if sig != SIGNATURE:
        raise GptError("missing 'EFI PART' signature")
    raw = bytearray(sector[:size])
    raw[16:20] = b"\0\0\0\0"
    if zlib.crc32(raw) != crc:
        raise GptError("header CRC mismatch")
    return fields


def parse_table(header_sector: bytes, entries: bytes) -> Table:
    (_s, _r, _sz, _c, _res, current, backup, first_usable, last_usable,
     _guid, entries_lba, count, entry_size, entries_crc) = parse_header(header_sector)
    raw = entries[: count * entry_size]
    if len(raw) != count * entry_size:
        raise GptError("partition entry array is truncated")
    if zlib.crc32(raw) != entries_crc:
        raise GptError("partition entry array CRC mismatch")
    parts = []
    for i in range(count):
        e = raw[i * entry_size : (i + 1) * entry_size]
        if e[:16] == b"\0" * 16:
            continue
        first, last = struct.unpack_from("<QQ", e, 32)
        name = e[56:128].decode("utf-16-le").split("\0", 1)[0]
        parts.append(Partition(name, first, last))
    return Table(current, backup, first_usable, last_usable, entries_lba, raw, tuple(parts))


def _entry_sectors(header_sector: bytes, sector_size: int) -> tuple[int, int]:
    fields = parse_header(header_sector)
    entries_lba, count, entry_size = fields[10], fields[11], fields[12]
    return entries_lba, -(-count * entry_size // sector_size)


def read_tables(phone, lun: str, sector_size: int) -> tuple[Table, Table]:
    """Read the primary and backup GPT of one LUN. Read-only."""
    head = phone.read_sectors(lun, sector_size, 1, 1)
    lba, n = _entry_sectors(head, sector_size)
    primary = parse_table(head, phone.read_sectors(lun, sector_size, lba, n))

    tail = phone.read_sectors(lun, sector_size, primary.backup_lba, 1)
    lba, n = _entry_sectors(tail, sector_size)
    backup = parse_table(tail, phone.read_sectors(lun, sector_size, lba, n))
    return primary, backup


def check_dualboot(primary: Table, backup: Table, rules: dict) -> list[str]:
    """Return every rule the table breaks; an empty list means it passes."""
    problems = []
    if primary.entries_raw != backup.entries_raw:
        problems.append("primary and backup partition entries differ")
    if primary.backup_lba != backup.current_lba:
        problems.append("primary header does not point at the backup header")
    try:
        data = primary.get(rules["data_partition"])
        linux = primary.get(rules["rootfs_partition"])
    except GptError as e:
        return problems + [str(e)]
    if data.first != rules["data_first"]:
        problems.append(f"{data.name} starts at {data.first}, stock start is {rules['data_first']}")
    if linux.first != data.last + 1:
        problems.append(f"{linux.name} does not start right after {data.name}")
    if linux.last != primary.last_usable:
        problems.append(f"{linux.name} ends at {linux.last}, last usable is {primary.last_usable}")
    share = data.sectors / (data.sectors + linux.sectors)
    if abs(share - rules["data_share"]) > 0.001:
        problems.append(f"{data.name} has {share:.3f} of the space, expected {rules['data_share']}")
    return problems
