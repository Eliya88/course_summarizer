import hashlib

import pytest

from src import updater


def _release(tmp_path, data: bytes, **overrides) -> updater.Release:
    src = tmp_path / "src.exe"
    src.write_bytes(data)
    fields = dict(tag="v9.9.9", page="https://example.invalid", installer_url=src.as_uri(),
                  installer_name="CourseSummarizer-Setup-9.9.9.exe", size=len(data),
                  sha256=hashlib.sha256(data).hexdigest())
    return updater.Release(**{**fields, **overrides})


def test_parse_release_picks_the_installer_and_its_checksum():
    r = updater.parse_release({
        "tag_name": "v1.1.4", "html_url": "https://github.com/x/releases/tag/v1.1.4",
        "assets": [{"name": "notes.txt", "browser_download_url": "u0"},
                   {"name": "CourseSummarizer-Setup-1.1.4.exe", "browser_download_url": "u1",
                    "size": 102045265, "digest": "sha256:abc"}]})
    assert (r.version, r.installer_url, r.size, r.sha256) == ("1.1.4", "u1", 102045265, "abc")
    assert updater.parse_release({"tag_name": "v2.0.0"}).installer_url == ""


def test_version_tuple_orders_releases():
    assert updater.version_tuple("v1.1.10") > updater.version_tuple("1.1.9")
    assert updater.version_tuple("nightly") == ()


def test_download_installer_checks_size_and_checksum(tmp_path, monkeypatch):
    monkeypatch.setattr(updater.tempfile, "gettempdir", lambda: str(tmp_path))
    data = b"installer bytes" * 1000
    seen = []
    path = updater.download_installer(_release(tmp_path, data), lambda done, total: seen.append((done, total)))
    assert path.read_bytes() == data and seen[-1] == (len(data), len(data))

    with pytest.raises(RuntimeError, match="checksum"):
        updater.download_installer(_release(tmp_path, data, sha256="0" * 64))
    with pytest.raises(RuntimeError, match="incomplete"):
        updater.download_installer(_release(tmp_path, data, size=len(data) + 1))
    with pytest.raises(RuntimeError, match="stopped"):
        updater.download_installer(_release(tmp_path, data), cancelled=lambda: True)
    with pytest.raises(RuntimeError, match="no installer"):
        updater.download_installer(updater.Release("v9.9.9", "p"))


# -- updating from master ---------------------------------------------------------------------------------
def _commit(sha: str, title: str, parents: int = 1) -> dict:
    return {"sha": sha, "parents": [{}] * parents,
            "commit": {"message": title + "\n\nmore text", "author": {"name": "Omer", "date": "2026-12-08T10:00:00Z"}}}


def test_up_to_date_when_github_says_identical():
    check = updater.decide("a" * 40, "a" * 40, {"status": "identical", "commits": []})
    assert check.state == "uptodate" and not check.changes


def test_update_available_lists_the_new_commits_newest_first_without_merges():
    comparison = {"status": "ahead", "commits": [_commit("1111111aaa", "Add the costs page"),
                                                 _commit("2222222bbb", "Merge pull request #30", parents=2),
                                                 _commit("3333333ccc", "Fix the chapter list")]}
    check = updater.decide("a" * 40, "b" * 40, comparison)
    assert check.state == "available" and check.target == "b" * 40
    assert [(c.sha, c.title, c.author) for c in check.changes] == [("3333333", "Fix the chapter list", "Omer"),
                                                                   ("1111111", "Add the costs page", "Omer")]


def test_a_build_ahead_of_master_or_unknown_to_github_is_local_and_never_offered():
    assert updater.decide("a" * 40, "b" * 40, {"status": "behind", "commits": []}).state == "local"
    assert updater.decide("a" * 40, "b" * 40, {"status": "diverged", "commits": [_commit("1", "x")]}).state == "local"
    assert updater.decide("a" * 40, "b" * 40, None).state == "local"  # GitHub doesn't know the commit
    assert updater.decide("", "b" * 40, None).state == "local"  # a build with no commit stamp


def test_no_update_until_ci_has_built_master():
    ahead = {"status": "ahead", "commits": [_commit("1111111", "New thing")]}
    assert updater.decide("a" * 40, "b" * 40, ahead, built=False).state == "nobuild"
    assert updater.decide("a" * 40, "", None, built=False).state == "nobuild"  # no master-latest release at all
    # already on the commit whose build is still missing: nothing to offer, and that's "up to date"
    assert updater.decide("b" * 40, "b" * 40, {"status": "identical"}, built=False).state == "uptodate"


def test_master_build_needs_the_installer_named_for_its_commit(monkeypatch):
    sha = "abcdef1234567890"
    asset = {"name": f"CourseSummarizer-Setup-1.4.0-{sha[:7]}.exe", "browser_download_url": "https://x/y.exe",
             "size": 5, "digest": "sha256:" + "0" * 64}
    monkeypatch.setattr(updater, "_api", lambda path: {"tag_name": "master-latest", "target_commitish": sha,
                                                       "assets": [asset]})
    commit, release = updater.master_build()
    assert commit == sha and release and release.installer_url == "https://x/y.exe"

    asset["name"] = "CourseSummarizer-Setup-1.4.0-0000000.exe"  # an older build still attached: not this one
    assert updater.master_build() == (sha, None)
    monkeypatch.setattr(updater, "_api", lambda path: None)
    assert updater.master_build() == ("", None)


def test_ago_reads_github_times():
    now = 1_765_000_000  # 2025-12-06T05:46:40Z
    assert updater.ago("2025-12-06T02:46:40Z", now) == "3 hours ago"
    assert updater.ago("2025-12-05T05:46:40Z", now) == "1 day ago"
    assert updater.ago("2025-12-06T05:46:30Z", now) == "just now"
    assert updater.ago("garbage", now) == ""
