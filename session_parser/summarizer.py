from collections import Counter

from session_parser.parser import extract_commands


def format_command_counts(commands):
    counts = Counter()
    for command in commands:
        counts.update(
            {name: count for name, count in extract_commands(command).items() if count is not True}
        )
    return ", ".join(f"{name}: {count}" for name, count in counts.items()) or "none"


class Summarizer:
    def __init__(self):
        pass

    def summarize_events(self, events):
        raise NotImplementedError("abstract method")

"""
Basis of evaluation, that skill was loaded.
{"id":"toolu_bdrk_01ChAqCW7PLTFsEbxFShRwqc-call","timestamp":"2026-09-08T13:50:50.702Z","payload":{"type":"tool_call","toolCallId":"toolu_bdrk_01ChAqCW7PLTFsEbxFShRwqc","toolName":"disclose_context","args":{"name":"pinot-new-table"},"status":"completed","kind":"other","executionId":"18cb31a5-2de8-479d-a958-8c0af3bed9fc","actionType":"disclose_context","title":"Loaded skill: pinot-new-table","_meta":{"kiro":{"agentMode":"vibe","toolOrigin":"acp","toolId":"disclose_context","disclosedContext":{"type":"skill","displayName":"pinot-new-table","uri":"file:///Users/abugaj/IdeaProjects/data-k8s-apps/.kiro/skills/pinot-new-table/SKILL.md"}}}}}

To get cwd: get session.json in the directory: session.json (the canonical metadata file) — workspacePaths and rootPaths both list /Users/abugaj/IdeaProjects/data-k8s-apps.

Flow analysis: adding a number to tool, bash, read, write, reasoning, timeElapsed for each (?)
"""

class KiroV3Summarizer(Summarizer):
    def shell_commands(self, events):
        for event in events:
            if event["type"] == "tool_call" and event["toolName"] == "execute_bash":
                yield event["args"]["command"]

    def summarize_events(self, events):
        tools_used = []
        bash_used = list(self.shell_commands(events))
        files_read = []
        files_written = []
        reasoning_steps_no = 0
        context_usg = []
        credits_used = []
        time_elapsed = []


        assert type(events) == list
        for event in events:
            assert type(event) == dict
            if event["type"] == "tool_call":
                if event["toolName"] == "read_file":
                    files_read.append(event["args"]["path"])
                if event["toolName"] == "fs_write" or event["toolName"] == "str_replace":
                    files_written.append(event["args"]["path"])
            if event["type"] == "assistant" and event["operationType"] == "Reasoning":
                reasoning_steps_no += 1
            if event["type"] == "session_metadata" and event["key"] == "contextUsage":
                context_usg.append(event["value"]["usagePercentage"])
            if event["type"] == "usage_summary":
                for execution in event["promptTurnSummaries"]:
                    credits_used.append(execution["usage"])
                    tools_used.extend(execution["usedTools"])
                time_elapsed.append(event["elapsedTime"])

        return (f"""
Bash command counts: {format_command_counts(bash_used)}

Files read:
{chr(10).join(files_read)}

Files written/modified:
{chr(10).join(files_written)}

Time elapsed: {sum(time_elapsed)} ms, Credits: {sum(credits_used)}, Reasoning steps: {reasoning_steps_no}
Unique tools used: {set(tools_used)}, Total tools used: {len(tools_used)}
Total bash calls: {len(bash_used)}, Total files read: {len(files_read)}, Total files written/modified: {len(set(files_written))}
Context usage: {[round(l, 2) for l in context_usg]}
        """)


