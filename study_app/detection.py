"""Which course / unit / topic a session was about (decision logic lives in study_courses)."""
import study_courses as sc
import study_git as sg

from .privacy import is_sensitive
from .progress import progress_for
from .settings import cfg, git_settings


def classify_note(name):
    """Obsidian note name -> (track, topic, unit)."""
    name = name.strip()
    m = sc.NOTE_RE.match(name)
    if m:
        track = "CMU 15-122" if m.group(1) == "L1-15-122" else m.group(1)
        return track, m.group(3), m.group(2)
    if sc.CYBER_RE.match(name):
        return "Cybersecurity", name, None
    return "Other", name, None


def forced_hit(s):
    """What the user forced: `study start <course>` pins the course, `study note ...`
    adds free text (unit, topic, or a whole note name). Both win over the detection.
    The text goes through the same rules as a window title; an unknown text keeps the
    old behaviour (classify_note). None when nothing was forced."""
    course, note = s.get("course"), s.get("note")
    if course:
        text = f"{course} {note or ''}".strip()
        hit = cfg().detect_title("manual", text, note=text)
        if hit and hit.get("course") == course:
            return hit
        return cfg().detect_title("manual", course, note=course)
    if not note:
        return None
    hit = cfg().detect_title("manual", note, note=note)
    if hit:
        return hit
    track, topic, unit = classify_note(note)
    return {"course": None, "track": track, "topic": topic, "unit": unit}


def file_hits(changed):
    """Course hits of the changed files (the files signal of the detection)."""
    hits = (cfg().detect_path(f["path"]) for f in changed)
    return [h for h in hits if h]


def changed_files(g):
    """git status of the work folder, or [] when git is off / unavailable."""
    if not (g["enabled"] and sg.is_repo(g["work_dir"])):
        return []
    try:
        return sg.status(g["work_dir"])
    except sg.GitError:
        return []


def decide_session(s, g=None):
    """The detection result for the finished cycles of session `s`."""
    g = g or git_settings()
    return sc.decide(cfg(), s["cycles"], file_hits(changed_files(g)), forced_hit(s))


def drop_sensitive(d):
    """Window titles can contain anything. Topic and resource names go to Notion and into
    commit messages, so they pass the same filter as commands."""
    if is_sensitive(d.get("topic")):
        d["topic"] = None
    d["resources"] = [r for r in d.get("resources") or [] if not is_sensitive(r["name"])]
    lm = d.get("last_media")
    if lm and is_sensitive(lm["name"]):
        d["last_media"] = None


def detect_and_store(s, g):
    """Decide the course once and keep it (and the progress) in the session."""
    s["detect"] = decide_session(s, g)
    drop_sensitive(s["detect"])
    s["detect"]["evidence_text"] = sc.evidence_text(s["detect"])
    s["progress"] = progress_for(s["detect"].get("course"), s.get("progress_start"))
