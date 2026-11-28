import argparse
import json

from session_parser.summarizer import KiroV3Summarizer

parser = argparse.ArgumentParser(
                    prog='LLM Usage Statistics',
                    description='Gathers useful insights about LLM session, its reasoning steps and how it converged to the solution.',
                    epilog='')

parser.add_argument('session_id')           # positional argument
parser.add_argument('-s', '--show-summary', help="Shows summary, such as tools used, files read/written, context window and credits used", action=argparse.BooleanOptionalAction)      # option that takes a value
parser.add_argument('-v', '--verbose', help="Shows full event log", action=argparse.BooleanOptionalAction)      # option that takes a value
parser.add_argument('-t', '--tool', help="LLM tool used. One of [kiro-cli]", default="kiro-cli")      # option that takes a value

args = parser.parse_args()
print(args.session_id, args.tool)

if args.tool == "kiro-cli":
    from session_parser import parser
    kiro_parser = parser.KiroV3CliParser(session_id=args.session_id)

    events = kiro_parser.parse()
    if args.verbose:
        for event in events:
            print(json.dumps(event))

if args.show_summary:
    summ = KiroV3Summarizer()
    print("===== SUMMARY =====")
    print(summ.summarize_events(events=events))
