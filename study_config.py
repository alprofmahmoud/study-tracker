#!/usr/bin/env python3
"""courses.toml: loading, validation, title / path matching and small text helpers.
Only READS files."""
from __future__ import annotations

import json
import os
import re
import tomllib
from pathlib import Path
from string import Formatter

# Default Obsidian note names (setting: note_regex)
NOTE_RE = re.compile(r"^((?:L\d|P)-.+?)-((?:Lec|Vid)\d+)-(.+)-(Notes|Slides|Transcript)$")
CYBER_RE = re.compile(r"^(\d+)\s+(.+)$")
KIND_NAMES = {"lecture": "Lec", "lec": "Lec", "video": "Vid", "vid": "Vid",
              "week": "Week", "lab": "Lab", "hw": "HW", "ps": "PS", "pset": "PS"}
PAD_KINDS = {"Lec", "Vid"}  # Lec01 / Vid03 like the file naming convention

DEFAULTS = {
    # must define the groups "kind" and "num"
    "unit_regex": r"(?<![A-Za-z])(?P<kind>lecture|lec|video|vid|week|lab|hw|pset|ps)"
                  r"[\s_#.\-]*(?P<num>\d{1,3})(?!\d)",
    # removed from window titles before matching (browser suffixes, "(3)" counters)
    "title_strip": [r"\s+[-–—]\s+(?:YouTube|Brave|Google Chrome|Chromium|Mozilla Firefox)\b.*$",
                    r"^\(\d+\)\s*"],
    "media": True,              # poll playerctl during the study part
    "media_weight": 1.0,        # playing media seconds count like focus seconds
    "command_weight_sec": 15,   # one command in a course folder = 15 s of evidence
    "file_weight_sec": 30,      # one changed file in a course folder = 30 s
    "min_unit_sec": 60,         # a unit needs this much evidence to be listed
    "max_resources": 8,
    # `study stop` inside a study part with no finished cycle to merge into: the
    # part becomes a cycle only when it lasted MORE than this many seconds.
    "min_partial_seconds": 900,
    # a pause or a never-ended break longer than this closes the session
    "auto_close_hours": 4,
    # Folder (inside the course folder) that holds the *-progress.md files.
    # {course_id} is replaced by the course id. A course may override it.
    "progress_dir": "{course_id}-progress",
    # ----- timer -----
    "pomodoro_min": 25,         # study part of one cycle (`start --minutes` overrides)
    "warn_before_sec": 30,      # desktop warning before the study part ends
    "break_beep_sec": 300,      # beep this often during the break
    "beep_until_sec": 1800,     # no more break beeps after this
    "partial_cap_sec": 3000,    # an unfinished study part never counts for more
    "pause_remind_sec": 1800,   # reminder while a session stays paused
    "resume_window_sec": 86400, # `resume` restarts an auto-closed course only this long
    "work_poll_sec": 5,         # watcher poll interval during the study part
    "break_poll_sec": 2,        # watcher poll interval during the break
    # ----- privacy -----
    "send_commands": True,      # False: command lines are counted but never uploaded
    "private_patterns": [],     # extra regexes: matching commands are never uploaded
    "max_command_chars": 80,
    # ----- limits -----
    "max_history": 100,         # closed sessions kept for `study explain`
    "min_media_sec": 10,        # shorter plays are ignored
    "lichess_max_puzzles": 50,  # newest activity rows fetched
    # ----- your desktop -----
    "obsidian_vault": "ObsidianVault",
    "terminal_classes": ["konsole", "kitty"],  # parts of the window class
    "browser_classes": ["brave"],              # start of the window class
    "browser_apps": ["Claude"],                # web apps counted under their own title
    # note name -> course, unit, topic (the 3 first groups)
    "note_regex": NOTE_RE.pattern,
    "legacy_note_course": "Cybersecurity",     # notes like "12 Title"; "" = off
    "kwin_managed": True,       # load the KWin collector on start, unload on stop
    "sound_file": "~/.local/share/study-tracker/sounds/alarm_digital_fast.mp3",
    "lichess_token_file": "~/.config/study-tracker/lichess_token",
}

# must be greater than zero
POSITIVE_SETTINGS = {"pomodoro_min", "break_beep_sec", "work_poll_sec", "break_poll_sec",
                     "auto_close_hours", "max_command_chars", "max_history",
                     "lichess_max_puzzles"}

