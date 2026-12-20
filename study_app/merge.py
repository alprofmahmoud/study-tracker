"""Pure merging of the captured data of two study parts (b happened after a)."""


def merge_all(parts, merge):
    """Fold `parts` with `merge`; None entries are skipped, all-None gives None."""
    present = [p for p in parts if p is not None]
    if not present:
        return None
    merged = present[0]
    for part in present[1:]:
        merged = merge(merged, part)
    return merged


def merge_cmds(a, b):
    a, b = a or {}, b or {}
    if not b:
        return a
    if not a:
        return b
    hits = {}
    for h in list(a.get("course_hits") or []) + list(b.get("course_hits") or []):
        key = (h["course"], h.get("unit"))
        hits[key] = hits.get(key, 0) + h["n"]
    return {"count": (a.get("count") or 0) + (b.get("count") or 0),
            "failed": (a.get("failed") or 0) + (b.get("failed") or 0),
            "items": list(a.get("items") or []) + list(b.get("items") or []),
            "course_hits": [{"course": k[0], "unit": k[1], "n": n} for k, n in hits.items()]}


def _sum_by_key(a, b):
    out = dict(a or {})
    for k, v in (b or {}).items():
        out[k] = out.get(k, 0) + v
    return out


def _merge_window_hits(a, b):
    hits = {}
    for h in list(a or []) + list(b or []):
        key = (h["course"], h.get("unit"), h.get("topic"), h["resource"])
        if key in hits:
            hits[key]["sec"] += h["sec"]
        else:
            hits[key] = dict(h)
    return list(hits.values())


def _merge_unmatched_windows(a, b):
    by_title = {}
    for u in list(a or []) + list(b or []):
        key = (u["tool"], u["title"])
        by_title[key] = by_title.get(key, 0) + u["sec"]
    top = sorted(by_title.items(), key=lambda kv: -kv[1])[:12]
    return [{"tool": k[0], "title": k[1], "sec": v} for k, v in top]


def merge_wins(a, b):
    a, b = a or {}, b or {}
    if not b:
        return a
    if not a:
        return b
    minutes = {k: round(v, 1) for k, v in _sum_by_key(a.get("minutes"), b.get("minutes")).items()}
    notes = _sum_by_key(a.get("notes"), b.get("notes"))
    return {"minutes": minutes, "switches": a.get("switches", 0) + b.get("switches", 0),
            "note": max(notes, key=notes.get) if notes else None, "notes": notes,
            "hits": _merge_window_hits(a.get("hits"), b.get("hits")),
            "unmatched": _merge_unmatched_windows(a.get("unmatched"), b.get("unmatched"))}


def merge_media_hits(a, b):
    """A resource seen in both parts is summed and moved to the end, so the newest
    media stays last (it decides "Stopped At")."""
    def key(h):
        return (h["course"], h.get("unit"), h.get("topic"), h["resource"])
    out = {key(h): dict(h) for h in a or []}
    for h in b or []:
        k = key(h)
        if k in out:
            old = out.pop(k)
            h = {**old, "sec": old["sec"] + h["sec"],
                 "pos": h.get("pos") if h.get("pos") is not None else old.get("pos")}
        out[k] = dict(h)
    return list(out.values())


def merge_media_unmatched(a, b):
    totals = {}
    for u in list(a or []) + list(b or []):
        totals[u["title"]] = totals.get(u["title"], 0) + u["sec"]
    return [{"title": k, "sec": v} for k, v in totals.items()]
