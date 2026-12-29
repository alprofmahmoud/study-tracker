"""The closing pipeline, in two steps.

close_session (state lock held, local work only): merge the unfinished cycle, detect the
course, commit, and move the session to queue/. A new session can start right after.

upload_closed (no state lock, upload lock only): push, snapshots, Lichess, Notion. The
queue file is removed only when Notion has everything, so an interrupted upload is
retried at login, by `study check` and by `study stop`.
"""
import copy
import json
import urllib.error
from datetime import datetime

import study_courses as sc

from .. import held, hooks, settings, state
from ..capture.puzzles import collect_puzzles
from ..cycles import session_totals
from ..desktop import kwin_unload, notify
from ..detection import detect_and_store
from ..errlog import log_exception
from ..models import Session
from ..notion.client import describe_error
from ..notion.ideas import log_idea
from ..notion.logbook import log_session
from ..settings import git_settings, notion_opt
from .git_steps import (CloseContext, commit_session, push_committed_session,
                        push_on_close, write_history)
from .open_cycle import archive_cycle, close_open_cycle


def _commit_locally(s, g):
    """Decide the course and commit. A failure never blocks the close (it is shown in
    the Notion row instead). No network here."""
    if not s["cycles"] or "page_id" in s:
        return  # the Notion row exists: freeze its content so a resumed body upload lines up
    try:
        if "detect" not in s:
            detect_and_store(s, g)
            state.save(s)
        # A failed or skipped commit (identity missing, index.lock, ...) is tried again
        # on the next close; a finished commit never is.
        if (s.get("git") or {}).get("status") in (None, "failed", "skipped"):
            s["git"] = commit_session(s, g)
            state.save(s)
        write_history(s)
    except Exception as e:  # keep the session closable whatever happens
        log_exception("detect / commit")
        print(f"Detection / git step failed: {e}")


def _merge_open_cycle(s):
    """close_open_cycle, but never blocks the close: on failure keep a local copy."""
    backup = copy.deepcopy(s)
    try:
        close_open_cycle(s)
    except Exception as e:
        log_exception("merge open cycle")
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


def _save_locally(s):
    """Notion is off: keep the whole session and append the parked ideas to a file."""
    settings.SESSIONS_DIR.mkdir(parents=True, exist_ok=True)
    state.write_json_atomic(settings.SESSIONS_DIR / f"{int(s['start'])}.json", s)
    with open(settings.IDEAS_FILE, "a", encoding="utf-8") as f:
        for idea in s.get("ideas", []):
            if not idea["synced"]:
                when = datetime.fromtimestamp(idea["ts"])
                f.write(f"- [ ] {when:%Y-%m-%d %H:%M} {idea['text']}\n")
                idea["synced"] = True


def _write_to_notion(s):
    cycles = s["cycles"]
    if cycles and "page_id" not in s:
        _retry_puzzles(s)
        _report_capture_gaps(cycles)
    if s.get("local_only"):
        return _save_locally(s)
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
    local = s.get("local_only")
    if not cycles:
        print(f"No finished cycle, so no session was logged (ideas: {ideas}).")
        return
    t = session_totals(cycles)
    paused = f", paused {t['paused_min'] / 60:.2f} h" if t["paused_min"] else ""
    where = f"Saved locally in {settings.SESSIONS_DIR}" if local else "Logged to Notion"
    print(f"{where}: {len(cycles)} cycles, study {t['study_min'] / 60:.2f} h, "
          f"break {t['break_min'] / 60:.2f} h{paused}, ideas: {ideas}, "
          f"commands: {t['cmds'].get('count', 'n/a')} (failed: {t['cmds'].get('failed', 'n/a')}), "
          f"break puzzles: {t['pz'].get('count', 'n/a')} (solved: {t['pz'].get('solved', 'n/a')})")
    d = s.get("detect") or {}
    print(sc.evidence_text(d) if d else "No detection data.")
    _print_commit_result(s, auto)


