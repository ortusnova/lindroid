import base64

import pytest

from lindroid import lineage

FLAG = 'name: "RELEASE_PLATFORM_SECURITY_PATCH"\nvalue {\n  string_value: "2026-11-01"\n}\n'


def commit(sha, title, date):
    return {"sha": sha, "commit": {"message": title + "\n\nbody", "committer": {"date": date}}}


HISTORY = [
    commit("c3", "release: Bump aconfig flags extension to CP2B", "2026-11-20T10:00:00Z"),
    commit("c2", "release: Bump Security String to 2026-11-01", "2026-11-04T18:31:02Z"),
    commit("c1", "release: Bump Security String to 2026-10-01", "2026-10-06T09:00:00Z"),
]


def fake_get(flag_text=FLAG):
    def get(url):
        if "/commits?" in url:
            return HISTORY
        if url.endswith("flag_values?ref=c2"):
            return [{"type": "dir", "name": "cp2a"}, {"type": "file", "name": "README"}]
        if "cp2a/RELEASE_PLATFORM_SECURITY_PATCH.textproto?ref=c2" in url:
            return {"content": base64.b64encode(flag_text.encode()).decode()}
        raise AssertionError(url)
    return get


def test_newest_bump_wins_and_unrelated_flag_commits_are_skipped():
    bump = lineage.upstream_bump("lineage-24.0", fake_get())
    assert (bump.level, bump.commit, bump.committed_at) == ("2026-11-01", "c2", "2026-11-04T18:31:02Z")


def test_title_that_disagrees_with_the_file_is_an_error():
    with pytest.raises(ValueError, match="file says 2026-10-01"):
        lineage.upstream_bump("lineage-24.0", fake_get(FLAG.replace("11-01", "10-01")))


def test_update_is_due_without_a_lock_or_when_upstream_is_newer():
    bump = lineage.SecurityBump("2026-12-01", "c4", "2026-12-03T00:00:00Z", "")
    assert lineage.security_update_due(None, bump)
    older = lineage.Lock("lineage-24.0", "2026-11-23T05:26:08Z", "2026-11-01", "baseline")
    assert lineage.security_update_due(older, bump)
    current = lineage.Lock("lineage-24.0", "2026-12-03T00:00:00Z", "2026-12-01", "security")
    assert not lineage.security_update_due(current, bump)


def test_read_lock(tmp_path):
    d = tmp_path / "lineage" / "locks" / "lineage-24.0"
    d.mkdir(parents=True)
    (d / "lock.toml").write_text(
        'branch = "lineage-24.0"\ncut_at = "2026-11-23T05:26:08Z"\n'
        'security_patch = "2026-11-01"\nreason = "baseline"\n'
    )
    assert lineage.read_lock(tmp_path, "lineage-24.0").reason == "baseline"
    assert lineage.read_lock(tmp_path, "lineage-25.0") is None
