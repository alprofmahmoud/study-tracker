"""The git part of closing a session: commit once, push the branch, remember the result."""
import json
import time
from dataclasses import dataclass
from datetime import datetime

import study_git as sg

from .. import held, hooks, settings, state
from ..cycles import session_totals
from ..desktop import notify
from ..settings import cfg, git_settings


# ---------- commit ----------

def commit_context(s, staged, d):
    """Fields available to the commit message templates (courses.toml [git])."""
    totals = session_totals(s["cycles"])
    start = datetime.fromtimestamp(s["cycles"][0]["start"]).astimezone()
    ctx = {
        "course_id": d.get("course") or "Study", "course_name": d.get("name") or "",
        "track": d.get("track") or "", "unit": d.get("unit") or "",
        "units": d.get("unit_text") or "", "topic": d.get("topic") or "",
        "resources": "; ".join(r["name"] for r in (d.get("resources") or [])[:3]),
        "session_min": totals["study_min"],
        "session_hours": round(totals["study_min"] / 60, 2), "cycles": len(s["cycles"]),
        "date": f"{start:%Y-%m-%d}", "time": f"{start:%H:%M}",
    }

    def course_of(path):
        hit = cfg().detect_path(path)
        return hit["course"] if hit else None

    ctx.update(sg.files_vars(staged, course_of))
    # Only meaningful when files of ANOTHER course changed too; otherwise empty so the
    # "Also touched" line disappears from the message.
    others = [c for c in ctx["courses_touched"].split(", ") if c and c != d.get("course")]
    ctx["courses_touched"] = ", ".join(others)
    return ctx


def commit_session(s, g):
    """Stage everything (minus private / huge files) and commit once. Returns the info
    dict stored in s["git"]. Never raises."""
    if not g["enabled"]:
        return {"status": "disabled"}
    work = g["work_dir"]
    if not sg.is_repo(work):
        return {"status": "skipped", "error": f"{work} is not a git repo (run study-init.sh)"}
    try:
        staged, skipped = sg.stage_all(work, g)
        if not staged:
            return {"status": "nothing", "skipped": skipped}
        subject, message = sg.build_message(g, commit_context(s, staged, s["detect"]))
        sha = sg.commit(work, message)
    except sg.GitError as e:
        return {"status": "failed", "error": str(e)}
    return {"status": "committed", "sha": sha, "subject": subject, "message": message,
            "files": staged[:200], "files_count": len(staged),
            "ins": sum(f["ins"] for f in staged), "del": sum(f["del"] for f in staged),
            "skipped": skipped, "pushed": False}


# ---------- push ----------

def push_current_branch(g):
    """Push the current branch when it has commits the remote lacks.
    Returns (state, text); state: ok | nothing | off | no_remote | no_branch | failed.
    Never raises."""
    if not g["enabled"]:
        return "off", "git is disabled"
    if not g["push"]:
        return "off", "push is off"
    work = g["work_dir"]
    try:
        if not sg.is_repo(work):
            return "off", f"{work} is not a git repo"
        if sg.remote_url(work, g["remote"]) is None:
            return "no_remote", (f"no remote named '{g['remote']}' "
                                 f"(git remote add {g['remote']} git@github.com:USER/REPO.git)")
        ahead = sg.unpushed(work, g["remote"])
        if not ahead["branch"]:
            return "no_branch", "Nothing to push (no commit yet, or HEAD is detached)."
        if ahead["ahead"] == 0:
            return "nothing", ""
        sg.push(work, g["remote"])
        return "ok", f"Pushed {ahead['ahead']} commit(s) to {g['remote']}/{ahead['branch']}."
    except Exception as e:  # a new step must never break the close (GitError included)
        return "failed", str(e)


@dataclass
class CloseContext:
    """Per-close state, so one close never pushes, prints or notifies twice."""
    git: dict
    notebook_ran: bool = False   # the snapshot notebook was already pushed by prepare_session
    _push: tuple = None
    _reported: bool = False

    @classmethod
    def create(cls):
        return cls(git_settings())

    def branch_push(self):
        if self._push is None:
            self._push = push_current_branch(self.git)
        return self._push

    def report_push(self, state_name, text):
        if self._reported:
            return
        self._reported = True
        if state_name in ("ok", "no_branch"):
            print(text)
        elif state_name == "no_remote":
            print(f"No remote is set, so nothing was pushed (everything stays local): {text}")
        elif state_name == "failed":
            print(f"Push FAILED (retried at the next stop): {text}")
            notify("Commits NOT pushed: " + text[:120])


def push_committed_session(s, ctx):
    """Push (retried on every close until it works) and build the GitHub link. The link
    is set even if the push failed: it works after the next push."""
    info = s.get("git") or {}
    if info.get("status") != "committed":
        return
    if "url" not in info:
        info["url"] = sg.commit_url(ctx.git, ctx.git["work_dir"], info["sha"])
    if not info.get("pushed"):
        result, text = ctx.branch_push()
        ctx.report_push(result, text)
        if result in ("ok", "nothing"):
            info["pushed"] = True  # the branch is on the remote, so this commit is too
            info.pop("push_error", None)
        elif result in ("no_remote", "failed"):
            info["push_error"] = text
    state.save(s)


def push_on_close(s, ctx):
    """Runs on EVERY stop, independent of Notion and of finished cycles. `s` is the
    session, or None when there is none. Never raises."""
    try:
        held.upload_all(ctx.git)
        result, text = ctx.branch_push()
        ctx.report_push(result, text)
        if s is not None:
            _remember_push_result(s, result, text)
        hooks.emit(hooks.CLOSE_PUSH, s=s, g=ctx.git, state=result, ctx=ctx)
    except Exception as e:
        print(f"Push step failed: {e}")


def _remember_push_result(s, result, text):
    info = s.get("git")
    if result in ("failed", "no_remote"):
        s.setdefault("git", {})["push_error"] = text  # shown in Notion, retried next close
    elif result in ("ok", "nothing") and info:
        info.pop("push_error", None)
        if info.get("status") == "committed":
            info["pushed"] = True
    state.save(s)


# ---------- history ----------

HISTORY_GIT_KEYS = ("status", "sha", "url", "subject", "files_count", "ins", "del",
                    "pushed", "error", "push_error", "skipped")


def write_history(s):
    """Small local record of how the session was detected, for `study explain`."""
    try:
        settings.HISTORY_DIR.mkdir(parents=True, exist_ok=True)
        g = s.get("git") or {}
        rec = {"start": s["start"], "closed": time.time(), "detect": s.get("detect"),
               "git": {k: g.get(k) for k in HISTORY_GIT_KEYS if k in g}}
        (settings.HISTORY_DIR / f"{int(s['start'])}.json").write_text(
            json.dumps(rec, indent=2, ensure_ascii=False))
        for old in sorted(settings.HISTORY_DIR.glob("*.json"))[:-settings.MAX_HISTORY]:
            old.unlink(missing_ok=True)
    except OSError:
        pass
