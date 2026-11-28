import argparse
import json

from session_parser.parser import CodexVSCodeParser, KiroV3CliParser
from session_parser.summarizer import CodexVSCodeSummarizer, KiroV3Summarizer, verbose_codex_event

parser = argparse.ArgumentParser(
                    prog='LLM Usage Statistics',
                    description='Gathers useful insights about LLM session, its reasoning steps and how it converged to the solution.',
                    epilog='')

parser.add_argument('session_id', help="Session ID or, for Codex, the path to a rollout .jsonl file")
parser.add_argument('-s', '--show-summary', help="Shows tool activity, timing, and usage metrics", action=argparse.BooleanOptionalAction)
parser.add_argument('-v', '--verbose', help="Shows parsed events", action=argparse.BooleanOptionalAction)
parser.add_argument('-t', '--tool', choices=("kiro-cli", "codex-vscode"))
parser.add_argument('--per-turn', action='store_true', help="Shows Codex events and token usage by turn")
parser.add_argument('--prune-above', type=int, metavar='N',
                    help="Keeps N characters in text previews (default 30, or 100 with --per-turn)")

args = parser.parse_args()
if args.prune_above is not None and args.prune_above < 0:
    parser.error("--prune-above must be non-negative")
args.tool = args.tool or ("codex-vscode" if args.per_turn else "kiro-cli")
if args.per_turn and args.tool != "codex-vscode":
    parser.error("--per-turn requires codex-vscode")
if not args.per_turn:
    print(args.session_id, args.tool)

if args.tool == "kiro-cli":
    preview_size = 30 if args.prune_above is None else args.prune_above
    events = KiroV3CliParser(session_id=args.session_id).parse(preview_size=preview_size)
    summarizer = KiroV3Summarizer()
else:
    session_file = args.session_id if args.session_id.endswith(".jsonl") else None
    try:
        events = CodexVSCodeParser(args.session_id, full_session_path=session_file).parse(
            include_prompts=args.per_turn, preview_size=args.prune_above
        )
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    summarizer = CodexVSCodeSummarizer()

if args.per_turn:
    for line in summarizer.summarize_turns(events, verbose=args.verbose, summary=args.show_summary):
        print(line)
elif args.verbose:
    verbose_events = (event for _, _, event in events) if args.tool == "codex-vscode" else events
    for event in verbose_events:
        if args.tool == "codex-vscode":
            event = verbose_codex_event(event)
        print(json.dumps(event))
    commands = list(summarizer.shell_commands(events))
    if commands:
        print("===== SHELL COMMANDS =====")
        for command in commands:
            print(f"$ {command}")

if args.show_summary:
    print("===== SUMMARY =====")
    print(summarizer.summarize_events(events=events))
