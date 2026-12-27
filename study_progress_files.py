#!/usr/bin/env python3
"""Reading the *-progress.md checkbox files. Only READS files."""
from __future__ import annotations

import os
import re
from pathlib import Path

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
