"""park (off-topic ideas) and note (manual course/unit/topic override)."""
import time

from ..detection import forced_hit
from ..registry import command
from ..state import load, save, state_lock


def _configure_park(p):
    p.add_argument("idea", nargs="+")


@command("park", help="save an off-topic idea for later (Parking DB)",
         configure=_configure_park, group="notes")
def cmd_park(args):
    text = " ".join(args.idea).strip()
    with state_lock():
        s = load()
        if not s:
            print("No active session. Start one first.")
            return
        if not text:
            print("Empty idea, nothing saved.")
            return
        s.setdefault("ideas", []).append({"text": text, "ts": time.time(), "synced": False})
        save(s)
        print(f"Parked ({len(s['ideas'])}). Back to studying.")


def _configure_note(p):
    p.add_argument("name", nargs="+")


@command("note", help="force the course / unit / topic of this session (free text)",
         configure=_configure_note, group="notes")
def cmd_note(args):
    """Accepts a full note name or free text, e.g. "L2-6006 Lec05" or
    "L1-15-122-Lec03-Stacks-Notes"."""
    with state_lock():
        s = load()
        if not s:
            print("No active session.")
            return
        s["note"] = " ".join(args.name).strip()
        save(s)
        print(f"Note set: {s['note']}")
        h = forced_hit(s)
        print(f"Will be logged as: course={h.get('course') or h.get('track')} "
              f"unit={h.get('unit')} topic={h.get('topic')}")
