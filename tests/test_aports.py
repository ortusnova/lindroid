import importlib.util
import re
from pathlib import Path

import pytest

APORTS = Path(__file__).resolve().parents[1] / "pmos" / "aports"

spec = importlib.util.spec_from_file_location("checksums", APORTS / "checksums.py")
checksums = importlib.util.module_from_spec(spec)
spec.loader.exec_module(checksums)

APKBUILDS = sorted(APORTS.rglob("APKBUILD"))


def test_aports_exist():
    assert APKBUILDS


@pytest.mark.parametrize("apkbuild", APKBUILDS, ids=lambda p: p.parent.name)
def test_checksums_are_current(apkbuild):
    old, new = checksums.refresh(apkbuild)
    assert old == new, "run pmos/aports/checksums.py"


@pytest.mark.parametrize("apkbuild", APKBUILDS, ids=lambda p: p.parent.name)
def test_every_local_file_is_a_source(apkbuild):
    """A file left out of source= never reaches the build."""
    text = apkbuild.read_text()
    listed = set(re.findall(r"^[0-9a-f]{128}  (\S+)$", text, re.M))
    present = {p.name for p in apkbuild.parent.iterdir() if p.name != "APKBUILD"}
    assert present <= listed


def test_refresh_rehashes_only_local_files(tmp_path):
    (tmp_path / "local.conf").write_text("new contents\n")
    apkbuild = tmp_path / "APKBUILD"
    apkbuild.write_text(
        'source="local.conf remote.bin::https://example.invalid/remote.bin added.conf"\n'
        'sha512sums="\n'
        f'{"0" * 128}  local.conf\n'
        f'{"1" * 128}  remote.bin\n'
        '"\n'
    )
    (tmp_path / "added.conf").write_text("x\n")
    _, new = checksums.refresh(apkbuild)
    sums = dict(reversed(line.split("  ")) for line in new.splitlines() if "  " in line)
    assert sums["remote.bin"] == "1" * 128
    assert sums["local.conf"] != "0" * 128
    assert "added.conf" in sums
