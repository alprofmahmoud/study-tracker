#!/usr/bin/env python3
"""study_courses: course / unit / topic detection for the study tracker.

Pure logic: it only READS files (courses.toml, progress files) and never writes
anything. The settings live in courses.toml, so a new course or a new title
pattern never needs a code change.

Signals (all matched with the same course rules):
  * window titles   (KWin journal events: browser tab, Obsidian note, Konsole, ...)
  * media titles    (what is PLAYING, via playerctl: works even when the
                     YouTube tab is not the focused window)
  * command folders (the directory each atuin command ran in)
  * changed files   (git status of the work folder at the end of the session)

Every signal becomes a number of "seconds of evidence" and the course with the
highest total wins (see decide()). Focus time is the main weight; commands and
files are small extras that break ties.
"""
from __future__ import annotations

import os
import re
import tomllib
from collections import defaultdict
from pathlib import Path
from string import Formatter

# Obsidian note names (the naming convention of study-init.sh)
NOTE_RE = re.compile(r"^((?:L\d|P)-.+?)-((?:Lec|Vid)\d+)-(.+)-(Notes|Slides|Transcript)$")
CYBER_RE = re.compile(r"^(\d+)\s+(.+)$")
LEGACY_CYBER_COURSE = "Cybersecurity"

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


class Config:
    def __init__(self, data=None, path=None):
        data = data or {}
        self.path = path
        self.errors = []
        self.settings = {**DEFAULTS, **(data.get("settings") or {})}
        self.git = dict(data.get("git") or {})
        self.courses = {}   # id -> {"id", "name", "track", "excludes", "order"}
        self.rules = []
        self.unit_rx = self._rx(self.settings["unit_regex"], "settings.unit_regex")
        if self.unit_rx and not {"kind", "num"} <= set(self.unit_rx.groupindex):
            self.errors.append("settings.unit_regex must define the groups 'kind' and 'num'")
            self.unit_rx = None
        self.strip_rx = [rx for rx in (self._rx(p, "settings.title_strip")
                                       for p in self.settings["title_strip"]) if rx]
        for key in data.get("settings") or {}:
            if key not in DEFAULTS:
                self.errors.append(f"settings.{key}: unknown setting (typo?)")
        for i, c in enumerate(data.get("course") or []):
            self._add_course(i, c)

    # ----- building -----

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
            if "pattern" not in r:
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
            m = NOTE_RE.match(note)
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
        if note and CYBER_RE.match(note):
            return self._hit(LEGACY_CYBER_COURSE, None, note, note, "note")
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


# ---------- the decision ----------

