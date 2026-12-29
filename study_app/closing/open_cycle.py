"""`study stop` (or a dead watcher found by `start`) with a cycle in progress.

The unfinished cycle is never thrown away:
  - stopped during the break      -> saved as a finished cycle (break capped)
  - stopped in a study part, with a finished cycle  -> its time is merged into the last one
  - stopped in a study part, no finished cycle      -> a cycle if it lasted > min_partial_seconds,
                                                       otherwise kept in discarded/
The caller holds the state lock. Every branch ends with ONE save().
"""
import json
import time
from datetime import datetime

from .. import hooks, settings, state
from ..capture import capture_cycle, capture_segments
from ..capture.media import last_media, media_hits, read_saved_media
from ..cycles import active_segments, close_open_pause, minutes, study_elapsed
from ..merge import merge_cmds, merge_media_hits, merge_media_unmatched, merge_wins
from ..settings import cfg, opt


def archive_cycle(s, c, reason):
    """Keep a local copy of a cycle that is NOT sent to Notion (never deleted)."""
    end = c.get("end") or time.time()
    if "cmds" not in c or "wins" not in c:
        cmds, wins = capture_cycle(c, end)
        c.setdefault("cmds", cmds or {})
        c.setdefault("wins", wins or {})
    try:
        settings.DISCARD_DIR.mkdir(parents=True, exist_ok=True)
        name = f"{datetime.fromtimestamp(c['start']):%Y%m%d-%H%M%S}.json"
        (settings.DISCARD_DIR / name).write_text(json.dumps(
            {"reason": reason, "session_start": s["start"], "cycle": c}, indent=2))
    except OSError as e:
        print(f"Could not keep a local copy of the unfinished cycle: {e}")


def close_open_cycle(s):
    c = s.get("cycle")
    if not c:
        return
    now = s.get("ended_at") or time.time()   # auto-close: when the pause / break began
    if "end" in c:
        return _save_interrupted_break(s, c, now)
    close_open_pause(c, now)
    # Capped at the planned length (and 50 min), so a watcher that died hours ago
    # does not inflate the time.
    elapsed = min(study_elapsed(c, now), c["duration_min"] * 60, opt("partial_cap_sec"))
    min_part = float(cfg().settings["min_partial_seconds"])
    if not s["cycles"] and elapsed <= min_part:
        return _discard_short_part(s, c, elapsed, min_part)
    segments = active_segments(c, now, cap_sec=elapsed)
    part = _capture_part(s, c, segments, elapsed)
    if s["cycles"]:
        into_n = _merge_into_last(s, c, part, elapsed)
    else:
        into_n = _convert_to_cycle(s, c, part, segments, elapsed)
    s["cycle"] = None
    hooks.emit(hooks.OPEN_CYCLE_MERGED, s=s, from_n=c["n"], into_n=into_n)
    state.save(s)


def _save_interrupted_break(s, c, now):
    """The study part is finished and captured, so this is a finished cycle. The break
    is capped like the watcher caps it."""
    c["break_end"] = max(min(now, time.time()), c.get("break_start", c["end"]))
    s["cycles"].append(c)
    s["cycle"] = None
    state.save(s)
    print(f"Cycle {c['n']} was stopped during its break: saved as a finished cycle.")


def _discard_short_part(s, c, elapsed, min_part):
    archive_cycle(s, c, f"unfinished study part of {minutes(elapsed)} min, too short")
    s["cycle"] = None
    state.save(s)
    print(f"Cycle {c['n']} lasted {minutes(elapsed)} min, which is not more than "
          f"{min_part / 60:g} min, so it is not counted "
          f"(local copy kept in {settings.DISCARD_DIR}).")


def _capture_part(s, c, segments, elapsed):
    cmds, wins = capture_segments(segments)
    if segments and cmds is None:
        print("Command capture failed (atuin) for the unfinished part.")
    items = read_saved_media(s, c)
    hits, unmatched = media_hits(items, cap=elapsed)
    return {"cmds": cmds, "wins": wins, "media_hits": hits, "media_unmatched": unmatched,
            "media_last": last_media(items)}


def _merge_into_last(s, c, part, elapsed):
    last = s["cycles"][-1]
    last["extra_study_sec"] = round(last.get("extra_study_sec", 0) + elapsed, 1)
    last["cmds"] = merge_cmds(last.get("cmds"), part["cmds"])
    last["wins"] = merge_wins(last.get("wins"), part["wins"])
    last["media_hits"] = merge_media_hits(last.get("media_hits"), part["media_hits"])
    last["media_unmatched"] = merge_media_unmatched(last.get("media_unmatched"),
                                                    part["media_unmatched"])
    last["media_last"] = part["media_last"]
    print(f"The unfinished part of cycle {c['n']} ({minutes(elapsed)} min) was added to "
          f"cycle {last['n']}.")
    return last["n"]


def _convert_to_cycle(s, c, part, segments, elapsed):
    end = segments[-1][1] if segments else c["start"]
    c.update({"end": end, "break_start": end, "break_end": end,
              "cmds": part["cmds"] or {}, "wins": part["wins"] or {},
              "media_hits": part["media_hits"], "media_unmatched": part["media_unmatched"],
              "media_last": part["media_last"], "puzzles": {}})  # no break, nothing to look up
    s["cycles"].append(c)
    print(f"Cycle {c['n']} was unfinished but lasted {minutes(elapsed)} min: saved as a "
          "finished cycle.")
    return c["n"]
