"""TEST DOUBLE of study_courses.py (the real file is not part of this refactor)."""
import re
import tomllib
from pathlib import Path

NOTE_RE = re.compile(r"^(L\d-[\w-]+?)-(Lec\d+)-(.+)-Notes$")
CYBER_RE = re.compile(r"^Cyber")


class Course:
    def __init__(self, d):
        self.id, self.name = d["id"], d.get("name", d["id"])
        self.keywords = d.get("keywords", [])


class Config:
    def __init__(self, path=None):
        self.path, self.errors, self.rules = path, [], []
        self.courses, self.git = {}, {"work_dir": "/nonexistent", "enabled": False}
        self.settings = {"media": False, "min_partial_seconds": 900}
        if path:
            data = tomllib.loads(Path(path).read_text())
            self.git.update(data.get("git", {}))
            self.settings.update(data.get("settings", {}))
            for d in data.get("course", []):
                self.courses[d["id"]] = Course(d)

    def detect_title(self, cls, title, note=None):
        for cid, c in self.courses.items():
            if re.search(rf"(?<![A-Za-z0-9]){re.escape(cid)}(?![A-Za-z0-9])", title):
                return {"course": cid, "unit": None, "topic": None, "resource": title, "via": "id"}
        return None

    def detect_path(self, p):
        return self.detect_title("path", p)

    def clean_title(self, t):
        return t

    def explain(self, text, kind):
        return []


def load_config(path=None):
    import os
    path = path or os.environ.get("STUDY_CONFIG")
    return Config(path)


def fmt_pos(sec):
    return f"{int(sec) // 60}:{int(sec) % 60:02d}"


def resource_line(r, with_course=None):
    return r["name"]


def progress_folder(c, work, cid):
    return Path(work) / cid / f"{cid}-progress"


def scan_progress(folder, cid):
    return {"folder_exists": False, "files": []}


def progress_summary(scan):
    return None


def decide(cfg, cycles, file_hits, forced):
    d = dict(forced or {"course": None, "track": "Other", "topic": None, "unit": None})
    d.setdefault("name", d.get("course"))
    d.update(resources=[], evidence={}, unit_text=d.get("unit"))
    return d


def evidence_text(d):
    return f"course={d.get('course')}"


def render_course_entry(cid, name, track, keywords):
    return f'\n[[course]]\nid = "{cid}"\nname = "{name or cid}"\n'
