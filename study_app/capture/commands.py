"""Commands run during a study part, read from atuin."""
import subprocess
from datetime import datetime

from ..privacy import display_command, is_own_command
from ..settings import cfg, opt

ATUIN_FORMAT = "{time}\t{exit}\t{duration}\t{directory}\t{command}"
TIME_FORMAT = "%Y-%m-%d %H:%M:%S"


def _run_atuin(start_ts):
    after = datetime.fromtimestamp(start_ts).strftime(TIME_FORMAT)
    try:
        out = subprocess.run(
            ["atuin", "search", "--after", after, "--filter-mode", "global",
             "--include-duplicates", "--reverse", "--timezone=local", "--print0",
             "--format", ATUIN_FORMAT],
            capture_output=True, timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.decode("utf-8", errors="replace") if out.returncode == 0 else None


def _parse_record(raw):
    """(time, exit code, directory, command) of one atuin record, or None."""
    parts = raw.lstrip("\n").split("\t", 4)
    if len(parts) < 5:
        return None
    try:
        when = datetime.strptime(parts[0].strip(), TIME_FORMAT)
        code = int(parts[1])
    except ValueError:
        return None
    return when, code, parts[3].strip(), parts[4]


def collect_commands(start_ts, end_ts):
    """Commands of one interval as a dict, or None when atuin failed."""
    text = _run_atuin(start_ts)
    if text is None:
        return None
    end_dt = datetime.fromtimestamp(end_ts)
    total = failed = 0
    entries = []                 # (datetime, display line)
    by_course = {}               # (course, unit) -> commands run in that course folder
    for raw in text.split("\0"):  # records are NUL-separated, fields tab-separated
        record = _parse_record(raw) if raw.strip() else None
        if record is None:
            continue
        when, code, cwd, cmd = record
        if code == -1 or when > end_dt or is_own_command(cmd):
            continue  # still running, after the study part, or the tool itself
        total += 1
        failed += code != 0
        _count_course(by_course, cwd)
        line = _display_line(when, code, cmd)
        if line:
            entries.append((when, line))
    # Sort by the full datetime (not the HH:MM:SS text) so a cycle that crosses
    # midnight keeps its order and "Stopped At" stays correct.
    entries.sort(key=lambda e: e[0])
    return {"count": total, "failed": failed, "items": [line for _, line in entries],
            "course_hits": [{"course": k[0], "unit": k[1], "n": n} for k, n in by_course.items()]}


def _count_course(by_course, cwd):
    hit = cfg().detect_path(cwd) if cwd else None
    if hit:
        key = (hit["course"], hit.get("unit"))
        by_course[key] = by_course.get(key, 0) + 1


def _may_upload(cmd):
    """send_commands and private_patterns of courses.toml."""
    if not opt("send_commands") or getattr(cfg(), "private_broken", False):
        return False
    return not any(rx.search(cmd) for rx in getattr(cfg(), "private_rx", []))


def _display_line(when, code, cmd):
    text = display_command(cmd, int(opt("max_command_chars"))) if _may_upload(cmd) else None
    if not text:
        return None
    mark = "FAILED " if code != 0 else ""
    return f"{when:%H:%M:%S} · {mark}{text}"
