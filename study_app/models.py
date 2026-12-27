"""The shape of session.json. These are plain dicts at run time; the types let an
editor or mypy catch a misspelled key."""
from typing import TypedDict


# "from" is a Python keyword, hence the functional syntax
Pause = TypedDict("Pause", {"from": float, "to": float | None, "reason": str})


class Idea(TypedDict):
    text: str
    ts: float
    synced: bool


class Cycle(TypedDict, total=False):
    n: int
    start: float
    duration_min: float
    pauses: list[Pause]
    end: float
    break_start: float
    break_end: float
    extra_study_sec: float
    cmds: dict
    wins: dict
    media_hits: list
    media_unmatched: list
    media_last: list
    puzzles: dict


class Session(TypedDict, total=False):
    v: int
    start: float
    cycle_min: float
    ideas: list[Idea]
    cycles: list[Cycle]
    cycle: Cycle | None
    course: str
    note: str
    pid: int
    progress_start: dict
    progress: dict | None
    detect: dict
    git: dict
    ended_at: float
    queued: bool
    page_id: str
    body_sent: int
    create_tried: bool
    plain_tables: bool
    snaps: list
    snaps_pushed: int
    snaps_push_error: str
    snap_pending: bool
