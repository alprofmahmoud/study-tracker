"""study doctor: one screen that says what works and what does not.

Each check is a small function registered with @check. Add a check = add a function.
"""
import shutil
import urllib.error

import study_courses as sc
import study_git as sg

from .. import settings
from ..notion.client import describe_error
from ..notion.columns import OPTIONAL_SCHEMA, REQUIRED_COLUMNS, db_columns
from ..notion.schema import NotionConfigError, parking_db
from ..registry import command
from ..settings import cfg, git_settings, notion_opt, opt, user_path

CHECKS = []


def check(fn):
    CHECKS.append(fn)
    return fn


class Report:
    def line(self, level, msg):
        print(f"[{level:<4}] {msg}")


# ---------- configuration ----------

@check
def check_config(r):
    c = cfg()
    if c.path:
        r.line("OK", f"config: {c.path} ({len(c.courses)} courses, {len(c.rules)} rules)")
    for e in c.errors:
        r.line("FAIL", f"config: {e}")


# ---------- git ----------

@check
def check_git(r):
    g = git_settings()
    work = g["work_dir"]
    if not g["enabled"]:
        return r.line("INFO", "git is disabled in courses.toml")
    if not work.is_dir():
        return r.line("FAIL", f"work folder {work} does not exist")
    if not sg.is_repo(work):
        return r.line("FAIL", f"{work} is not the top of a git repo (run: git -C {work} init)")
    r.line("OK", f"git repo: {work}")
    try:
        sg.compile_rules(g)
        blocked = sg.unfinished_operation(work)
        if blocked:
            r.line("WARN", f"sessions are not committed: {blocked}")
        _check_identity(r, work)
        _check_remote(r, g, work)
        _check_gitignore(r, work)
        _check_course_folders(r, work)
    except sg.GitError as e:
        r.line("FAIL", str(e))


def _check_identity(r, work):
    who = [sg.run(["config", k], work, timeout=10).stdout.strip() for k in ("user.name", "user.email")]
    r.line("OK" if all(who) else "FAIL",
           "git identity: " + (" / ".join(who) if all(who) else "set user.name and user.email"))


def _check_remote(r, g, work):
    url = sg.remote_url(work, g["remote"])
    if not url:
        return r.line("FAIL", f"no remote '{g['remote']}': git remote add {g['remote']} "
                              "git@github.com:USER/REPO.git")
    web = sg.repo_web_url(g, url)
    r.line("OK" if web else "WARN", f"remote {sg.mask_url(url)} -> "
           + (web or "no GitHub link (set repo_url or [git.host_alias])"))
    try:
        sg.ls_remote(work, g["remote"])
        r.line("OK", "remote reachable without a password (ssh key works)")
    except sg.GitError as e:
        r.line("FAIL", f"remote not reachable: {e}")
        r.line("INFO", "background pushes never ask questions. Unlock the key database, and run "
                       "'ssh -T git@github.com' once so that github.com is in known_hosts.")


def _check_gitignore(r, work):
    ign = work / ".gitignore"
    if not ign.exists() or "source" not in ign.read_text(errors="replace"):
        r.line("WARN", f"{ign} does not ignore */source/ (course material would be committed)")


def _check_course_folders(r, work):
    """Folders without a course entry are never detected from titles or paths."""
    known = set(cfg().courses)
    folders = sorted(p.name for p in work.iterdir() if p.is_dir() and not p.name.startswith("."))
    extra = [f for f in folders if f not in known]
    if extra:
        r.line("WARN", "folders with no [[course]] in courses.toml: " + ", ".join(extra))
    gone = [k for k in sorted(known) if k not in folders]
    if gone:
        r.line("INFO", "courses without a folder yet: " + ", ".join(gone))


# ---------- progress files ----------

@check
def check_progress(r):
    work = git_settings()["work_dir"]
    try:
        ok = sum(_course_progress_ok(r, cid, work) for cid in sorted(cfg().courses)
                 if (work / cid).is_dir())
    except Exception as e:
        return r.line("WARN", f"progress check failed: {e}")
    if ok:
        r.line("OK", f"progress files: {ok} course(s) with checkboxes in every file")


def _course_progress_ok(r, cid, work):
    """True when the course has progress files, all with checkboxes."""
    folder = sc.progress_folder(cfg(), work, cid)
    if folder is None:
        r.line("WARN", f"{cid}: progress_dir is not a relative path inside the course folder")
        return False
    scan = sc.scan_progress(folder, cid)
    if not scan["folder_exists"]:
        r.line("WARN", f"{cid}: no progress folder ({folder})")
    elif not scan["files"]:
        r.line("WARN", f"{cid}: no *-progress.md file in {folder}")
    else:
        empty = [f["name"] for f in scan["files"] if not f["items"]]
        if empty:
            r.line("WARN", f"{cid}: files with no checkboxes: " + ", ".join(empty))
        return not empty
    return False


# ---------- tools and files ----------

REQUIRED_TOOLS = ("atuin", "journalctl", "qdbus6", "notify-send", "paplay", "loginctl")


@check
def check_tools(r):
    for tool in REQUIRED_TOOLS:
        if shutil.which(tool):
            r.line("OK", f"tool: {tool}")
        else:
            r.line("FAIL", f"tool missing: {tool}")
    if shutil.which("playerctl"):
        r.line("OK", "tool: playerctl")
    else:
        r.line("WARN", "playerctl missing: videos are detected only while their window "
                       "is focused (sudo apt install playerctl)")


@check
def check_files(r):
    r.line("OK" if settings.KWIN_SCRIPT.exists() else "FAIL", f"KWin collector script: {settings.KWIN_SCRIPT}")
    if notion_opt("enabled"):
        token = user_path(notion_opt("token_file"))
        r.line("OK" if token.exists() else "FAIL", f"Notion token: {token}")
    lichess = user_path(opt("lichess_token_file"))
    r.line("OK" if lichess.exists() else "INFO", f"Lichess token (optional): {lichess}")
    sound = user_path(opt("sound_file"))
    r.line("OK" if sound.is_file() else "WARN", f"sound file: {sound}")


@check
def check_notion_columns(r):
    if not notion_opt("enabled"):
        return r.line("INFO", "Notion is off: sessions and ideas are saved locally only")
    try:
        parking_db()
        have = db_columns()
    except NotionConfigError as e:
        return r.line("FAIL", str(e))
    except (urllib.error.URLError, OSError, KeyError, ValueError) as e:
        return r.line("WARN", f"Notion not checked: {describe_error(e)}")
    miss = [k for k in REQUIRED_COLUMNS if k not in have]
    opt = [k for k in OPTIONAL_SCHEMA if k not in have]
    r.line("FAIL" if miss else "OK", "Notion required columns" + (f" missing: {', '.join(miss)}" if miss else ""))
    r.line("WARN" if opt else "OK", "Notion optional columns"
           + (f" missing: {', '.join(opt)} (run: study setup-notion)" if opt else ""))


@command("doctor", help="check the whole setup", group="diagnostics")
def cmd_doctor(_args):
    report = Report()
    for run_check in CHECKS:
        run_check(report)
