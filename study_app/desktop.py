"""Desktop side effects: notifications, sounds, screen lock, the KWin collector.

Every helper swallows its own failures: the study session must never crash
because a desktop tool is missing.
"""
import os
import subprocess

from . import settings


def _run_quietly(cmd, timeout=10):
    try:
        subprocess.run(cmd, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        pass


def notify(msg):
    _run_quietly(["notify-send", "Study", msg])


def play_sound():
    _run_quietly(["paplay", str(settings.SOUND_FILE)], timeout=15)


def lock_screen():
    _run_quietly(["loginctl", "lock-session"])


def locked_hint():
    """True = locked, False = unlocked, None = cannot tell."""
    sid = os.environ.get("XDG_SESSION_ID")
    if not sid:
        return None
    try:
        out = subprocess.run(
            ["loginctl", "show-session", sid, "-p", "LockedHint"],
            capture_output=True, text=True, timeout=10,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    return {"LockedHint=yes": True, "LockedHint=no": False}.get(out)


def _kwin_call(*args):
    """One qdbus6 call against KWin; stdout, or None on failure."""
    try:
        out = subprocess.run(["qdbus6", "org.kde.KWin", *args],
                             capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() if out.returncode == 0 else None


def kwin_load():
    """Idempotent: a leftover copy is unloaded first so a crash never leaves two
    collectors. Silently skipped when the script file is missing."""
    if not settings.KWIN_SCRIPT.exists():
        return
    scripting = "/Scripting"
    _kwin_call(scripting, "org.kde.kwin.Scripting.unloadScript", settings.KWIN_PLUGIN)
    _kwin_call(scripting, "org.kde.kwin.Scripting.loadScript",
               str(settings.KWIN_SCRIPT), settings.KWIN_PLUGIN)
    _kwin_call(scripting, "org.kde.kwin.Scripting.start")


def kwin_unload():
    _kwin_call("/Scripting", "org.kde.kwin.Scripting.unloadScript", settings.KWIN_PLUGIN)