def decide(cfg, cycles, files=None, forced=None):
    """Pick the course / unit / topic of a session from all captured signals.

    cycles: finished cycles. They may contain
        wins["hits"], wins["unmatched"]       (window titles)
        media_hits, media_unmatched           (playing media)
        cmds["course_hits"]                   (command folders)
    files:  hits of the changed files (from detect_path)
    forced: a hit from 'study note', it overrides the course choice
    Returns a JSON-friendly dict (stored in session.json and shown by 'explain').
    """
    st = cfg.settings
    cw, fw, mw = float(st["command_weight_sec"]), float(st["file_weight_sec"]), float(st["media_weight"])
    ev = defaultdict(lambda: {"window": 0.0, "media": 0.0, "time": 0.0, "commands": 0, "files": 0})
    units = defaultdict(lambda: defaultdict(float))
    topics = defaultdict(lambda: defaultdict(float))
    res = {}
    unmatched = defaultdict(float)
    last_media = None

    def credit(h, weight):
        if h.get("unit"):
            units[h["course"]][h["unit"]] += weight
        if h.get("topic"):
            topics[h["course"]][h["topic"]] += weight

    def resource(h, kind):
        # One entry per (course, name). It is a "media" entry if the resource
        # was playing at any point, so a video seen as a window in one cycle
        # and as playing media in another is listed once.
        r = res.setdefault((h["course"], h["resource"]), {"sec": 0.0, "pos": None, "kind": kind})
        r["sec"] += h["sec"]
        if kind == "media":
            r["kind"] = "media"
        if h.get("pos") is not None:
            r["pos"] = h["pos"]

    # The same video is often both FOCUSED and PLAYING: that is one stretch of
    # time, not two. Per cycle and resource only the larger of the two counts.
    for c in cycles:
        w = c.get("wins") or {}
        per = {}  # (course, unit, topic, resource) -> {"window": s, "media": s, "pos": p}
        for h in w.get("hits") or []:
            k = (h["course"], h.get("unit"), h.get("topic"), h["resource"])
            per.setdefault(k, {"window": 0.0, "media": 0.0, "pos": None})["window"] += h["sec"]
        for h in c.get("media_hits") or []:
            k = (h["course"], h.get("unit"), h.get("topic"), h["resource"])
            e = per.setdefault(k, {"window": 0.0, "media": 0.0, "pos": None})
            e["media"] += h["sec"] * mw
            e["pos"] = h.get("pos")
            last_media = h
        for (course, unit, topic, name), e in per.items():
            h = {"course": course, "unit": unit, "topic": topic, "resource": name}
            sec = max(e["window"], e["media"])
            ev[course]["window"] += e["window"]
            ev[course]["media"] += e["media"] / mw if mw else 0
            ev[course]["time"] += sec
            credit(h, sec)
            resource({**h, "sec": sec, "pos": e["pos"]}, "media" if e["media"] else "window")
        for u in w.get("unmatched") or []:
            unmatched[(u["tool"], u["title"])] += u["sec"]
        for u in c.get("media_unmatched") or []:
            unmatched[("Media", u["title"])] += u["sec"]
        for h in (c.get("cmds") or {}).get("course_hits") or []:
            ev[h["course"]]["commands"] += h["n"]
            credit(h, h["n"] * cw)
    for h in files or []:
        ev[h["course"]]["files"] += 1
        credit(h, fw)

    evidence = {}
    for cid, e in ev.items():
        score = e["time"] + e["commands"] * cw + e["files"] * fw
        evidence[cid] = {"window_min": round(e["window"] / 60, 1),
                         "media_min": round(e["media"] / 60, 1),
                         "commands": e["commands"], "files": e["files"],
                         "score": round(score, 1)}
    total = sum(e["score"] for e in evidence.values())
    winner = max(evidence, key=lambda k: (evidence[k]["score"], -cfg.courses.get(k, {}).get("order", 10**6))) \
        if evidence else None
    forced_unit = forced_topic = None
    track = None
    if forced:
        # 'study note ...' decides everything. A text that matches no course
        # gives course=None (track "Other"), never a half-detected course.
        winner = forced.get("course")
        track = forced.get("track")
        forced_unit, forced_topic = forced.get("unit"), forced.get("topic")

    unit_list = []
    if winner and winner in units:
        ranked = sorted(units[winner].items(), key=lambda kv: -kv[1])
        unit_list = [u for i, (u, wt) in enumerate(ranked) if i == 0 or wt >= st["min_unit_sec"]][:3]
    topic = None
    if winner and winner in topics:
        topic = max(topics[winner], key=topics[winner].get)
    if forced_unit:
        unit_list = [forced_unit]
    if forced_topic:
        topic = forced_topic

    resources = [{"course": c, "kind": v["kind"], "name": n, "min": round(v["sec"] / 60, 1),
                  "pos": v["pos"]}
                 for (c, n), v in sorted(res.items(), key=lambda kv: -kv[1]["sec"])
                 if v["sec"] >= 20][:int(st["max_resources"])]
    um = [{"tool": t, "title": title[:120], "min": round(sec / 60, 1)}
          for (t, title), sec in sorted(unmatched.items(), key=lambda kv: -kv[1]) if sec >= 20][:15]
    d = {
        "course": winner,
        "track": track or (cfg.track_of(winner) if winner else "Other"),
        "name": cfg.name_of(winner) if winner else None,
        "unit": unit_list[0] if unit_list else None,
        "units": unit_list,
        "unit_text": ", ".join(unit_list) or None,
        "topic": topic,
        "share": round(evidence[winner]["score"] / total, 2) if winner in evidence and total else None,
        "forced": bool(forced),
        "evidence": evidence,
        "resources": resources,
        "unmatched": um,
        "last_media": ({"name": last_media["resource"], "pos": last_media.get("pos"),
                        "course": last_media["course"]}
                       if last_media else None),
    }
    d["evidence_text"] = evidence_text(d)
    return d


