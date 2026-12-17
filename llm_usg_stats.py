import argparse
import json

from session_parser.parser import CodexVSCodeParser, KiroV3CliParser
from session_parser.summarizer import Summarizer, verbose_event

parser = argparse.ArgumentParser(
                    prog='LLM Usage Statistics',
                    description='Gathers useful insights about LLM session, its reasoning steps and how it converged to the solution.',
                    epilog='')

parser.add_argument('session_id', help="Session ID or, for Codex, the path to a rollout .jsonl file")
parser.add_argument('-s', '--show-summary', help="Shows tool activity, timing, and usage metrics", action=argparse.BooleanOptionalAction)
parser.add_argument('-v', '--verbose', help="Shows parsed events", action=argparse.BooleanOptionalAction)
parser.add_argument('-t', '--tool', choices=("kiro-cli", "codex-vscode"))
parser.add_argument('--per-turn', action='store_true', help="Shows events and token usage by turn")
parser.add_argument('--prune-above', type=int, metavar='N',
                    help="Keeps N characters in text previews (default 30, or 100 with --per-turn)")

args = parser.parse_args()
if args.prune_above is not None and args.prune_above < 0:
    parser.error("--prune-above must be non-negative")
args.tool = args.tool or ("codex-vscode" if args.per_turn else "kiro-cli")
if not args.per_turn:
    print(args.session_id, args.tool)

parser_class = KiroV3CliParser if args.tool == "kiro-cli" else CodexVSCodeParser
session_file = args.session_id if args.session_id.endswith(".jsonl") else None
try:
    events = parser_class(args.session_id, full_session_path=session_file).parse(
        include_prompts=args.per_turn, preview_size=args.prune_above
    )
except (OSError, ValueError) as exc:
    parser.error(str(exc))
summarizer = Summarizer()

if args.per_turn:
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

if args.show_summary:
    print("===== SUMMARY =====")
    print(summarizer.summarize_events(events=events))
