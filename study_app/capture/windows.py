"""Focused windows of a study part: KWin collector events read from the journal."""
import re
import subprocess
from datetime import datetime

from ..settings import cfg

# "<ts> host ... STUDYTRACK|class|title"
EVENT_RE = re.compile(r"^(\S+)\s.*?STUDYTRACK\|([^|]*)\|(.*)$")
OBS_VAULT = "ObsidianVault"
OBS_TITLE_RE = re.compile(r"^(?P<note>.+) - " + re.escape(OBS_VAULT) + r" - Obsidian[\d. ]*$")
DIRECTION_MARKS = ("\u200e", "\u200f")  # invisible marks Qt may add to titles
MAX_UNMATCHED = 12


def note_from_title(title):
    """The note name of an Obsidian window title, or None."""
    m = OBS_TITLE_RE.match(title)
    return m.group(1).strip() if m else None


# (tool, rule on the lower-cased class and the title); the first match wins.
# A new tool is one new line here.
TOOL_RULES = (
    ("Obsidian", lambda c, t: "obsidian" in c),
    ("Terminal", lambda c, t: "konsole" in c or "kitty" in c),
    ("Browser", lambda c, t: c.startswith("brave-browser")),
    ("Claude", lambda c, t: c.startswith("brave-") and t.strip() == "Claude"),
    ("Browser", lambda c, t: c.startswith("brave")),
)


def tool_of(cls, title):
    """Window class (and the title for the Claude PWA) -> tool bucket."""
    c = cls.lower()
    return next((tool for tool, rule in TOOL_RULES if rule(c, title)), "Other")


def _journal(start_ts, end_ts):
    fmt = "%Y-%m-%d %H:%M:%S"
    try:
        out = subprocess.run(
            ["journalctl", "--user", "--since", datetime.fromtimestamp(start_ts).strftime(fmt),
             "--until", datetime.fromtimestamp(end_ts).strftime(fmt), "--no-pager", "-o", "short-iso"],
            capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout if out.returncode == 0 else None


def _focus_events(journal_text):
    """[(timestamp, window class, title)] in journal order."""
    events = []
    for line in journal_text.splitlines():
        m = EVENT_RE.match(line)
        if not m:
            continue
        try:
            t = datetime.fromisoformat(m.group(1)).timestamp()
        except ValueError:
            continue
        cls, title = m.group(2).strip(), m.group(3)
        for mark in DIRECTION_MARKS:
            title = title.replace(mark, "")
        title = title.strip()
        if cls == "plasmashell" and not title:
            continue
        events.append((t, cls, title))
    return events


def collect_windows(start_ts, end_ts):
    """Focus usage of one interval as a dict, or None (no collector / no events)."""
    text = _journal(start_ts, end_ts)
    events = _focus_events(text) if text is not None else []
    if not events:
        return None
    totals, notes, hits, unmatched = {}, {}, {}, {}
    # Each window is "active" until the next focus event; the first one is assumed
    # active from the start of the interval.
    for i, (t, cls, title) in enumerate(events):
        begin = start_ts if i == 0 else t
        nxt = events[i + 1][0] if i + 1 < len(events) else end_ts
        secs = max(nxt - begin, 0)
        tool = tool_of(cls, title)
        totals[tool] = totals.get(tool, 0) + secs
        note = note_from_title(title) if tool == "Obsidian" else None
        if note:
            notes[note] = notes.get(note, 0) + secs
        hit = cfg().detect_title(cls, title, note=note)
        if hit:
            key = (hit["course"], hit["unit"], hit["topic"], hit["resource"])
            hits[key] = hits.get(key, 0) + secs
        elif title:
            unmatched[(tool, title)] = unmatched.get((tool, title), 0) + secs
    return _window_record(events, totals, notes, hits, unmatched)


def _window_record(events, totals, notes, hits, unmatched):
    top_unmatched = sorted(unmatched.items(), key=lambda kv: -kv[1])[:MAX_UNMATCHED]
    return {
        "minutes": {k: round(v / 60, 1) for k, v in totals.items()},
        "switches": max(len(events) - 1, 0),
        "note": max(notes, key=notes.get) if notes else None,  # the cycle's note
        "notes": {k: round(v) for k, v in notes.items()},       # seconds per note
        # course evidence (see study_courses.decide). Local only: the unmatched titles
        # stay in session.json / history for tuning and never go to Notion.
        "hits": [{"kind": "window", "course": k[0], "unit": k[1], "topic": k[2],
                  "resource": k[3], "sec": round(v)} for k, v in hits.items()],
        "unmatched": [{"tool": k[0], "title": k[1][:120], "sec": round(v)}
                      for k, v in top_unmatched],
    }
