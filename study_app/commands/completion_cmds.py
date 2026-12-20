"""completion (print / install the shell script) and _complete (the engine it calls)."""
import os
from pathlib import Path

from .. import completion
from ..registry import CliError, command


def _configure_completion(p):
    p.add_argument("shell", nargs="?", choices=sorted(completion.SCRIPTS),
                   help="bash, zsh or fish (default: from $SHELL)")
    p.add_argument("--install", action="store_true", help="write it where the shell loads it")


def _shell_from_env():
    name = Path(os.environ.get("SHELL", "")).name
    if name not in completion.SCRIPTS:
        raise CliError("cannot tell your shell: run 'study completion bash|zsh|fish'")
    return name


@command("completion", help="print or install the shell autocomplete (bash, zsh, fish)",
         configure=_configure_completion, group="setup")
def cmd_completion(args):
    shell = args.shell or _shell_from_env()
    script = completion.SCRIPTS[shell]
    if not args.install:
        print(script, end="")
        return
    path = completion.INSTALL_PATHS[shell].expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(script)
    print(f"Installed {shell} completion: {path}")
    print(completion.INSTALL_HINTS[shell])


def _configure_complete(p):
    p.add_argument("words", nargs="*")


@command("_complete", help="internal: completion candidates", configure=_configure_complete,
         group="internal", hidden=True)
def cmd_complete(args):
    from ..main import build_cli  # late: main imports the registry that holds this command
    print(completion.format_candidates(completion.candidates(build_cli(), args.words)))
