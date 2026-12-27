"""`study progress <id>`: upload a part of the progress files, or publish them."""
import study_git as sg

from . import held
from .push import push_report
from .settings import cfg, git_settings


def progress_part(cid, publish=False):
    """`study progress <id>`: upload a part, or publish the files to the current branch."""
    g = git_settings()
    if cid not in cfg().courses:
        print(f"Unknown course '{cid}' (register it: study add-course {cid} --progress).")
        return
    if not g["enabled"] or not sg.is_repo(g["work_dir"]):
        print("The work folder is not a git repo, or git is disabled.")
        return
    work = g["work_dir"]
    try:
        if publish and cid not in held.held_ids(work):
            print(f"{cid} is not held: nothing to publish.")
            return
        sha, state = held.upload(g, cid)
        if publish:
            _publish(g, cid)
        elif not sha and state != "ok":
            print(f"No new progress files for {cid}.")
    except (held.HeldError, sg.GitError) as e:
        print(f"REFUSED: {e}")


def _publish(g, cid):
    work, rel = g["work_dir"], held.progress_rel(g, cid)
    held.release(work, cid)
    try:
        staged, skipped = sg.stage_all(work, g, path=rel)
        if not staged:
            raise held.HeldError("nothing to publish.")
        sha = sg.commit(work, f"progress({cid}): publish\n", paths=[rel])
    except (held.HeldError, sg.GitError):
        held.hold(work, cid, rel)
        raise
    print(f"Published {len(staged)} file(s) of {cid} in commit {sha[:7]}.")
    for x in skipped:
        print(f"  not committed: {x['path']} ({x['reason']})")
    push_report(g, sha)
