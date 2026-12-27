"""Parked ideas -> Parking DB."""
from datetime import datetime

from . import client
from .client import NotionApi
from .schema import (PARKING_DB_ID, PK_CAPTURED, PK_IDEA, PK_SESSION, PK_STATUS,
                     TEXT_LIMIT)


def _title_parts(text):
    """One rich_text item holds TEXT_LIMIT chars, a property at most 100 items."""
    return [{"text": {"content": text[i:i + TEXT_LIMIT]}}
            for i in range(0, min(len(text), 100 * TEXT_LIMIT), TEXT_LIMIT)]


def log_idea(idea, session_page_id, api: NotionApi = client):
    """One parked idea in the Parking DB, linked to the session row (no link when the
    session had no finished cycle, so no row)."""
    captured = datetime.fromtimestamp(idea["ts"]).astimezone()
    props = {
        PK_IDEA: {"title": _title_parts(idea["text"])},
        PK_STATUS: {"select": {"name": "Open"}},
        PK_CAPTURED: {"date": {"start": captured.isoformat(timespec="seconds")}},
    }
    if session_page_id:
        props[PK_SESSION] = {"relation": [{"id": session_page_id}]}
    return api.create_page(PARKING_DB_ID, props)
