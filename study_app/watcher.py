"""The background watcher: ONE detached process runs the whole session
(study part -> screen lock -> break -> unlock -> next study part ...).

Pause/resume: `study pause` only writes a pause record into the cycle (see cycles.py).
The watcher notices it on its next poll, stops the clock and the media polling, and
carries on when the pause is closed. Nothing else needs to know.
"""
import copy
import os
import subprocess
import sys
import time

from . import hooks, settings
from .capture import capture_cycle
from .capture.media import MediaTracker, read_saved_media
from .capture.puzzles import collect_puzzles
from .closing.session import close_session, upload_closed
from .errlog import log_exception
from .expiry import break_limit_sec, close_if_expired, expired_since
from .cycles import is_paused, new_cycle, open_pause, planned_end, remaining_sec
from .desktop import kwin_load, lock_screen, locked_hint, notify, play_sound
from .progress import ticked_now
from .state import current_cycle, load, save, session_of, state_lock


# ---------- starting ----------

def launch_session(minutes, course=None):
    """Create the session file, load the collector and spawn the single watcher.
    The caller holds the state lock."""
    now = time.time()
    s = {"v": settings.STATE_VERSION, "start": now, "cycle_min": minutes, "ideas": [],
         "cycles": [], "cycle": new_cycle(1, now, minutes)}
    if course:
        s["course"] = course
    s["progress_start"] = ticked_now()
    save(s)
    settings.AUTO_CLOSED_FILE.unlink(missing_ok=True)
    settings.MEDIA_FILE.unlink(missing_ok=True)  # never read the media state of an older session
    spawn_watcher(s)
    return s


