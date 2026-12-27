"""add-course --progress / study progress, against a real temporary repo and remote."""
import subprocess

import pytest

import study_git as sg
from study_app import course_progress, courses_admin, held


def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True,
                          text=True).stdout.strip()


@pytest.fixture
def repo(tmp_path, monkeypatch):
    work, remote = tmp_path / "work", tmp_path / "remote.git"
    work.mkdir()
    git(tmp_path, "init", "-q", "--bare", str(remote))
    git(work, "init", "-q", "-b", "main")
    git(work, "config", "user.name", "t")
    git(work, "config", "user.email", "t@t")
    git(work, "commit", "-q", "--allow-empty", "-m", "start")
    git(work, "remote", "add", "origin", str(remote))
    g = sg.settings({})
    g.update(work_dir=work, enabled=True, push=True, remote="origin")
    monkeypatch.setattr(courses_admin, "git_settings", lambda: g)
    monkeypatch.setattr(course_progress, "git_settings", lambda: g)
    cid = "L0-CS50x"                       # already in courses.test.toml
    rel = held.progress_rel(g, cid)
    (work / rel).mkdir(parents=True)
    return work, remote, g, cid, rel


def test_parts_go_to_the_course_branch_only(repo):
    work, remote, g, cid, rel = repo
    (work / rel / "lec1-progress.md").write_text("- [ ] a\n")
    course_progress.progress_part(cid)
    (work / rel / "lec2-progress.md").write_text("- [ ] b\n")
    held.upload_all(g)

    assert git(work, "branch", "--show-current") == "main"
    assert git(work, "status", "--porcelain") == ""
    assert git(work, "ls-files") == ""
    assert (work / rel / "lec1-progress.md").exists()
    log = git(remote, "log", "--format=%s", cid).splitlines()
    assert log[0] == f"progress({cid}): part 2 - lec2-progress.md"
    assert log[1] == f"progress({cid}): part 1 - lec1-progress.md"


def test_no_change_means_no_commit(repo):
    work, _, g, cid, rel = repo
    (work / rel / "lec1-progress.md").write_text("- [ ] a\n")
    held.upload(g, cid)
    assert held.upload(g, cid)[0] is None


def test_publish_moves_the_files_to_main(repo):
    work, remote, g, cid, rel = repo
    (work / rel / "lec1-progress.md").write_text("- [ ] a\n")
    course_progress.progress_part(cid)
    course_progress.progress_part(cid, publish=True)
    assert git(work, "ls-files") == f"{rel}/lec1-progress.md"
    assert held.held_ids(work) == []
    assert git(remote, "rev-parse", "main") == git(work, "rev-parse", "main")


def test_add_course_with_progress(tmp_path, monkeypatch, repo):
    work, remote, g, _, _ = repo
    toml = tmp_path / "courses.toml"
    toml.write_text("[settings]\n")
    conf = courses_admin.sc.load_config(toml)
    monkeypatch.setattr(courses_admin, "cfg", lambda: conf)
    rel = held.progress_rel(g, "NEW1")
    (work / rel).mkdir(parents=True)
    (work / rel / "lec1-progress.md").write_text("- [ ] a\n")
    courses_admin.add_course("NEW1", progress=True)
    assert "NEW1" in toml.read_text()
    assert git(work, "ls-files") == ""
    assert git(remote, "log", "-1", "--format=%s", "NEW1").startswith("progress(NEW1): part 1")


def test_add_course_creates_and_holds_an_empty_folder(tmp_path, monkeypatch, repo):
    work, remote, g, _, _ = repo
    toml = tmp_path / "courses.toml"
    toml.write_text("[settings]\n")
    conf = courses_admin.sc.load_config(toml)
    monkeypatch.setattr(courses_admin, "cfg", lambda: conf)
    courses_admin.add_course("NEW2", progress=True)
    rel = held.progress_rel(g, "NEW2")
    assert (work / rel).is_dir() and held.held_ids(work) == ["NEW2"]
    (work / rel / "lec1-progress.md").write_text("- [ ] a\n")
    held.upload_all(g)
    assert git(work, "ls-files") == ""
    assert git(remote, "log", "-1", "--format=%s", "NEW2").startswith("progress(NEW2): part 1")


def test_restore_after_clone_holds_again(tmp_path, repo):
    work, remote, g, cid, rel = repo
    (work / rel / "lec1-progress.md").write_text("- [ ] a\n")
    held.upload(g, cid)
    git(work, "push", "-q", "origin", "main")
    other = tmp_path / "other"
    git(tmp_path, "clone", "-q", "-b", "main", str(remote), str(other))
    git(other, "restore", f"--source=origin/{cid}", "--", rel)
    held.upload(dict(g, work_dir=other), cid)
    assert held.held_ids(other) == [cid]
    assert git(other, "status", "--porcelain") == ""