def evidence_text(d):
    if not d.get("course"):
        return f"Set by hand: {d.get('track')}." if d.get("forced") else "No course detected."
    e = (d.get("evidence") or {}).get(d["course"]) or {}
    share = f" ({round(d['share'] * 100)}%)" if d.get("share") else ""
    how = "set by hand" if d.get("forced") else "detected"
    return (f"{d['course']} {how}{share}: windows {e.get('window_min', 0)} min, "
            f"media {e.get('media_min', 0)} min, commands {e.get('commands', 0)}, "
            f"files {e.get('files', 0)}")


# ---------- progress files (*-progress.md) ----------
#
# One folder per course (settings.progress_dir, default "<course-id>-progress")
# inside the course folder. Its direct children named *-progress.md hold
# checkbox lists. Only checkbox lines count; code fences are ignored.

PROGRESS_SUFFIX_RE = re.compile(r"-progress\.md$", re.IGNORECASE)
CHECKBOX_RE = re.compile(r"^\s*[-*]\s+\[([ xX])\](?:\s+(.*))?\s*$")
LECTURE_NUM_RES = (
    re.compile(r"(?<![A-Za-z])(?:lecture|lec|video|vid)[\s_#.\-]*0*(\d{1,3})(?!\d)", re.IGNORECASE),
    re.compile(r"(?<![A-Za-z])(?:week|lab|hw|pset|ps|chapter|unit)[\s_#.\-]*0*(\d{1,3})(?!\d)",
               re.IGNORECASE),
)
MAX_ITEM_CHARS = 120


def progress_folder(cfg, work, cid):
    """Path of the progress folder of a course, or None when the template is unsafe
    (absolute path or '..'). The folder may not exist."""
    tpl = (cfg.courses.get(cid) or {}).get("progress_dir") or cfg.settings["progress_dir"]
    rel = str(tpl).replace("{course_id}", cid).strip()
    if not rel or os.path.isabs(rel) or ".." in Path(rel).parts:
        return None
    return Path(work) / cid / rel


def lecture_number(name, cid):
    """Lecture number from a progress file name, or None. The course id and the
    '-progress.md' suffix are removed first, so digits inside ids like
    L1-15-122 are never taken for a lecture number. Lec1 == Lec01."""
    stem = PROGRESS_SUFFIX_RE.sub("", name)
    stem = re.sub(re.escape(cid), "", stem, flags=re.IGNORECASE)
    for rx in LECTURE_NUM_RES:
        m = rx.search(stem)
        if m:
            return int(m.group(1))
    return None


def parse_checkboxes(text):
    """[(checked, text)] of the checkbox lines, in file order. Lines inside
    ``` fences are ignored. Nested (indented) checkboxes count."""
    out, fenced = [], False
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            fenced = not fenced
            continue
        if fenced:
            continue
        m = CHECKBOX_RE.match(line)
        if m:
            body = (m.group(2) or "").strip() or "(empty)"
            if len(body) > MAX_ITEM_CHARS:
                body = body[:MAX_ITEM_CHARS - 1] + "…"
            out.append((m.group(1) in "xX", body))
    return out


def parse_tree(text):
    """[(leaf, section)] aligned with parse_checkboxes(text). `leaf` is False for a
    checkbox that has nested checkboxes; `section` is the text of the parent."""
    rows, fenced = [], False
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            fenced = not fenced
        elif not fenced and CHECKBOX_RE.match(line):
            rows.append(line.expandtabs(4))
    depth = [len(x) - len(x.lstrip()) for x in rows]
    items = parse_checkboxes(text)
    out, parents = [], []
    for i, d in enumerate(depth):
        while parents and parents[-1][0] >= d:
            parents.pop()
        leaf = i + 1 >= len(depth) or depth[i + 1] <= d
        out.append((leaf, parents[-1][1].strip("* ") if parents else None))
        parents.append((d, items[i][1]))
    return out


