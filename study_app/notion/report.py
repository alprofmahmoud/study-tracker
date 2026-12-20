"""The Notion page body of a session: summary tables, then one section per cycle.

Headings, paragraphs, code and TABLE blocks only, never bullets in the summary
(the recap reads bullets as commands). The tables stay in the first 100 blocks,
which create the page.
"""
from datetime import datetime

import study_courses as sc

from .. import hooks
from ..capture.puzzles import puzzle_summary
from ..cycles import (break_seconds, cycle_span, extra_sec, minutes, paused_seconds,
                      session_totals, study_seconds)
from ..privacy import is_sensitive, safe_text
from .blocks import bullet, code_blocks, heading, paragraph, table

MAX_CYCLE_CMDS = 200   # command bullets kept per cycle in the page body
MAX_CYCLE_ROWS = 30    # rows of the cycles table


# ---------- small formatters ----------

def _by_minutes(minutes_by_tool):
    return sorted(minutes_by_tool.items(), key=lambda kv: -kv[1])


def window_summary(wins):
    """One-line window usage, or None when there is no data."""
    mins = (wins or {}).get("minutes") or {}
    if not mins:
        return None
    parts = [f"{k} {v} min" for k, v in _by_minutes(mins)]
    parts.append(f"Switches: {wins.get('switches', 0)}")
    return " · ".join(parts)


def media_line(m):
    """'title @ 22:05 (player)'."""
    line = m["title"]
    if m.get("pos") is not None:
        line += f" @ {sc.fmt_pos(m['pos'])}"
    if m.get("player"):
        line += f" ({m['player']})"
    return line


def stopped_at(s, totals):
    """Where the session stopped: the last command, or the video and its position,
    or the last edited file."""
    d, g = s.get("detect") or {}, s.get("git") or {}
    stopped = totals["last_item"]
    lm = d.get("last_media")
    won = (d.get("evidence") or {}).get(d.get("course")) or {}
    if lm and lm.get("course") == d.get("course") and (not stopped or not won.get("commands")):
        stopped = lm["name"] + (f" @ {sc.fmt_pos(lm['pos'])}" if lm.get("pos") is not None else "")
    if not stopped and g.get("files"):
        stopped = "edited " + g["files"][-1]["path"]
    return stopped


def resource_lines(d):
    return [sc.resource_line(r, with_course=d.get("course")) for r in d.get("resources") or []]


# ---------- one cycle ----------

def cycle_blocks(c, n):
    """Section of one finished cycle: times, windows, media at stop, break puzzles and
    commands (a part is left out when it has no data). Paragraphs, not bullets, except
    the commands (print_recap reads only bullets)."""
    t0, t1 = cycle_span(c)
    times = f"Study {minutes(study_seconds(c))} min · Break {minutes(break_seconds(c))} min"
    if paused_seconds(c):
        times += f" · Paused {minutes(paused_seconds(c))} min"
    blocks = [heading(f"Cycle {n} · {t0:%H:%M}–{t1:%H:%M}"), paragraph(times)]
    blocks += _windows_section(c)
    blocks += _media_section(c)
    blocks += _puzzles_section(c)
    blocks += _commands_section(c)
    return blocks


def _windows_section(c):
    summary = window_summary(c.get("wins"))
    return [heading("Windows", 3), paragraph(summary)] if summary else []


def _media_section(c):
    media = [m for m in c.get("media_last") or [] if not is_sensitive(m["title"])]
    if not media:
        return []
    return [heading("Media at stop", 3)] + [paragraph(media_line(m)) for m in media]


def _puzzles_section(c):
    summary = puzzle_summary(c.get("puzzles"))
    return [heading("Break puzzles", 3), paragraph(summary)] if summary else []


def _commands_section(c):
    items = (c.get("cmds") or {}).get("items") or []
    if not items:
        return []
    blocks = [heading("Commands", 3)] + [bullet(x) for x in items[:MAX_CYCLE_CMDS]]
    if len(items) > MAX_CYCLE_CMDS:
        blocks.append(bullet(f"... {len(items) - MAX_CYCLE_CMDS} more"))
    return blocks


# ---------- summary tables ----------

def _course_row(d):
    course, nm = d.get("course"), d.get("name")
    if course:
        return ["Course", f"{course} ({nm})" if nm and nm != course else course]
    return ["Course", f"none detected ({d.get('track') or 'Other'})"]


