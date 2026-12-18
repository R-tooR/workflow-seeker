import argparse
import json
import sqlite3
import sys

from session_parser.opencode import OpenCodeParser
from session_parser.parser import CodexVSCodeParser, KiroV3CliParser
from session_parser.summarizer import Summarizer, verbose_event

parser = argparse.ArgumentParser(
                    prog='LLM Usage Statistics',
                    description='Gathers useful insights about LLM session, its reasoning steps and how it converged to the solution.',
                    epilog='')

parser.add_argument('session_id', help="Session ID or, for Codex, the path to a rollout .jsonl file")
parser.add_argument('-s', '--show-summary', help="Deprecated: show a text summary", action=argparse.BooleanOptionalAction)
parser.add_argument('-v', '--verbose', help="Deprecated: show parsed events as text", action=argparse.BooleanOptionalAction)
parsers = {"kiro-cli": KiroV3CliParser, "codex-vscode": CodexVSCodeParser, "opencode": OpenCodeParser}
parser.add_argument('-t', '--tool', choices=parsers)
parser.add_argument('--per-turn', action='store_true', help="Deprecated: show events and token usage by turn")
parser.add_argument('--json-summary', action='store_true', help="Print only the structured JSON summary")
parser.add_argument('--json-briefing', action='store_true', help="Print only the session-wide JSON summary (default)")
parser.add_argument('--prune-above', type=int, metavar='N',
                    help="Keeps N characters in text previews (default 30, or 100 with --per-turn)")

args = parser.parse_args()
if args.prune_above is not None and args.prune_above < 0:
    parser.error("--prune-above must be non-negative")
if args.tool is None:
    args.tool = "opencode" if args.session_id.startswith("ses_") else ("codex-vscode" if args.per_turn else "kiro-cli")
text_output = not (args.json_summary or args.json_briefing) and bool(
    args.per_turn or args.verbose or args.show_summary
)
if text_output:
    print("Warning: text output is deprecated; use --json-summary or --json-briefing.", file=sys.stderr)
if text_output and not args.per_turn:
    print(args.session_id, args.tool)

parser_class = parsers[args.tool]
session_file = args.session_id if args.session_id.endswith(".jsonl") else None
try:
    events = parser_class(args.session_id, full_session_path=session_file).parse(
        include_prompts=args.per_turn or not text_output, preview_size=args.prune_above
    )
except (OSError, ValueError, sqlite3.Error) as exc:
    parser.error(str(exc))
summarizer = Summarizer()

if not text_output:
    result = summarizer.json_summary(events)
    if args.json_briefing or not args.json_summary:
        result.pop("turns")
    print(json.dumps(result, ensure_ascii=False))
elif args.per_turn:
    for line in summarizer.summarize_turns(events, verbose=args.verbose, summary=args.show_summary):
        print(line)
elif args.verbose:
    for event in events:
        print(json.dumps(verbose_event(event)))
    commands = list(summarizer.shell_commands(events))
    if commands:
        print("===== SHELL COMMANDS =====")
        for command in commands:
            print(f"$ {command}")

if args.show_summary and text_output:
    print("===== SUMMARY =====")
    print(summarizer.summarize_events(events=events))
