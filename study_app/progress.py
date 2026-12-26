"""Course progress from the *-progress.md files (read-only, see study_courses)."""
import study_courses as sc

from .settings import cfg, git_settings


def _scan(cid):
    folder = sc.progress_folder(cfg(), git_settings()["work_dir"], cid)
    return sc.scan_progress(folder, cid)


def _summary(cid):
    return sc.progress_summary(_scan(cid))


def ticked_now():
    """{course: [keys of ticked items]}, taken when a session starts."""
    out = {}
    for cid in cfg().courses:
        try:
            out[cid] = [k for k, _, _ in sc.ticked_items(_scan(cid))]
        except Exception:
            continue
    return out


def progress_for(cid, at_start=None):
    """Where the user is in the course, stored in the session once so a resumed Notion
    upload builds the same body. `ticked` lists what was ticked since `at_start`.
    None when unknown. Never raises."""
    try:
        summ = _summary(cid) if cid else None
        if not summ:
            return None
        ticked = []
        if at_start and cid in at_start:
            ticked = [{"text": t, "section": sec} for k, t, sec in sc.ticked_items(_scan(cid))
                      if k not in at_start[cid]]
        return {**summ, "course": cid, "ticked": ticked}
    except Exception:
        return None


def where_lines(cid, summ):
    """Printable summary of one course (see sc.progress_summary)."""
    head = f"{cid}  " + ("DONE  " if summ["finished"] else "") + f"{summ['done']}/{summ['total']}"
    ld = summ["last_done"]
    out = [head, "  last done: " + (f"[x] {ld['text']}  ({ld['file']})" if ld else "-")]
    if summ["finished"]:
        return out
    if summ["no_checkboxes"]:
        out.append(f"  continue : no checkboxes yet  ({summ['no_checkboxes']})")
    else:
        nx = summ["next"]
        out.append(f"  continue : [ ] {nx['text']}  ({nx['file']})")
    return out


def print_where(only=None, heading=None):
    """Progress of every course that has progress files (or of one). Courses without
    progress files are skipped quietly. Returns how many were shown."""
    shown = 0
    for cid in ([only] if only else list(cfg().courses)):
        summ = _summary(cid)
        if not summ:
            continue
        if not shown and heading:
            print(heading)
        print("\n".join(where_lines(cid, summ)))
        shown += 1
    return shown
