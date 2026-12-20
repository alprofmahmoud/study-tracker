"""Real processes: start (spawns the detached watcher), pause, status, resume, stop."""
import os
import subprocess
import sys
import time
from pathlib import Path

from study_app import cycles as cy, settings, state

ROOT = Path(__file__).resolve().parent.parent


def study(*args):
    env = {**os.environ, "PYTHONPATH": str(ROOT / "tests/fakes"), "STUDY_ENTRY": str(ROOT / "study")}
    return subprocess.run([sys.executable, str(ROOT / "study"), *args], capture_output=True,
                          text=True, env=env, timeout=60)


def test_full_flow_with_pause():
    out = study("start", "L1-15-122", "--minutes", "0.1").stdout
    assert "Tracking course: L1-15-122" in out
    assert "A session is already active." in study("start").stdout
    time.sleep(1)
    assert "Paused" in study("pause", "test").stdout
    assert "PAUSED" in study("status").stdout
    time.sleep(8)                                    # 6 s of study would be over by now
    s = state.load()
    assert "end" not in s["cycle"]                   # the watcher respected the pause
    assert "Resumed" in study("resume").stdout
    for _ in range(40):                              # the watcher ends the study part
        time.sleep(1)
        s = state.load()
        if s and (s["cycle"] or {}).get("end"):
            break
    c = s["cycle"]
    assert c["end"] and 5.5 < cy.study_seconds(c) < 7.5 and cy.paused_seconds(c) > 8
    out = study("stop").stdout                       # stopped during the break
    assert "saved as a finished cycle" in out