NOTION_DEFAULTS = {
    "enabled": True,            # False: sessions and ideas are only saved locally
    "token_file": "~/.config/study-tracker/notion_token",
    "logbook_db_id": "",
    "parking_db_id": "",
    "columns": {},              # rename columns, see NOTION_COLUMNS
}

# key in [notion.columns] -> default column name in Notion
NOTION_COLUMNS = {
    "session": "Session", "started": "Started", "stopped_at": "Stopped At",
    "duration": "Duration (h)", "course": "Course", "unit": "Unit", "topic": "Topic",
    "commit_message": "Commit Message", "commit": "Commit",
    "idea": "Idea", "status": "Status", "captured": "Captured", "idea_session": "Session",
}


COURSE_KEYS = {"id", "name", "track", "keywords", "keyword_sources", "exclude", "rule",
               "progress_dir", "description"}


class _Safe(dict):
    def __missing__(self, key):
        return ""


def render(tpl, ctx):
    """Format tpl with {name} fields from ctx. Unknown names are empty. Returns ""
    when the template has fields and ALL of them are empty (so the whole part
    disappears instead of leaving "Resources: ")."""
    try:
        fields = [f for _, f, _, _ in Formatter().parse(tpl) if f]
    except ValueError:
        return tpl
    names = [re.split(r"[.\[]", f, 1)[0] for f in fields]
    # "Empty" means None or "". A real 0 (zero lines, zero minutes) is a value.
    if names and all(ctx.get(n) in (None, "") for n in names):
        return ""
    try:
        return tpl.format_map(_Safe(ctx))
    except (ValueError, KeyError, IndexError, AttributeError):
        return tpl


def fmt_pos(sec):
    sec = int(sec)
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def _type_ok(value, default):
    if isinstance(default, bool):
        return isinstance(value, bool)
    if isinstance(default, (int, float)):
        return isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0
    if isinstance(default, list):
        return isinstance(value, list) and all(isinstance(x, str) and x for x in value)
    return isinstance(value, type(default))


