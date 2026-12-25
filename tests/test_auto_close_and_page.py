import importlib.util
import json
import time
from datetime import datetime
from pathlib import Path

from study_app import cycles as cy, expiry, settings, state
from study_app.closing import open_cycle, session
from study_app.notion import logbook, report

ROOT = Path(__file__).resolve().parent.parent


def real_courses():
    spec = importlib.util.spec_from_file_location("real_sc", ROOT / "study_courses.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_next_item_is_a_child_after_the_last_done(tmp_path):
    sc = real_courses()
    (tmp_path / "x-progress.md").write_text(
        "- [ ] **Week 0**\n  - [x] v1\n- [ ] **Week 1**\n  - [x] v2\n  - [ ] v3\n")
    pr = sc.progress_summary(sc.scan_progress(tmp_path, "x"))
    assert pr["next"]["text"] == "v3" and pr["next"]["section"] == "Week 1"
    assert pr["last_done"]["text"] == "v2" and (pr["done"], pr["total"]) == (2, 3)


def finished_session(start):
    c = cy.new_cycle(1, start, 25)
    c.update(end=start + 1500, break_start=start + 1500, break_end=start + 1800)
    return {"v": settings.STATE_VERSION, "start": start, "cycle_min": 25, "ideas": [],
            "cycles": [c], "cycle": None}


def paused_session(ago):
    now = time.time()
    s = finished_session(now - ago - 3000)
    c = cy.new_cycle(2, now - ago - 600, 25)
    c["pauses"] = [{"from": now - ago, "to": None, "reason": ""}]
    s.update(cycle=c, course="L2-6006")
    state.save(s)
    return s, now - ago


def offline(*a, **k):
    raise OSError("offline")


def fake_capture(monkeypatch):
    monkeypatch.setattr(open_cycle, "capture_segments", lambda segs: (None, None))
    monkeypatch.setattr(session, "collect_puzzles", lambda a, b: {})


def test_pause_under_limit_is_kept():
    paused_session(3 * 3600)
    assert not expiry.close_if_expired() and state.load()


def test_long_pause_closes_at_pause_start_and_queues(monkeypatch):
    fake_capture(monkeypatch)
    monkeypatch.setattr(session, "log_session", offline)
    _, paused_at = paused_session(5 * 3600)
    assert expiry.close_if_expired()
    assert state.load() is None and expiry.auto_closed()["course"] == "L2-6006"
    [queued] = settings.QUEUE_DIR.glob("*.json")
    assert str(paused_at)[:8] in queued.read_text()
    monkeypatch.setattr(session, "log_session", lambda s: None)
    session.retry_queued()
    assert not list(settings.QUEUE_DIR.glob("*.json"))


def test_long_break_counts_no_break_time():
    s = finished_session(time.time() - 40000)
    c = s["cycles"].pop()
    del c["break_end"]
    s.update(cycle=c, ended_at=c["break_start"])
    open_cycle.close_open_cycle(s)
    assert cy.break_seconds(s["cycles"][0]) == 0


def test_page_title_callout_and_toggles():
    start = datetime(2026, 12, 24, 23, 50).timestamp()   # crosses midnight: one session
    s = finished_session(start)
    s["cycles"][0]["cmds"] = {"count": 2, "failed": 1,
                              "items": ["00:01:00 · ls", "00:02:00 · FAILED gcc x.c"]}
    s["progress"] = {"done": 9, "total": 90, "ticked": [{"text": "v2", "section": "Week 1"}],
                     "next": {"text": "v3"}}
    assert report.page_title(s, "X") == "X · Week 1 · v2 (+1)"
    blocks = report.body_blocks(s)
    assert "9/90 (10%)" in report.callout_text(s) and blocks[0]["type"] == "callout"
    names = [b["toggle"]["rich_text"][0]["text"]["content"] for b in blocks[1:]]
    assert names == ["Cycles", "Commands", "Failed commands", "Stats"]
    s["progress"]["ticked"] = []
    s["progress"]["last_done"] = {"text": "v1", "section": "Week 1"}
    assert report.page_title(s, "X").endswith("v1 (practice)")


def test_chunk_respects_nested_block_limit():
    toggle = {"type": "toggle", "toggle": {"children": [{"type": "paragraph", "paragraph": {}}] * 99}}
    assert len(logbook._chunk([toggle] * 20)) == 9


def test_rejected_upload_does_not_block_the_queue(monkeypatch):
    settings.QUEUE_DIR.mkdir(parents=True, exist_ok=True)
    for n in (1, 2):
        (settings.QUEUE_DIR / f"{n}.json").write_text(json.dumps({"start": n}))
    seen = []

    def write(s):
        seen.append(s["start"])
        if s["start"] == 1:
            raise RuntimeError("rejected")

    monkeypatch.setattr(session, "push_committed_session", lambda *a: None)
    monkeypatch.setattr(session, "_write_to_notion", write)
    monkeypatch.setattr(session, "notify", lambda m: None)
    session.retry_queued()
    assert seen == [1, 2]
    assert (settings.QUEUE_DIR.parent / "failed" / "1.json").exists()