def _when_text(cycles):
    start = datetime.fromtimestamp(cycles[0]["start"]).astimezone()
    last = cycles[-1]
    end = datetime.fromtimestamp(last["break_end"] + extra_sec(last)).astimezone()
    end_txt = f"{end:%H:%M}" if end.date() == start.date() else f"{end:%Y-%m-%d %H:%M}"
    return f"{start:%a %Y-%m-%d %H:%M} → {end_txt}"


def _time_row(tot, cycles):
    text = f"{tot['study_min']} min study · {tot['break_min']} min break"
    if tot["paused_min"]:
        text += f" · {tot['paused_min']} min paused"
    return ["Time", f"{text} · {len(cycles)} cycle(s)"]


def progress_rows(pr):
    rows = [["Progress", f"{pr['done']}/{pr['total']}" + ("  DONE" if pr["finished"] else "")]]
    ld = pr.get("last_done")
    if ld:
        rows.append(["Last done", safe_text(f"{ld['text']}  ({ld['file']})")])
    if pr.get("no_checkboxes"):
        rows.append(["Continue at", f"no checkboxes yet  ({pr['no_checkboxes']})"])
    elif pr.get("next"):
        rows.append(["Continue at", safe_text(f"{pr['next']['text']}  ({pr['next']['file']})")])
    return rows


def session_rows(s, tot):
    """The session in one table (what used to be many Notion columns)."""
    d, cycles = s.get("detect") or {}, s["cycles"]
    rows = [["Item", "Value"], _course_row(d)]
    if d.get("track") and d["track"] != d.get("course"):
        rows.append(["Track", d["track"]])
    for label, key in (("Unit", "unit_text"), ("Topic", "topic")):
        if d.get(key):
            rows.append([label, d[key]])
    rows += [["When", _when_text(cycles)], _time_row(tot, cycles)]
    cm = tot["cmds"]
    if cm.get("count") is not None:
        rows.append(["Commands", f"{cm['count']} ({cm['failed']} failed)"])
    w = tot["wins"]
    if w:
        rows.append(["Windows", " · ".join(f"{k} {v} min" for k, v in _by_minutes(w["minutes"]))
                     + f" · {w['switches']} switches"])
    pz = tot["pz"]
    if pz and pz.get("count"):
        rows.append(["Break puzzles", f"{pz['count']} played, {pz['solved']} solved"
                     + (f", avg rating {pz['avg_rating']}" if pz.get("avg_rating") else "")])
    stopped = stopped_at(s, tot)
    if stopped:
        rows.append(["Stopped at", stopped])
    if s.get("progress"):
        rows += progress_rows(s["progress"])
    return rows


def _evidence_section(d, plain):
    ev = d.get("evidence") or {}
    if len(ev) < 2:
        return []
    rows = [["Course", "Score", "Windows", "Media", "Commands", "Files"]]
    for cid, e in sorted(ev.items(), key=lambda kv: -kv[1]["score"]):
        rows.append([("▶ " if cid == d.get("course") else "") + cid, str(e["score"]),
                     f"{e['window_min']} min", f"{e['media_min']} min",
                     str(e["commands"]), str(e["files"])])
    return [heading("Course evidence", 3)] + table(rows, plain)


def _resources_section(d, plain):
    if not d.get("resources"):
        return []
    rows = [["Resource", "Course", "Kind", "Minutes", "Stopped at"]]
    for r in d["resources"]:
        pos = sc.fmt_pos(r["pos"]) if r.get("pos") is not None and r["kind"] == "media" else ""
        rows.append([r["name"], r["course"], r["kind"], str(r["min"]), pos])
    return [heading("Resources", 3)] + table(rows, plain)


def cycles_rows(cycles):
    rows = [["#", "Time", "Study", "Break", "Commands", "Windows", "Puzzles"]]
    for n, c in enumerate(cycles[:MAX_CYCLE_ROWS], 1):
        t0, t1 = cycle_span(c)
        cm = c.get("cmds") or {}
        cmds = "-" if cm.get("count") is None else (
            f"{cm['count']}" + (f" ({cm['failed']} failed)" if cm.get("failed") else ""))
        mins = (c.get("wins") or {}).get("minutes") or {}
        top = " · ".join(f"{k} {v}" for k, v in _by_minutes(mins)[:2])
        pz = c.get("puzzles") or {}
        rows.append([str(n), f"{t0:%H:%M}–{t1:%H:%M}", f"{minutes(study_seconds(c))} min",
                     f"{minutes(break_seconds(c))} min", cmds, top or "-",
                     f"{pz['solved']}/{pz['count']}" if pz.get("count") else "-"])
    return rows


