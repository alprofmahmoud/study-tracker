"""The state lock must be free while a closed session is uploaded."""
import fcntl
import time

from study_app import settings, state
from study_app.closing import session


def state_lock_is_free():
    with open(settings.LOCK_FILE, "w") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
    return True


def closed_session(monkeypatch):
    for name in ("kwin_unload", "notify", "push_on_close"):
        monkeypatch.setattr(session, name, lambda *a, **k: None)
    s = {"v": 2, "start": time.time(), "cycle_min": 25, "ideas": [], "cycles": [], "cycle": None}
    with state.state_lock():
        state.save(s)
        return session.close_session(s)


def test_close_frees_the_session_before_any_upload(monkeypatch):
    path = closed_session(monkeypatch)
    assert state.load() is None and path.exists()


def test_state_lock_is_free_during_the_upload(monkeypatch):
    path, seen = closed_session(monkeypatch), []
    monkeypatch.setattr(session, "_write_to_notion", lambda s: seen.append(state_lock_is_free()))
    assert session.upload_closed(path, auto=False)
    assert seen == [True] and not path.exists()


def test_failed_upload_stays_queued(monkeypatch):
    path = closed_session(monkeypatch)

    def offline(s):
        raise OSError("offline")

    monkeypatch.setattr(session, "_write_to_notion", offline)
    assert not session.upload_closed(path, auto=False)
    assert path.exists()
