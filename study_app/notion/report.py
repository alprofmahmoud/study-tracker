"""The Notion page of a session: title, a callout readable in 10 seconds, then
collapsed sections. Durations are in hours. The recap reads the Commands toggle."""
from datetime import datetime

import study_courses as sc

from .. import hooks
from ..capture.puzzles import puzzle_summary
from ..cycles import (break_seconds, cycle_span, extra_sec, paused_seconds,
                      session_totals, study_seconds)
from ..privacy import is_sensitive, safe_text
from .blocks import (bullet, callout, code_blocks, heading, link_paragraph, paragraph,
                     table, toggles)

MAX_CYCLE_ROWS = 90    # rows of the cycles table


# ---------- small formatters ----------

def hours(seconds):
    return f"{seconds / 3600:.2f} h"


def _by_minutes(minutes_by_tool):
    return sorted(minutes_by_tool.items(), key=lambda kv: -kv[1])


def _tools_text(minutes_by_tool):
    """'Browser 0.50 h · ...'; tools that round to zero are left out."""
    return " · ".join(f"{k} {hours(v * 60)}" for k, v in _by_minutes(minutes_by_tool)
                      if hours(v * 60) != "0.00 h")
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


# ---------- title and callout ----------

def _last_item(pr):
    """The last item finished: what was ticked now, else the last one in the files."""
    ticked = pr.get("ticked") or []
    return ticked[-1] if ticked else pr.get("last_done")


def page_title(s, course):
    pr, d = s.get("progress") or {}, s.get("detect") or {}
    item = _last_item(pr) or {}
    parts = [course, item.get("section") or d.get("unit_text"),
             safe_text(item["text"]) if item.get("text") else None]
    n = len(pr.get("ticked") or [])
    return " · ".join(p for p in parts if p) + (f" (+{n})" if n else " (practice)")


def callout_text(s):
    pr, g = s.get("progress") or {}, s.get("git") or {}
    lines = []
    item = _last_item(pr) if pr else None
    if item:
        lines.append(f"Last finished: {safe_text(item['text'])}")
    if pr.get("next"):
        lines.append(f"Next: {safe_text(pr['next']['text'])}")
    lines.append(f"Duration: {hours(session_totals(s['cycles'])['study_min'] * 60)}")
    snaps = s.get("snaps") or []
    if snaps:
        lines.append(f"Latest snapshot: {snaps[-1].get('url') or snaps[-1]['sha'][:7]}")
    if g.get("message"):
        lines.append(f"Comment: {g['message'].rstrip()}")
    if pr.get("total"):
        lines.append(f"Progress: {pr['done']}/{pr['total']} ({round(100 * pr['done'] / pr['total'])}%)")
    if g.get("push_error") or (g.get("status") == "committed" and not g.get("pushed")):
        lines.append(f"⚠️ Push FAILED: {g.get('push_error') or 'not pushed yet'}")
    return "\n".join(lines)


# ---------- commit, snapshots, cycles, commands ----------

def _commit_section(g):
    status = g.get("status")
    body = []
    if status == "committed":
        body.append(link_paragraph(f"{g['sha'][:7]} · {g.get('files_count', 0)} file(s) · "
                                   f"+{g.get('ins', 0)} -{g.get('del', 0)}", g.get("url")))
        listing = "\n".join(f"{f['status']:<2} {f['path']}  +{f['ins']} -{f['del']}"
                            for f in g.get("files", []))
        if g.get("files_count", 0) > len(g.get("files", [])):
            listing += f"\n... {g['files_count'] - len(g['files'])} more"
        body += code_blocks(listing)
    elif status in ("failed", "skipped"):
        body.append(paragraph(f"Git {status}: {g.get('error', '')}"))
    elif status == "nothing":
        body.append(paragraph("No file changes, nothing to commit."))
    if g.get("skipped"):
        body.append(paragraph("Not committed: " + "; ".join(
            f"{x['path']} ({x['reason']})" for x in g["skipped"][:20])))
    return toggles("Commit", body)


def cycles_rows(cycles):
    rows = [["#", "Time", "Study", "Break"]]
    for n, c in enumerate(cycles[:MAX_CYCLE_ROWS], 1):
        t0, t1 = cycle_span(c)
        rows.append([str(n), f"{t0:%H:%M}–{t1:%H:%M}", hours(study_seconds(c)),
                     hours(break_seconds(c))])
    return rows


