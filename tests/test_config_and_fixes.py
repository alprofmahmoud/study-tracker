"""Settings from courses.toml and regressions of the second review."""
import subprocess
import tomllib
import urllib.error
from pathlib import Path
from types import SimpleNamespace

import pytest

import study_config
import study_git as sg
from study_app import desktop, settings, state, watcher
from study_app.capture import commands, puzzles, windows
from study_app.closing import session
from study_app.privacy import display_command

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def config(monkeypatch):
    """Replace courses.toml for one test."""
    def use(data):
        c = study_config.Config(data)
        monkeypatch.setattr(settings, "cfg", lambda: c)
        monkeypatch.setattr(commands, "cfg", lambda: c)
        return c
    return use


def test_example_config_is_valid_and_complete():
    data = tomllib.loads((ROOT / "courses.example.toml").read_text())
    c = study_config.Config(data)
    assert c.errors == []
    assert set(study_config.DEFAULTS) - {"unit_regex", "title_strip", "note_regex",
                                         "progress_dir"} <= set(data["settings"])
    assert set(data["notion"]["columns"]) == set(study_config.NOTION_COLUMNS)


@pytest.mark.parametrize("data", [
    {"course": {"id": "a"}}, {"course": ["a"]}, {"git": [1]}, {"settings": "x"},
    {"notion": [1]}, {"course": [{"id": "a", "rule": ["x"]}]},
])
def test_wrong_table_shape_is_reported_not_raised(data):
    assert study_config.Config(data).errors


def test_bad_setting_values_fall_back_to_the_default():
    c = study_config.Config({"settings": {"pomodoro_min": "25", "work_poll_sec": 0,
                                          "terminal_classes": "konsole"}})
    assert len(c.errors) == 3
    assert (c.settings["pomodoro_min"], c.settings["work_poll_sec"]) == (25, 5)


def test_window_classes_come_from_the_config(config):
    assert windows.tool_of("brave-browser", "x") == "Browser"
    assert windows.tool_of("brave-abc-Default", "Claude") == "Claude"
    config({"settings": {"terminal_classes": ["alacritty"], "obsidian_vault": "My Vault"}})
    assert windows.tool_of("Alacritty", "x") == "Terminal"
    assert windows.note_from_title("n - My Vault - Obsidian 1.8.0") == "n"


@pytest.mark.parametrize("cmd", [
    "git remote set-url origin https://tok123@github.com/u/r.git",
    "ssh-keygen -t ed25519 -N hunter2", "ssh-keygen -p -P old",
    "net user bob Winter2026 /add", "kerbrute passwordspray -d x users.txt Winter2026",
    "curl -H 'X-Auth: abc123' http://x", "curl --header=\"X-Api-Token: abc\" http://x",
])
def test_reported_secret_commands_are_hidden(cmd):
    assert display_command(cmd) is None


@pytest.mark.parametrize("cmd", [
    "git remote set-url origin git@github.com:u/r.git", "curl -H 'Accept: text/html' http://x",
    "net user bob /delete", "ssh-keygen -t ed25519", "kerbrute userenum users.txt",
])
def test_similar_ordinary_commands_are_still_shown(cmd):
    assert display_command(cmd) == cmd


def test_command_upload_can_be_switched_off(config):
    config({})
    assert commands._may_upload("ls")
    config({"settings": {"send_commands": False}})
    assert not commands._may_upload("ls")
    config({"settings": {"private_patterns": ["^vault "]}})
    assert commands._may_upload("ls") and not commands._may_upload("vault read x")
    config({"settings": {"private_patterns": ["("]}})
    assert not commands._may_upload("ls")          # broken rule: upload nothing


@pytest.fixture
def repo(tmp_path):
    def git(*a):
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a],
                              cwd=tmp_path, capture_output=True, text=True)
    git("init", "-q", "-b", "main")
    (tmp_path / "f").write_text("base\n")
    git("add", "f")
    git("commit", "-qm", "base")
    return tmp_path, git


def test_merge_conflict_is_never_committed(repo):
    work, git = repo
    git("switch", "-qc", "other")
    (work / "f").write_text("theirs\n")
    git("commit", "-qam", "theirs")
    git("switch", "-q", "main")
    (work / "f").write_text("ours\n")
    git("commit", "-qam", "ours")
    assert git("merge", "other").returncode != 0
    with pytest.raises(sg.GitError, match="not committing"):
        sg.stage_all(work, sg.settings({"work_dir": str(work)}))
    assert git("ls-files", "-u").stdout               # still unresolved
    git("add", "f")                                    # resolved, merge not finished
    with pytest.raises(sg.GitError, match="merge is in progress"):
        sg.stage_all(work, sg.settings({"work_dir": str(work)}))


