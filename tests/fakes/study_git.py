"""TEST DOUBLE of study_git.py (the real file is not part of this refactor)."""
import os
from pathlib import Path


class GitError(Exception):
    pass


def settings(git):
    return {"enabled": bool(git.get("enabled", False)), "push": False, "remote": "origin",
            "work_dir": Path(os.environ.get("STUDY_TEST_WORK", git.get("work_dir", "/nonexistent")))}


def is_repo(work):
    return False


def status(work):
    return []


def remote_url(work, remote):
    return None
