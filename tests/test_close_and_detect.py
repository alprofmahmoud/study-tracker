import time

from study_app import cycles as cy, settings, state
from study_app.closing import open_cycle
from study_app.detection import forced_hit


def base(cycles=None, cycle=None):
    return {"v": settings.STATE_VERSION, "start": 5.0, "cycle_min": 25, "ideas": [],
            "cycles": cycles or [], "cycle": cycle}


def patch_capture(monkeypatch):
    monkeypatch.setattr(open_cycle, "capture_segments", lambda segs: ({"count": len(segs), "failed": 0, "items": []}, None))


def test_short_unfinished_part_is_discarded(monkeypatch):
    patch_capture(monkeypatch)
    monkeypatch.setattr(open_cycle, "capture_cycle", lambda *a, **k: (None, None))
    s = base(cycle=cy.new_cycle(1, time.time() - 300, 25))
    open_cycle.close_open_cycle(s)
    assert s["cycles"] == [] and s["cycle"] is None
    assert list(settings.DISCARD_DIR.glob("*.json"))


def test_long_part_without_cycles_becomes_a_cycle(monkeypatch):
    patch_capture(monkeypatch)
    s = base(cycle=cy.new_cycle(1, time.time() - 1200, 25))
    open_cycle.close_open_cycle(s)
    c = s["cycles"][0]
    assert round(cy.study_seconds(c)) == 1200 and cy.break_seconds(c) == 0


def test_paused_part_counts_only_active_time(monkeypatch):
    patch_capture(monkeypatch)
    now = time.time()
    c = cy.new_cycle(1, now - 1500, 25)
    c["pauses"] = [{"from": now - 900, "to": now - 300, "reason": ""}]   # 600 s paused
    s = base(cycle=c)
    open_cycle.close_open_cycle(s)
    assert round(cy.study_seconds(s["cycles"][0])) == 900


def test_stop_while_paused_closes_the_pause(monkeypatch):
    patch_capture(monkeypatch)
    now = time.time()
    c = cy.new_cycle(1, now - 2000, 25)
    c["pauses"] = [{"from": now - 1000, "to": None, "reason": ""}]
    s = base(cycle=c)
    open_cycle.close_open_cycle(s)
    assert round(cy.study_seconds(s["cycles"][0])) == 1000


def test_part_is_merged_into_last_cycle(monkeypatch):
    patch_capture(monkeypatch)
    now = time.time()
    last = cy.new_cycle(1, now - 4000, 25)
    last.update(end=now - 2500, break_start=now - 2500, break_end=now - 2200)
    s = base(cycles=[last], cycle=cy.new_cycle(2, now - 100, 25))
    open_cycle.close_open_cycle(s)
    assert len(s["cycles"]) == 1 and round(last["extra_study_sec"]) == 100


def test_pinned_course_wins_and_note_adds_text():
    assert forced_hit({"course": "L2-6006"})["course"] == "L2-6006"
    assert forced_hit({"course": "L2-6006", "note": "Lec05"})["course"] == "L2-6006"
    # a note naming ANOTHER course cannot override the pinned one
    assert forced_hit({"course": "L2-6006", "note": "L0-CS50x W1"})["course"] == "L2-6006"
    assert forced_hit({}) is None