def test_bad_never_commit_regex_stages_nothing(repo):
    work, git = repo
    (work / ".env").write_text("A=1")
    with pytest.raises(sg.GitError, match="never_commit"):
        sg.stage_all(work, sg.settings({"work_dir": str(work), "never_commit": ["("]}))
    assert git("diff", "--cached", "--name-only").stdout == ""


def _http(code, url):
    return urllib.error.HTTPError(url, code, "x", {}, None)


def test_only_session_specific_errors_are_rejected():
    s = {"start": 1.0, "queued": True, "page_id": "p", "body_sent": 3}
    assert not session._is_rejected(_http(401, "u/pages"), s)
    assert not session._is_rejected(_http(429, "u/pages"), s)
    assert not session._is_rejected(_http(404, "u/pages"), s)   # wrong database id
    assert not session._is_rejected(OSError("offline"), s)
    assert session._is_rejected(_http(400, "u/pages"), s) and "page_id" in s
    assert session._is_rejected(_http(404, "u/blocks/p/children"), s)
    assert "page_id" not in s and "body_sent" not in s


def test_without_notion_ideas_are_kept_locally(monkeypatch):
    monkeypatch.setattr(session, "log_session", lambda s: pytest.fail("network"))
    s = {"start": 7.0, "cycles": [], "local_only": True, "queued": True,
         "ideas": [{"text": "read later", "ts": 0, "synced": False}]}
    session._write_to_notion(s)
    assert "read later" in settings.IDEAS_FILE.read_text()
    assert (settings.SESSIONS_DIR / "7.json").exists()


def test_other_commands_do_not_retry_the_queue(monkeypatch):
    from study_app import expiry
    tried = []
    monkeypatch.setattr(expiry, "retry_queued", lambda: tried.append(1))
    settings.QUEUE_DIR.mkdir(parents=True, exist_ok=True)
    (settings.QUEUE_DIR / "1.json").write_text("{}")
    expiry.maintenance()
    assert not tried
    expiry.maintenance(retry=True)
    assert tried


@pytest.mark.parametrize("env", [None, "stale"])
def test_lock_state_falls_back_to_loginctl(monkeypatch, env):
    if env:
        monkeypatch.setenv("XDG_SESSION_ID", env)
    else:
        monkeypatch.delenv("XDG_SESSION_ID", raising=False)

    def fake(*args):
        if args[0] == "show-user":
            return "3"
        return "LockedHint=yes" if args[1] == "3" else None
    monkeypatch.setattr(desktop, "_loginctl", fake)
    assert desktop.locked_hint() is True


def test_watcher_crash_is_logged(monkeypatch):
    sent = []
    monkeypatch.setattr(watcher, "_watch", lambda start: 1 / 0)
    monkeypatch.setattr(watcher, "notify", sent.append)
    with pytest.raises(ZeroDivisionError):
        watcher.run_watcher(1.0)
    assert sent and "ZeroDivisionError" in settings.ERROR_LOG.read_text()


def test_no_lichess_token_is_not_a_failure(monkeypatch, tmp_path):
    monkeypatch.setattr(puzzles, "token_file", lambda: tmp_path / "missing")
    assert puzzles.collect_puzzles(0, 1) == {}


def test_url_credentials_are_masked():
    assert sg.mask_url("https://user:TOK@github.com/u/r") == "https://***@github.com/u/r"
    assert sg.mask_url("git@github.com:u/r.git") == "git@github.com:u/r.git"


# built from pieces, so this file does not look like it holds real keys
@pytest.mark.parametrize("text", [
    "AIza" + "A" * 35,
    "sk_live_" + "a1" * 12,
    "aws_secret_access_key = " + "Ab1/" * 10,
    "eyJ" + "a" * 12 + ".eyJ" + "b" * 12 + "." + "c" * 12,
])
@pytest.mark.parametrize("encoding", ["utf-8", "utf-16"])
def test_more_secret_formats_are_not_committed(tmp_path, text, encoding):
    (tmp_path / "f.txt").write_text(f"x: {text}\n", encoding=encoding)
    g = sg.settings({"work_dir": str(tmp_path)})
    assert "f.txt" in sg.filter_paths(tmp_path, g, ["f.txt"])


def test_ordinary_text_is_still_committed(tmp_path):
    (tmp_path / "f.md").write_text("password = hunter2\neyJ is how a JWT starts\n",
                                   encoding="utf-16")
    g = sg.settings({"work_dir": str(tmp_path)})
    assert sg.filter_paths(tmp_path, g, ["f.md"]) == {}
