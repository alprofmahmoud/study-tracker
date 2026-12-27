"""Registering a new course: a courses.toml entry + ONE commit of ./<id> only.

All or nothing, except that a push failure keeps everything. The steps:
  validate -> append to courses.toml (backup) -> git init/stage/commit -> push.
"""
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

import study_courses as sc
import study_git as sg

from . import held, state
from .course_file import TomlEdit
from .push import push_report
from .settings import cfg, git_settings


class Refusal(Exception):
    """The registration was refused. `changed` tells whether files were touched."""

    def __init__(self, message, changed=False):
        super().__init__(message)
        self.changed = changed


@dataclass
class Plan:
    cid: str
    folder: Path
    toml_path: Path
    old_text: str
    repo_state: str   # "none" | "top" | "nested" | None (git disabled)


# ---------- 1. validation ----------

def is_valid_course_id(cid):
    """A plain folder name: no separators or glob characters, no leading dot."""
    return bool(cid) and not cid.startswith(".") and not re.search(r"[/\\*?\[\]]", cid)

def validate(cid):
    c, g = cfg(), git_settings()
    if not is_valid_course_id(cid):
        raise Refusal(f"'{cid}' is not a valid course id (a folder name: no / \\ * ? [ ], "
                      "not starting with a dot).")
    if not c.path:
        raise Refusal("courses.toml was not found.")
    folder = g["work_dir"] / cid
    if not folder.is_dir():
        raise Refusal(f"the folder {folder} does not exist. Create it (with its progress "
                      "files) first: the id must equal the folder name.")
    if cid in c.courses:
        raise Refusal(f"'{cid}' is already in {c.path}.")
    path = Path(c.path)
    try:
        old_text = path.read_text(encoding="utf-8")
        tomllib.loads(old_text)
    except (OSError, ValueError) as e:
        raise Refusal(f"{path} cannot be read as TOML, fix it first: {e}")
    state = _check_git_preconditions(cid, g, folder) if g["enabled"] else None
    return Plan(cid, folder, path, old_text, state)


def _check_git_preconditions(cid, g, folder):
    work = g["work_dir"]
    try:
        state = sg.repo_state(work)
        if state == "nested":
            raise Refusal(f"{work} is inside another git repo. A nested repo is never created. "
                          "Fix the work folder setting first.")
        if state == "top":
            tracked = sg.tracked_under(work, cid)
            if tracked:
                raise Refusal(f"git already tracks {len(tracked)} file(s) under {cid}/ "
                              f"(for example {tracked[0]}).")
        if (folder / "source").exists():
            _check_source_ignored(cid, work, state)
        return state
    except sg.GitError as e:
        raise Refusal(f"git check failed: {e}")


def _check_source_ignored(cid, work, state):
    if state != "top":
        raise Refusal(f"{cid}/source exists and {work} is not a git repo yet, so 'source' would "
                      "be committed after 'git init'. Run 'git init' there yourself and add "
                      "'*/source/' to .gitignore first.")
    if not sg.is_ignored(work, f"{cid}/source"):
        raise Refusal(f"{cid}/source exists and is not git-ignored, so it would be committed. "
                      "Add '*/source/' to .gitignore first.")


# ---------- 3. git ----------

def commit_course(plan, g):
    """git init if needed, stage ONLY ./<id>, commit ONLY that path. Returns
    (sha, staged, skipped); raises sg.GitError, or Refusal when nothing is staged."""
    work, cid = g["work_dir"], plan.cid
    if plan.repo_state == "none":
        sg.init_repo(work)
        print(f"git init: {work} is now a git repo.")
    staged, skipped = sg.stage_all(work, g, path=cid)
    if not staged:
        lines = [f"nothing to commit under {cid}/ (no progress files added, or every file "
                 "was filtered out)."]
        lines += [f"  not committed: {x['path']} ({x['reason']})" for x in skipped]
        raise Refusal("\n".join(lines), changed=True)
    return sg.commit(work, f"add {cid}\n", paths=[cid]), staged, skipped


