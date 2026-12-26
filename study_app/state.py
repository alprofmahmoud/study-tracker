"""session.json: atomic read/write, the lock, and watcher liveness.

session.json layout:
  v, start, cycle_min, ideas, note (manual, optional), course (pinned, optional),
  pid (watcher)
  cycles : finished cycles (study part + break, all data captured)
  cycle  : the cycle in progress, or None while the session waits to be saved
  page_id, body_sent : progress of the Notion write (makes a retry safe)
A cycle that was paused carries `pauses`: [{"from", "to", "reason"}] (see cycles.py).
"""
import json
import os
import sys
import time
from contextlib import contextmanager
from pathlib import Path

try:
    import fcntl
except ImportError:  # pragma: no cover - Linux only tool
    fcntl = None

from . import settings
from .desktop import notify


def load():
    """The active session dict, or None. A corrupt or old-layout file is moved aside
    (never deleted) so its content can still be inspected by hand."""
    path = settings.STATE_FILE
    if not path.exists():
        return None
    try:
        s = json.loads(path.read_text())
        if not isinstance(s, dict) or s.get("v") != settings.STATE_VERSION:
            raise ValueError("unsupported session layout")
        return s
    except FileNotFoundError:
        return None  # removed by a stop between the check and the read
    except ValueError:
        return _move_aside(path)


def _move_aside(path):
    bad = path.with_name(f"session.json.corrupt-{int(time.time())}")
    try:
        path.rename(bad)
    except OSError:
        pass
    msg = f"Session file was unreadable and moved to {bad}"
    print(msg, file=sys.stderr)
    notify(msg)
    return None


def write_json_atomic(path, data):
    """Temp file + fsync + rename: a crash leaves the old or the new file, never half."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    with open(tmp, "w") as f:
        json.dump(data, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def queue_path(s):
    return settings.QUEUE_DIR / f"{int(s['start'])}.json"


def save(s):
    """A queued session (closed, not uploaded yet) is saved to its own file."""
    write_json_atomic(queue_path(s) if s.get("queued") else settings.STATE_FILE, s)


@contextmanager
def state_lock():
    """Exclusive lock: the watcher and the CLI never change the session together.
    Hold it for the whole load -> change -> save. Never nest it (it would wait forever)."""
    settings.STATE_DIR.mkdir(parents=True, exist_ok=True)
    with open(settings.LOCK_FILE, "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


@contextmanager
def upload_lock(wait=False):
    """Lock of the upload queue, so slow network calls never hold the state lock.
    wait=False yields False when another process is uploading; wait=True waits for it.
    Never take it while holding state_lock."""
    settings.STATE_DIR.mkdir(parents=True, exist_ok=True)
    with open(settings.STATE_DIR / "upload.lock", "w") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            if not wait:
                yield False
                return
            print("Waiting for another upload to finish...")
            fcntl.flock(f, fcntl.LOCK_EX)
        yield True


def session_of(start):
    """The active session if it is the one started at `start` (caller holds the lock)."""
    s = load()
    return s if s and s["start"] == start else None


def current_cycle(start):
    """The cycle in progress of the session a watcher belongs to, or None."""
    s = load()
    return s.get("cycle") if s and s["start"] == start else None


def watcher_alive(s):
    pid = s.get("pid")
    if not pid:
        return False
    try:
        cmdline = Path(f"/proc/{pid}/cmdline").read_bytes()
    except OSError:
        return False
    return b"_watch" in cmdline