class CodexVSCodeSummarizer(Summarizer):
    def shell_commands(self, events):
        for _, _, event in events:
            if event["type"] != "tool_call":
                continue
            args = event["args"]
            command = args.get("cmd") or args.get("command")
            if event["toolName"] in ("exec_command", "shell_command", "shell") and isinstance(command, str):
                yield command
            for call in event.get("toolCalls", ()):
                if call["toolName"] == "exec_command":
                    yield call["command"]

    def token_usage_history(self, events):
        """Return chronological token snapshots with the recorded context window."""
        history = []
        context_window = None
        model = None
        for _, _, event in events:
            if event.get("contextWindow") is not None:
                context_window = event["contextWindow"]
            if event["type"] == "turn_context":
                model = event.get("model") or model
            if event["type"] != "token_usage" or not event.get("totals"):
                continue

            source = event.get("source")
            last_usage = event.get("lastUsage")
            previous = history[-1] if history else None
            if (
                previous and source and source not in previous["sources"]
                and event["totals"] == previous["totals"]
                and model == previous["model"]
                and (not last_usage or not previous["lastUsage"] or last_usage == previous["lastUsage"])
            ):
                previous["sources"].append(source)
                previous["lastUsage"] = previous["lastUsage"] or last_usage
                previous["contextWindow"] = context_window
                continue

            history.append({
                "timestamp": event.get("timestamp"),
                "model": model,
                "contextWindow": context_window,
                "totals": event["totals"],
                "lastUsage": last_usage,
                "sources": [source] if source else [],
            })
        return history

    def summarize_events(self, events):
        tools_used = Counter()
        files_read = []
        files_changed = set()
        models = []
        cwd = None
        token_history = self.token_usage_history(events)
        token_totals = token_history[-1]["totals"] if token_history else {}
        token_types = dict.fromkeys(key for sample in token_history for key in sample["totals"])
        context_window = None
        reasoning_steps = 0
        turns = Counter()
        durations = []

        for _, _, event in events:
            event_type = event["type"]
            if event.get("contextWindow") is not None:
                context_window = event["contextWindow"]
            if event_type == "session_metadata":
                cwd = event.get("cwd") or cwd
            elif event_type == "turn_context":
                model = event.get("model")
                if model and model not in models:
                    models.append(model)
            elif event_type == "reasoning":
                reasoning_steps += 1
            elif event_type == "turn_end":
                turns[event["status"]] += 1
                if event.get("durationMs") is not None:
                    durations.append(event["durationMs"])
            elif event_type == "file_change":
                files_changed.update(event["paths"])
            elif event_type == "tool_call":
                name = event["toolName"]
                tools_used[name] += 1
                args = event["args"]
                if name == "read_file" and isinstance(args.get("path"), str):
                    files_read.append(args["path"])

        tool_counts = ", ".join(f"{name} ({count})" for name, count in sorted(tools_used.items()))
        token_counts = ", ".join(
            f"{label}: {token_totals[key]}" for key, label in (
                ("total_tokens", "total"),
                ("input_tokens", "input"),
                ("cached_input_tokens", "cached input"),
                ("cache_write_input_tokens", "cache write input"),
                ("output_tokens", "output"),
                ("reasoning_output_tokens", "reasoning output"),
            ) if key in token_totals
        )
        elapsed = f"{sum(durations)} ms across {len(durations)} recorded turns" if durations else "unavailable"

        return "\n".join([
            f"Workspace: {cwd or 'unavailable'}",
            f"Models: {', '.join(models) or 'unavailable'}",
            f"Turns: {turns['completed']} completed, {turns['aborted']} aborted",
            f"Turn time: {elapsed}",
            f"Reasoning records: {reasoning_steps}",
            f"Tokens: {token_counts or 'unavailable'}",
            f"Latest context window: {context_window if context_window is not None else 'unavailable'}",
            f"Token usage history ({len(token_history)} snapshots):",
            *(f"{key}: {[sample['totals'].get(key) for sample in token_history]}"
              for key in token_types),
            f"Recorded tool calls: {sum(tools_used.values())} ({tool_counts or 'none'}): {tools_used}",
            f"Shell command counts: {format_command_counts(self.shell_commands(events))}",
            f"Explicit file reads ({len(files_read)}):",
            *files_read,
            f"Files changed ({len(files_changed)}):",
            *sorted(files_changed),
        ])

