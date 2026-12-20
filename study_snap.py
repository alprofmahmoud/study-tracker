#!/usr/bin/env python3
"""study_snap: working-folder snapshots kept as hidden git refs.

Standalone: imports nothing from the other study files, and `study` works the
same if this file is missing. A snapshot is a git commit of the whole working
folder, stored ONLY under refs/study/<session>/NNN. It never touches the branch,
the real index, HEAD or the normal history, and it never shows in branches /
tags / `git log`. It opens through its direct link (<repo>/commit/<sha>) once
the refs are pushed. Snapshots are never deleted.

Each snapshot is chained to the previous one of the session (the first has HEAD
as parent), so its GitHub page shows what changed since the previous snapshot.

Settings: optional [snap] table in courses.toml
    [snap]
    enabled = true   # master switch
    auto    = true   # one snapshot at the end of every study part
    push    = true   # push refs/study/* together with the session push
    filter  = true   # leave out private / huge / secret-looking files (see set_skip)

The session dict `s` (session.json) is only used as a notebook: this module
adds s["snaps"] (list) and s["snaps_pushed"] (count). The caller loads/saves it.
"""
from __future__ import annotations

import os
import subprocess
import time
import tomllib
from pathlib import Path

DEFAULTS = {"enabled": True, "auto": True, "push": True, "filter": True}
REF_ROOT = "refs/study"


class SnapError(Exception):
    pass


# Optional filter, set by the caller (this module imports nothing from the other
# study files). skip(work, names) -> {path: reason}: those files are left out of
# every snapshot. If it raises, the snapshot FAILS (never an unfiltered one).
_skip = None


def set_skip(fn):
    global _skip
    _skip = fn


# ---------- settings ----------

def _config_paths():
    env = os.environ.get("STUDY_CONFIG")
    if env:
        yield Path(env).expanduser()
    yield Path.home() / ".config/study-tracker/courses.toml"
    yield Path(__file__).resolve().parent / "courses.toml"


def settings():
    raw = {}
    for p in _config_paths():
        if p.is_file():
            try:
                raw = tomllib.loads(p.read_text(encoding="utf-8")).get("snap", {})
            except (OSError, ValueError):
                raw = {}
            break
    return {**DEFAULTS, **(raw if isinstance(raw, dict) else {})}


# ---------- git ----------

def _git(work, args, env=None, input=None, timeout=60, strip=True):
    full = os.environ.copy()
    full["GIT_TERMINAL_PROMPT"] = "0"
    if env:
        full.update(env)
    try:
        r = subprocess.run(
            ["git", "-c", "core.quotepath=false", *args], cwd=str(work), input=input,
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=timeout, env=full)
    except FileNotFoundError:
        raise SnapError("git is not installed")
    except subprocess.TimeoutExpired:
        raise SnapError(f"git {args[0]} timed out after {timeout}s")
    except OSError as e:
        raise SnapError(str(e))
    if r.returncode != 0:
        why = (r.stderr.strip() or r.stdout.strip() or str(r.returncode))[-300:]
        raise SnapError(f"git {args[0]}: {why}")
    return r.stdout.strip() if strip else r.stdout


def _head(work):
    try:
        return _git(work, ["rev-parse", "--verify", "-q", "HEAD"], timeout=10) or None
    except SnapError:
        return None


def session_id(s):
    return time.strftime("%Y%m%d-%H%M%S", time.localtime(s["start"]))


# ---------- take / push ----------

def add(s, work, message, cycle, kind, base_url=None):
    """Snapshot the working folder and record it in s["snaps"].
    kind = "auto" (skipped when nothing changed since the previous snapshot)
         | "manual" (always taken).
    Returns the new record, or None when skipped. Raises SnapError."""
    snaps = s.setdefault("snaps", [])
    seq = len(snaps) + 1
    gitdir = _git(work, ["rev-parse", "--absolute-git-dir"], timeout=10)
    # private temporary index: the real index is never read or changed
    idx = os.path.join(gitdir, f"study-snap-index.{os.getpid()}")
    env = {"GIT_INDEX_FILE": idx}
    try:
        _git(work, ["add", "-A"], env=env, timeout=120)
        left_out = []
        if _skip is not None and settings()["filter"]:
            names = [n for n in _git(work, ["ls-files", "-z"], env=env, timeout=60,
                                     strip=False).split("\0") if n]
            try:
                bad = _skip(work, names)
            except Exception as e:  # fail closed: never snapshot unfiltered
                raise SnapError(f"secret filter failed: {e}")
            if bad:
                _git(work, ["update-index", "--force-remove", "-z", "--stdin"], env=env,
                     input="\0".join(bad) + "\0", timeout=60)
                left_out = [{"path": p, "reason": bad[p]} for p in sorted(bad)]
        tree = _git(work, ["write-tree"], env=env, timeout=60)
    finally:
        try:
            os.unlink(idx)
        except OSError:
            pass
    parent = snaps[-1]["sha"] if snaps else _head(work)
    if kind == "auto" and parent and _git(
            work, ["rev-parse", f"{parent}^{{tree}}"], timeout=10) == tree:
        return None
    sid = session_id(s)
    subject = f"snap {sid} #{seq:03d} · cycle {cycle} · {kind}"
    if message:
        subject += f" · {message}"
    cmd = ["commit-tree", tree] + (["-p", parent] if parent else []) + ["-F", "-"]
    sha = _git(work, cmd, input=subject + "\n", timeout=30)
    ref = f"{REF_ROOT}/{sid}/{seq:03d}"
    _git(work, ["update-ref", ref, sha], timeout=10)
    rec = {"seq": seq, "sha": sha, "ref": ref, "cycle": cycle, "kind": kind,
           "message": message or "", "ts": time.time(), "left_out": left_out,
           "url": f"{base_url}/commit/{sha}" if base_url else None}
    snaps.append(rec)
    return rec


