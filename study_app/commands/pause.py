"""pause / resume: stop and restart the study clock without ending the session."""
import time

from .. import cycles
from ..registry import command
from ..state import load, save, state_lock, watcher_alive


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
        print("Warning: the watcher is not running; 'study stop' will close this session.")


@command("resume", help="resume a paused study timer")
def cmd_resume(_args):
    with state_lock():
        s = load()
        c = _running_cycle(s)
        if not c:
            return
        try:
            pause = cycles.resume(c, time.time())
        except cycles.PauseError as e:
            print(f"Cannot resume: {e}.")
            return
        save(s)
        left = _left_text(c)
    paused_min = round((pause["to"] - pause["from"]) / 60, 1)
    print(f"Resumed after {paused_min} min. {left} of study time left.")
