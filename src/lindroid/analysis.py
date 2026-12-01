"""Find crash evidence in a raw memory image or a crash-dump directory.

A bootloader's crash-dump table often exposes regions that are empty even
when the phone died hard, because the kernel log lives in pstore/ramoops
outside that table. These helpers scan raw bytes for the markers that
actually explain a crash, so a dump can be read without a hex editor.

Nothing here writes: it reads files and returns findings.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Sequence

# Strings that appear when the kernel, the bootloader or the verified-boot
# chain decides to stop. Ordered roughly by how conclusive they are.
MARKERS: tuple[bytes, ...] = (
    b"Kernel panic",
    b"Unable to handle kernel",
    b"Internal error: Oops",
    b"Oops - undefined instruction",
    b"Synchronous External Abort",
    b"Asynchronous External Abort",
    b"SError Interrupt",
    b"Bad mode in",
    b"Unhandled kernel",
    b"BUG: unable to handle",
    b"WARNING: CPU",
    b"Call trace:",
    b"soft lockup",
    b"hard LOCKUP",
    b"PC is at ",
    b"pc : ",
    b"lr : ",
    b"Modules linked in",
    b"CPU: ",
    b"dm-verity",
    b"verity",
    b"avb_slot_verify",
    b"Failed to load",
    b"Boot image",
    b"error verifying",
    b"initrd",
    b"ramdisk",
)

# The kernel writes this magic at the start of a ramoops zone header.
RAMOOPS_MAGIC = b"DBGC"


@dataclass(frozen=True)
class Hit:
    """One marker occurrence and the readable text around it."""

    offset: int
    marker: bytes
    context: str


def _readable(chunk: bytes) -> str:
    text = chunk.decode("utf-8", "replace")
    out = []
    for char in text:
        if char.isprintable() or char in "\n\t":
            out.append(char)
        else:
            out.append(" ")
    return "".join(out)


def _context(data: bytes, offset: int, before: int = 160, after: int = 480) -> str:
    start = max(0, offset - before)
    end = min(len(data), offset + after)
    return _readable(data[start:end]).strip()


def scan_bytes(
    data: bytes, markers: Sequence[bytes] = MARKERS, limit: int = 200
) -> list[Hit]:
    """Return every marker occurrence, at most ``limit`` of them."""
    hits: list[Hit] = []
    for marker in markers:
        start = 0
        while True:
            offset = data.find(marker, start)
            if offset < 0:
                break
            hits.append(Hit(offset, marker, _context(data, offset)))
            if len(hits) >= limit:
                return hits
            start = offset + len(marker)
    hits.sort(key=lambda hit: hit.offset)
    return hits


def ramoops_offsets(data: bytes) -> list[int]:
    """Offsets of plausible ramoops zone headers."""
    found: list[int] = []
    start = 0
    while True:
        offset = data.find(RAMOOPS_MAGIC, start)
        if offset < 0:
            return found
        found.append(offset)
        start = offset + len(RAMOOPS_MAGIC)


def printable_runs(data: bytes, minimum: int = 24, limit: int = 40) -> list[tuple[int, str]]:
    """Readable strings long enough to be a log line, ignoring short noise."""
    pattern = re.compile(rb"[\x20-\x7e\t]{%d,}" % minimum)
    runs = []
    for match in pattern.finditer(data):
        runs.append((match.start(), match.group().decode("ascii", "replace")))
        if len(runs) >= limit:
            break
    return runs


def _describe_file(path: Path, limit: int) -> list[str]:
    data = path.read_bytes()
    lines = [f"{path}  ({len(data)} bytes)"]
    hits = scan_bytes(data, limit=limit)
    zones = ramoops_offsets(data)
    if zones:
        lines.append(f"  ramoops headers at {', '.join(hex(o) for o in zones)}")
    if not hits:
        lines.append("  no crash markers")
        return lines
    for hit in hits:
        lines.append(f"  0x{hit.offset:x} {hit.marker.decode('ascii', 'replace')}")
        for line in hit.context.splitlines():
            if line.strip():
                lines.append(f"      {line.strip()}")
    return lines


def describe(path: Path, limit: int = 40) -> str:
    """Summarise one file or every file under a crash-dump directory."""
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(path)
    files = sorted(p for p in path.rglob("*") if p.is_file()) if path.is_dir() else [path]
    blocks = []
    for file in files:
        try:
            blocks.append("\n".join(_describe_file(file, limit)))
        except OSError as exc:  # unreadable file inside a dump
            blocks.append(f"{file}  (unreadable: {exc})")
    return "\n\n".join(blocks)
