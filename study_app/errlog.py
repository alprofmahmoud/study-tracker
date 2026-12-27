"""Swallowed errors keep their traceback in a local log (never sent anywhere)."""
import time
import traceback

from . import settings

MAX_LOG_BYTES = 200_000


def log_exception(where):
    """Call inside an `except` block. Never raises."""
    try:
        settings.STATE_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
        log = settings.ERROR_LOG
        if log.exists() and log.stat().st_size > MAX_LOG_BYTES:
            log.replace(log.with_name(log.name + ".old"))
        with open(log, "a", encoding="utf-8") as f:
            f.write(f"\n--- {time.strftime('%Y-%m-%d %H:%M:%S')} {where}\n{traceback.format_exc()}")
    except OSError:
        pass
