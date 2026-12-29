"""Paths, timings and the cached courses.toml configuration.

User settings come from courses.toml (their defaults are in study_config.py):
read them with opt() / notion_opt(). What stays here is internal.
"""
import os
from functools import lru_cache
from pathlib import Path

import study_courses as sc
from study_config import DEFAULTS, NOTION_COLUMNS, NOTION_DEFAULTS

HOME = Path.home()
PROJECT_DIR = Path(__file__).resolve().parent.parent

# ---- local state (STUDY_STATE_DIR lets tests use a temporary folder) ----
STATE_DIR = Path(os.environ.get("STUDY_STATE_DIR") or HOME / ".local/state/study-tracker")
STATE_FILE = STATE_DIR / "session.json"
LOCK_FILE = STATE_DIR / "session.lock"
MEDIA_FILE = STATE_DIR / "media.json"      # last polled media (watcher writes, stop reads)
DISCARD_DIR = STATE_DIR / "discarded"
HISTORY_DIR = STATE_DIR / "history"        # one small json per closed session
BACKUP_DIR = STATE_DIR / "backups"         # copies of courses.toml before each edit
FAILED_DIR = STATE_DIR / "failed"          # sessions Notion rejected
ERROR_LOG = STATE_DIR / "errors.log"       # tracebacks of swallowed errors
SESSIONS_DIR = STATE_DIR / "sessions"      # closed sessions when Notion is off
IDEAS_FILE = STATE_DIR / "ideas.md"        # parked ideas when Notion is off
QUEUE_DIR = STATE_DIR / "queue"            # closed sessions waiting for the Notion upload
AUTO_CLOSED_FILE = STATE_DIR / "auto_closed.json"   # lets `resume` restart the course
STATE_VERSION = 2                          # layout of session.json

# ---- KWin collector ----
KWIN_SCRIPT = Path(__file__).resolve().parent.parent / "kwin/study-collector.js"
KWIN_PLUGIN = "studycollector"

# The executable the detached watcher is started from (set by the `study` script).
ENTRY_SCRIPT = Path(os.environ.get("STUDY_ENTRY") or Path(__file__).resolve().parent.parent / "study")


@lru_cache(maxsize=None)
def cfg():
    """courses.toml, loaded once per process. Never raises: a broken file gives an
    empty config (no detection) and the problems are listed in cfg().errors."""
    return sc.load_config()


def opt(key):
    """A [settings] value of courses.toml, or its default."""
    return cfg().settings.get(key, DEFAULTS[key])


def notion_opt(key):
    """A [notion] value of courses.toml, or its default."""
    return getattr(cfg(), "notion", {}).get(key, NOTION_DEFAULTS[key])


def column(key):
    """The name of a Notion column ([notion.columns] can rename it)."""
    return notion_opt("columns").get(key) or NOTION_COLUMNS[key]


def user_path(value):
    """A path from courses.toml: ~ is expanded, relative = inside the project."""
    path = Path(value).expanduser()
    return path if path.is_absolute() else PROJECT_DIR / path


def git_settings():
    """The [git] table with defaults applied (see study_git.settings)."""
    import study_git as sg
    return sg.settings(cfg().git)
