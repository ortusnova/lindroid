import pytest

from lindroid import edl


class FakePopen:
    """A subprocess.Popen stand-in with canned, line-buffered output."""

    def __init__(self, cmd, stdout=None, lines=None, **kwargs):
        self.cmd = cmd
        self.kwargs = kwargs
        self.stdout = iter(lines or ["Device detected :)\n", "Done dumping memory\n"])

    def wait(self):
        return 0


@pytest.fixture
def tool(tmp_path):
    path = tmp_path / "edl.py"
    path.write_text("# fake upstream client\n")
    return path


@pytest.fixture
def phone_dir(tmp_path, monkeypatch):
    root = tmp_path / "phones"
    monkeypatch.setattr(edl.state, "phone_dir", lambda serial: root / serial)
    monkeypatch.setattr(edl, "_uv", lambda: "uv")
    return root


def test_memorydump_streams_output_and_writes_a_log(tool, phone_dir):
    lines = []
    out = edl.memorydump(
        ["KMSG.txt"],
        serial="S",
        tool=tool,
        log=lines.append,
        _popen=lambda cmd, **kw: FakePopen(cmd, lines=["Device detected :)\n", "Done dumping memory\n"], **kw),
    )
    assert "Device detected :)" in lines
    assert "Done dumping memory" in lines
    assert (out / "edl.log").read_text() == "Device detected :)\nDone dumping memory\n"


def test_each_dump_gets_its_own_directory_and_keeps_the_previous_one(tool, phone_dir):
    first = edl.memorydump(
        ["KMSG.txt"], serial="S", tool=tool, log=lambda *_: None, _popen=FakePopen
    )
    second = edl.memorydump(
        ["KMSG.txt"], serial="S", tool=tool, log=lambda *_: None, _popen=FakePopen
    )
    assert first != second
    assert first.is_dir()
    assert second.is_dir()


def test_debug_mode_is_on_by_default_and_can_be_turned_off(tool, phone_dir):
    seen = {}

    def fake_popen(cmd, **kwargs):
        seen["cmd"] = cmd
        return FakePopen(cmd, **kwargs)

    edl.memorydump(["KMSG.txt"], serial="S", tool=tool, log=lambda *_: None, _popen=fake_popen)
    assert "--debugmode" in seen["cmd"]

    edl.memorydump(
        ["KMSG.txt"], serial="S", tool=tool, debug=False,
        log=lambda *_: None, _popen=fake_popen,
    )
    assert "--debugmode" not in seen["cmd"]


def test_a_missing_edl_client_is_a_clear_error(tmp_path):
    with pytest.raises(edl.EdlError, match="no EDL client at"):
        edl.memorydump(["KMSG.txt"], tool=tmp_path / "not-here.py", log=lambda *_: None)


def test_read_memory_writes_the_requested_range(tmp_path, monkeypatch):
    reader = tmp_path / "tools" / "edl"
    reader.mkdir(parents=True)
    (reader / "edl.py").write_text("# vendored client\n")
    (reader / "memread.py").write_text("# reader\n")
    monkeypatch.setattr(edl, "_uv", lambda: "uv")
    target = tmp_path / "ramoops.bin"

    seen = {}

    def fake_popen(cmd, **kwargs):
        seen["cmd"] = cmd
        target.write_bytes(b"\x00" * 16)
        return FakePopen(cmd, lines=["wrote 16 bytes\n"], **kwargs)

    out = edl.read_memory(
        0xA9800000,
        0x400000,
        tool=reader / "edl.py",
        out=target,
        log=lambda *_: None,
        _popen=fake_popen,
    )
    assert out == target
    assert "memread.py" in " ".join(seen["cmd"])
    assert "0xa9800000" in seen["cmd"]
    assert "0x400000" in seen["cmd"]


def test_read_memory_refuses_without_a_reader(tmp_path):
    tool = tmp_path / "edl.py"
    tool.write_text("# no memread.py beside me\n")
    with pytest.raises(edl.EdlError, match="no memory reader"):
        edl.read_memory(0x1000, 0x10, tool=tool, out=tmp_path / "x.bin", log=lambda *_: None)


# --- the vendored client's Sahara handshake -------------------------------
#
# The phone answers a fresh EDL open with a HELLO after a short delay. The
# vendored client used to read once with a 1 ms budget, miss it, write an XML
# NOP to a device that only speaks Sahara binary, and then fail to recognise
# the HELLO that arrived late. A real 7T Pro in memory-dump mode reported
# "Mode detected: error" because of exactly that.

HELLO_REQ = bytes.fromhex(
    "01000000300000000200000001000000000400000200000000000000"
    "0000000000000000000000000000000000000000"
)


class FakeCdc:
    """Feeds canned read results, one per read() call."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.writes = []

    def read(self, length=None, timeout=-1):
        return self.replies.pop(0) if self.replies else b""

    def write(self, data):
        self.writes.append(data)
        return True


def _sahara(cdc):
    import logging
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parents[1] / "tools" / "edl"
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    from edlclient.Library.sahara import sahara

    return sahara(cdc, logging.CRITICAL)


def test_handshake_waits_for_a_late_hello():
    s = _sahara(FakeCdc([b"", b"", HELLO_REQ]))
    resp = s.connect()
    assert resp["mode"] == "sahara"
    assert resp["cmd"] == 1
    assert resp["data"].mode == 2  # SAHARA_MODE_MEMORY_DEBUG


def test_handshake_recognises_a_hello_that_arrives_after_the_nop():
    s = _sahara(FakeCdc([b"", HELLO_REQ]))
    resp = s.connect()
    assert resp["mode"] == "sahara"
    assert resp["cmd"] == 1

