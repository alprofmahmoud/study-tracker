"""Auto-close and upload retry: the one shared check. Auto-close runs in the watcher,
the login service and at the start of every `study` command; uploads are retried
only by `study check` (the login service) and `study stop`."""
import json
import os
import time

from . import settings, state
from .closing.session import close_session, retry_queued, upload_closed
from .cycles import open_pause
from .desktop import notify
from .errlog import log_exception
from .settings import cfg


def pause_limit_sec():
    return float(cfg().settings.get("auto_close_hours", 4)) * 3600


def break_limit_sec():
    return float(os.environ.get("STUDY_BREAK_MAX_SEC") or pause_limit_sec())


def expired_since(s, now):
    """When the too long pause / break began, or None."""
    c = (s or {}).get("cycle")
    if not c:
        return None
    if "end" in c:
        began, limit = c.get("break_start", c["end"]), break_limit_sec()
    else:
        p = open_pause(c)
        if not p:
            return None
        began, limit = p["from"], pause_limit_sec()
    return began if now - began >= limit else None


def close_if_expired(now=None):
    """Closes under the state lock, uploads after it. True when the session was closed."""
    now = time.time() if now is None else now
    with state.state_lock():
        s = state.load()
        since = expired_since(s, now)
        if since is None:
            return False
        s["ended_at"] = since
        state.save(s)
        queued = close_session(s)
        course = s.get("course") or (s.get("detect") or {}).get("course")
        state.write_json_atomic(settings.AUTO_CLOSED_FILE, {"course": course, "at": since})
    uploaded = upload_closed(queued, auto=True)
    notify("Session auto-closed" + ("." if uploaded else " (upload will be retried)."))
    return True


def auto_closed():
    """{"course", "at"} of the last auto-closed session, or None."""
    try:
        return json.loads(settings.AUTO_CLOSED_FILE.read_text())
    except (OSError, ValueError):
        return None


def maintenance(retry=False):
    """Close an expired session; with retry=True also upload the queue (only `check`
    and `stop` do that, so other commands stay offline and quiet). Never raises:
    a failure here must not block the command the user typed."""
    try:
        if settings.STATE_FILE.exists():
            close_if_expired()
        if retry and any(settings.QUEUE_DIR.glob("*.json")):
            with state.upload_lock() as free:
                if free:
                    retry_queued()
    except Exception as e:
        log_exception("maintenance")
        print(f"Session check failed: {e}")
