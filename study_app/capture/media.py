"""Playing media (playerctl).

The focused window is not enough for videos: you often LISTEN to a lecture while the
terminal or Obsidian is focused. playerctl reads what is playing (MPRIS: YouTube in
Brave gives the title and the position). The watcher polls it every few seconds during
the study part and leaves the last polled state in media.json for `study stop`.
"""
import json
import shutil
import subprocess
import time

from .. import settings
from ..settings import cfg
from ..state import write_json_atomic

MAX_POLL_GAP_SEC = 10.0   # a suspend must not count as playing time
MIN_MEDIA_SEC = 10        # shorter plays are ignored
PLAYERCTL_FORMAT = "{{status}}\t{{position}}\t{{playerName}}\t{{title}}"


class MediaTracker:
    """Accumulates the playing seconds of every title during one study part."""

    def __init__(self):
        self.items = {}      # title -> {"sec", "pos", "player"}
        self._last_poll = None

    def reset(self):
        self.items = {}
        self._last_poll = None

    def skip_clock(self):
        """Call while paused: the next poll must not count the paused time."""
        self._last_poll = None

    def tick(self, session_start, cycle_start):
        """One poll. Silent no-op without playerctl or when disabled in courses.toml."""
        if not cfg().settings.get("media") or not shutil.which("playerctl"):
            return
        now = time.time()
        last, self._last_poll = self._last_poll, now
        elapsed = 0.0 if last is None else min(now - last, MAX_POLL_GAP_SEC)
        out = _poll_playerctl()
        if out is None:
            return
        for line in out.splitlines():
            self._add_playing(line, elapsed)
        self._save(session_start, cycle_start)

    def _add_playing(self, line, elapsed):
        parts = line.split("\t", 3)
        if len(parts) < 4 or parts[0].strip() != "Playing" or not parts[3].strip():
            return
        item = self.items.setdefault(parts[3].strip(), {"sec": 0.0, "pos": None, "player": None})
        item["sec"] += elapsed
        item["player"] = parts[2].strip() or item.get("player")
        try:
            item["pos"] = float(parts[1]) / 1_000_000  # playerctl gives microseconds
        except ValueError:
            pass

    def _save(self, session_start, cycle_start):
        # Atomic, no lock: `study stop` runs in another process and cannot see this object.
        try:
            write_json_atomic(settings.MEDIA_FILE, {
                "session": session_start, "cycle_start": cycle_start,
                "ts": time.time(), "items": self.items})
        except OSError:
            pass

    def collect(self):
        return media_hits(self.items)


def _poll_playerctl():
    try:
        out = subprocess.run(["playerctl", "-a", "metadata", "--format", PLAYERCTL_FORMAT],
                             capture_output=True, text=True, timeout=3)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout if out.returncode == 0 else None


def read_saved_media(s, c):
    """Media state of the unfinished study part `c`, as the watcher left it. Empty when
    the file is missing or belongs to another session / study part."""
    try:
        d = json.loads(settings.MEDIA_FILE.read_text())
    except (OSError, ValueError):
        return {}
    if not isinstance(d, dict) or d.get("session") != s["start"] or d.get("cycle_start") != c["start"]:
        return {}
    items = d.get("items")
    return items if isinstance(items, dict) else {}


def media_hits(items, cap=None):
    """Polled media -> (hits, unmatched). `cap` limits each title (stop reads old data)."""
    hits, unmatched = [], []
    for title, it in items.items():
        sec = it["sec"] if cap is None else min(it["sec"], cap)
        if sec < MIN_MEDIA_SEC:
            continue
        hit = cfg().detect_title("media", title)
        if hit:
            hits.append({"kind": "media", "course": hit["course"], "unit": hit["unit"],
                         "topic": hit["topic"], "resource": hit["resource"],
                         "sec": round(sec), "pos": it.get("pos")})
        else:
            unmatched.append({"title": title[:120], "sec": round(sec)})
    return hits, unmatched


def last_media(items):
    """What was playing when the part ended, for the "Media at stop" section."""
    return [{"title": title[:120], "player": it.get("player"), "pos": it.get("pos")}
            for title, it in sorted(items.items())]
