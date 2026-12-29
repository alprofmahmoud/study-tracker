"""Entry point: build the argparse parser from the registry and dispatch."""
import argparse
import sys
from dataclasses import dataclass

from . import registry, settings


@dataclass
class Cli:
    parser: argparse.ArgumentParser
    subparsers: dict   # command name -> its argparse parser


def load_plugins():
    registry.discover("study_app.commands")
    registry.discover("study_app.features")


def build_cli():
    parser = argparse.ArgumentParser(
        prog="study", description="Pomodoro study tracker (Git + Notion). "
                                  "Try: study start <course-id>, study pause, study resume.")
    sub = parser.add_subparsers(dest="cmd", required=True, metavar="<command>")
    parsers = {}
    for cmd in registry.ordered_commands():
        help_text = argparse.SUPPRESS if cmd.hidden else cmd.help
        p = sub.add_parser(cmd.name, help=help_text, description=cmd.help)
        p.set_defaults(fn=cmd.run)
        if cmd.configure:
            cmd.configure(p)
        parsers[cmd.name] = p
    return Cli(parser, parsers)


def main(entry_script=None, argv=None):
    if entry_script:
        settings.ENTRY_SCRIPT = entry_script
    load_plugins()
    args = build_cli().parser.parse_args(argv)
    if args.cmd not in ("_watch", "_complete", "completion", "check"):
        from .expiry import maintenance
        maintenance(retry=args.cmd == "stop")
    try:
        args.fn(args)
    except registry.CliError as e:
        print(f"study: {e}", file=sys.stderr)
        return 1
    return 0
