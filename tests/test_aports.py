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
    """A file left out of source= never reaches the build.

    Install scripts are the exception: abuild takes them from install=.
    """
    text = apkbuild.read_text()
    listed = set(re.findall(r"^[0-9a-f]{128}  (\S+)$", text, re.M))
    scripts = re.search(r'^install="([^"]*)"', text, re.M)
    pkgname = re.search(r"^pkgname=(\S+)$", text, re.M).group(1)
    listed |= {n.replace("$pkgname", pkgname) for n in (scripts.group(1).split() if scripts else [])}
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


def test_refresh_keeps_checksums_in_source_order(tmp_path):
    """abuild pairs source= and sha512sums by position."""
    for name in ("first", "second", "third"):
        (tmp_path / name).write_text(name)
    apkbuild = tmp_path / "APKBUILD"
    apkbuild.write_text(
        'source="\n\tfirst\n\tsecond\n\tthird\n"\n'
        'sha512sums="\n'
        f'{"0" * 128}  first\n'
        f'{"0" * 128}  third\n'
        '"\n'
    )
    _, new = checksums.refresh(apkbuild)
    order = [line.split("  ")[1] for line in new.splitlines() if "  " in line]
    assert order == ["first", "second", "third"]


def test_refresh_places_a_new_file_after_a_downloaded_source(tmp_path):
    """The downloaded source's name holds a variable; its line still anchors."""
    (tmp_path / "fix.patch").write_text("x\n")
    apkbuild = tmp_path / "APKBUILD"
    apkbuild.write_text(
        '_pkgver=2.1.1\n'
        'source="https://example.invalid/app-$_pkgver.tar.xz\n\tfix.patch\n\t"\n'
        'sha512sums="\n'
        f'{"1" * 128}  app-2.1.1.tar.xz\n'
        '"\n'
    )
    _, new = checksums.refresh(apkbuild)
    order = [line.split("  ")[1] for line in new.splitlines() if "  " in line]
    assert order == ["app-2.1.1.tar.xz", "fix.patch"]


@pytest.mark.parametrize("apkbuild", APKBUILDS, ids=lambda p: p.parent.name)
def test_checksums_match_the_full_source_order(apkbuild):
    """Downloaded sources count too: abuild pairs the two lists by position."""
    text = apkbuild.read_text()
    summed = re.findall(r"^[0-9a-f]{128}  (\S+)$", text, re.M)
    listed = [n for n in checksums.source_names(text) if n in summed]
    assert [n for n in summed if n in listed] == listed


@pytest.mark.parametrize("apkbuild", APKBUILDS, ids=lambda p: p.parent.name)
def test_checksums_follow_source_order(apkbuild):
    """abuild fails with a checksum error when the two lists disagree in order."""
    text = apkbuild.read_text()
    sources = checksums.local_sources(text, apkbuild.parent)
    summed = [n for n in re.findall(r"^[0-9a-f]{128}  (\S+)$", text, re.M) if n in sources]
    assert summed == sources
