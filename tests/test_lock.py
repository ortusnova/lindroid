import importlib.util
import os
import subprocess
import tomllib
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location(
    "lock", Path(__file__).resolve().parents[1] / "lineage" / "lock.py"
)
lock = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lock)

FLAG = 'name: "RELEASE_PLATFORM_SECURITY_PATCH"\nvalue {\n  string_value: "%s"\n}\n'


def commit(repo: Path, when: str, files: dict[str, str]) -> str:
    for name, text in files.items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text(text)
    env = dict(os.environ, GIT_AUTHOR_DATE=when, GIT_COMMITTER_DATE=when,
               GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
               GIT_COMMITTER_EMAIL="t@t")
    subprocess.run(["git", "-C", repo, "add", "-A"], check=True)
    subprocess.run(["git", "-C", repo, "commit", "-qm", when], check=True, env=env)
    return lock.git(repo, "rev-parse", "HEAD")


@pytest.fixture
def tree(tmp_path):
    work = tmp_path / "work"
    revs = {}
    for path in ("vendor/lineage", "device/oneplus/guacamole", "external/aosp"):
        repo = work / path
        repo.mkdir(parents=True)
        subprocess.run(["git", "init", "-q", repo], check=True)
    flag = "release/flag_values/cp2a/RELEASE_PLATFORM_SECURITY_PATCH.textproto"
    v = work / "vendor/lineage"
    revs["v_oct"] = commit(v, "2026-10-06T09:00:00Z", {flag: FLAG % "2026-10-01"})
    revs["v_nov"] = commit(v, "2026-11-04T18:35:59Z", {flag: FLAG % "2026-11-01"})
    revs["v_late"] = commit(v, "2026-11-26T10:00:00Z", {"README": "feature"})
    d = work / "device/oneplus/guacamole"
    revs["d_first"] = commit(d, "2026-10-20T00:00:00Z", {"a": "0"})
    revs["d_old"] = commit(d, "2026-11-19T00:00:00Z", {"a": "1"})
    revs["d_late"] = commit(d, "2026-11-25T00:00:00Z", {"a": "2"})
    a = work / "external/aosp"
    revs["a_tag"] = commit(a, "2026-06-01T00:00:00Z", {"x": "1"})

    merged = tmp_path / "merged.xml"
    merged.write_text(
        '<manifest><remote name="github" fetch=".."/>'
        '<remote name="aosp" fetch="https://a" revision="refs/tags/android-17.0.0_r1"/>'
        '<default revision="refs/heads/lineage-24.0" remote="github"/>'
        '<project path="vendor/lineage" name="v"/>'
        '<project path="device/oneplus/guacamole" name="d" revision="lineage-24.0"/>'
        '<project path="external/aosp" name="a" remote="aosp"/></manifest>'
    )
    resolved = tmp_path / "resolved.xml"
    resolved.write_text(
        "<manifest>"
        f'<project path="vendor/lineage" name="v" revision="{revs["v_late"]}"/>'
        f'<project path="device/oneplus/guacamole" name="d" revision="{revs["d_late"]}"/>'
        f'<project path="external/aosp" name="a" revision="{revs["a_tag"]}"/></manifest>'
    )
    return work, merged, resolved, revs, tmp_path / "out"


def test_branch_projects_are_cut_and_tagged_ones_kept(tree):
    work, merged, resolved, revs, out = tree
    lock.cut(work, merged, resolved, "2026-11-23T05:26:08Z", "baseline", "lineage-24.0", out)
    pins = {p.get("path"): p.get("revision")
            for p in ET.parse(out / "manifest.xml").getroot().findall("project")}
    assert pins == {
        "vendor/lineage": revs["v_nov"],
        "device/oneplus/guacamole": revs["d_old"],
        "external/aosp": revs["a_tag"],
    }
    meta = tomllib.loads((out / "lock.toml").read_text())
    assert meta["security_patch"] == "2026-11-01"
    assert meta["cut_at"] == "2026-11-23T05:26:08Z"


def test_cut_before_a_bump_reports_the_older_patch_level(tree):
    work, merged, resolved, _, out = tree
    lock.cut(work, merged, resolved, "2026-11-01T00:00:00Z", "baseline", "lineage-24.0", out)
    assert tomllib.loads((out / "lock.toml").read_text())["security_patch"] == "2026-10-01"


