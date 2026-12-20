"""explain and match: understand how a course was (or would be) detected."""
import json
from datetime import datetime

import study_courses as sc

from ..detection import decide_session
from ..notion.report import resource_lines
from ..registry import command
from ..settings import HISTORY_DIR, cfg
from ..state import load


def print_decision(d):
    print(sc.evidence_text(d))
    print(f"  track: {d.get('track')}   unit(s): {d.get('unit_text')}   topic: {d.get('topic')}")
    for cid, e in sorted((d.get("evidence") or {}).items(), key=lambda kv: -kv[1]["score"]):
        print(f"  {cid:<18} score {e['score']:>7}  windows {e['window_min']} min · "
              f"media {e['media_min']} min · commands {e['commands']} · files {e['files']}")
    if d.get("resources"):
        print("Resources:")
        for line in resource_lines(d):
            print(f"  {line}")
    if d.get("unmatched"):
        print("Titles no rule matched (add a keyword for the real course ones):")
        for u in d["unmatched"][:10]:
            print(f"  {u['min']:>5} min  [{u['tool']}] {u['title']}")


def _explain_last_closed():
    files = sorted(HISTORY_DIR.glob("*.json")) if HISTORY_DIR.exists() else []
    if not files:
        print("No active session and no history yet.")
        return
    rec = json.loads(files[-1].read_text())
    print(f"Last closed session ({datetime.fromtimestamp(rec['start']):%Y-%m-%d %H:%M}):")
    print_decision(rec["detect"] or {})
    if rec.get("git"):
        g = rec["git"]
        print(f"Git: {g.get('status')} {g.get('sha', '')[:7]} {g.get('subject', '')} "
              f"{g.get('url') or ''}".rstrip())


@command("explain", help="how the course of the session was chosen", group="diagnostics")
def cmd_explain(_args):
    s = load()
    if not s:
        return _explain_last_closed()
    print(f"Live view of the {len(s['cycles'])} finished cycle(s). The running cycle is "
          "read when its study part ends.")
    print_decision(decide_session(s))


def _configure_match(p):
    p.add_argument("text", nargs="+")
    p.add_argument("--path", action="store_true", help="the text is a folder / file path")
    p.add_argument("--note", action="store_true", help="the text is an Obsidian note name")


@command("match", help="test a window title / path against courses.toml",
         configure=_configure_match, group="diagnostics")
def cmd_match(args):
    c = cfg()
    for e in c.errors:
        print(f"config problem: {e}")
    text = " ".join(args.text)
    if args.path:
        print("Matching rules (best first):")
        cand, hit = c.explain(text, "path"), c.detect_path(text)
    else:
        cleaned = text if args.note else c.clean_title(text)
        print(f"Cleaned title: {cleaned}")
        print("Matching rules (best first):")
        cand = c.explain(cleaned, "title")
        hit = c.detect_title("test", text, note=text if args.note else None)
    for m in cand:
        print(f"  {m['course']:<16} {m['label']:<28} matched: {m['matched']!r}")
    if not cand:
        print("  (none)")
    if hit:
        print(f"=> course={hit['course']}  unit={hit['unit']}  topic={hit['topic']}  via={hit['via']}")
    else:
        print("=> no course matched")
