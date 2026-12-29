"""Optional feature: work-folder snapshots as hidden git refs (needs study_snap.py).

Without study_snap.py this module registers nothing and the tool works unchanged.
It reaches the core only through hooks and the command registry.
"""
import study_git as sg

from .. import hooks
from ..desktop import notify
from ..privacy import is_sensitive
from ..registry import command
from ..settings import git_settings
from ..state import load, save, state_lock

try:
    import study_snap as ss
except ImportError:
    ss = None


# ---------- helpers ----------

def _repo_web_url(g):
    try:
        return sg.repo_web_url(g, sg.remote_url(g["work_dir"], g["remote"]))
    except sg.GitError:
        return None


def _ready(g):
    return bool(g["enabled"] and ss.settings()["enabled"] and sg.is_repo(g["work_dir"]))


def _take(s, g, kind, message=""):
    """The caller holds the state lock. Returns the record, or None (nothing changed)."""
    c = s.get("cycle")
    # no link for a snapshot that stays on this machine
    rec = ss.add(s, g["work_dir"], message, c["n"] if c else len(s["cycles"]), kind,
                 _repo_web_url(g) if ss.settings()["push"] else None)
    if rec:
        save(s)
    return rec


def _skip_filter(work, names):
    """Snapshots follow the SAME rules as the session commit (private names,
    max_file_mb, secret scan from [git])."""
    return sg.filter_paths(work, git_settings(), names)


# ---------- hook listeners ----------

def on_study_part_ended(start):
    """Automatic snapshot at the end of a study part (outside the lock: it locks itself)."""
    g = git_settings()
    if not (_ready(g) and ss.settings()["auto"]):
        return
    with state_lock():
        s = load()
        if s and s["start"] == start:
            _take(s, g, "auto")


def on_open_cycle_merged(s, from_n, into_n):
    """Snapshots taken in the unfinished part now belong to the cycle it was merged into;
    the final snapshot of that cycle is resumable through s["snap_pending"]."""
    for r in s.get("snaps", []):
        if r.get("cycle") == from_n:
            r["cycle"] = into_n
    s["snap_pending"] = True


def on_session_closing(s):
    """Final automatic snapshot for a merged / converted cycle (state lock is held). A
    failure keeps the flag, so the next stop tries again."""
    if not s.get("snap_pending"):
        return
    g = git_settings()
    if _ready(g) and ss.settings()["auto"]:
        _take(s, g, "auto")
    s.pop("snap_pending", None)
    save(s)


def on_session_committed(s, g):
    """With the session push: fill in the snapshot links and push refs/study/*."""
    if not s.get("snaps"):
        return
    if g["push"] and ss.settings()["push"]:
        ss.fill_urls(s, _repo_web_url(g))
        err = ss.push(s, g["work_dir"], g["remote"])
        if err:
            notify("Snapshots NOT pushed: " + err[:120])
    save(s)


def on_close_push(s, g, state, ctx):
    """Every stop: push snapshot refs. With a notebook that still has unpushed snapshots
    the normal step does it; otherwise ss.push_all pushes them without any notebook."""
    if not g["push"] or state in ("no_remote", "off"):
        return
    snaps = (s or {}).get("snaps") or []
    if snaps:
        if s.get("snaps_pushed") == len(snaps) or ctx.notebook_ran:
            return  # already covered by the notebook push
        on_session_committed(s, g)
        return
    err = ss.push_all(g["work_dir"], g["remote"])
    if err:
        print(f"Snapshots NOT pushed (retried at the next stop): {err[:200]}")
        notify("Snapshots NOT pushed: " + err[:120])


def on_snapshot_blocks(s):
    """All snapshots as one list (study_snap builds them per cycle, with a heading)."""
    return [b for n in sorted({r.get("cycle") for r in s.get("snaps", [])})
            for b in ss.notion_blocks(s, n) if b["type"] == "paragraph"]


# ---------- commands ----------

def _configure_snap(p):
    p.add_argument("message", nargs="*")
    p.add_argument("-p", "--push", action="store_true", help="push it now, so the link opens")


def cmd_snap(args):
    g = git_settings()
    if not _ready(g):
        print("Snapshots are off, or the work folder is not a git repo.")
        return
    text = " ".join(args.message).strip()
    if text and is_sensitive(text):
        print("The description looks sensitive (token / password ...), so it is not used.")
        text = ""
    with state_lock():
        s = load()
        if not s:
            print("No active session.")
            return
        try:
            rec = _take(s, g, "manual", text)
        except ss.SnapError as e:
            print(f"Snapshot failed: {e}")
            return
        if args.push:
            err = ss.push(s, g["work_dir"], g["remote"])
            if not err:
                ss.fill_urls(s, _repo_web_url(g))
            save(s)
            print("Pushed." if not err else f"Push failed: {err}")
    print(f"Snapshot #{rec['seq']:03d} (cycle {rec['cycle']})  {rec['sha'][:7]}")
    if rec.get("url"):
        print(rec["url"])
    if not args.push:
        print("Saved locally. It is pushed when the session closes."
              if ss.settings()["push"] else
              "Saved locally only ([snap] push = false). To upload it: study snap --push")


def _configure_snaps(p):
    p.add_argument("-n", type=int, default=20, help="how many (default 20)")


def cmd_snaps(args):
    g = git_settings()
    if not _ready(g):
        print("Snapshots are off, or the work folder is not a git repo.")
        return
    base = _repo_web_url(g)
    try:
        rows = ss.list_all(g["work_dir"], args.n)
    except ss.SnapError as e:
        print(f"Could not list snapshots: {e}")
        return
    if not rows:
        print("No snapshots yet.")
    elif base and not ss.settings()["push"]:
        print("[snap] push = false: a link works only if that snapshot was pushed.")
    for r in rows:
        print(f"{r['date']}  {r['sha'][:7]}  {r['message']}")
        if base:
            print(f"    {base}/commit/{r['sha']}")


# ---------- registration (only when study_snap.py exists) ----------

def register():
    ss.set_skip(_skip_filter)
    hooks.on(hooks.STUDY_PART_ENDED, on_study_part_ended)
    hooks.on(hooks.OPEN_CYCLE_MERGED, on_open_cycle_merged)
    hooks.on(hooks.SESSION_CLOSING, on_session_closing)
    hooks.on(hooks.SESSION_COMMITTED, on_session_committed)
    hooks.on(hooks.CLOSE_PUSH, on_close_push)
    hooks.on(hooks.SNAPSHOT_BLOCKS, on_snapshot_blocks)
    command("snap", help="snapshot the work folder now (optional description)",
            configure=_configure_snap, group="snapshots")(cmd_snap)
    command("snaps", help="list every snapshot with its link",
            configure=_configure_snaps, group="snapshots")(cmd_snaps)


if ss is not None:
    register()
