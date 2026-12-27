#!/usr/bin/env python3
"""The one way to start git in the background: no prompts, always a timeout.
Shared by study_git and study_snap."""
import os
import subprocess


class GitProcessError(Exception):
    """git could not be run at all (missing, timed out, OS error)."""


def run_git(args, cwd, timeout=30, input=None, env=None):
    """The CompletedProcess of `git <args>`; a non-zero exit is NOT an error here."""
    full_env = os.environ.copy()
    full_env["GIT_TERMINAL_PROMPT"] = "0"
    full_env.update(env or {})
    try:
        return subprocess.run(
            ["git", "-c", "core.quotepath=false", *args], cwd=str(cwd), input=input,
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=timeout, env=full_env,
        )
    except FileNotFoundError as e:
        raise GitProcessError("git is not installed") from e
    except subprocess.TimeoutExpired as e:
        raise GitProcessError(f"git {args[0]} timed out after {timeout}s") from e
    except OSError as e:
        raise GitProcessError(str(e)) from e


def batch_ssh_env(timeout=15):
    """Keep ssh from asking for a passphrase or a host key."""
    return {"GIT_SSH_COMMAND": f"ssh -o BatchMode=yes -o ConnectTimeout={timeout}"}
