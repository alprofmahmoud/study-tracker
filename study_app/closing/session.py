"""finish_session: the closing pipeline. The caller holds the state lock.

Every step stores its result in session.json, so a retry (`study stop` or `study start`
again) never repeats finished work. Returns True only when everything was saved.
"""
import copy
import json

import study_courses as sc

from .. import hooks, settings, state
from ..capture.puzzles import collect_puzzles
from ..cycles import session_totals
from ..desktop import kwin_unload, notify
from ..detection import detect_and_store
from ..notion.client import describe_error
from ..notion.logbook import log_idea, log_session
from .git_steps import (CloseContext, commit_session, push_committed_session,
                        push_on_close, write_history)
from .open_cycle import archive_cycle, close_open_cycle


def prepare_session(s, ctx):
    """Before the Notion write: decide the course, then commit and push. A failure here
    never blocks the Notion write (it is shown in the row instead)."""
    if not s["cycles"] or "page_id" in s:
        return  # the Notion row exists: freeze its content so a resumed body upload lines up
    g = ctx.git
    try:
        if "detect" not in s:
            detect_and_store(s, g)
            state.save(s)
        # A failed or skipped commit (identity missing, index.lock, ...) is tried again
        # on the next close; a finished commit never is.
        if (s.get("git") or {}).get("status") in (None, "failed", "skipped"):
            s["git"] = commit_session(s, g)
            state.save(s)
        push_committed_session(s, ctx)
        hooks.emit(hooks.SESSION_COMMITTED, s=s, g=g)
        write_history(s)
    except Exception as e:  # keep the session closable whatever happens
        print(f"Detection / git step failed: {e}")


def _merge_open_cycle(s):
    """close_open_cycle, but never blocks the close: on failure keep a local copy."""
    backup = copy.deepcopy(s)
    try:
        close_open_cycle(s)
    except Exception as e:
        print(f"Could not merge the unfinished cycle ({e}); keeping a local copy instead.")
        s.clear()
        s.update(backup)
        c = s.get("cycle")
        if c:
            archive_cycle(s, c, "merge failed")
            s["cycle"] = None
            state.save(s)


def _retry_puzzles(s):
    """A Lichess failure at the end of a break is not final: try once more now."""
    changed = False
    for c in s["cycles"]:
        if "puzzles" in c:
            continue
        pz = collect_puzzles(c["break_start"], c["break_end"])
        if pz is None:
            print(f"Puzzle capture failed (Lichess) for cycle {c['n']}. "
                  "It is saved without puzzles.")
        else:
            c["puzzles"] = pz
            changed = True
    if changed:
        state.save(s)


def _report_capture_gaps(cycles):
    no_cmds = [str(n) for n, c in enumerate(cycles, 1) if not c.get("cmds")]
    no_wins = [str(n) for n, c in enumerate(cycles, 1) if not c.get("wins")]
    if no_cmds:
        print(f"Command capture failed (atuin) in cycle(s) {', '.join(no_cmds)}. "
              "They are saved without commands.")
    if no_wins:
        print(f"Window capture: no focus events in cycle(s) {', '.join(no_wins)} "
              "(is the KWin collector loaded?). They are saved without window data.")


def _write_to_notion(s):
    cycles = s["cycles"]
    if cycles and "page_id" not in s:
        _retry_puzzles(s)
        _report_capture_gaps(cycles)
    if cycles:
        log_session(s)
    for idea in s.get("ideas", []):  # each marked as synced right after it is written
        if not idea["synced"]:
            log_idea(idea, s.get("page_id"))
            idea["synced"] = True
            state.save(s)


def _print_commit_result(s, auto):
    g = s.get("git") or {}
    if g.get("status") == "committed":
        print(f"Commit {g['sha'][:7]} ({'pushed' if g.get('pushed') else 'NOT pushed'}): {g['subject']}")
        if g.get("url"):
            print(g["url"])
    elif g.get("status"):
        print(f"Git: {g['status']}" + (f" - {g['error']}" if g.get("error") else ""))
    if g.get("skipped"):
        print("Not committed: " + ", ".join(f"{x['path']} ({x['reason']})" for x in g["skipped"]))
    if auto and g.get("status") == "committed":
        notify(f"Committed {g['sha'][:7]}: {g['subject']}")


def _print_success(s, auto):
    cycles, ideas = s["cycles"], len(s.get("ideas", []))
    if not cycles:
        print(f"No finished cycle, so nothing was logged to Notion (ideas: {ideas}).")
        return
    t = session_totals(cycles)
    paused = f", paused {t['paused_min'] / 60:.2f} h" if t["paused_min"] else ""
    print(f"Logged to Notion: {len(cycles)} cycles, study {t['study_min'] / 60:.2f} h, "
          f"break {t['break_min'] / 60:.2f} h{paused}, ideas: {ideas}, "
          f"commands: {t['cmds'].get('count', 'n/a')} (failed: {t['cmds'].get('failed', 'n/a')}), "
          f"break puzzles: {t['pz'].get('count', 'n/a')} (solved: {t['pz'].get('solved', 'n/a')})")
    d = s.get("detect") or {}
    print(sc.evidence_text(d) if d else "No detection data.")
    _print_commit_result(s, auto)


def finish_session(s, auto):
    _merge_open_cycle(s)
    hooks.emit(hooks.SESSION_CLOSING, s=s)
    ctx = CloseContext.create()
    page_existed = "page_id" in s
    prepare_session(s, ctx)
    ctx.notebook_ran = bool(s["cycles"]) and not page_existed
    push_on_close(s, ctx)  # independent of Notion, also with no finished cycle
    try:
        _write_to_notion(s)
        settings.STATE_FILE.unlink(missing_ok=True)  # everything saved: the session is closed
    except Exception as e:  # not only network errors: the watcher must never die on it
        print(f"Notion write FAILED: {describe_error(e)}")
        _queue(s)
        print("Session queued: the upload is retried at login and by any 'study' command.")
        if auto:
            notify("Notion write FAILED. It will be retried.")
        return False
    _print_success(s, auto)
    if settings.KWIN_MANAGED:
        kwin_unload()
    return True


def _queue(s):
    """Move the session out of session.json so a new one can start."""
    s["queued"] = True
    state.save(s)
    settings.STATE_FILE.unlink(missing_ok=True)
    if settings.KWIN_MANAGED:
        kwin_unload()


def retry_queued():
    """Upload the queued sessions, oldest first (caller holds the upload lock).
    A rejected session moves to failed/; any other failure stops the run."""
    for path in sorted(settings.QUEUE_DIR.glob("*.json")):
        try:
            s = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        push_committed_session(s, CloseContext.create())
        try:
            _write_to_notion(s)
        except Exception as e:
            print(f"Queued upload still failing: {describe_error(e)}")
            rejected = isinstance(e, RuntimeError) or getattr(e, "code", None) == 400
            if not rejected:
                return  # temporary: try again later
            failed = settings.QUEUE_DIR.parent / "failed"
            failed.mkdir(parents=True, exist_ok=True)
            path.replace(failed / path.name)
            notify("A queued session was moved to failed/.")
            continue
        path.unlink(missing_ok=True)
        print("Uploaded a queued session to Notion.")


def stop_without_session():
    """`study stop` with no session still pushes any local commits and snapshot refs."""
    push_on_close(None, CloseContext.create())