def fill_urls(s, base_url):
    """Give every snapshot without a link its link (the remote may be set later)."""
    for r in s.get("snaps", []):
        if base_url and not r.get("url"):
            r["url"] = f"{base_url}/commit/{r['sha']}"


def push(s, work, remote):
    """Push every refs/study/* (older unpushed ones go too). Returns an error
    text, or None when pushed / nothing to push. Never raises."""
    n = len(s.get("snaps", []))
    if not n or s.get("snaps_pushed") == n:
        return None
    env = {}
    if "GIT_SSH_COMMAND" not in os.environ:
        try:
            has_cfg = bool(_git(work, ["config", "core.sshCommand"], timeout=10))
        except SnapError:
            has_cfg = False
        if not has_cfg:
            env["GIT_SSH_COMMAND"] = "ssh -o BatchMode=yes -o ConnectTimeout=15"
    try:
        _git(work, ["push", remote, f"{REF_ROOT}/*:{REF_ROOT}/*"], env=env, timeout=90)
    except SnapError as e:
        s["snaps_push_error"] = str(e)
        return str(e)
    s["snaps_pushed"] = n
    s.pop("snaps_push_error", None)
    return None


def push_all(work, remote):
    """Push every refs/study/* without any session notebook (used on every
    `study stop`, also when there is no session). Respects [snap] enabled/push.
    Returns an error text, or None when pushed / nothing to push / switched off.
    Never raises."""
    cfg = settings()
    if not (cfg["enabled"] and cfg["push"]):
        return None
    try:
        if not _git(work, ["for-each-ref", "--count=1", "--format=%(refname)", f"{REF_ROOT}/"],
                    timeout=30):
            return None  # no snapshot refs: nothing to send, no network
        env = {}
        if "GIT_SSH_COMMAND" not in os.environ:
            try:
                has_cfg = bool(_git(work, ["config", "core.sshCommand"], timeout=10))
            except SnapError:
                has_cfg = False
            if not has_cfg:
                env["GIT_SSH_COMMAND"] = "ssh -o BatchMode=yes -o ConnectTimeout=15"
        _git(work, ["push", remote, f"{REF_ROOT}/*:{REF_ROOT}/*"], env=env, timeout=90)
    except SnapError as e:
        return str(e)
    return None


def list_all(work, limit=20):
    """Newest first: [{"ref","sha","date","message"}] of every snapshot ever taken."""
    out = _git(work, ["for-each-ref", f"--count={limit}", "--sort=-creatordate",
                      "--format=%(refname)%09%(objectname)%09"
                      "%(creatordate:format:%Y-%m-%d %H:%M)%09%(contents:subject)",
                      f"{REF_ROOT}/"], timeout=30)
    rows = []
    for line in out.splitlines():
        a = line.split("\t", 3)
        if len(a) == 4:
            rows.append({"ref": a[0], "sha": a[1], "date": a[2], "message": a[3]})
    return rows


# ---------- Notion page body ----------

def _rich(text, url=None):
    item = {"type": "text", "text": {"content": text[:2000]}}
    if url:
        item["text"]["link"] = {"url": url}
    return [item]


def notion_blocks(s, cycle):
    """Blocks for the body section of one cycle: a heading and one linked
    paragraph per snapshot of that cycle. Empty list when it has none."""
    mine = [r for r in s.get("snaps", []) if r.get("cycle") == cycle]
    if not mine:
        return []
    pushed = s.get("snaps_pushed", 0)
    blocks = [{"object": "block", "type": "heading_3",
               "heading_3": {"rich_text": _rich("Snapshots")}}]
    for r in mine:
        label = f"#{r['seq']:03d} · {r['sha'][:7]} · {time.strftime('%H:%M', time.localtime(r['ts']))}"
        if r["kind"] == "manual":
            label += " · manual"
        if r["message"]:
            label += f" · {r['message']}"
        if r.get("left_out"):
            names = ", ".join(x["path"] for x in r["left_out"][:3])
            more = len(r["left_out"]) - 3
            label += f" (left out: {names}{f' +{more}' if more > 0 else ''})"
        if r["seq"] > pushed:
            label += " (not pushed yet: the link works after the next push)"
        blocks.append({"object": "block", "type": "paragraph",
                       "paragraph": {"rich_text": _rich(label, r.get("url"))}})
    return blocks