def scan_progress(folder, cid):
    """Progress files of a course, in reading order (lecture number, files without
    a number first, ties by file name). Returns
    {"folder_exists": bool, "files": [{"name", "path", "items": [(checked, text)]}]}.
    Never raises: an unreadable file is listed with items=None."""
    folder = Path(folder) if folder else None
    res = {"folder_exists": bool(folder and folder.is_dir()), "files": []}
    if not res["folder_exists"]:
        return res
    try:
        names = [p for p in folder.iterdir()
                 if p.is_file() and PROGRESS_SUFFIX_RE.search(p.name)]
    except OSError:
        return res
    for p in names:
        try:
            text = p.read_text(encoding="utf-8-sig", errors="replace")
            items, tree = parse_checkboxes(text), parse_tree(text)
        except OSError:
            items, tree = None, []
        res["files"].append({"name": p.name, "path": str(p), "items": items, "tree": tree,
                             "num": lecture_number(p.name, cid)})
    res["files"].sort(key=lambda f: (f["num"] is not None, f["num"] or 0, f["name"].lower(),
                                     f["name"]))
    return res


def leaf_items(f):
    """[(checked, text, section)] of the child checkboxes of one scanned file."""
    items = f.get("items") or []
    tree = f.get("tree") or [(True, None)] * len(items)
    return [(c, text, sec) for (c, text), (leaf, sec) in zip(items, tree) if leaf]


def ticked_items(scan):
    """[(key, text, section)] of the ticked child checkboxes, in reading order."""
    return [(f"{f['name']}|{sec}|{text}", text, sec)
            for f in scan["files"] for c, text, sec in leaf_items(f) if c]


def progress_summary(scan):
    """Where the user is in a course. None when it has no progress files.
    Only child checkboxes count; a parent heading is never an item.
    "next" is the first unchecked item after the last finished one."""
    files = scan["files"]
    if not files:
        return None
    flat, no_box = [], None
    for f in files:
        leaves = leaf_items(f)
        if not leaves and no_box is None:
            no_box = f["name"]
        flat += [(c, {"text": text, "file": f["name"], "section": sec}) for c, text, sec in leaves]
    last = max((i for i, (c, _) in enumerate(flat) if c), default=-1)
    open_items = [(i, item) for i, (c, item) in enumerate(flat) if not c]
    nxt = next((item for i, item in open_items if i > last),
               open_items[0][1] if open_items else None)
    return {"done": sum(1 for c, _ in flat if c), "total": len(flat),
            "finished": nxt is None and no_box is None,
            "last_done": flat[last][1] if last >= 0 else None,
            "next": nxt, "no_checkboxes": no_box}


def _toml_str(s):
    # TOML literal string when possible (no escaping), else a basic string
    if "'" not in s and not any(ord(ch) < 32 for ch in s):
        return f"'{s}'"
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def render_course_entry(cid, name=None, track=None, keywords=None):
    """Text of a new [[course]] entry (appended to courses.toml as text, so the
    comments and layout of the file are kept)."""
    kws = list(keywords) if keywords else [re.escape(cid)]
    return ("\n[[course]]\n"
            f"id = {_toml_str(cid)}\n"
            f"name = {_toml_str(name or cid)}\n"
            f"track = {_toml_str(track or cid)}\n"
            f"keywords = [{', '.join(_toml_str(k) for k in kws)}]\n")


def resource_line(r, with_course=None):
    extra = f"{r['min']} min"
    if r.get("pos") is not None and r["kind"] == "media":
        extra += f", stopped at {fmt_pos(r['pos'])}"
    prefix = f"[{r['course']}] " if with_course and r["course"] != with_course else ""
    return f"{prefix}{r['name']} ({extra})"
