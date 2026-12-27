import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from study_app import settings
from study_app.course_file import TomlEdit
from study_app.notion.ideas import log_idea
from study_app.privacy import display_command

ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize("cmd", [
    "redis-cli -a Hunter2 ping",
    "echo Hunter2 | su -",
    "curl -H 'Cookie: session=abc' http://x",
    "openssl enc -aes-256-cbc -k Hunter2",
])
def test_reviewed_secret_patterns_are_hidden(cmd):
    assert display_command(cmd) is None


@pytest.mark.parametrize("cmd", ["curl -k http://x", "echo hi | sudo tee f", "redis-cli ping"])
def test_ordinary_commands_still_shown(cmd):
    assert display_command(cmd) == cmd


def test_failed_unstage_stops_the_commit():
    """Uses the REAL study_git (a child process, so the test doubles stay out)."""
    code = """
import pathlib, subprocess, tempfile, study_git as sg
w = pathlib.Path(tempfile.mkdtemp())
subprocess.run(["git", "init", "-q"], cwd=w, check=True)
(w / ".env").write_text("K=1")
real = sg.run
def fake(args, *a, **k):
    if "rm" in args or "restore" in args:
        return subprocess.CompletedProcess(args, 128, "", "index.lock")
    return real(args, *a, **k)
sg.run = fake
try:
    sg.stage_all(w, sg.settings({"work_dir": str(w)}))
except sg.GitError as e:
    assert "could not unstage" in str(e)
else:
    raise SystemExit("private file stayed staged")
"""
    subprocess.run([sys.executable, "-c", code], cwd=ROOT, check=True)


def test_backup_goes_to_state_folder(tmp_path):
    toml = tmp_path / "courses.toml"
    toml.write_text("a = 1\n")
    edit = TomlEdit(toml, toml.read_text())
    edit.apply("b = 2\n")
    assert edit.bak.parent == settings.BACKUP_DIR
    assert list(tmp_path.iterdir()) == [toml]
    edit.restore()
    assert toml.read_text() == "a = 1\n"


def test_long_idea_is_split_not_cut():
    sent = {}
    api = SimpleNamespace(create_page=lambda db, props: sent.update(props) or "id")
    log_idea({"text": "x" * 4500, "ts": 0, "synced": False}, None, api)
    parts = [p["text"]["content"] for p in sent["Idea"]["title"]]
    assert [len(p) for p in parts] == [2000, 2000, 500]


def test_add_course_description_is_written_and_readable():
    """The REAL renderer, in a child process (the test doubles stay out)."""
    code = """
import tomllib, study_courses as sc
text = sc.render_course_entry("L1-C1-X", description='Say "hi"\\nsecond line')
c = tomllib.loads(text)["course"][0]
assert c["id"] == "L1-C1-X" and "name" not in c
assert c["description"] == 'Say "hi"\\nsecond line', c
assert "description" not in sc.render_course_entry("L1-C1-X")
"""
    subprocess.run([sys.executable, "-c", code], cwd=ROOT, check=True)
