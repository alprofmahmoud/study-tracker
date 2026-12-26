"""start, stop, status and the internal watcher entry."""
import argparse
import difflib
from datetime import datetime

from ..closing.session import finish_session, stop_without_session
from ..cycles import is_paused, open_pause, remaining_sec
from ..notion.logbook import print_recap
from ..progress import print_where
from ..registry import CliError, command
from .. import settings
from ..settings import POMODORO_MIN, cfg
from ..state import load, state_lock, watcher_alive
from ..watcher import launch_session, run_watcher


# ---------- start ----------

def _positive_minutes(text):
    value = float(text)
    if not 0 < value < float("inf"):
        raise argparse.ArgumentTypeError("must be a positive number")
    return value


def _configure_start(p):
    p.add_argument("course", nargs="?",
                   help="course id from courses.toml to track (default: detect it)"
                   ).completer = "courses"
    p.add_argument("--minutes", type=_positive_minutes, help="override cycle length (for testing)")


def _check_course(course):
    """The course id, validated against courses.toml. CliError when unknown."""
    if not course:
        return None
    if course in cfg().courses:
        return course
    close = difflib.get_close_matches(course, list(cfg().courses), n=3)
    hint = f" Did you mean: {', '.join(close)}?" if close else ""
    raise CliError(f"unknown course '{course}' (it is not in courses.toml).{hint} "
                   "Add it with: study add-course <id>")


def _stale_session_closed(s, args):
    """Handle an existing session. True when `start` may go on."""
    if watcher_alive(s):
        print("A session is already active.")
        cmd_status(args)
        return False
    # The watcher is gone (reboot, crash): close the old session first. Its unfinished
    # cycle is merged or saved, the finished ones are sent.
    print("The previous session has no running watcher. Closing it first.")
    if not finish_session(s, auto=False) and settings.STATE_FILE.exists():
        print("Fix the error above and run 'study stop' to retry before starting.")
        return False
    return True


def _print_start_info(course, minutes):
    print(f"Session started: cycles of {minutes:g} min.")
    if course:
        print(f"Tracking course: {course}")
    if cfg().errors:
        print("courses.toml problems (detection may be partial, run 'study doctor'):")
        for e in cfg().errors:
            print(f"  - {e}")
    print_recap(course)
    try:  # where each course stands; must never stop 'start'
        print_where(only=course, heading="Progress:")
    except Exception as e:
        print(f"Progress summary unavailable: {e}")


@command("start", help="start a study session (give a course id to track that course)",
         configure=_configure_start)
def cmd_start(args):
    course = _check_course(args.course)
    with state_lock():
        s = load()
        if s and not _stale_session_closed(s, args):
            return
        minutes = args.minutes if args.minutes else POMODORO_MIN
        launch_session(minutes, course)
    _print_start_info(course, minutes)


# ---------- status ----------

def _cycle_line(c):
    if "end" in c:
        return f"Cycle {c['n']}: break in progress."
    left = remaining_sec(c)
    if is_paused(c):
        since = datetime.fromtimestamp(open_pause(c)["from"])
        return (f"Cycle {c['n']} - PAUSED since {since:%H:%M} "
                f"(time left frozen at {left // 60}m {left % 60}s). Run: study resume")
    if left > 0:
        return f"Cycle {c['n']} - time left: {left // 60}m {left % 60}s"
    return f"Cycle {c['n']} - time is up (over by {-left // 60}m {-left % 60}s)."


@command("status", help="show the running session and the time left")
def cmd_status(_args):
    s = load()
    if not s:
        print("No active session.")
        return
    c = s.get("cycle")
    if s.get("course"):
        print(f"Course: {s['course']}")
    print(_cycle_line(c) if c else "The session is waiting to be saved to Notion. Run: study stop")
    print(f"Finished cycles: {len(s['cycles'])}")
    print(f"Parked ideas: {len(s.get('ideas', []))}")
    if c and not watcher_alive(s):
        print("Warning: the watcher is not running. 'study start' or 'study stop' "
              "will close this session.")


# ---------- stop ----------

@command("stop", help="end the session: commit, push and log it to Notion")
def cmd_stop(_args):
    """The unfinished cycle is merged or saved, the finished cycles go to Notion.
    The push check also runs when there is no session."""
    with state_lock():
        s = load()
        if not s:
            print("No active session.")
            stop_without_session()
            return
        finish_session(s, auto=False)


# ---------- internal ----------

def _configure_watch(p):
    p.add_argument("start")


@command("_watch", help="internal: the background watcher", configure=_configure_watch,
         group="internal", hidden=True)
def cmd_watch(args):
    run_watcher(float(args.start))
