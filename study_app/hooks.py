"""A tiny event bus: optional features plug into the core here.

The core announces *what happened* (`emit`); a feature (snapshots, ...) listens.
Deleting a feature file therefore removes it without touching the core.
A failing listener only notifies; it never stops a session.
"""
import sys
from collections import defaultdict

from .desktop import notify
from .errlog import log_exception

# Event names (the contract between the core and its features).
STUDY_PART_ENDED = "study_part_ended"        # (start)            watcher, after the screen lock
OPEN_CYCLE_MERGED = "open_cycle_merged"      # (s, from_n, into_n) stop merged an unfinished part
SESSION_CLOSING = "session_closing"          # (s)                state lock held
SESSION_COMMITTED = "session_committed"      # (s, g)             after commit + push of the session
CLOSE_PUSH = "close_push"                    # (s, g, state, ctx) every stop
SNAPSHOT_BLOCKS = "snapshot_blocks"          # (s) -> Notion blocks of the one snapshot list

_listeners = defaultdict(list)


def on(event, fn=None):
    """Register `fn` for `event`; usable as a decorator `@on(EVENT)`."""
    def register(handler):
        _listeners[event].append(handler)
        return handler
    return register(fn) if fn else register


def emit(event, **kwargs):
    """Call every listener; return their non-None results. Failures only notify."""
    results = []
    for handler in list(_listeners[event]):
        try:
            result = handler(**kwargs)
        except Exception as e:  # a feature must never break the core
            log_exception(f"hook {event}")
            print(f"[{event}] {handler.__module__}: {e}", file=sys.stderr)
            notify(f"{handler.__module__.rsplit('.', 1)[-1]} failed: {str(e)[:100]}")
            continue
        if result is not None:
            results.append(result)
    return results


def collect(event, **kwargs):
    """Like emit, but every listener returns a list and the lists are joined."""
    return [item for part in emit(event, **kwargs) for item in part]


def clear():
    """For tests."""
    _listeners.clear()
