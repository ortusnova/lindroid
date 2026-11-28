import struct
import zlib

import pytest

from lindroid import devices, gpt

SS = 4096
TOTAL = 61409280  # 7 Pro 256 GB LUN 0, in 4 KiB sectors
LAST_USABLE = TOTAL - 6
RULES = devices.load("guacamole").gpt


def entry(name, first, last):
    e = bytearray(128)
    e[0:16] = b"\x01" * 16  # any non-zero type GUID
    struct.pack_into("<QQ", e, 32, first, last)
    e[56 : 56 + 2 * len(name)] = name.encode("utf-16-le")
    return bytes(e)


def entries(parts):
    raw = b"".join(entry(*p) for p in parts)
    return raw + bytes(32 * 128 - len(raw))


def header(current, backup, entries_lba, raw_entries):
    h = bytearray(
        gpt.HEADER.pack(
            b"EFI PART", 0x10000, 92, 0, 0, current, backup, 6, LAST_USABLE,
            b"\x02" * 16, entries_lba, 32, 128, zlib.crc32(raw_entries),
        )
    )
    struct.pack_into("<I", h, 16, zlib.crc32(h))
    return bytes(h) + bytes(SS - len(h))


def tables(parts):
    raw = entries(parts)
    primary = gpt.parse_table(header(1, TOTAL - 1, 2, raw), raw)
    backup = gpt.parse_table(header(TOTAL - 1, 1, TOTAL - 2, raw), raw)
    return primary, backup


DUALBOOT = [("rawdump", 1913224, 1945991), ("userdata", 1945992, 31678463),
            ("linuxroot", 31678464, LAST_USABLE)]


def test_planned_dualboot_layout_passes():
    assert gpt.check_dualboot(*tables(DUALBOOT), RULES) == []


def test_stock_layout_without_linuxroot_fails():
    stock = [("rawdump", 1913224, 1945991), ("userdata", 1945992, LAST_USABLE)]
    assert gpt.check_dualboot(*tables(stock), RULES) == ["no partition named 'linuxroot'"]


def test_linuxroot_short_of_the_end_fails():
    short = DUALBOOT[:2] + [("linuxroot", 31678464, LAST_USABLE - 10)]
    problems = gpt.check_dualboot(*tables(short), RULES)
    assert any("last usable" in p for p in problems)


def test_moved_userdata_fails():
    moved = [("userdata", 1945999, 31678463), ("linuxroot", 31678464, LAST_USABLE)]
    assert any("stock start" in p for p in gpt.check_dualboot(*tables(moved), RULES))


def test_backup_that_disagrees_with_primary_fails():
    primary, _ = tables(DUALBOOT)
    _, other = tables(DUALBOOT[:2] + [("linuxroot", 31678464, LAST_USABLE - 1)])
    assert "primary and backup partition entries differ" in gpt.check_dualboot(
        primary, other, RULES
    )


def test_corrupt_header_is_rejected():
    raw = entries(DUALBOOT)
    bad = bytearray(header(1, TOTAL - 1, 2, raw))
    bad[40] ^= 0xFF
    with pytest.raises(gpt.GptError, match="header CRC"):
        gpt.parse_table(bytes(bad), raw)


class FakePhone:
    def __init__(self):
        raw = entries(DUALBOOT)
        self.sectors = {
            1: header(1, TOTAL - 1, 2, raw), 2: raw,
            TOTAL - 1: header(TOTAL - 1, 1, TOTAL - 2, raw), TOTAL - 2: raw,
        }

    def read_sectors(self, block, sector_size, first, count):
        assert (block, sector_size, count) == ("sda", SS, 1)
        return self.sectors[first]


def test_read_tables_follows_header_pointers():
    primary, backup = gpt.read_tables(FakePhone(), "sda", SS)
    assert primary.get("linuxroot").last == LAST_USABLE
    assert backup.current_lba == TOTAL - 1
