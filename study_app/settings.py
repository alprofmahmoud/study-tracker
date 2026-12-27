"""Paths, timings and the cached courses.toml configuration.

Everything a user or a test may want to change lives here, in one place.
"""
import os
from functools import lru_cache
from pathlib import Path

import study_courses as sc

HOME = Path.home()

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
QUEUE_DIR = STATE_DIR / "queue"            # closed sessions waiting for the Notion upload
AUTO_CLOSED_FILE = STATE_DIR / "auto_closed.json"   # lets `resume` restart the course
MAX_HISTORY = 100
STATE_VERSION = 2                          # layout of session.json

# ---- user files ----
CONFIG_DIR = HOME / ".config/study-tracker"
TOKEN_FILE = CONFIG_DIR / "notion_token"
LICHESS_TOKEN_FILE = CONFIG_DIR / "lichess_token"
SOUND_FILE = HOME / ".local/share/study-tracker/sounds/alarm_digital_fast.mp3"

# ---- timings (seconds unless the name says otherwise) ----
POMODORO_MIN = 25          # study part of one cycle
WARN_BEFORE_SEC = 30       # desktop warning before the study part ends
BREAK_BEEP_SEC = 300       # beep every 5 minutes during the break
BEEP_UNTIL_SEC = 1800      # no more break beeps after this
PARTIAL_CAP_SEC = 3000     # an unfinished study part never counts for more than 50 min
PAUSE_REMIND_SEC = 1800    # reminder while a session stays paused
RESUME_WINDOW_SEC = 86400  # `resume` restarts an auto-closed course only this long
WORK_POLL_SEC = 5          # watcher poll interval during the study part
BREAK_POLL_SEC = 2         # watcher poll interval during the break

# ---- KWin collector ----
# True: `start` loads the collector and a successful close unloads it. Set to False
# when something else (autostart, systemd) keeps it loaded all the time.
KWIN_MANAGED = True
KWIN_SCRIPT = Path(__file__).resolve().parent.parent / "kwin/study-collector.js"
KWIN_PLUGIN = "studycollector"

# The executable the detached watcher is started from (set by the `study` script).
ENTRY_SCRIPT = Path(os.environ.get("STUDY_ENTRY") or Path(__file__).resolve().parent.parent / "study")


@lru_cache(maxsize=None)
def cfg():
    """courses.toml, loaded once per process. Never raises: a broken file gives an
    empty config (no detection) and the problems are listed in cfg().errors."""
    return sc.load_config()


def git_settings():
    """The [git] table with defaults applied (see study_git.settings)."""
    import study_git as sg
    return sg.settings(cfg().git)
