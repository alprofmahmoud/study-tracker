"""Chess puzzles solved during a break (Lichess activity API)."""
import json
import urllib.request

from ..settings import opt, user_path


def token_file():
    return user_path(opt("lichess_token_file"))


def _fetch_activity():
    token = token_file().read_text().strip()
    req = urllib.request.Request(
        f"https://lichess.org/api/puzzle/activity?max={opt('lichess_max_puzzles')}",
        headers={"Authorization": f"Bearer {token}", "Accept": "application/x-ndjson"})
    with urllib.request.urlopen(req, timeout=15) as r:
        return r.read().decode("utf-8", errors="replace").splitlines()


def collect_puzzles(start_ts, end_ts):
    """Puzzles solved between the two timestamps, None on failure, {} without a token
    (Lichess is optional). The time filter is done here, so it works even if the API
    ignores date params. Only the newest lichess_max_puzzles rows are fetched, so a
    late retry can miss puzzles of an old break."""
    if not token_file().exists():
        return {}
    try:
        lines = _fetch_activity()
    except OSError:  # URLError and HTTPError are subclasses of OSError
        return None
    items = list(_puzzles_between(lines, start_ts, end_ts))
    ratings = [i["rating"] for i in items if i["rating"]]
    return {"count": len(items), "solved": sum(1 for i in items if i["win"]),
            "avg_rating": round(sum(ratings) / len(ratings)) if ratings else None,
            "items": items}


def _puzzles_between(lines, start_ts, end_ts):
    for line in lines:
        if not line.strip():
            continue
        try:
            a = json.loads(line)
            t = a["date"] / 1000  # Lichess dates are in milliseconds
        except (ValueError, KeyError):
            continue
        if t > end_ts:
            continue
        if t < start_ts:
            return  # newest first, so everything after this is older
        pz = a.get("puzzle") or {}
        yield {"id": pz.get("id", "?"), "win": bool(a.get("win")), "rating": pz.get("rating")}


def puzzle_summary(pz):
    """One-line summary for the page body, or None when there were no puzzles."""
    if not pz or not pz.get("count"):
        return None
    head = f"{pz['count']} played, {pz['solved']} solved"
    detail = " · ".join(f"{i['id']} {'✓' if i['win'] else '✗'} ({i['rating']})" for i in pz["items"])
    return f"{head} · {detail}"
