import pytest

from lindroid import analysis


def test_scan_finds_a_panic_and_its_context():
    data = b"\x00" * 100 + b"Kernel panic - not syncing: Attempted to kill init!" + b"\x00" * 100
    hits = analysis.scan_bytes(data)
    assert [hit.marker for hit in hits] == [b"Kernel panic"]
    assert "Attempted to kill init" in hits[0].context


def test_scan_reports_every_marker_in_offset_order():
    data = b"Call trace:" + b"\x00" * 50 + b"Unable to handle kernel paging request"
    hits = analysis.scan_bytes(data)
    assert [hit.marker for hit in hits] == [b"Call trace:", b"Unable to handle kernel"]
    assert hits[0].offset < hits[1].offset


def test_scan_respects_the_limit():
    data = b"Kernel panic" * 50
    assert len(analysis.scan_bytes(data, limit=5)) == 5


def test_scan_finds_nothing_in_an_empty_region():
    assert analysis.scan_bytes(b"\x00" * 4096) == []


def test_ramoops_headers_are_reported():
    data = b"\x00" * 64 + b"DBGC" + b"\x00" * 64 + b"DBGC"
    assert analysis.ramoops_offsets(data) == [64, 132]


def test_describe_walks_a_dump_directory(tmp_path):
    (tmp_path / "KMSG.txt").write_bytes(b"\x00" * 32 + b"Kernel panic - not syncing")
    (tmp_path / "PMSG.bin").write_bytes(b"\x00" * 32)
    report = analysis.describe(tmp_path)
    assert "KMSG.txt" in report
    assert "Kernel panic" in report
    assert "PMSG.bin" in report
    assert "no crash markers" in report


def test_describe_rejects_a_missing_path(tmp_path):
    with pytest.raises(FileNotFoundError):
        analysis.describe(tmp_path / "nope")


def test_printable_runs_skips_short_noise():
    data = b"ab\x00" + b"a real log line that is long enough" + b"\x00"
    runs = analysis.printable_runs(data, minimum=24)
    assert [text for _, text in runs] == ["a real log line that is long enough"]
