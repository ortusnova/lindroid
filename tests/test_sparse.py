import hashlib
import shutil
import struct
import subprocess

import pytest

from lindroid import sparse

B = sparse.BLOCK


def chunk(kind, blocks, body=b""):
    return struct.pack("<2H2I", kind, 0, blocks, 12 + len(body)) + body


def image(tmp_path, chunks, blocks):
    head = struct.pack("<I4H4I", sparse.MAGIC, 1, 0, 28, 12, B, blocks, len(chunks), 0)
    p = tmp_path / "s.img"
    p.write_bytes(head + b"".join(chunks))
    return p


def test_raw_fill_and_dont_care_map_to_offsets(tmp_path):
    raw = bytes(range(256)) * (B // 256)
    p = image(tmp_path, [chunk(sparse.RAW, 1, raw), chunk(sparse.DONT_CARE, 2),
                         chunk(sparse.FILL, 3, b"\xaa\xbb\xcc\xdd"), chunk(sparse.FILL, 1, bytes(4))], 7)
    ex = sparse.extents(p)
    assert [(e.kind, e.offset, e.size) for e in ex] == [
        (sparse.RAW, 0, B), (sparse.FILL, 3 * B, 3 * B), (sparse.FILL, 6 * B, B)]
    assert sparse.digest(p, ex[0]) == hashlib.sha256(raw).hexdigest()
    assert sparse.digest(p, ex[1]) == hashlib.sha256(b"\xaa\xbb\xcc\xdd" * (3 * B // 4)).hexdigest()
    assert ex[2].is_zero_fill and not ex[1].is_zero_fill
    assert sparse.expanded_size(p) == 7 * B


def test_length_mismatch_is_rejected(tmp_path):
    p = image(tmp_path, [chunk(sparse.DONT_CARE, 2)], 3)
    with pytest.raises(sparse.SparseError, match="length differs"):
        sparse.extents(p)


def test_corrupt_raw_chunk_is_rejected(tmp_path):
    bad = struct.pack("<2H2I", sparse.RAW, 0, 1, 99) + bytes(B)
    p = image(tmp_path, [bad], 1)
    with pytest.raises(sparse.SparseError, match="invalid RAW"):
        sparse.extents(p)


@pytest.mark.skipif(shutil.which("img2simg") is None, reason="needs img2simg")
def test_matches_img2simg_output(tmp_path):
    raw = tmp_path / "r.raw"
    data = bytearray(64 * B)
    data[5 * B: 6 * B] = b"\x01" * B
    data[40 * B: 42 * B] = bytes(range(256)) * (2 * B // 256)
    raw.write_bytes(data)
    simg = tmp_path / "r.simg"
    subprocess.run(["img2simg", raw, simg], check=True)
    rebuilt = bytearray(sparse.expanded_size(simg))
    for e in sparse.extents(simg):
        rebuilt[e.offset:e.offset + e.size] = b"".join(sparse.payload(simg, e))
    assert bytes(rebuilt) == bytes(data)
