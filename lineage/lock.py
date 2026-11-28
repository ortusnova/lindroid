#!/usr/bin/env python3
"""Cut a synced LineageOS tree at one moment, and verify a tree against a lock.

    lock.py cut WORK MERGED RESOLVED CUT REASON BRANCH OUTDIR
    lock.py verify WORK MANIFEST
    lock.py shallow MANIFEST

MERGED is `repo manifest` (revisions as configured: branch, tag or commit) and
RESOLVED is `repo manifest -r` (every project at the commit it was synced to).
For a project that follows a branch, the lock takes the last first-parent
commit at or before CUT. Projects pinned to a tag (the AOSP projects, at
android-17.0.0_r1) or a commit already cannot move, so they keep the commit
they resolved to.

Runs on the build host with only the standard library and git.
"""

from __future__ import annotations

import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from lindroid.lineage import FLAG_FILE, FLAGS_DIR, parse_flag  # noqa: E402

SHA = re.compile(r"[0-9a-f]{40}")


def git(path: Path, *args: str) -> str:
    return subprocess.check_output(["git", "-C", str(path), *args], text=True).strip()


def configured_revisions(merged: ET.Element) -> dict[str, str]:
    default = merged.find("default")
    default_rev = default.get("revision", "") if default is not None else ""
    default_remote = default.get("remote", "") if default is not None else ""
    remote_rev = {r.get("name"): r.get("revision", "") for r in merged.findall("remote")}
    out = {}
    for p in merged.findall("project"):
        path = p.get("path", p.get("name"))
        remote = p.get("remote", default_remote)
        out[path] = p.get("revision") or remote_rev.get(remote) or default_rev
    return out


def is_fixed(revision: str) -> bool:
    return revision.startswith("refs/tags/") or bool(SHA.fullmatch(revision))


def security_patch(work: Path, vendor_rev: str) -> str:
    vendor = work / "vendor" / "lineage"
    configs = git(vendor, "ls-tree", "--name-only", f"{vendor_rev}:{FLAGS_DIR}").split()
    if len(configs) != 1:
        raise SystemExit(f"expected one release config in vendor/lineage, found {configs}")
    return parse_flag(git(vendor, "show", f"{vendor_rev}:{FLAGS_DIR}/{configs[0]}/{FLAG_FILE}"))


def cut(work, merged, resolved, cut_at, reason, branch, outdir) -> int:
    work, outdir = Path(work), Path(outdir)
    wanted = configured_revisions(ET.parse(merged).getroot())
    tree = ET.parse(resolved)
    moved = 0
    for p in tree.getroot().findall("project"):
        path = p.get("path", p.get("name"))
        if path not in wanted:
            raise SystemExit(f"{path}: in the resolved manifest but not the merged one")
        if is_fixed(wanted[path]):
            continue
        rev = git(work / path, "rev-list", "-1", "--first-parent", f"--before={cut_at}", "HEAD")
        if not SHA.fullmatch(rev):
            raise SystemExit(f"{path}: no commit at or before {cut_at}")
        if rev != p.get("revision"):
            moved += 1
        p.set("revision", rev)

    projects = tree.getroot().findall("project")
    vendor_rev = next(p.get("revision") for p in projects if p.get("path") == "vendor/lineage")
    level = security_patch(work, vendor_rev)

    outdir.mkdir(parents=True, exist_ok=True)
    ET.indent(tree)
    tree.write(outdir / "manifest.xml", encoding="UTF-8", xml_declaration=True)
    (outdir / "lock.toml").write_text(
        f'branch = "{branch}"\n'
        f'cut_at = "{cut_at}"\n'
        f'security_patch = "{level}"\n'
        f'reason = "{reason}"\n'
        f"projects = {len(projects)}\n"
    )
    print(f"locked {len(projects)} projects at {cut_at} ({moved} moved back from their tips), "
          f"security patch {level}")
    return 0


def shallow(manifest) -> int:
    """Print the names of clone-depth projects, comma-separated.

    Partial clone gains nothing on a shallow project (there is no history to
    skip) and moves its file downloads into checkout, which repo does not
    retry. On 2026-11-28 that left six large prebuilts (clang, both JDKs,
    build-tools, misc, emulator) with a correct HEAD and an empty checkout.
    """
    names = [p.get("name") for p in ET.parse(manifest).getroot().findall("project")
             if p.get("clone-depth")]
    print(",".join(names))
    return 0


def checkout_problem(path: Path) -> str | None:
    """A checkout is complete when the index matches HEAD and no file is missing."""
    staged = subprocess.run(["git", "-C", str(path), "diff-index", "--cached", "--quiet", "HEAD", "--"])
    if staged.returncode != 0:
        return "index differs from HEAD (incomplete checkout)"
    if git(path, "ls-files", "--deleted"):
        return "tracked files missing from the work tree"
    return None


def verify(work, manifest) -> int:
    work = Path(work)
    bad = []
    projects = ET.parse(manifest).getroot().findall("project")
    for p in projects:
        path = p.get("path", p.get("name"))
        head = git(work / path, "rev-parse", "HEAD")
        if head != p.get("revision"):
            bad.append(f"{path}: HEAD {head[:12]}, lock {p.get('revision')[:12]}")
        elif problem := checkout_problem(work / path):
            bad.append(f"{path}: {problem}")
    for line in bad:
        print(f"FAIL: {line}", file=sys.stderr)
    if bad:
        raise SystemExit(f"{len(bad)} of {len(projects)} projects differ from the lock")
    print(f"tree matches the lock: {len(projects)} projects")
    return 0


if __name__ == "__main__":
    cmd, *rest = sys.argv[1:]
    sys.exit({"cut": cut, "verify": verify, "shallow": shallow}[cmd](*rest))
