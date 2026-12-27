"""Pure cycle arithmetic: pauses, study seconds, totals. No I/O.

A cycle is a dict: {n, start, duration_min, [pauses], [end, break_start, break_end, ...]}.
A pause is {"from": ts, "to": ts | None, "reason": str}; `to` is None while it is open.
Study time never includes a pause. Wall-clock times (start, end, break_*) stay real.
"""
import time
from datetime import datetime

from .models import Cycle, Pause


class PauseError(Exception):
    """A pause/resume request that does not make sense right now."""


def new_cycle(n: int, start: float, minutes: float) -> Cycle:
    return {"n": n, "start": start, "duration_min": minutes}


# ---------- pauses ----------

def paused_within(c, upto):
    """Seconds paused before `upto` (an open pause counts up to `upto`)."""
    total = 0.0
    for p in c.get("pauses") or []:
        finish = p["to"] if p.get("to") is not None else upto
        total += max(min(finish, upto) - p["from"], 0.0)
    return total


def open_pause(c: Cycle) -> Pause | None:
    return next((p for p in c.get("pauses") or [] if p.get("to") is None), None)


def is_paused(c):
    return open_pause(c) is not None


def pause(c: Cycle, now: float, reason: str = "") -> None:
    if "end" in c:
        raise PauseError("the study part is over (break in progress): "
                         "unlock the screen to start the next cycle, then pause it")
    if is_paused(c):
        raise PauseError("already paused (run: study resume)")
    if remaining_sec(c, now) <= 0:
        raise PauseError("the time of this study part is up, the break starts in seconds")
    c.setdefault("pauses", []).append({"from": now, "to": None, "reason": reason})


def resume(c, now):
    p = open_pause(c)
    if p is None:
        raise PauseError("not paused")
    p["to"] = now
    return p


def close_open_pause(c, now):
    """Used when a session is closed while paused."""
    p = open_pause(c)
    if p:
        p["to"] = now


# ---------- the study part in progress ----------

def study_elapsed(c, now):
    return max(now - c["start"] - paused_within(c, now), 0.0)


def remaining_sec(c, now=None):
    """Study seconds left (negative once over). Frozen while paused."""
    now = time.time() if now is None else now
    return int(c["duration_min"] * 60 - study_elapsed(c, now))


def planned_end(c):
    """Wall-clock end of the study part. Only meaningful while not paused."""
    closed = sum(p["to"] - p["from"] for p in c.get("pauses") or [] if p.get("to") is not None)
    return c["start"] + c["duration_min"] * 60 + closed


def active_segments(c, upto, cap_sec=None):
    """Wall-clock intervals of the study part (start .. upto) outside the pauses,
    optionally cut so their total is at most `cap_sec`."""
    segments, cursor = [], c["start"]
    for p in sorted(c.get("pauses") or [], key=lambda p: p["from"]):
        if p["from"] >= upto:
            break
        if p["from"] > cursor:
            segments.append((cursor, p["from"]))
        if p.get("to") is None or p["to"] >= upto:
            cursor = upto  # the rest is paused
            break
        cursor = max(cursor, p["to"])
    if cursor < upto:
        segments.append((cursor, upto))
    return _clip(segments, cap_sec)


def _clip(segments, cap_sec):
    if cap_sec is None:
        return segments
    clipped, left = [], cap_sec
    for begin, finish in segments:
        if left <= 0:
            break
        length = min(finish - begin, left)
        clipped.append((begin, begin + length))
        left -= length
    return clipped


# ---------- finished cycles ----------

def extra_sec(c):
    return c.get("extra_study_sec", 0)


def study_seconds(c: Cycle) -> float:
    return c["end"] - c["start"] - paused_within(c, c["end"]) + extra_sec(c)


def break_seconds(c):
    return c["break_end"] - c["break_start"]


def paused_seconds(c):
    return paused_within(c, c["end"])


def cycle_span(c):
    """(start, end) datetimes of a finished cycle; a merged part ends it later."""
    return (datetime.fromtimestamp(c["start"]),
            datetime.fromtimestamp(c["break_end"] + extra_sec(c)))


def minutes(seconds, digits=1):
    return round(seconds / 60, digits)


# ---------- session totals ----------

def session_totals(cycles: list[Cycle]) -> dict:
    """Totals over the finished cycles. Commands, windows and puzzles are summed only
    over the cycles where they were captured; {} means "not captured"."""
    study = brk = paused = 0.0
    cmds, pz, ratings = {}, {}, []
    last_item, tool_min, switches = None, {}, 0
    for c in cycles:
        study += study_seconds(c)
        brk += break_seconds(c)
        paused += paused_seconds(c)
        last_item = _add_commands(cmds, c.get("cmds") or {}) or last_item
        switches += _add_windows(tool_min, c.get("wins") or {})
        ratings += _add_puzzles(pz, c.get("puzzles") or {})
    if pz:
        pz["avg_rating"] = round(sum(ratings) / len(ratings)) if ratings else None
    wins = {}
    if tool_min:
        wins = {"minutes": {k: round(v, 1) for k, v in tool_min.items()}, "switches": switches}
    return {"study_min": minutes(study), "break_min": minutes(brk), "paused_min": minutes(paused),
            "cmds": cmds, "last_item": last_item, "wins": wins, "pz": pz}


def _add_commands(total, cm):
    if cm.get("count") is not None:
        total["count"] = total.get("count", 0) + cm["count"]
        total["failed"] = total.get("failed", 0) + cm["failed"]
    items = cm.get("items")
    return items[-1] if items else None


def _add_windows(tool_min, w):
    if not w.get("minutes"):
        return 0
    for tool, v in w["minutes"].items():
        tool_min[tool] = tool_min.get(tool, 0) + v
    return w.get("switches", 0)


def _add_puzzles(total, p):
    if not p:
        return []
    total["count"] = total.get("count", 0) + p["count"]
    total["solved"] = total.get("solved", 0) + p["solved"]
    return [i["rating"] for i in p["items"] if i["rating"]]