# ---------- the whole operation ----------

def _add_held(plan, g, edit):
    """add-course --progress: commit the progress files to the course branch only."""
    cid = plan.cid
    try:
        if plan.repo_state == "none":
            sg.init_repo(g["work_dir"])
        sha, _ = held.upload(g, cid)
    except (held.HeldError, sg.GitError) as e:
        if sg.is_repo(g["work_dir"]):
            held.release(g["work_dir"], cid)
        edit.restore()
        print(f"REFUSED: {e}\ncourses.toml was restored: {cid} is NOT registered.")
        return
    if not sha:
        print(f"Put your *-progress.md files in: {g['work_dir'] / held.progress_rel(g, cid)}")
    print(f"Course {cid} registered. Its progress files stay off the current branch.\n"
          f"Add more parts with: study progress {cid}")


def _make_folders(cid, g):
    """Create <id>/<progress folder> for a new course. Returns the folders created,
    deepest first, so a refusal can remove them again."""
    if cid in cfg().courses or not is_valid_course_id(cid):
        return []   # validate() explains the refusal
    folder = sc.progress_folder(cfg(), g["work_dir"], cid)
    if not folder:
        return []
    made = []
    for path in (folder, *folder.parents):
        if path == g["work_dir"] or path.exists():
            break
        made.append(path)
    folder.mkdir(parents=True, exist_ok=True)
    return made


def add_course(cid, track=None, keywords=None, progress=False,
               description=None):
    with state.file_lock("courses.lock"):   # two add-course runs never lose an entry
        _add_course(cid, track, keywords, progress, description)


def _add_course(cid, track, keywords, progress, description):
    g = git_settings()
    if progress and not g["enabled"]:
        print("REFUSED: --progress needs git, and it is disabled.\nNothing was changed.")
        return
    made = _make_folders(cid, g) if progress else []
    try:
        plan = validate(cid)
    except Refusal as e:
        for path in made:
            path.rmdir()
        print(f"REFUSED: {e}\nNothing was changed.")
        return
    edit = TomlEdit(plan.toml_path, plan.old_text)
    edit.apply(sc.render_course_entry(cid, track, keywords, description))
    bad = edit.validated(cid)
    if bad:
        edit.restore()
        print(f"REFUSED: courses.toml did not validate after the edit, so it was restored ({edit.bak}).")
        for problem in bad:
            print(f"  - {problem}")
        return
    _register(plan, g, edit, progress)


def _register(plan, g, edit, progress):
    """The entry is in courses.toml: commit it, or restore the file."""
    cid = plan.cid
    if not g["enabled"]:
        print(f"Course {cid} registered in {plan.toml_path}.")
        print("Git is disabled in courses.toml ([git] enabled = false): no git init, "
              "no commit, no push.")
        return
    if progress:
        _add_held(plan, g, edit)
        return
    try:
        sha, staged, skipped = commit_course(plan, g)
    except Refusal as e:
        edit.restore()
        print(f"REFUSED: {e}")
        print(f"courses.toml was restored ({edit.bak}): {cid} is NOT registered. Add your "
              "files, then run the command again.")
        return
    except sg.GitError as e:
        _unstage(g, cid)
        edit.restore()
        print(f"REFUSED: the commit failed ({e}).")
        print(f"courses.toml was restored ({edit.bak}): {cid} is NOT registered.")
        return
    print(f"Course {cid} registered in {plan.toml_path}.")
    print(f"Committed {sha[:7]} 'add {cid}': {len(staged)} file(s).")
    for x in skipped:
        print(f"  not committed: {x['path']} ({x['reason']})")
    push_report(g, sha)


def _unstage(g, cid):
    try:
        sg.unstage_path(g["work_dir"], cid)
    except sg.GitError:
        pass
