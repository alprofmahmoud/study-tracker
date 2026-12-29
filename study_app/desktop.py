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
    sound = settings.user_path(settings.opt("sound_file"))
    if sound.is_file():
        _run_quietly(["paplay", str(sound)], timeout=15)


def _loginctl(*args):
    """stdout of one loginctl call, or None on failure."""
    try:
        out = subprocess.run(["loginctl", *args], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() if out.returncode == 0 else None


def _session_ids():
    """Login sessions to ask, best first: XDG_SESSION_ID, else (or when it is stale)
    the user's graphical session as logind knows it."""
    sid = os.environ.get("XDG_SESSION_ID")
    if sid:
        yield sid
    display = _loginctl("show-user", str(os.getuid()), "-p", "Display", "--value")
    if display and display != sid:
        yield display


def _locked_session():
    """(session id, locked) of the first session that answers, else (None, None)."""
    for sid in _session_ids():
        out = _loginctl("show-session", sid, "-p", "LockedHint")
        if out in ("LockedHint=yes", "LockedHint=no"):
            return sid, out.endswith("yes")
    return None, None


def lock_screen():
    sid, _ = _locked_session()
    _run_quietly(["loginctl", "lock-session", *([sid] if sid else [])])


def locked_hint():
    """True = locked, False = unlocked, None = cannot tell."""
    return _locked_session()[1]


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