def close_session(s: Session):
    """Step 1 (caller holds the state lock). Returns the queue file of the session."""
    _merge_open_cycle(s)
    hooks.emit(hooks.SESSION_CLOSING, s=s)
    g = git_settings()
    _commit_locally(s, g)
    held.commit_all(g)
    s["queued"] = True
    s["local_only"] = not notion_opt("enabled")
    state.save(s)
    settings.STATE_FILE.unlink(missing_ok=True)
    if settings.opt("kwin_managed"):
        kwin_unload()  # here, never later: a new session may load it right after
    return state.queue_path(s)


def _push_session(s):
    """Everything git sends for this session. A failure is shown, never raised."""
    ctx = CloseContext.create()
    try:
        push_committed_session(s, ctx)
        if s["cycles"] and "page_id" not in s:
            hooks.emit(hooks.SESSION_COMMITTED, s=s, g=ctx.git)
            ctx.notebook_ran = True
    except Exception as e:
        log_exception("push session")
        print(f"Push step failed: {e}")
    push_on_close(s, ctx)  # independent of Notion, also with no finished cycle
    if "detect" in s:
        write_history(s)  # now with the push result


def _is_rejected(e, s):
    """True when retrying THIS session cannot help, so it must not block the queue.
    Token, network, rate limit, server and configuration problems are retried."""
    if isinstance(e, urllib.error.HTTPError):
        if e.code == 404 and "/blocks/" in (e.filename or ""):
            # its page was deleted: `study retry-failed` creates a new one
            for key in ("page_id", "body_sent", "create_tried"):
                s.pop(key, None)
            state.save(s)
            return True
        return e.code == 400
    return isinstance(e, (RuntimeError, KeyError, TypeError))


def _upload(path):
    """Upload one queue file (upload lock held). Returns (result, session), result being
    "done", "retry" or "rejected"."""
    s = json.loads(path.read_text())
    _push_session(s)
    try:
        _write_to_notion(s)
    except Exception as e:  # not only network errors: the watcher must never die on it
        log_exception("notion write")
        print(f"Notion write FAILED: {describe_error(e)}")
        return ("rejected" if _is_rejected(e, s) else "retry"), s
    path.unlink(missing_ok=True)
    return "done", s


def upload_closed(path, auto):
    """Step 2 for the session just closed. Call WITHOUT the state lock. Waits for a
    running upload, prints the result. False when it stays queued."""
    with state.upload_lock(wait=True):
        if not path.exists():
            print("Already uploaded by another 'study' process.")
            return True
        try:
            result, s = _upload(path)
        except Exception as e:  # the queue file stays
            log_exception("upload")
            print(f"Upload failed: {e}")
            result = "retry"
    if result == "done":
        _print_success(s, auto)
        return True
    print("Session queued: the upload is retried at login and by 'study stop' / 'study check'.")
    if auto:
        notify("Notion write FAILED. It will be retried.")
    return False


def retry_queued():
    """Upload the queued sessions, oldest first (caller holds the upload lock).
    A rejected session moves to failed/; any other failure stops the run."""
    for path in sorted(settings.QUEUE_DIR.glob("*.json")):
        try:
            # queued while Notion was on: waits until it is on again
            if not notion_opt("enabled") and not json.loads(path.read_text()).get("local_only"):
                continue
            result, _ = _upload(path)
        except (OSError, ValueError):
            continue  # unreadable file: leave it, try the next
        if result == "done":
            print("Processed a queued session.")
        if result == "retry":
            return
        if result == "rejected":
            failed = settings.FAILED_DIR
            failed.mkdir(parents=True, exist_ok=True)
            path.replace(failed / path.name)
            notify("A queued session was moved to failed/.")


def requeue_failed():
    """Move every rejected session back to the queue (caller holds the upload lock).
    Returns how many were moved."""
    files = sorted(settings.FAILED_DIR.glob("*.json"))
    if files:
        settings.QUEUE_DIR.mkdir(parents=True, exist_ok=True)
    for path in files:
        path.replace(settings.QUEUE_DIR / path.name)
    return len(files)


def commit_without_session():
    """`study stop` with no session, step 1 (state lock held)."""
    held.commit_all(git_settings())


def push_without_session():
    """Step 2: push any local commits and snapshot refs (no state lock)."""
    push_on_close(None, CloseContext.create())