class Config:
    def __init__(self, data=None, path=None):
        data = data or {}
        self.path = path
        self.errors = []
        raw = self._table(data, "settings")
        self.settings = dict(DEFAULTS)
        for key, value in raw.items():
            default = DEFAULTS.get(key)
            if default is None:
                self.errors.append(f"settings.{key}: unknown setting (typo?)")
            elif not _type_ok(value, default) or (key in POSITIVE_SETTINGS and value <= 0):
                self.errors.append(f"settings.{key}: invalid value, the default is used")
            else:
                self.settings[key] = value
        self.git = self._table(data, "git")
        self.notion = self._notion(self._table(data, "notion"))
        self.courses = {}   # id -> {"id", "name", "track", "excludes", "order"}
        self.rules = []
        self.unit_rx = self._rx(self.settings["unit_regex"], "settings.unit_regex")
        if self.unit_rx and not {"kind", "num"} <= set(self.unit_rx.groupindex):
            self.errors.append("settings.unit_regex must define the groups 'kind' and 'num'")
            self.unit_rx = None
        self.strip_rx = [rx for rx in (self._rx(p, "settings.title_strip")
                                       for p in self.settings["title_strip"]) if rx]
        self.note_rx = self._note_rx(self.settings["note_regex"])
        self.private_rx, self.private_broken = [], "private_patterns" in raw and \
            self.settings["private_patterns"] != raw["private_patterns"]
        for pattern in self.settings["private_patterns"]:
            rx = self._rx(pattern, "settings.private_patterns")
            if rx:
                self.private_rx.append(rx)
            else:
                self.private_broken = True  # fail closed: upload no command at all
        courses = data.get("course") or []
        if not isinstance(courses, list):
            self.errors.append("'course' must be written [[course]] (double brackets)")
            courses = []
        for i, c in enumerate(courses):
            if isinstance(c, dict):
                self._add_course(i, c)
            else:
                self.errors.append(f"course #{i + 1}: not a [[course]] table")

    # ----- building -----

    def _table(self, data, name):
        value = data.get(name) or {}
        if isinstance(value, dict):
            return dict(value)
        self.errors.append(f"[{name}] must be a table (single brackets)")
        return {}

    def _notion(self, raw):
        out = {**NOTION_DEFAULTS, "columns": {}}
        for key, value in raw.items():
            if key not in NOTION_DEFAULTS:
                self.errors.append(f"notion.{key}: unknown setting (typo?)")
            elif not _type_ok(value, NOTION_DEFAULTS[key]):
                self.errors.append(f"notion.{key}: invalid value, the default is used")
            else:
                out[key] = value
        for key, value in list(out["columns"].items()):
            if key not in NOTION_COLUMNS or not isinstance(value, str) or not value:
                self.errors.append(f"notion.columns.{key}: unknown column or empty name")
                out["columns"] = {k: v for k, v in out["columns"].items() if k != key}
        return out

    def _note_rx(self, pattern):
        try:
            rx = re.compile(pattern)
        except re.error as e:
            self.errors.append(f"settings.note_regex: bad regex: {e}")
            return NOTE_RE
        if rx.groups < 3:
            self.errors.append("settings.note_regex needs 3 groups: course, unit, topic")
            return NOTE_RE
        return rx

    def _rx(self, pattern, where):
        try:
            return re.compile(str(pattern), re.IGNORECASE)
        except re.error as e:
            self.errors.append(f"{where}: bad regex {pattern!r}: {e}")
            return None

    def _rule(self, course, rank, sources, rx, label, unit=None, topic_rx=None):
        if rx is None:
            return
        self.rules.append({"course": course, "rank": rank, "sources": set(sources),
                           "rx": rx, "unit": unit, "topic_rx": topic_rx,
                           "label": label, "order": len(self.rules)})

    def _add_course(self, i, c):
        cid = str(c.get("id", "")).strip()
        if not cid:
            self.errors.append(f"course #{i + 1}: missing 'id'")
            return
        if cid in self.courses:
            self.errors.append(f"course {cid}: duplicate id (ignored)")
            return
        for key in c:
            if key not in COURSE_KEYS:
                self.errors.append(f"course {cid}: unknown key '{key}' (typo?) - ignored")
        excludes = [rx for rx in (self._rx(p, f"course {cid}: exclude")
                                  for p in c.get("exclude") or []) if rx]
        self.courses[cid] = {"id": cid, "name": c.get("name") or cid,
                             "track": c.get("track") or cid,
                             "progress_dir": c.get("progress_dir") or None,
                             "excludes": excludes, "order": i}
        # 1) explicit rules (strongest)
        for j, r in enumerate(c.get("rule") or [], 1):
            where = f"course {cid}: rule #{j}"
            if not isinstance(r, dict) or "pattern" not in r:
                self.errors.append(f"{where}: missing 'pattern'")
                continue
            srcs = r.get("source") or ["title"]
            srcs = [srcs] if isinstance(srcs, str) else srcs
            topic = r.get("topic_pattern")
            self._rule(cid, 0, srcs, self._rx(r["pattern"], where), f"rule #{j}",
                       unit=r.get("unit"),
                       topic_rx=self._rx(topic, where + " topic_pattern") if topic else None)
        # 2) the course id itself (folder names, note names, Konsole titles)
        id_rx = self._rx(r"(?<![A-Za-z0-9])" + re.escape(cid) + r"(?![A-Za-z0-9])", cid)
        self._rule(cid, 1, ["title", "path"], id_rx, "id")
        # 3) keywords (course names as they appear on YouTube, in folders, ...)
        ksrc = c.get("keyword_sources") or ["title", "path"]
        for kw in c.get("keywords") or []:
            self._rule(cid, 2, ksrc, self._rx(kw, f"course {cid}: keyword"), f"keyword {kw}")

    # ----- queries -----

    def track_of(self, cid):
        return (self.courses.get(cid) or {}).get("track") or cid

    def name_of(self, cid):
        return (self.courses.get(cid) or {}).get("name")

    def clean_title(self, title):
        t = title.strip()
        for rx in self.strip_rx:
            t = rx.sub("", t).strip()
        return t

    def find_unit(self, text):
        if not self.unit_rx:
            return None
        m = self.unit_rx.search(text)
        if not m:
            return None
        kind = KIND_NAMES.get(m.group("kind").lower())
        if not kind:
            return None
        num = int(m.group("num"))
        return f"{kind}{num:02d}" if kind in PAD_KINDS else f"{kind}{num}"

    def candidates(self, text, source):
        """All rules matching text for this source, best first:
        explicit rule > course id > keyword; then the longest match; then file order."""
        out = []
        for r in self.rules:
            if source not in r["sources"]:
                continue
            m = r["rx"].search(text)
            if not m:
                continue
            if any(x.search(text) for x in self.courses[r["course"]]["excludes"]):
                continue
            out.append(((r["rank"], -(m.end() - m.start()), r["order"]), r, m))
        out.sort(key=lambda x: x[0])
        return [(r, m) for _, r, m in out]

    def _hit(self, course, unit, topic, resource, via):
        return {"course": course, "unit": unit or None,
                "topic": (topic or "").strip()[:140] or None,
                "resource": (resource or "").strip()[:140], "via": via}

    def detect_title(self, cls, title, note=None):
        """Course hit for a window / media / note title, or None."""
        if note:
            note = note.strip()
            m = self.note_rx.match(note)
            if m:
                return self._hit(m.group(1), m.group(2), m.group(3), note, "note")
            text = note
        else:
            text = self.clean_title(title)
        if not text:
            return None
        cand = self.candidates(text, "title")
        if cand:
            r, m = cand[0]
            groups = {k: (v or "") for k, v in m.groupdict().items()}
            unit = render(r["unit"], groups) if r["unit"] else None
            unit = unit or self.find_unit(text)
            topic = None
            if r["topic_rx"]:
                mt = r["topic_rx"].search(text)
                if mt:
                    topic = mt.groupdict().get("topic") or (mt.group(1) if mt.groups() else mt.group(0))
            if not topic and "|" in text:
                topic = text.rsplit("|", 1)[1]
            return self._hit(r["course"], unit, topic, text, r["label"])
        legacy = self.settings["legacy_note_course"]
        if legacy and note and CYBER_RE.match(note):
            return self._hit(legacy, None, note, note, "note")
        return None

    def detect_path(self, path):
        """Course hit for a folder or file path (command folder, changed file)."""
        text = str(path).replace("\\", "/")
        cand = self.candidates(text, "path")
        if not cand:
            return None
        r, _m = cand[0]
        return self._hit(r["course"], self.find_unit(text), None,
                         text.rsplit("/", 1)[-1], r["label"])

    def explain(self, text, source):
        """Every rule that matches text (for the 'match' command), best first."""
        return [{"course": r["course"], "label": r["label"], "rank": r["rank"],
                 "matched": m.group(0)[:60]} for r, m in self.candidates(text, source)]


