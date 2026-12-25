import subprocess
import sys
from pathlib import Path

import pytest

from study_app import completion, hooks, registry
from study_app.main import build_cli, load_plugins, main

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def cli():
    load_plugins()
    return build_cli()


def values(cli, *words):
    return [v for v, _ in completion.candidates(cli, list(words))]


def test_commands_complete_with_help_and_hide_internal(cli):
    got = dict(completion.candidates(cli, [""]))
    assert {"start", "stop", "pause", "resume", "status", "completion", "add-course"} <= set(got)
    assert "_watch" not in got and "_complete" not in got
    assert got["pause"] and values(cli, "pa") == ["pause", "park"]


def test_start_completes_courses_with_descriptions(cli):
    got = dict(completion.candidates(cli, ["start", ""]))
    assert set(got) == {"L1-15-122", "L2-6006", "L0-CS50x"}
    assert "Imperative computation" in got["L1-15-122"] and got["L2-6006"] == "MIT 6.006"
    assert values(cli, "start", "L2") == ["L2-6006"]
    assert "--minutes" in values(cli, "start", "--")
    assert values(cli, "start", "L2-6006", "") == []        # only one course


def test_where_and_unknown(cli):
    assert "L0-CS50x" in values(cli, "where", "")
    assert values(cli, "nope", "") == []


def test_complete_command_output_format(capsys):
    main(argv=["_complete", "--", "start", "L1"])
    assert capsys.readouterr().out.strip() == "L1-15-122\tCMU 15-122 — Imperative computation in C0"


def test_start_rejects_unknown_course(capsys):
    assert main(argv=["start", "L1-15-12"]) == 1
    err = capsys.readouterr().err
    assert "unknown course" in err and "L1-15-122" in err


def test_completion_scripts_and_install(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("HOME", str(tmp_path))
    for shell in ("bash", "zsh", "fish"):
        main(argv=["completion", shell])
        assert "study _complete" in capsys.readouterr().out
    monkeypatch.setitem(completion.INSTALL_PATHS, "bash", tmp_path / "c" / "study")
    main(argv=["completion", "bash", "--install"])
    assert (tmp_path / "c" / "study").read_text().startswith("# bash completion")


def test_duplicate_command_is_rejected():
    with pytest.raises(ValueError):
        registry.command("start")(lambda a: None)


def test_hooks_isolate_failures():
    hooks.clear()
    hooks.on("x", lambda: 1 / 0)
    hooks.on("x", lambda: [1])
    assert hooks.collect("x") == [1]
    hooks.clear()


def test_without_study_snap_there_is_no_snap_command(cli):
    if (ROOT / "study_snap.py").exists():
        pytest.skip("this tree has the real study_snap.py")
    # no study_snap.py in the test doubles: the feature registers nothing
    assert "snap" not in registry.COMMANDS and "snaps" not in registry.COMMANDS


def test_snapshots_feature_registers_when_study_snap_exists(tmp_path):
    fake = tmp_path / "study_snap.py"
    fake.write_text("def set_skip(f): pass\ndef settings(): return {}\nclass SnapError(Exception): pass\n")
    code = ("import sys; sys.path[:0]=[%r, %r, %r]\n"
            "from study_app.main import load_plugins; load_plugins()\n"
            "from study_app import registry; print(sorted(c for c in registry.COMMANDS if 'snap' in c))"
            % (str(tmp_path), str(ROOT / "tests/fakes"), str(ROOT)))
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert "['snap', 'snaps']" in out.stdout, out.stderr
