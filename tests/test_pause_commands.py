import time

from study_app import cycles as cy, settings, state
from study_app.main import main


def make_session(minutes=25, age=600):
    now = time.time()
    s = {"v": settings.STATE_VERSION, "start": now - age, "cycle_min": minutes, "ideas": [],
         "cycles": [], "cycle": cy.new_cycle(1, now - age, minutes), "pid": 1}
    state.save(s)
    return s


def test_pause_then_resume_roundtrip(capsys):
    make_session()
    assert main(argv=["pause", "phone", "call"]) == 0
    s = state.load()
    assert cy.is_paused(s["cycle"]) and s["cycle"]["pauses"][0]["reason"] == "phone call"
    assert "Paused" in capsys.readouterr().out
    main(argv=["status"])
    assert "PAUSED" in capsys.readouterr().out
    main(argv=["resume"])
    s = state.load()
    assert not cy.is_paused(s["cycle"]) and s["cycle"]["pauses"][0]["to"] is not None
    assert "Resumed" in capsys.readouterr().out


def test_double_pause_and_resume_without_pause(capsys):
    make_session()
    main(argv=["resume"])
    assert "Cannot resume" in capsys.readouterr().out
    main(argv=["pause"])
    main(argv=["pause"])
    assert "already paused" in capsys.readouterr().out


def test_no_session(capsys):
    main(argv=["pause"])
    main(argv=["resume"])
    assert capsys.readouterr().out.count("No active session.") == 2


def test_cannot_pause_during_break(capsys):
    s = make_session()
    s["cycle"].update(end=time.time(), break_start=time.time())
    state.save(s)
    main(argv=["pause"])
    assert "break" in capsys.readouterr().out
