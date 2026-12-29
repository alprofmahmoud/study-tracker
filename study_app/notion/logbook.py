"""The Logbook row of a session and its page body (resumable)."""
import urllib.error
from datetime import datetime, timedelta

from .. import state
from ..cycles import session_totals
from ..desktop import notify
from ..models import Session
from . import client
from .client import NotionApi, describe_error, list_children, plain
from .report import body_blocks, page_title, stopped_at
from .schema import (MAX_BODY_BLOCKS, P_COMMIT, P_COMMIT_MSG, P_COURSE,
                     P_DURATION, P_SESSION, P_STARTED, P_STOPPED_AT, P_TOPIC, P_UNIT,
                     logbook_db)


def _text(value):
    return {"rich_text": [{"text": {"content": value[:2000]}}]}


# ---------- the session row ----------

def _required_properties(s, totals, start_dt, course):
    props = {
        P_SESSION: {"title": [{"text": {"content": page_title(s, course)[:2000]}}]},
        P_STARTED: {"date": {"start": start_dt.isoformat(timespec="seconds")}},
    }
    stopped = stopped_at(s, totals)
    if stopped:
        props[P_STOPPED_AT] = _text(stopped)
    return props


def _optional_properties(d, g, course, totals):
    optional = {P_COURSE: {"select": {"name": course}},
                P_DURATION: {"number": round(totals["study_min"] / 60, 2)}}
    if d.get("topic"):
        optional[P_TOPIC] = _text(d["topic"])
    if d.get("unit_text"):
        optional[P_UNIT] = {"rich_text": [{"text": {"content": d["unit_text"]}}]}
    if g.get("status") == "committed":
        optional[P_COMMIT_MSG] = _text(g["subject"])
        if g.get("url"):
            optional[P_COMMIT] = {"url": g["url"]}
    return optional


def create_logbook_page(props, optional, children, api):
    """Create the row. If Notion rejects an optional column (it does not exist there),
    drop THAT column only and try again, until the row is accepted."""
    optional, dropped = dict(optional), []
    while True:
        try:
            page_id = api.create_page(logbook_db(), {**props, **optional}, children)
            break
        except urllib.error.HTTPError as e:
            if e.code != 400 or not optional:
                raise
            detail = describe_error(e)
            # Notion names the bad column; take the longest match so "Break Puzzles"
            # does not hide "Break Puzzles Solved".
            bad = max((k for k in optional if k in detail), key=len, default=None)
            if bad is None:
                raise RuntimeError(f"Notion rejected the row: {detail}") from e
            print(f"Notion rejected column '{bad}' ({detail}). Saving without it.")
            del optional[bad]
            dropped.append(bad)
    if dropped:
        notify("Columns missing in Notion: " + ", ".join(dropped))
    return page_id


def _size(block):
    """Number of blocks including nested ones."""
    kids = block.get(block["type"], {}).get("children") or []
    return 1 + sum(_size(k) for k in kids)


def _chunk(blocks):
    """The leading blocks that fit in one request (100 top level, 900 in total)."""
    total = 0
    for n, b in enumerate(blocks[:MAX_BODY_BLOCKS]):
        total += _size(b)
        if n and total > 900:
            return blocks[:n]
    return blocks[:MAX_BODY_BLOCKS]


def _has_table(blocks):
    return any(b["type"] == "table" or _has_table(b.get(b["type"], {}).get("children") or [])
               for b in blocks)


def _find_row(props, api: NotionApi = client):
    """Id of a row with the same start time and title, or None. Used when an earlier
    create may have succeeded although its answer never arrived."""
    started = datetime.fromisoformat(props[P_STARTED]["date"]["start"])
    title = props[P_SESSION]["title"][0]["text"]["content"]
    window = [{"property": P_STARTED, "date": {op: (started + delta).isoformat()}}
              for op, delta in (("on_or_after", -timedelta(minutes=1)),
                                ("on_or_before", timedelta(minutes=1)))]
    res = api.request("POST", f"databases/{logbook_db()}/query", {"filter": {"and": window}})
    for row in res.get("results", []):
        if plain(row["properties"][P_SESSION]["title"]) == title:
            return row["id"]
    return None


def _create_row(s, props, optional, api):
    """Create the row with the first 100 blocks. If Notion refuses the body (most likely
    the table blocks) the same tables are built as text; remembered in the session so a
    resumed upload is identical. Returns all blocks."""
    blocks = body_blocks(s)
    first = _chunk(blocks)
    try:
        s["page_id"] = create_logbook_page(props, optional, first, api)
    except (urllib.error.HTTPError, RuntimeError) as e:
        rejected = isinstance(e, RuntimeError) or e.code == 400
        if s.get("plain_tables") or not rejected or not _has_table(first):
            raise
        print(f"Notion refused the page body ({describe_error(e)[:200]}). "
              "Retrying with text tables.")
        s["plain_tables"] = True
        state.save(s)
        blocks = body_blocks(s)
        first = _chunk(blocks)
        s["page_id"] = create_logbook_page(props, optional, first, api)
    s["body_sent"] = len(first)
    state.save(s)
    return blocks


def log_session(s: Session, api: NotionApi = client):
    """Write the logbook row and its body. Resumable: s["page_id"] and s["body_sent"]
    record the progress, so a retry never creates a second row or repeats a block."""
    cycles = s["cycles"]
    totals = session_totals(cycles)
    start_dt = datetime.fromtimestamp(cycles[0]["start"]).astimezone()
    d, g = s.get("detect") or {}, s.get("git") or {}
    course = d.get("course") or d.get("track") or "Other"
    props = _required_properties(s, totals, start_dt, course)
    optional = _optional_properties(d, g, course, totals)
    resumed = "page_id" in s
    if not resumed and s.get("create_tried"):
        found = _find_row(props, api)
        if found:
            s["page_id"], s["body_sent"], resumed = found, 0, True
    if resumed:
        blocks = body_blocks(s)
        # Count what really arrived: an append may have succeeded without an answer.
        s["body_sent"] = max(s.get("body_sent", 0),
                             min(len(list_children(s["page_id"], api.request)), len(blocks)))
        state.save(s)
    else:
        s["create_tried"] = True
        state.save(s)
        blocks = _create_row(s, props, optional, api)
    # Notion takes 100 blocks per request: the rest is appended in chunks
    while s["body_sent"] < len(blocks):
        chunk = _chunk(blocks[s["body_sent"]:])
        api.request("PATCH", f"blocks/{s['page_id']}/children", {"children": chunk}, timeout=15)
        s["body_sent"] += len(chunk)
        state.save(s)
