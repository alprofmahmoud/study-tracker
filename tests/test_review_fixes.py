from types import SimpleNamespace
"""Regression tests for the problems found in the code review."""
import subprocess
import time

import pytest

import study_courses as sc
import study_git as sg
from study_app import held, state, watcher
from study_app.commands import pause
from study_app.notion import logbook
from study_app.privacy import display_command, is_sensitive


@pytest.mark.parametrize("cmd", [
    "mysql -u root -psecret123", "sshpass -p hunter2 ssh a@b",
    "curl -u admin:S3cret http://x", "export PGPASSWORD=abc",
    "evil-winrm -i 10.0.0.1 -u adm -p 'P4ss!'",
    "smbclient //h/s -U 'corp\\adm%Winter2024'", "echo x | sudo -S id",
    "secretsdump.py corp/adm:P4ss@10.0.0.1", "tool --key abc", "API_KEY=1 run",
])
def test_password_commands_are_not_sent(cmd):
    assert display_command(cmd) is None


def test_ordinary_text_is_kept():
    for text in ("Primary key", "two-pass compiler", "Binary search: key idea"):
        assert not is_sensitive(text)
    for cmd in ("mkdir -p a/b", "ssh -p 22 user@host", "nmap -p 80 10.0.0.1",
                "psql -p 5432 db"):
        assert display_command(cmd) == cmd


def test_folder_stays_held_when_every_file_is_filtered(tmp_path, monkeypatch):
    def git(*a):
        subprocess.run(["git", *a], cwd=tmp_path, check=True, capture_output=True)
    git("init", "-q", "-b", "main")
    git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "i", "--allow-empty")
    folder = tmp_path / "c1" / "c1-progress"
    folder.mkdir(parents=True)
    (folder / ".env").write_text("A=1")
    monkeypatch.setattr(held, "cfg", lambda: sc.Config({"course": [{"id": "c1"}]}))
    g = sg.settings({"work_dir": str(tmp_path), "push": False})
    held.commit_part(g, "c1")
    (folder / "a-progress.md").write_text("- [ ] a\n")
    assert held.held_ids(tmp_path) == ["c1"]
    assert sg.status(tmp_path) == []


def _in_break():
    now = time.time()
    s = {"v": 2, "start": now - 3000, "cycle_min": 25, "ideas": [], "cycles": [],
         "cycle": {"n": 1, "start": now - 3000, "duration_min": 25,
                   "end": now - 1500, "break_start": now - 1500}}
    state.save(s)
    return s


def test_restarted_watcher_continues_after_a_break(monkeypatch):
    s, seen = _in_break(), []
    monkeypatch.setattr(watcher, "locked_hint", lambda: False)
    monkeypatch.setattr(watcher, "complete_cycle",
                        lambda start, end, keep_going: seen.append(keep_going) or "next")
    assert watcher.run_break(s["start"], restarted=True) == "next"
    assert seen == [True]


def test_resume_during_break_restarts_the_watcher(monkeypatch, capsys):
    _in_break()
    spawned = []
    monkeypatch.setattr(pause, "spawn_watcher", spawned.append)
    pause.cmd_resume(None)
    assert spawned and "Cannot resume" not in capsys.readouterr().out


def test_old_auto_closed_session_is_not_resumed(monkeypatch, capsys):
    monkeypatch.setattr(pause, "auto_closed", lambda: {"course": None, "at": 0})
    monkeypatch.setattr(pause, "launch_session", lambda *a: pytest.fail("started"))
    pause.cmd_resume(None)
    assert "too old" in capsys.readouterr().out


def test_description_is_a_known_course_key():
    assert sc.Config({"course": [{"id": "a", "description": "x"}]}).errors == []


def test_upload_lock_does_not_wait():
    with state.upload_lock() as first, state.upload_lock() as second:
        assert first and not second


def test_row_is_found_after_a_lost_answer(monkeypatch):
    props = {"Session": {"title": [{"text": {"content": "T"}}]},
             "Started": {"date": {"start": "2026-12-26T22:00:00+02:00"}}}
    row = {"id": "p1", "properties": {"Session": {"title": [{"plain_text": "T"}]}}}
    fake = SimpleNamespace(request=lambda *a, **k: {"results": [row]})
    assert logbook._find_row(props, fake) == "p1"
