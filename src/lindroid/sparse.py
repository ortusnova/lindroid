"""Android sparse images: parse them, and hash what each extent must contain.

Ported from the OnePlus 6T project (lib/dualboot.py sparse_chunks). Writing a
sparse image extent by extent from a root recovery, then hashing each extent
back on the phone, replaced `fastboot flash` there: fastboot reported OKAY for
a linuxroot that read back with 14 corrupt extents.
"""

from __future__ import annotations

import hashlib
import os
import struct
from dataclasses import dataclass
from pathlib import Path

MAGIC = 0xED26FF3A
RAW, FILL, DONT_CARE, CRC = 0xCAC1, 0xCAC2, 0xCAC3, 0xCAC4
BLOCK = 4096


class SparseError(ValueError):
    pass


@dataclass(frozen=True)
class Extent:
    kind: int          # RAW or FILL
    offset: int        # byte offset in the expanded image
    size: int          # bytes
    source: int | bytes  # RAW: file offset of the payload; FILL: 4-byte pattern

    @property
    def is_zero_fill(self) -> bool:
        return self.kind == FILL and self.source == bytes(4)


def is_sparse(path: Path) -> bool:
    with open(path, "rb") as f:
        return f.read(4) == struct.pack("<I", MAGIC)


def expanded_size(path: Path) -> int:
    with open(path, "rb") as f:
        header = f.read(28)
    if len(header) != 28:
        raise SparseError("short sparse header")
    _magic, _maj, _min, _fh, _ch, block, blocks, _count, _crc = struct.unpack("<I4H4I", header)
    return block * blocks


def extents(path: Path) -> list[Extent]:
    """Every RAW and FILL extent, validated; DONT_CARE and CRC carry nothing."""
    out = []
    with open(path, "rb") as f:
        header = f.read(28)
        if len(header) != 28:
            raise SparseError("short sparse header")
        magic, major, minor, file_header, chunk_header, block, blocks, count, _crc = struct.unpack(
            "<I4H4I", header)
        if (magic != MAGIC or major != 1 or minor != 0 or file_header < 28
                or chunk_header < 12 or block != BLOCK):
            raise SparseError("unsupported sparse image")
        expanded = blocks * block
        f.seek(file_header)
        offset = 0
        for _ in range(count):
            raw = f.read(chunk_header)
            if len(raw) != chunk_header:
                raise SparseError("short sparse chunk header")
            kind, _reserved, chunk_blocks, total = struct.unpack("<2H2I", raw[:12])
            size = chunk_blocks * block
            if kind == RAW:
                if total != chunk_header + size:
                    raise SparseError("invalid RAW chunk")
                out.append(Extent(RAW, offset, size, f.tell()))
                f.seek(size, os.SEEK_CUR)
            elif kind == FILL:
                pattern = f.read(4)
                if total != chunk_header + 4 or len(pattern) != 4:
                    raise SparseError("invalid FILL chunk")
                out.append(Extent(FILL, offset, size, pattern))
            elif kind == DONT_CARE:
                if total != chunk_header:
                    raise SparseError("invalid DONT_CARE chunk")
            elif kind == CRC:
                if chunk_blocks or total != chunk_header + 4 or len(f.read(4)) != 4:
                    raise SparseError("invalid CRC chunk")
            else:
                raise SparseError(f"unknown chunk type {kind:#x}")
            offset += size
            if offset > expanded:
                raise SparseError("sparse image exceeds its declared size")
        if offset != expanded or f.read(1):
            raise SparseError("sparse image length differs from its header")
    return out


def payload(path: Path, extent: Extent, chunk: int = 1 << 20):
    """Yield the bytes an extent must hold, in pieces."""
    left = extent.size
    if extent.kind == RAW:
        with open(path, "rb") as f:
            f.seek(extent.source)
            while left:
                data = f.read(min(left, chunk))
                if not data:
                    raise SparseError("short RAW payload")
                left -= len(data)
                yield data
    else:
        fill = extent.source * (chunk // 4)
        while left:
            piece = fill[: min(left, len(fill))]
            left -= len(piece)
            yield piece


def digest(path: Path, extent: Extent) -> str:
    h = hashlib.sha256()
    for data in payload(path, extent):
        h.update(data)
    return h.hexdigest()