def _cycles_section(cycles, plain):
    body = table(cycles_rows(cycles), plain)
    if len(cycles) > MAX_CYCLE_ROWS:
        body.append(paragraph(f"+{len(cycles) - MAX_CYCLE_ROWS} more cycles."))
    media = [m for c in cycles for m in c.get("media_last") or [] if not is_sensitive(m["title"])]
    body += [paragraph("Media at stop: " + media_line(m)) for m in media[-5:]]
    return toggles("Cycles", body)


def _commands_sections(cycles):
    items = [x for c in cycles for x in (c.get("cmds") or {}).get("items") or []]
    ok = [bullet(x) for x in items if " · FAILED " not in x]
    failed = [bullet(x) for x in items if " · FAILED " in x]
    return toggles("Commands", ok) + toggles("Failed commands", failed)


# ---------- stats ----------

def data_notes(cycles):
    """Things to know about the data: merged parts, failed captures."""
    notes = []
    for n, c in enumerate(cycles, 1):
        if extra_sec(c):
            notes.append(f"Cycle {n} includes an unfinished study part of "
                         f"{hours(extra_sec(c))} added when the session was stopped.")
    no_cmds = [str(n) for n, c in enumerate(cycles, 1) if not c.get("cmds")]
    no_wins = [str(n) for n, c in enumerate(cycles, 1) if not c.get("wins")]
    if no_cmds:
        notes.append(f"No command data (atuin failed) in cycle(s) {', '.join(no_cmds)}.")
    if no_wins:
        notes.append(f"No window data (is the KWin collector loaded?) in cycle(s) {', '.join(no_wins)}.")
    return notes


def _when_text(s):
    cycles = s["cycles"]
    start = datetime.fromtimestamp(cycles[0]["start"]).astimezone()
    last = cycles[-1]
    end = datetime.fromtimestamp(
        s.get("ended_at") or last["break_end"] + extra_sec(last)).astimezone()
    end_txt = f"{end:%H:%M}" if end.date() == start.date() else f"{end:%Y-%m-%d %H:%M}"
    return f"{start:%a %Y-%m-%d %H:%M} → {end_txt}"


def _stats_section(s, tot, plain):
    d = s.get("detect") or {}
    body = [paragraph(f"When: {_when_text(s)}")]
    if tot["paused_min"]:
        body.append(paragraph(f"Paused: {hours(tot['paused_min'] * 60)}"))
    if tot["break_min"]:
        body.append(paragraph(f"Break: {hours(tot['break_min'] * 60)}"))
    w = tot["wins"]
    if w and _tools_text(w["minutes"]):
        body.append(paragraph(f"Windows: {_tools_text(w['minutes'])} · {w['switches']} switches"))
    pz = puzzle_summary({"count": tot["pz"].get("count"), "solved": tot["pz"].get("solved"),
                         "items": [i for c in s["cycles"]
                                   for i in (c.get("puzzles") or {}).get("items", [])]})
    if pz:
        body.append(paragraph(f"Break puzzles: {pz}"))
    for cid, e in sorted((d.get("evidence") or {}).items(), key=lambda kv: -kv[1]["score"]):
        parts = [f"{label} {hours(e[key] * 60)}" for label, key in
                 (("windows", "window_min"), ("media", "media_min")) if e.get(key)]
        parts += [f"{e[key]} {key}" for key in ("commands", "files") if e.get(key)]
        if parts:
            body.append(paragraph(f"{cid}: " + " · ".join(parts)))
    for r in d.get("resources") or []:
        if r["min"]:
            pos = (f", stopped at {sc.fmt_pos(r['pos'])}"
                   if r.get("pos") is not None and r["kind"] == "media" else "")
            body.append(paragraph(f"{r['name']} ({hours(r['min'] * 60)}{pos})"))
    body += [paragraph(x) for x in data_notes(s["cycles"])]
    return toggles("Stats", body)


# ---------- the whole body ----------

def body_blocks(s):
    plain = bool(s.get("plain_tables"))
    g, cycles = s.get("git") or {}, s["cycles"]
    snapshots = hooks.collect(hooks.SNAPSHOT_BLOCKS, s=s)
    return ([callout(callout_text(s))]
            + _commit_section(g)
            + toggles("Snapshots", snapshots)
            + _cycles_section(cycles, plain)
            + _commands_sections(cycles)
            + _stats_section(s, session_totals(cycles), plain))
