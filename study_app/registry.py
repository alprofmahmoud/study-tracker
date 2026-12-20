"""Command registry: the single place that knows which commands exist.

Adding a command  = create a function with `@command(...)` in any module under
                    study_app/commands/ or study_app/features/ (found automatically).
Removing a command = delete that function/module.
The parser, `--help` and shell completion are all generated from this registry.
"""
import importlib
import pkgutil
from dataclasses import dataclass
from typing import Callable, Optional

GROUPS = ["session", "notes", "courses", "snapshots", "diagnostics", "setup", "internal"]


class CliError(Exception):
    """A user mistake (bad argument). Printed without a traceback, exit code 1."""


@dataclass(frozen=True)
class Command:
    name: str
    help: str
    run: Callable
    configure: Optional[Callable] = None   # fn(subparser): add the arguments
    group: str = "session"                 # only used to order `study --help`
    hidden: bool = False                   # internal commands (_watch, _complete)


COMMANDS = {}


def command(name, help="", configure=None, group="session", hidden=False):
    """Decorator: register `fn(args)` as `study <name>`."""
    def wrap(fn):
        if name in COMMANDS:
            raise ValueError(f"command '{name}' is registered twice")
        COMMANDS[name] = Command(name, help, fn, configure, group, hidden)
        return fn
    return wrap


def ordered_commands():
    rank = {g: i for i, g in enumerate(GROUPS)}
    return sorted(COMMANDS.values(), key=lambda c: rank.get(c.group, len(GROUPS)))


def discover(package_name):
    """Import every module of a package so its @command / hook registrations run."""
    package = importlib.import_module(package_name)
    for mod in pkgutil.iter_modules(package.__path__):
        importlib.import_module(f"{package_name}.{mod.name}")
