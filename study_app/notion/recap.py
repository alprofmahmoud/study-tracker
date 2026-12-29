"""The "where you stopped" recap printed at the start of a session."""
import urllib.error

from ..settings import notion_opt
from .client import describe_error, list_children, plain, request
from .schema import (P_COURSE, P_STARTED, P_STOPPED_AT, logbook_db)


def _page_bullets(page_id):
    """Command bullets: from the Commands toggle(s), or top level on old pages."""
    blocks = list_children(page_id)
    inner = []
    for b in blocks:
        if b.get("type") == "toggle" and plain(b["toggle"]["rich_text"]).startswith("Commands"):
            inner += list_children(b["id"])
    return [plain(b["bulleted_list_item"]["rich_text"]) for b in (inner or blocks)
            if b.get("type") == "bulleted_list_item"]


def _last_row(course=None):
    flt = {"property": P_STOPPED_AT, "rich_text": {"is_not_empty": True}}
    if course:
        flt = {"and": [flt, {"property": P_COURSE, "select": {"equals": course}}]}
    res = request("POST", f"databases/{logbook_db()}/query", {
        "filter": flt, "sorts": [{"property": P_STARTED, "direction": "descending"}],
        "page_size": 1})
    rows = res.get("results", [])
    return rows[0] if rows else None


def print_recap(course=None):
    """Show where the last session (of `course`, when given) stopped. Never breaks
    `start`: a failure is printed as one line."""
    if not notion_opt("enabled"):
        return
    try:
        try:
            page = _last_row(course)
        except urllib.error.HTTPError as e:
            if not course or e.code != 400:
                raise
            page, course = _last_row(), None  # no usable Course column: recap of any course
        if not page:
            print("Recap: no previous session" + (f" for {course}" if course else "")
                  + " with 'Stopped At'.")
            return
        props = page["properties"]
        started = (props[P_STARTED]["date"] or {}).get("start", "?")
        print(f"Last time ({started[:16].replace('T', ' ')}) stopped at: "
              f"{plain(props[P_STOPPED_AT]['rich_text'])}")
        bullets = [b for b in _page_bullets(page["id"]) if not b.startswith("... ")]
        for b in bullets[-3:]:
            print(f"  {b}")
    except (urllib.error.URLError, OSError, KeyError, ValueError) as e:
        print(f"Recap unavailable: {describe_error(e)}")
