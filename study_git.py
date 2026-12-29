#!/usr/bin/env python3
"""study_git: one commit per study session on the work folder, plus the GitHub link.

Used by `study` when a session closes. Everything here is safe to run in the
background: git never asks questions (no password / passphrase prompt) and every
call has a timeout. Settings come from the [git] table of courses.toml.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

from study_courses import render
from study_gitproc import GitProcessError, batch_ssh_env, run_git

DEFAULTS = {
    "enabled": True,
    "work_dir": "~/Documents/CyberWork",
    "remote": "origin",
    "push": True,
    "repo_url": "",
    "max_file_mb": 5,
    "max_subject": 100,
    "subject_sep": " · ",
    "subject": ["{course_id}", "{unit}", "{topic}", "{files_short}"],
    "body": ["Files ({files_count}): {files}",
             "Lines: +{insertions} -{deletions}",
             "Session: {session_hours} h, {cycles} cycles",
             "Resources: {resources}"],
    "vars": {},
    "host_alias": {},
    # Content scan for tokens / private keys. Turn it off, or exempt paths
    # (regex) such as security notes that contain example keys.
    "secret_scan": True,
    "secret_allow": [],
    # files that must never be committed by the tool (regex on the path)
    "never_commit": [
        r"(^|/)\.env(\..*)?$",
        r"(^|/)id_(rsa|ed25519|ecdsa|dsa)$",
        r"\.(pem|key|p12|pfx|kdbx|gpg)$",
        r"(^|/)credentials(\.json)?$",
        r"(^|/)\.netrc$",
    ],
}

# Lines that look like a real secret. A file containing one is NOT committed.
SECRET_LINE_RE = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----|ghp_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}"
    r"|ntn_[A-Za-z0-9]{20,}|secret_[A-Za-z0-9]{30,}|AKIA[0-9A-Z]{16}|sk-[A-Za-z0-9_\-]{30,}"
    r"|xox[abprs]-[A-Za-z0-9\-]{10,}|lip_[A-Za-z0-9]{12,}"
    r"|AIza[0-9A-Za-z_\-]{35}"                              # Google API key
    r"|(?:sk|rk)_(?:live|test)_[0-9A-Za-z]{20,}"            # Stripe
    r"|(?i:aws_secret_access_key)['\"]?\s*[=:]\s*['\"]?[A-Za-z0-9/+=]{40}"
    r"|eyJ[A-Za-z0-9_\-]{10,}\.eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}"   # JWT
)

WEB_HOSTS = {"github.com"}


class GitError(Exception):
    pass


def settings(raw):
    g = {**DEFAULTS, **(raw or {})}
    g["work_dir"] = Path(os.path.expanduser(str(g["work_dir"])))
    # A single string in courses.toml is accepted where a list is expected
    for key in ("subject", "body", "never_commit", "secret_allow"):
        if isinstance(g[key], str):
            g[key] = [g[key]]
    return g


def run(args, cwd, timeout=30, input=None, env=None):
    try:
        return run_git(args, cwd, timeout=timeout, input=input, env=env)
    except GitProcessError as e:
        raise GitError(str(e)) from e


def mask_url(text):
    """Hide the user / token part of URLs before showing or storing a text."""
    return re.sub(r"://[^/\s'\"]+@", "://***@", text or "")


def check(r, what):
    if r.returncode != 0:
        msg = mask_url(r.stderr.strip() or r.stdout.strip() or f"exit {r.returncode}")
        raise GitError(f"{what}: {msg[-400:]}")
    return r


def is_repo(work):
    # The folder must be the TOP of its own repo. Without this check a work
    # folder inside another repo (a dotfiles repo in $HOME, say) would be
    # committed into that other repo.
    work = Path(work)
    if not work.is_dir():
        return False
    try:
        r = run(["rev-parse", "--show-toplevel"], work, timeout=10)
    except GitError:
        return False
    return r.returncode == 0 and os.path.realpath(r.stdout.strip()) == os.path.realpath(work)


def has_head(work):
    return run(["rev-parse", "--verify", "-q", "HEAD"], work, timeout=10).returncode == 0


def status(work):
    """Changed files (staged, unstaged and untracked) as [{"status", "path"}]."""
    r = check(run(["status", "--porcelain=v1", "-z", "-uall"], work, timeout=60), "git status")
    parts = r.stdout.split("\0")
    out, i = [], 0
    while i < len(parts):
        e = parts[i]
        i += 1
        if len(e) < 4:
            continue
        xy, path = e[:2], e[3:]
        if xy[0] in "RC":
            i += 1  # porcelain -z lists the old name as an extra entry
        out.append({"status": xy.strip() or "?", "path": path})
    return out


def _unstage(work, path):
    """Take one file out of the index. Raises GitError when git refuses, so a
    private file can never stay staged and be committed."""
    args = (["restore", "--staged"] if has_head(work)
            else ["rm", "--cached", "-q", "--ignore-unmatch"])
    check(run(["--literal-pathspecs", *args, "--", path], work, timeout=30),
          f"could not unstage {path}")


def compile_rules(g):
    """(never_commit, secret_allow) compiled. GitError on a bad value in [git]."""
    out = []
    for key in ("never_commit", "secret_allow"):
        try:
            out.append([re.compile(p, re.IGNORECASE) for p in g[key]])
        except (re.error, TypeError) as e:
            raise GitError(f"[git] {key} in courses.toml: bad regex ({e})") from e
    try:
        float(g["max_file_mb"])
    except (TypeError, ValueError) as e:
        raise GitError("[git] max_file_mb in courses.toml must be a number") from e
    return out


def unfinished_operation(work):
    """What blocks an automatic commit (conflict, merge, rebase, ...), or None."""
    if check(run(["ls-files", "-u"], work, timeout=30), "git ls-files").stdout.strip():
        return "there are unresolved merge conflicts"
    for name, what in (("MERGE_HEAD", "a merge"), ("rebase-merge", "a rebase"),
                       ("rebase-apply", "a rebase / am"), ("CHERRY_PICK_HEAD", "a cherry-pick"),
                       ("REVERT_HEAD", "a revert")):
        path = check(run(["rev-parse", "--git-path", name], work, timeout=10),
                     "git rev-parse").stdout.strip()
        if (Path(work) / path).exists():
            return f"{what} is in progress"
    return None


def _skip_by_name_or_size(work, g, names, never):
    skip = {}
    limit = float(g["max_file_mb"]) * 1024 * 1024
    for p in names:
        if any(rx.search(p) for rx in never):
            skip[p] = "private file name"
            continue
        try:
            if (Path(work) / p).stat().st_size > limit:
                skip[p] = f"larger than {g['max_file_mb']} MB"
        except OSError:
            pass  # deleted file
    return skip


def _has_secret(path, limit):
    """The file is read from disk (right after "git add -A" it equals the staged
    version). Reading the file instead of parsing "git diff" output keeps this
    correct for names with spaces, quotes or non-ASCII letters."""
    try:
        with open(path, "rb") as f:
            raw = f.read(limit + 1)
    except OSError:
        return False  # deleted file: nothing new to leak
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        encoding = "utf-16"  # text with a byte order mark: full of NUL bytes, not binary
    elif b"\0" in raw[:8000]:
        return False  # binary file: not scanned
    else:
        encoding = "utf-8"
    return bool(SECRET_LINE_RE.search(raw.decode(encoding, errors="replace")))


def filter_paths(work, g, names):
    """The rules of what must never be committed, as one function: private file
    names, files over max_file_mb, text files that contain a secret-looking string.
    names = paths relative to work. Returns {path: reason}. Also used (through a
    hook) to filter snapshots, so both follow the same rules."""
    never, allow = compile_rules(g)
    skip = _skip_by_name_or_size(work, g, names, never)
    if not g["secret_scan"]:
        return skip
    limit = int(float(g["max_file_mb"]) * 1024 * 1024)
    for p in names:
        if p in skip or any(rx.search(p) for rx in allow):
            continue
        if _has_secret(Path(work) / p, limit):
            skip[p] = "looks like it contains a secret"
    return skip


def stage_all(work, g, path=None):
    """git add -A, then take out what must not be committed.
    With path (a course folder, for add-course) ONLY that path is staged and
    looked at: other things already staged by the user are left alone and are
    not reported.
    Returns (staged, skipped): staged = [{"status","path","ins","del"}],
    skipped = [{"path","reason"}]."""
    # Both checks run BEFORE "git add": it marks conflicts as resolved, and a bad
    # rule found later would leave private files staged.
    compile_rules(g)
    blocked = unfinished_operation(work)
    if blocked:
        raise GitError(f"not committing: {blocked}. Finish or abort it; the changes go "
                       "into the next session commit")
    if path:
        lit, spec = ["--literal-pathspecs"], ["--", path]
        check(run([*lit, "add", "--", path], work, timeout=120), "git add")
    else:
        lit, spec = [], []
        check(run(["add", "-A"], work, timeout=120), "git add")
    names = [n for n in check(run([*lit, "diff", "--cached", "--name-only", "--no-renames", "-z",
                                   *spec], work, timeout=60), "git diff").stdout.split("\0") if n]
    skip = filter_paths(work, g, names)
    for p in skip:
        _unstage(work, p)
    ns = check(run([*lit, "diff", "--cached", "--name-status", "--no-renames", "-z", *spec],
                   work, timeout=60), "git diff").stdout.split("\0")
    kinds = {ns[i + 1]: ns[i] for i in range(0, len(ns) - 1, 2)}
    nums = {}
    for rec in check(run([*lit, "diff", "--cached", "--numstat", "--no-renames", "-z", *spec],
                         work, timeout=60), "git diff").stdout.split("\0"):
        a = rec.split("\t", 2)
        if len(a) == 3:
            nums[a[2]] = (int(a[0]) if a[0].isdigit() else 0, int(a[1]) if a[1].isdigit() else 0)
    staged = [{"status": kinds[p], "path": p, "ins": nums.get(p, (0, 0))[0],
               "del": nums.get(p, (0, 0))[1]} for p in sorted(kinds)]
    return staged, [{"path": p, "reason": why} for p, why in sorted(skip.items())]


def files_vars(staged, course_of=None):
    """Template fields about the staged files."""
    paths = [f["path"] for f in staged]
    n = len(paths)
    files = ", ".join(paths[:12]) + (f" +{n - 12} more" if n > 12 else "")
    base = [p.rsplit("/", 1)[-1] for p in paths]
    short = ", ".join(base[:2]) + (f" +{n - 2}" if n > 2 else "")
    touched = sorted({course_of(p) for p in paths if course_of and course_of(p)})
    return {"files": files, "files_short": short, "files_count": n,
            "insertions": sum(f["ins"] for f in staged),
            "deletions": sum(f["del"] for f in staged),
            "courses_touched": ", ".join(touched)}


def build_message(g, ctx):
    """Returns (subject, full_message)."""
    ctx = dict(ctx)
    for k, tpl in (g.get("vars") or {}).items():   # user variables, one pass
        ctx[k] = render(str(tpl), ctx)
    parts = [render(t, ctx).strip() for t in g["subject"]]
    subject = " ".join(g["subject_sep"].join(p for p in parts if p).split())
    limit = int(g["max_subject"])
    if len(subject) > limit:
        subject = subject[:limit - 1] + "…"
    subject = subject or "Study session"
    body = [b for b in (render(t, ctx).rstrip() for t in g["body"]) if b.strip()]
    return subject, subject + ("\n\n" + "\n".join(body) if body else "") + "\n"


def commit(work, message, paths=None):
    """One commit. With paths ONLY those paths are committed (git commit -- paths),
    so anything else already staged stays staged and out of the commit."""
    cmd = ["commit", "-q", "-F", "-"]
    if paths:
        cmd = ["--literal-pathspecs", *cmd, "--", *paths]
    check(run(cmd, work, timeout=90, input=message), "git commit")
    return check(run(["rev-parse", "HEAD"], work, timeout=10), "git rev-parse").stdout.strip()


def ssh_env(work, timeout=15):
    """Environment that keeps ssh from asking for a passphrase or a host key in the
    background. Empty when the user already configured their own ssh command."""
    if "GIT_SSH_COMMAND" in os.environ or run(
            ["config", "core.sshCommand"], work, timeout=10).stdout.strip():
        return {}
    return batch_ssh_env(timeout)


def push(work, remote):
    branch = check(run(["rev-parse", "--abbrev-ref", "HEAD"], work, timeout=10),
                   "git rev-parse").stdout.strip()
    check(run(["push", "-u", remote, branch], work, timeout=90, env=ssh_env(work)), "git push")


def repo_state(work):
    """'top' = work is the top of its own repo, 'nested' = inside another repo,
    'none' = not in any repo."""
    r = run(["rev-parse", "--show-toplevel"], work, timeout=10)
    if r.returncode != 0:
        return "none"
    same = os.path.realpath(r.stdout.strip()) == os.path.realpath(work)
    return "top" if same else "nested"


def init_repo(work):
    check(run(["init", "-q"], work, timeout=30), "git init")


def tracked_under(work, path):
    """Files git already tracks (index) under path."""
    r = check(run(["--literal-pathspecs", "ls-files", "-z", "--", path], work, timeout=30),
              "git ls-files")
    return [x for x in r.stdout.split("\0") if x]


def is_ignored(work, path):
    return run(["check-ignore", "-q", "--", path], work, timeout=10).returncode == 0


def unpushed(work, remote):
    """Commits of the current branch that the remote does not have.
    Compared with the upstream branch, or with <remote>/<branch> when no upstream
    is set; a branch the remote has never seen counts all its commits.
    Returns {"branch": name or None, "ahead": n}. branch is None when there is
    nothing to push (no commit yet, or a detached HEAD). Raises GitError."""
    if not has_head(work):
        return {"branch": None, "ahead": 0}
    branch = check(run(["rev-parse", "--abbrev-ref", "HEAD"], work, timeout=10),
                   "git rev-parse").stdout.strip()
    if branch == "HEAD":
        return {"branch": None, "ahead": 0}
    up = run(["rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}"], work, timeout=10)
    base = up.stdout.strip() if up.returncode == 0 and up.stdout.strip() else None
    if base is None and run(["rev-parse", "--verify", "-q", f"refs/remotes/{remote}/{branch}"],
                            work, timeout=10).returncode == 0:
        base = f"{remote}/{branch}"
    rng = f"{base}..HEAD" if base else "HEAD"
    n = check(run(["rev-list", "--count", rng], work, timeout=30), "git rev-list").stdout.strip()
    return {"branch": branch, "ahead": int(n or 0)}


def remote_url(work, remote):
    r = run(["remote", "get-url", remote], work, timeout=10)
    return r.stdout.strip() if r.returncode == 0 and r.stdout.strip() else None


def repo_web_url(g, url):
    """https://github.com/USER/REPO from the config override or the remote URL."""
    if g.get("repo_url"):
        return str(g["repo_url"]).rstrip("/")
    if not url:
        return None
    u = url.strip()
    for rx in (r"^https?://(?:[^@/]+@)?(?P<host>[^/]+)/(?P<path>.+?)(?:\.git)?/?$",
               r"^ssh://(?:[^@/]+@)?(?P<host>[^:/]+)(?::\d+)?/(?P<path>.+?)(?:\.git)?/?$",
               r"^(?:[^@/]+@)?(?P<host>[^:/]+):(?P<path>[^/].*?)(?:\.git)?/?$"):
        m = re.match(rx, u)
        if m:
            host = (g.get("host_alias") or {}).get(m.group("host"), m.group("host"))
            if host.lower() in WEB_HOSTS:
                return f"https://{host.lower()}/{m.group('path')}"
            return None
    return None


def commit_url(g, work, sha):
    base = repo_web_url(g, remote_url(work, g["remote"]))
    return f"{base}/commit/{sha}" if base else None


def ls_remote(work, remote):
    """For 'study doctor': can we reach the remote without any prompt?"""
    check(run(["ls-remote", "--heads", remote], work, timeout=30, env=ssh_env(work, 10)),
          "git ls-remote")


def unstage_path(work, path):
    """Undo 'git add -- path' (used when add-course fails after staging)."""
    if has_head(work):
        run(["--literal-pathspecs", "restore", "--staged", "--", path], work, timeout=30)
    else:
        run(["--literal-pathspecs", "rm", "-r", "--cached", "-q", "--ignore-unmatch", "--", path],
            work, timeout=30)
