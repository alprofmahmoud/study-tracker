"""Course progress held off the main branch.

The progress folder of a held course is listed in .git/info/exclude, so it never
reaches the current branch. It is committed to a branch named after the course with
a temporary index: no checkout, so the files stay on disk and `study where` works.
"""
import os
import tempfile
from pathlib import Path

import study_courses as sc
import study_git as sg

from .settings import cfg

MARK = "# study-held: "


class HeldError(Exception):
    pass


def _git(work, *args, env=None, input=None, timeout=60):
    return sg.check(sg.run(list(args), work, timeout=timeout, env=env, input=input),
                    f"git {args[0]}").stdout.strip()


def _rev(work, ref):
    r = sg.run(["rev-parse", "--verify", "-q", ref], work, timeout=10)
    return r.stdout.strip() if r.returncode == 0 else None


def _exclude_file(work):
    return Path(work) / _git(work, "rev-parse", "--git-path", "info/exclude")


def _lines(work):
    path = _exclude_file(work)
    return path.read_text(encoding="utf-8").splitlines() if path.exists() else []


def held_ids(work):
    return [x[len(MARK):] for x in _lines(work) if x.startswith(MARK)]


def hold(work, cid, rel):
    if cid in held_ids(work):
        return
    path = _exclude_file(work)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join([*_lines(work), MARK + cid, f"/{rel}/"]) + "\n", encoding="utf-8")


def release(work, cid):
    lines = _lines(work)
    if MARK + cid in lines:
        i = lines.index(MARK + cid)
        del lines[i:i + 2]
        _exclude_file(work).write_text("".join(x + "\n" for x in lines), encoding="utf-8")


def progress_rel(g, cid):
    """The progress folder of the course, relative to the work folder."""
    folder = sc.progress_folder(cfg(), g["work_dir"], cid)
    if not folder:
        raise HeldError(f"{cid}: progress_dir is not a relative path inside the course folder.")
    return folder.relative_to(g["work_dir"]).as_posix()


def check_can_hold(g, cid):
    work = g["work_dir"]
    if sg.run(["check-ref-format", "--branch", cid], work, timeout=10).returncode != 0:
        raise HeldError(f"'{cid}' cannot be used as a branch name.")
    if sg.run(["symbolic-ref", "--short", "-q", "HEAD"], work, timeout=10).stdout.strip() == cid:
        raise HeldError(f"You are on branch '{cid}'. Switch back first: git switch main")
    rel = progress_rel(g, cid)
    if sg.tracked_under(work, rel):
        raise HeldError(f"{rel} is already committed on the current branch, so it cannot be held.")
    return rel


def commit_part(g, cid):
    """Commit new / changed progress files to the course branch. Never deletes files
    from the branch. Returns (sha or None, files, skipped)."""
    work = g["work_dir"]
    rel = check_can_hold(g, cid)
    if not (work / rel).is_dir():
        raise HeldError(f"the folder {work / rel} does not exist.")
    # Held first: even when every file is filtered out, later files must not
    # reach the current branch.
    hold(work, cid, rel)
    if not any(p.is_file() for p in (work / rel).rglob("*")):
        return None, [], []
    ref = f"refs/heads/{cid}"
    old = _rev(work, ref)
    remote_tip = _rev(work, f"refs/remotes/{g['remote']}/{cid}")
    parent = old or remote_tip or _rev(work, "HEAD")
    with tempfile.TemporaryDirectory() as tmp:
        env = {"GIT_INDEX_FILE": os.path.join(tmp, "index")}
        if parent:
            _git(work, "read-tree", parent, env=env)
        _git(work, "--literal-pathspecs", "add", "-f", "--ignore-removal", "--", rel, env=env)
        base = [parent] if parent else []
        names = _git(work, "diff", "--cached", "--name-only", "--no-renames", "-z", *base,
                     env=env).split("\0")
        names = [n for n in names if n]
        skip = sg.filter_paths(work, g, names)
        for p in skip:
            if parent:
                _git(work, "--literal-pathspecs", "reset", "-q", parent, "--", p, env=env)
            else:
                _git(work, "--literal-pathspecs", "rm", "--cached", "-q", "--", p, env=env)
        files = [n for n in names if n not in skip]
        skipped = [{"path": p, "reason": why} for p, why in skip.items()]
        sha = None
        if files:
            tree = _git(work, "write-tree", env=env)
            log = _git(work, "log", "--format=%s", parent) if parent else ""
            part = sum(x.startswith(f"progress({cid}): part ") for x in log.splitlines()) + 1
            short = ", ".join(Path(f).name for f in files[:3])
            if len(files) > 3:
                short += f" (+{len(files) - 3} more)"
            message = f"progress({cid}): part {part} - {short}\n\n" + "\n".join(files) + "\n"
            args = ["commit-tree", tree, *(["-p", parent] if parent else []), "-F", "-"]
            sha = _git(work, *args, input=message)
            _git(work, "update-ref", ref, sha, old or "")
    return sha, files, skipped


def push_branch(g, cid):
    """Push the course branch when the remote lacks commits. Returns (state, text)."""
    work, remote = g["work_dir"], g["remote"]
    tip = _rev(work, f"refs/heads/{cid}")
    if not g["push"] or not tip or sg.remote_url(work, remote) is None:
        return "off", ""
    if _rev(work, f"refs/remotes/{remote}/{cid}") == tip:
        return "nothing", ""
    try:
        _git(work, "push", remote, f"refs/heads/{cid}:refs/heads/{cid}", env=sg.ssh_env(work), timeout=90)
    except sg.GitError as e:
        return "failed", str(e)
    return "ok", f"Pushed branch {cid} to {remote}."


def _commit_and_report(g, cid):
    sha, files, skipped = commit_part(g, cid)
    for x in skipped:
        print(f"  not committed: {x['path']} ({x['reason']})")
    if sha:
        print(f"Committed {sha[:7]} to branch {cid}: {len(files)} file(s).")
    return sha


def _push_and_report(g, cid):
    state, text = push_branch(g, cid)
    if state == "failed":
        print(f"Push FAILED (retried at the next stop): {text}")
    elif text:
        print(text)
    return state


def upload(g, cid):
    """commit_part + push, with the printed report."""
    sha = _commit_and_report(g, cid)
    return sha, _push_and_report(g, cid)


def _each_held(g, action, what):
    """Run action(g, cid) for every held course. Never raises."""
    if not g["enabled"] or not sg.is_repo(g["work_dir"]):
        return
    try:
        ids = held_ids(g["work_dir"])
    except Exception as e:
        print(f"Held courses check failed: {e}")
        return
    for cid in ids:
        try:
            action(g, cid)
        except Exception as e:
            print(f"Progress {what} of {cid} failed: {e}")


def commit_all(g):
    """Local only: safe under the state lock."""
    _each_held(g, _commit_and_report, "commit")


def push_all(g):
    """Network: call without the state lock."""
    _each_held(g, _push_and_report, "push")


def upload_all(g):
    commit_all(g)
    push_all(g)
