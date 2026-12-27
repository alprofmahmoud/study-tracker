#!/usr/bin/env python3
"""Choosing the course / unit / topic of a session. Pure logic, no I/O."""
from __future__ import annotations

from collections import defaultdict

# ---------- the decision ----------

class _Signals:
    """Collects the evidence of every captured signal."""

    def __init__(self, weights):
        self.cw, self.fw, self.mw = weights
        self.ev = defaultdict(lambda: {"window": 0.0, "media": 0.0, "time": 0.0,
                                       "commands": 0, "files": 0})
        self.units = defaultdict(lambda: defaultdict(float))
        self.topics = defaultdict(lambda: defaultdict(float))
        self.res = {}
        self.unmatched = defaultdict(float)
        self.last_media = None

    def credit(self, h, weight):
        if h.get("unit"):
            self.units[h["course"]][h["unit"]] += weight
        if h.get("topic"):
            self.topics[h["course"]][h["topic"]] += weight

    def _resource(self, course, name, sec, pos, kind):
        # One entry per (course, name). It is a "media" entry if the resource
        # was playing at any point, so a video seen as a window in one cycle
        # and as playing media in another is listed once.
        r = self.res.setdefault((course, name), {"sec": 0.0, "pos": None, "kind": kind})
        r["sec"] += sec
        if kind == "media":
            r["kind"] = "media"
        if pos is not None:
            r["pos"] = pos

    def _merge_focus_and_media(self, c):
        """(course, unit, topic, resource) -> {"window": s, "media": s, "pos": p}"""
        per = {}

        def entry(h):
            k = (h["course"], h.get("unit"), h.get("topic"), h["resource"])
            return per.setdefault(k, {"window": 0.0, "media": 0.0, "pos": None})

        for h in (c.get("wins") or {}).get("hits") or []:
            entry(h)["window"] += h["sec"]
        for h in c.get("media_hits") or []:
            e = entry(h)
            e["media"] += h["sec"] * self.mw
            e["pos"] = h.get("pos")
            self.last_media = h
        return per

    def add_cycle(self, c):
        # The same video is often both FOCUSED and PLAYING: that is one stretch of
        # time, not two. Per cycle and resource only the larger of the two counts.
        for (course, unit, topic, name), e in self._merge_focus_and_media(c).items():
            sec = max(e["window"], e["media"])
            self.ev[course]["window"] += e["window"]
            self.ev[course]["media"] += e["media"] / self.mw if self.mw else 0
            self.ev[course]["time"] += sec
            self.credit({"course": course, "unit": unit, "topic": topic}, sec)
            self._resource(course, name, sec, e["pos"], "media" if e["media"] else "window")
        for u in (c.get("wins") or {}).get("unmatched") or []:
            self.unmatched[(u["tool"], u["title"])] += u["sec"]
        for u in c.get("media_unmatched") or []:
            self.unmatched[("Media", u["title"])] += u["sec"]
        for h in (c.get("cmds") or {}).get("course_hits") or []:
            self.ev[h["course"]]["commands"] += h["n"]
            self.credit(h, h["n"] * self.cw)

    def add_file(self, h):
        self.ev[h["course"]]["files"] += 1
        self.credit(h, self.fw)

    def evidence(self):
        out = {}
        for cid, e in self.ev.items():
            score = e["time"] + e["commands"] * self.cw + e["files"] * self.fw
            out[cid] = {"window_min": round(e["window"] / 60, 1),
                        "media_min": round(e["media"] / 60, 1),
                        "commands": e["commands"], "files": e["files"],
                        "score": round(score, 1)}
        return out

    def resources(self, limit):
        ranked = sorted(self.res.items(), key=lambda kv: -kv[1]["sec"])
        return [{"course": c, "kind": v["kind"], "name": n, "min": round(v["sec"] / 60, 1),
                 "pos": v["pos"]}
                for (c, n), v in ranked if v["sec"] >= 20][:limit]

    def unmatched_titles(self):
        ranked = sorted(self.unmatched.items(), key=lambda kv: -kv[1])
        return [{"tool": t, "title": title[:120], "min": round(sec / 60, 1)}
                for (t, title), sec in ranked if sec >= 20][:15]

    def units_of(self, course, min_sec):
        if not course or course not in self.units:
            return []
        ranked = sorted(self.units[course].items(), key=lambda kv: -kv[1])
        return [u for i, (u, wt) in enumerate(ranked) if i == 0 or wt >= min_sec][:3]

    def topic_of(self, course):
        if not course or course not in self.topics:
            return None
        return max(self.topics[course], key=self.topics[course].get)


def _winner(cfg, evidence):
    if not evidence:
        return None
    return max(evidence, key=lambda k: (evidence[k]["score"],
                                        -cfg.courses.get(k, {}).get("order", 10**6)))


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
    signals = _Signals(tuple(float(st[k]) for k in
                             ("command_weight_sec", "file_weight_sec", "media_weight")))
    for c in cycles:
        signals.add_cycle(c)
    for h in files or []:
        signals.add_file(h)

    evidence = signals.evidence()
    total = sum(e["score"] for e in evidence.values())
    winner = _winner(cfg, evidence)
    # 'study note ...' decides everything. A text that matches no course
    # gives course=None (track "Other"), never a half-detected course.
    forced_values = forced or {}
    track = None
    if forced:
        winner, track = forced.get("course"), forced.get("track")

    unit_list = signals.units_of(winner, st["min_unit_sec"])
    topic = signals.topic_of(winner)
    if forced_values.get("unit"):
        unit_list = [forced_values["unit"]]
    topic = forced_values.get("topic") or topic

    last = signals.last_media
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
        "resources": signals.resources(int(st["max_resources"])),
        "unmatched": signals.unmatched_titles(),
        "last_media": ({"name": last["resource"], "pos": last.get("pos"), "course": last["course"]}
                       if last else None),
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