def _cycles_section(cycles, plain):
    blocks = [heading("Cycles", 3)] + table(cycles_rows(cycles), plain)
    if len(cycles) > MAX_CYCLE_ROWS:
        blocks.append(paragraph(f"+{len(cycles) - MAX_CYCLE_ROWS} more cycles (see the sections below)."))
    return blocks


def data_notes(cycles):
    """Things to know about the data: merged parts, pauses, failed captures."""
    notes = []
    for n, c in enumerate(cycles, 1):
        if extra_sec(c):
            notes.append(f"Cycle {n} includes an unfinished study part of "
                         f"{minutes(extra_sec(c))} min added when the session was stopped.")
        if paused_seconds(c):
            notes.append(f"Cycle {n} was paused for {minutes(paused_seconds(c))} min "
                         "(not counted as study time).")
    no_cmds = [str(n) for n, c in enumerate(cycles, 1) if not c.get("cmds")]
    no_wins = [str(n) for n, c in enumerate(cycles, 1) if not c.get("wins")]
    if no_cmds:
        notes.append(f"No command data (atuin failed) in cycle(s) {', '.join(no_cmds)}.")
    if no_wins:
        notes.append(f"No window data (is the KWin collector loaded?) in cycle(s) {', '.join(no_wins)}.")
    return notes


def _notes_section(cycles):
    notes = data_notes(cycles)
    return [heading("Notes", 3)] + [paragraph(x) for x in notes] if notes else []


# ---------- commit section ----------

def _commit_section(g, plain):
    status = g.get("status")
    if status == "committed":
        return _committed_blocks(g, plain)
    if status in ("failed", "skipped"):
        return [heading("Commit", 3), paragraph(f"Git {status}: {g.get('error', '')}")]
    if status == "nothing":
        return [heading("Commit", 3), paragraph("No file changes, nothing to commit.")]
    return []


def _committed_blocks(g, plain):
    pushed = "yes" if g.get("pushed") else (
        f"NOT yet ({g.get('push_error') or 'push is off'}). The link works after the next push.")
    rows = [["Item", "Value"],
            ["Commit", (g["sha"][:7], g.get("url"))],
            ["Subject", g["subject"]],
            ["Files", f"{g.get('files_count', 0)} · +{g.get('ins', 0)} -{g.get('del', 0)}"],
            ["Pushed", pushed]]
    blocks = [heading("Commit", 3)] + table(rows, plain) + code_blocks(g.get("message", "").rstrip())
    listing = "\n".join(f"{f['status']:<2} {f['path']}  +{f['ins']} -{f['del']}"
                        for f in g.get("files", []))
    if g.get("files_count", 0) > len(g.get("files", [])):
        listing += f"\n... {g['files_count'] - len(g['files'])} more"
    return blocks + (code_blocks(listing) if listing else [])


def _skipped_section(g):
    if not g.get("skipped"):
        return []
    return [paragraph("Not committed: " + "; ".join(
        f"{x['path']} ({x['reason']})" for x in g["skipped"][:20]))]


# ---------- the whole body ----------

def summary_blocks(s):
    plain = bool(s.get("plain_tables"))
    d, g, cycles = s.get("detect") or {}, s.get("git") or {}, s["cycles"]
    tot = session_totals(cycles)
    blocks = [heading("Summary")]
    line = " · ".join(x for x in (d.get("name") or d.get("course"), d.get("unit_text"),
                                  d.get("topic")) if x)
    if line:
        blocks.append(paragraph(line))
    if d.get("evidence_text"):
        blocks.append(paragraph(d["evidence_text"]))
    blocks += table(session_rows(s, tot), plain)
    blocks += _evidence_section(d, plain)
    blocks += _resources_section(d, plain)
    blocks += _cycles_section(cycles, plain)
    blocks += _notes_section(cycles)
    blocks += _commit_section(g, plain)
    blocks += _skipped_section(g)
    return blocks


def body_blocks(s):
    """The summary, then one section per finished cycle, oldest first (features such
    as snapshots add their blocks to each section through the CYCLE_BLOCKS hook)."""
    blocks = summary_blocks(s)
    for n, c in enumerate(s["cycles"], 1):
        blocks += cycle_blocks(c, n)
        blocks += hooks.collect(hooks.CYCLE_BLOCKS, s=s, n=n)
    return blocks
