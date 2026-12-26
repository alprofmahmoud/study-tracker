"""pause / resume: stop and restart the study clock without ending the session."""
import time

from .. import cycles
from ..expiry import auto_closed
from ..registry import command
from ..settings import POMODORO_MIN, RESUME_WINDOW_SEC
from ..state import load, save, state_lock, watcher_alive
from ..watcher import launch_session, spawn_watcher


def _configure_pause(p):
    p.add_argument("reason", nargs="*", help="optional reason (kept locally, never sent to Notion)")


def _running_cycle(s):
    """The cycle that can be paused/resumed, or None (with the reason printed)."""
    if not s:
        print("No active session.")
        return None
    c = s.get("cycle")
    if not c:
        print("The session is waiting to be saved to Notion. Run: study stop")
    return c


def _left_text(c):
    left = cycles.remaining_sec(c)
    return f"{left // 60}m {left % 60}s"


@command("pause", help="pause the study timer (paused time is not study time)",
         configure=_configure_pause)
def cmd_pause(args):
    reason = " ".join(args.reason).strip()
    with state_lock():
        s = load()
        c = _running_cycle(s)
        if not c:
            return
        try:
            cycles.pause(c, time.time(), reason)
        except cycles.PauseError as e:
            print(f"Cannot pause: {e}.")
            return
        save(s)
        left = _left_text(c)
        watcher_ok = watcher_alive(s)
    print(f"Paused. The clock is stopped with {left} of study time left. Run: study resume")
    if not watcher_ok:
        print("Warning: the watcher is not running; 'study resume' starts a new one.")


@command("resume", help="resume a paused study timer")
def cmd_resume(_args):
    with state_lock():
        s = load()
        closed = None if s else auto_closed()
        if closed and time.time() - closed["at"] > RESUME_WINDOW_SEC:
            print("The auto-closed session is too old to resume. Run: study start")
            return
        if closed:
            launch_session(POMODORO_MIN, closed.get("course"))
            print("The paused session was auto-closed. Started a new one"
                  + (f" for {closed['course']}." if closed.get("course") else "."))
            return
        c = _running_cycle(s)
        if not c:
            return
        if "end" in c and not watcher_alive(s):
            spawn_watcher(s)
            print("The watcher was not running during the break: started a new one.")
            return
        pause = None
        try:
            pause = cycles.resume(c, time.time())
            save(s)
        except cycles.PauseError as e:
            print(f"Cannot resume: {e}.")
        if not watcher_alive(s):
            spawn_watcher(s)
            print("The watcher was not running: started a new one.")
        if not pause:
            return
        left = _left_text(c)
    paused_h = round((pause["to"] - pause["from"]) / 3600, 2)
    print(f"Resumed after {paused_h} h. {left} of study time left.")
