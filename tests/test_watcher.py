import time

from study_app import cycles as cy, settings, state, watcher
from study_app.capture.media import MediaTracker


def session_with(cycle):
    s = {"v": settings.STATE_VERSION, "start": 1.0, "cycle_min": 25, "ideas": [],
         "cycles": [], "cycle": cycle, "pid": 1}
    state.save(s)
    return s


def over_cycle(pauses=None):
    now = time.time()
    c = cy.new_cycle(1, now - 25 * 60 - 5, 25)
    if pauses is not None:
        c["pauses"] = pauses
    return c


def test_end_work_stores_study_seconds(monkeypatch):
    session_with(over_cycle())
    monkeypatch.setattr(watcher, "capture_cycle", lambda c, end, cap_sec=None: ({"count": 1, "failed": 0, "items": []}, None))
    monkeypatch.setattr(watcher, "lock_screen", lambda: None)
    assert watcher.end_work(1.0, MediaTracker()) == "done"
    c = state.load()["cycle"]
    assert "break_start" in c and cy.study_seconds(c) == 25 * 60


def test_end_work_with_a_closed_pause(monkeypatch):
    now = time.time()
    c = cy.new_cycle(1, now - 25 * 60 - 305, 25)
    c["pauses"] = [{"from": now - 1000, "to": now - 700, "reason": ""}]   # 300 s
    session_with(c)
    seen = {}
    monkeypatch.setattr(watcher, "capture_cycle", lambda c, end, cap_sec=None: seen.update(end=end, cap=cap_sec) or (None, None))
    monkeypatch.setattr(watcher, "lock_screen", lambda: None)
    assert watcher.end_work(1.0, MediaTracker()) == "done"
    done = state.load()["cycle"]
    assert seen["cap"] == 25 * 60
    assert done["end"] == done["start"] + 25 * 60 + 300
    assert round(cy.study_seconds(done)) == 25 * 60


def test_end_work_retries_when_paused_during_capture(monkeypatch):
    session_with(over_cycle())

    def capture_and_pause(c, end, cap_sec=None):
        s = state.load()
        s["cycle"].setdefault("pauses", []).append({"from": time.time(), "to": time.time() + 1, "reason": ""})
        state.save(s)
        return None, None

    monkeypatch.setattr(watcher, "capture_cycle", capture_and_pause)
    monkeypatch.setattr(watcher, "lock_screen", lambda: None)
    assert watcher.end_work(1.0, MediaTracker()) == "retry"
    assert "end" not in state.load()["cycle"]


def test_end_work_refuses_a_paused_cycle(monkeypatch):
    c = over_cycle([{"from": time.time(), "to": None, "reason": ""}])
    session_with(c)
    assert watcher.end_work(1.0, MediaTracker()) == "retry"


def test_wait_work_end_ignores_time_while_paused(monkeypatch):
    now = time.time()
    c = cy.new_cycle(1, now - 25 * 60 - 100, 25)
    c["pauses"] = [{"from": now - 100, "to": None, "reason": ""}]  # paused with seconds left
    session_with(c)
    calls = {"n": 0}

    def fake_sleep(_):
        calls["n"] += 1
        if calls["n"] == 3:   # the user resumes after three polls
            s = state.load()
            s["cycle"]["pauses"][0]["to"] = time.time()
            state.save(s)

    monkeypatch.setattr(watcher.time, "sleep", fake_sleep)
    monkeypatch.setattr(watcher, "notify", lambda m: None)
    # Paused with 25 min - (now-100 - start = 25*60) => 0 s... time is exactly up once resumed
    assert watcher.wait_work_end(1.0, MediaTracker()) is True
    assert calls["n"] >= 3
