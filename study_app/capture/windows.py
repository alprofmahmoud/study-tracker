"""Focused windows of a study part: KWin collector events read from the journal."""
import re
import subprocess
from datetime import datetime

from ..settings import cfg, opt

# "<ts> host ... STUDYTRACK|class|title"
EVENT_RE = re.compile(r"^(\S+)\s.*?STUDYTRACK\|([^|]*)\|(.*)$")
DIRECTION_MARKS = ("\u200e", "\u200f")  # invisible marks Qt may add to titles
MAX_UNMATCHED = 12


def note_from_title(title):
    """The note name of an Obsidian window title, or None."""
    vault = re.escape(opt("obsidian_vault"))
    m = re.match(rf"^(?P<note>.+) - {vault} - Obsidian[\d. ]*$", title)
    return m.group("note").strip() if m else None


def tool_of(cls, title):
    """Window class (and the title for web apps) -> tool bucket. The classes come
    from courses.toml; the first match wins."""
    c, name = cls.lower(), title.strip()
    if "obsidian" in c:
        return "Obsidian"
    if any(x.lower() in c for x in opt("terminal_classes")):
        return "Terminal"
    for browser in (x.lower() for x in opt("browser_classes")):
        if not c.startswith(browser):
            continue
        web_app = c.startswith(browser + "-") and not c.startswith(browser + "-browser")
        return name if web_app and name in opt("browser_apps") else "Browser"
    return "Other"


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