def find_config(explicit=None):
    cands = []
    if explicit:
        cands.append(Path(explicit).expanduser())
    if os.environ.get("STUDY_CONFIG"):
        cands.append(Path(os.environ["STUDY_CONFIG"]).expanduser())
    cands.append(Path.home() / ".config/study-tracker/courses.toml")
    cands.append(Path(__file__).resolve().parent / "courses.toml")
    for p in cands:
        if p.is_file():
            return p
    return None


def load_config(path=None):
    """Never raises: a broken file gives an empty config with .errors filled."""
    p = find_config(path)
    if p is None:
        cfg = Config({})
        cfg.errors.append("courses.toml not found (looked next to the script and "
                          "in ~/.config/study-tracker/)")
        return cfg
    try:
        data = tomllib.loads(p.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as e:
        cfg = Config({}, p)
        cfg.errors.append(f"{p}: {e}")
        return cfg
    return Config(data, p)


def _toml_str(s):
    # TOML literal string when possible (no escaping), else a basic string
    if "'" not in s and not any(ord(ch) < 32 for ch in s):
        return f"'{s}'"
    # JSON escapes are valid TOML; only DEL has to be escaped by hand
    return json.dumps(s, ensure_ascii=False).replace("\x7f", "\\u007f")


def render_course_entry(cid, track=None, keywords=None, description=None):
    """Text of a new [[course]] entry (appended to courses.toml as text, so the
    comments and layout of the file are kept)."""
    kws = list(keywords) if keywords else [re.escape(cid)]
    return ("\n[[course]]\n"
            f"id = {_toml_str(cid)}\n"
            + (f"description = {_toml_str(description)}\n" if description else "") +
            f"track = {_toml_str(track or cid)}\n"
            f"keywords = [{', '.join(_toml_str(k) for k in kws)}]\n")


def resource_line(r, with_course=None):
    extra = f"{r['min']} min"
    if r.get("pos") is not None and r["kind"] == "media":
        extra += f", stopped at {fmt_pos(r['pos'])}"
    prefix = f"[{r['course']}] " if with_course and r["course"] != with_course else ""
    return f"{prefix}{r['name']} ({extra})"