def spawn_watcher(s):
    """Start the detached watcher of session `s` (caller holds the lock). Also used by
    `resume` when the old one died."""
    if settings.opt("kwin_managed"):
        kwin_load()
    # Detached (new session, no stdio) so it outlives the terminal.
    p = subprocess.Popen(
        [sys.executable, str(settings.ENTRY_SCRIPT), "_watch", repr(s["start"])],
        start_new_session=True,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    s["pid"] = p.pid
    save(s)


# ---------- the study part ----------

def _remind_while_paused(c, anchor):
    """Notify every PAUSE_REMIND_SEC while paused; returns the new reminder anchor."""
    now = time.time()
    anchor = anchor or open_pause(c)["from"]
    if now - anchor >= settings.opt("pause_remind_sec"):
        notify("Study is still paused. Run: study resume")
        return now
    return anchor


def wait_work_end(start, tracker):
    """Poll the clock (robust to suspend) and warn before the end of the study part.
    True when the time is up, False when the session ended meanwhile."""
    warned, reminder_anchor = False, None
    while True:
        c = current_cycle(start)
        if not c or "end" in c:
            return False  # session ended, replaced, or being closed
        if is_paused(c):
            if expired_since({"cycle": c}, time.time()) and close_if_expired():
                return False
            reminder_anchor = _remind_while_paused(c, reminder_anchor)
            tracker.skip_clock()
        else:
            reminder_anchor = None
            left = remaining_sec(c)
            if left <= 0:
                return True
            if left > settings.opt("warn_before_sec"):
                warned = False  # a resume after the warning re-arms it
            elif not warned:
                notify(f"About {max(left, 1)} sec left in this cycle.")
                warned = True
            tracker.tick(start, c["start"])  # what is playing right now
        time.sleep(settings.opt("work_poll_sec"))


def end_work(start, tracker):
    """The study part is over: store its commands and windows, then lock the screen.
    The slow captures run outside the lock; only the result is saved under it.
    Returns "done", "retry" (the cycle was paused meanwhile) or "gone"."""
    c = current_cycle(start)
    if not c or "end" in c:
        return "gone"
    if is_paused(c):
        return "retry"
    end = planned_end(c)  # planned end, even after a suspend
    pauses_seen = copy.deepcopy(c.get("pauses"))
    cmds, wins = capture_cycle(c, end, cap_sec=c["duration_min"] * 60)
    media_hits, media_unmatched = tracker.collect()
    with state_lock():
        s = session_of(start)
        c = s.get("cycle") if s else None
        if not c or "end" in c:
            return "gone"  # stopped while we were collecting
        if c.get("pauses") != pauses_seen:
            return "retry"  # paused while we were collecting: the end moved
        c.update(end=end, cmds=cmds or {}, wins=wins or {}, media_hits=media_hits,
                 media_unmatched=media_unmatched, break_start=time.time())
        save(s)
    lock_screen()
    hooks.emit(hooks.STUDY_PART_ENDED, start=start)
    return "done"


# ---------- the break ----------

def complete_cycle(start, break_end, keep_going):
    """The break is over: attach the break puzzles and move the cycle to the finished
    list. keep_going=True starts the next cycle at once; False ends the whole session
    and sends it to Notion. Returns "next", "closed" or "gone"."""
    c = current_cycle(start)
    if not c or "end" not in c:
        return "gone"
    # No break measured (lock not confirmed) -> nothing to look up
    puzzles = collect_puzzles(c["break_start"], break_end) if break_end > c["break_start"] else {}
    with state_lock():
        s = session_of(start)
        c = s.get("cycle") if s else None
        if not c or "end" not in c or "break_end" in c:
            return "gone"
        c["break_end"] = break_end
        if puzzles is not None:  # a failed lookup is retried when the session is saved
            c["puzzles"] = puzzles
        s["cycles"].append(c)
        if keep_going:
            s["cycle"] = new_cycle(len(s["cycles"]) + 1, break_end, s["cycle_min"])
            save(s)
            return "next"
        s["cycle"] = None
        save(s)
        queued = close_session(s)
    upload_closed(queued, auto=True)
    return "closed"


def run_break(start, restarted=False):
    """Break flow, right after the lock. A restarted watcher does not wait for a lock:
    an unlocked screen simply means the break is over. Env overrides exist for testing short breaks."""
    beep_every = float(os.environ.get("STUDY_BREAK_BEEP_SEC", settings.opt("break_beep_sec")))
    max_break = break_limit_sec()
    c = current_cycle(start)
    if not c or "break_start" not in c:
        return "gone"
    break_start = c["break_start"]
    while not restarted and locked_hint() is not True:  # the hint can take a moment to flip to "locked"
        if time.time() - break_start > 15:
            notify("Could not confirm the screen lock. This cycle is saved without a break.")
            return complete_cycle(start, break_start, keep_going=False)
        time.sleep(1)
    next_beep = beep_every
    while True:
        if not current_cycle(start):
            return "gone"
        now = time.time()
        elapsed = now - break_start
        if elapsed < max_break and locked_hint() is False:
            return complete_cycle(start, now, keep_going=True)  # unlocked: next cycle
        if elapsed >= next_beep:
            if next_beep <= settings.opt("beep_until_sec") and elapsed - next_beep < 10:  # skip stale beeps (e.g. after suspend)
                play_sound()
            next_beep += beep_every
        if elapsed >= max_break:
            close_if_expired()   # ends the session at the start of the break
            return "closed"
        time.sleep(settings.opt("break_poll_sec"))


# ---------- the whole session ----------

def run_watcher(start):
    """The watcher has no terminal, so a crash is logged and announced."""
    try:
        _watch(start)
    except Exception as e:
        log_exception("watcher")
        notify(f"The study timer stopped on an error: {str(e)[:100]}. "
               "See errors.log, then run: study stop")
        raise


def _watch(start):
    tracker = MediaTracker()
    s, c = load(), current_cycle(start)
    if s and c:
        tracker.items = read_saved_media(s, c)   # a restarted watcher keeps what it had
    restarted_in_break = bool(c and "end" in c)
    while True:
        c = current_cycle(start)
        if not (c and "end" in c):   # a restarted watcher may find a break in progress
            if not wait_work_end(start, tracker):
                return  # session ended, replaced, or being closed
            outcome = end_work(start, tracker)
            if outcome == "retry":
                continue
            if outcome == "gone":
                return
        outcome = run_break(start, restarted_in_break)
        restarted_in_break = False
        if outcome != "next":
            return  # session closed (break too long) or stopped meanwhile
        tracker.reset()
