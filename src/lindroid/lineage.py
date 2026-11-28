"""Track the LineageOS security patch level upstream.

LineageOS has no tagged releases: each lineage-X.Y branch is rolling. The one
clean signal is the security patch string in vendor/lineage, bumped once a
month by a commit titled "release: Bump Security String to YYYY-MM-01". Our
policy is to re-lock the whole tree at that commit's time as soon as it lands;
feature updates in between are manual.
"""

from __future__ import annotations

import base64
import json
import re
import tomllib
import urllib.request
from dataclasses import dataclass
from pathlib import Path

VENDOR_REPO = "LineageOS/android_vendor_lineage"
FLAGS_DIR = "release/flag_values"
FLAG_FILE = "RELEASE_PLATFORM_SECURITY_PATCH.textproto"
BUMP_TITLE = re.compile(r"Bump Security String to (\d{4}-\d{2}-\d{2})")


@dataclass(frozen=True)
class SecurityBump:
    level: str  # YYYY-MM-DD, as shipped in ro.build.version.security_patch
    commit: str
    committed_at: str  # ISO 8601, the cut time for a security re-lock
    title: str


@dataclass(frozen=True)
class Lock:
    """lineage/locks/<branch>/lock.toml: why and when the tree was cut."""

    branch: str
    cut_at: str
    security_patch: str
    reason: str  # "baseline", "security" or "feature"


def locks_dir(repo_root: Path) -> Path:
    return repo_root / "lineage" / "locks"


def read_lock(repo_root: Path, branch: str) -> Lock | None:
    path = locks_dir(repo_root) / branch / "lock.toml"
    if not path.exists():
        return None
    data = tomllib.loads(path.read_text())
    return Lock(data["branch"], data["cut_at"], data["security_patch"], data["reason"])


def security_update_due(lock: Lock | None, upstream: SecurityBump) -> bool:
    return lock is None or lock.security_patch < upstream.level


def parse_flag(textproto: str) -> str:
    m = re.search(r'string_value:\s*"(\d{4}-\d{2}-\d{2})"', textproto)
    if not m:
        raise ValueError("no security patch string in flag file")
    return m.group(1)


def latest_bump(commits: list[dict]) -> SecurityBump | None:
    """Newest bump in a GitHub commits listing (newest first)."""
    for c in commits:
        title = c["commit"]["message"].splitlines()[0]
        m = BUMP_TITLE.search(title)
        if m:
            return SecurityBump(m.group(1), c["sha"], c["commit"]["committer"]["date"], title)
    return None


def _get(url: str):
    req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.load(resp)


def upstream_bump(branch: str, get=_get) -> SecurityBump:
    """Current security level on `branch` and the commit that set it."""
    api = f"https://api.github.com/repos/{VENDOR_REPO}"
    commits = get(f"{api}/commits?sha={branch}&path={FLAGS_DIR}&per_page=30")
    bump = latest_bump(commits)
    if bump is None:
        raise LookupError(f"no security bump commit found on {branch}")
    # Trust the file, not the commit title: confirm the value at that commit.
    for entry in get(f"{api}/contents/{FLAGS_DIR}?ref={bump.commit}"):
        if entry["type"] != "dir":
            continue
        meta = get(f"{api}/contents/{FLAGS_DIR}/{entry['name']}/{FLAG_FILE}?ref={bump.commit}")
        value = parse_flag(base64.b64decode(meta["content"]).decode())
        if value != bump.level:
            raise ValueError(f"{bump.commit[:12]} title says {bump.level}, file says {value}")
        return bump
    raise LookupError(f"no {FLAG_FILE} under {FLAGS_DIR} at {bump.commit[:12]}")