def test_cut_before_a_project_existed_is_an_error(tree):
    work, merged, resolved, _, out = tree
    with pytest.raises(SystemExit, match="no commit at or before"):
        lock.cut(work, merged, resolved, "2026-10-01T00:00:00Z", "baseline", "lineage-24.0", out)


def on_lock(tree):
    work, merged, resolved, revs, out = tree
    lock.cut(work, merged, resolved, "2026-11-23T05:26:08Z", "baseline", "lineage-24.0", out)
    for path, rev in (("vendor/lineage", revs["v_nov"]), ("device/oneplus/guacamole", revs["d_old"])):
        subprocess.run(["git", "-C", work / path, "checkout", "-q", rev], check=True)
    return work, out / "manifest.xml"


def test_right_head_with_an_empty_checkout_fails(tree):
    # What partial clone left behind on six prebuilts: HEAD set, nothing checked out.
    work, manifest = on_lock(tree)
    subprocess.run(["git", "-C", work / "external/aosp", "rm", "-rq", "--cached", "."], check=True)
    with pytest.raises(SystemExit, match="1 of 3 projects differ"):
        lock.verify(work, manifest)


def test_missing_work_tree_file_fails(tree):
    work, manifest = on_lock(tree)
    (work / "device/oneplus/guacamole/a").unlink()
    assert lock.checkout_problem(work / "device/oneplus/guacamole") == (
        "tracked files missing from the work tree"
    )


def test_shallow_lists_only_clone_depth_projects(tmp_path, capsys):
    m = tmp_path / "m.xml"
    m.write_text('<manifest><project name="platform/prebuilts/clang" clone-depth="1"/>'
                 '<project name="LineageOS/android_frameworks_base"/>'
                 '<project name="platform/prebuilts/jdk/jdk21" clone-depth="1"/></manifest>')
    lock.shallow(m)
    assert capsys.readouterr().out.strip() == "platform/prebuilts/clang,platform/prebuilts/jdk/jdk21"


LOCKS = Path(__file__).resolve().parents[1] / "lineage" / "locks"


@pytest.mark.parametrize("lock_dir", sorted(LOCKS.iterdir()), ids=lambda p: p.name)
def test_committed_lock_pins_every_project_to_a_commit(lock_dir):
    root = ET.parse(lock_dir / "manifest.xml").getroot()
    projects = root.findall("project")
    meta = tomllib.loads((lock_dir / "lock.toml").read_text())
    assert meta["branch"] == lock_dir.name
    assert meta["projects"] == len(projects)
    paths = [p.get("path", p.get("name")) for p in projects]  # repo: path defaults to name
    assert len(paths) == len(set(paths))
    for p in projects:
        assert lock.SHA.fullmatch(p.get("revision")), p.get("path")
    for device in ("guacamole", "hotdog"):
        assert f"device/oneplus/{device}" in paths
        assert f"vendor/oneplus/{device}" in paths


PATCHES = Path(__file__).resolve().parents[1] / "lineage" / "patches"


def test_every_patch_directory_is_a_locked_project():
    # build.sh applies lineage/patches/<project path>/*.patch; a directory
    # that names no project would be skipped silently.
    patched = {str(p.parent.relative_to(PATCHES)) for p in PATCHES.rglob("*.patch")}
    assert patched, "expected at least the SystemUI patch"
    for lock_dir in LOCKS.iterdir():
        root = ET.parse(lock_dir / "manifest.xml").getroot()
        paths = {p.get("path", p.get("name")) for p in root.findall("project")}
        assert patched <= paths, patched - paths


def test_verify_catches_a_tree_off_the_lock(tree):
    work, merged, resolved, revs, out = tree
    lock.cut(work, merged, resolved, "2026-11-23T05:26:08Z", "baseline", "lineage-24.0", out)
    with pytest.raises(SystemExit, match="differ from the lock"):
        lock.verify(work, out / "manifest.xml")  # tree is still at the tips
    for path, rev in (("vendor/lineage", revs["v_nov"]), ("device/oneplus/guacamole", revs["d_old"])):
        subprocess.run(["git", "-C", work / path, "checkout", "-q", rev], check=True)
    assert lock.verify(work, out / "manifest.xml") == 0
