import json
import re
from collections import Counter
from datetime import datetime

from session_parser.parser import extract_commands


TOKEN_FIELDS = {
    "totalTokens": "total_tokens",
    "inputTokens": "input_tokens",
    "cachedInputTokens": "cached_input_tokens",
    "cacheWriteInputTokens": "cache_write_input_tokens",
    "outputTokens": "output_tokens",
    "reasoningOutputTokens": "reasoning_output_tokens",
}


def command_counts(commands):
    counts = Counter()
    for command in commands:
        counts.update(
            {name: count for name, count in extract_commands(command).items() if count is not True}
        )
    return dict(counts)


def format_command_counts(commands):
    return ", ".join(f"{name}: {count}" for name, count in command_counts(commands).items()) or "none"


def timestamp_ms(value):
    if not isinstance(value, str):
        return None
    try:
        timestamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if timestamp.utcoffset() is None:
            return None
        return int(timestamp.timestamp() * 1000)
    except (ValueError, OverflowError, OSError):
        return None


def verbose_event(event):
    if event["type"] != "tool_call":
        return event
    visible = {key: value for key, value in event.items() if key not in ("input", "patch")}
    if "toolCalls" in visible:
        visible["toolCalls"] = [
            {key: value for key, value in call.items() if key != "patch"}
            for call in visible["toolCalls"]
        ]
    return visible


def _decision(value):
    if isinstance(value, list):
        return _decision(value[0]) if len(value) == 1 else None
    if isinstance(value, dict):
        return _decision(value.get("kind") or value.get("label") or value.get("id"))
    word = re.split(r"[\s,.:;_!-]+", str(value).strip().lower(), maxsplit=1)[0]
    if word in ("yes", "allow", "allowed", "approve", "approved", "accept", "accepted"):
        return "accepted"
    if word in ("no", "deny", "denied", "reject", "rejected", "decline", "declined"):
        return "rejected"


def permission_requests(events):
    requests = []
    pending = {}
    for event in events:
        kind = event["type"]
        if kind not in ("pending_interaction", "interaction_resolved"):
            continue
        key = (event.get("interactionId") or event.get("callId"), event.get("questionIndex"))
        if kind == "pending_interaction":
            # Keep non-permission questions in the matching queue as well:
            # an unkeyed answer to one must not resolve a permission request.
            raw_input = event.get("input")
            if raw_input is not None and not isinstance(raw_input, str):
                raw_input = json.dumps(raw_input, ensure_ascii=False)
            description = (f"{event.get('question') or 'N/A'}\n"
                           f"    Input: {raw_input if raw_input is not None else 'N/A'}\n"
                           f"    Command: {event.get('command') or 'N/A'}")
            request = {"description": description, "decision": None, "command": event.get("command"),
                       "event": event}
            pending.setdefault(key, []).append(request)
            if str(event.get("interactionType")).lower() in ("permission", "approval"):
                requests.append(request)
        else:
            matches = pending.get(key, [])
            if len(matches) == 1:
                request = matches.pop()
                request["decision"] = _decision(event.get("outcome")) or _decision(event.get("selectedOption"))

    return requests


def permission_summary(events):
    requests = permission_requests(events)
    yield f"Permission requests: {len(requests)}"
    unknown = [r for r in requests if r["decision"] is None]
    for decision in ("accepted", "rejected"):
        descriptions = [r["description"] for r in requests if r["decision"] == decision]
        count = "N/A" if unknown and not descriptions else str(len(descriptions))
        yield f"Permissions {decision}: {count}"
        yield from (f"  - {description}" for description in descriptions)
    if unknown:
        yield "Permissions with outcome N/A:"
        yield from (f"  - {r['description']}" for r in unknown)


def compact_turn_event(event):
    kind = event["type"]
    if kind == "reasoning":
        return event
    fields = ("type", "toolName", "status", "paths", "content")
    visible = {key: event[key] for key in fields if key in event}
    if kind in ("pending_interaction", "interaction_resolved"):
        for key in ("interactionType", "callId", "questionIndex", "question", "options", "input", "command",
                    "outcome", "selectedOption"):
            if key in event:
                visible[key] = event[key]
    if kind == "token_usage":
        for key in ("totals", "lastUsage"):
            if isinstance(event.get(key), dict):
                visible[key] = {
                    name: event[key][name] for name in ("input_tokens", "output_tokens")
                    if name in event[key]
                }
    if kind == "tool_call":
        if "command" in event:
            visible["command"] = event["command"]
        if "toolCalls" in event:
            visible["toolCalls"] = verbose_event(event)["toolCalls"]
    return visible


class Summarizer:
    def json_summary(self, events):
        """Build a structured summary from recorded usage and activity markers."""
        requests = permission_requests(events)
        turns = []
        current = None
        previous_context = None
        current_model = None
        previous_tokens = None
        for event in events:
            if event["type"] == "turn_start":
                current = {"events": [], "contextBefore": previous_context, "model": current_model,
                           "tokensBefore": previous_tokens, "startTime": event.get("timestamp")}
                turns.append(current)
            if event["type"] == "turn_context" and event.get("model"):
                current_model = {"name": event["model"], "reasoning": event.get("reasoning")}
                if current is not None:
                    current["model"] = current_model
            if current is not None:
                current["events"].append(event)
            if event.get("contextUsagePercent") is not None:
                previous_context = event["contextUsagePercent"]
            if event["type"] == "token_usage" and event.get("totals"):
                previous_tokens = event["totals"]

        def permissions(group):
            ids = {id(event) for event in group}
            selected = [request for request in requests if id(request["event"]) in ids]
            return {
                "requested": len(selected),
                "accepted": sum(r["decision"] == "accepted" for r in selected),
                "rejected": sum(r["decision"] == "rejected" for r in selected),
                "exactPermissions": [
                    {"command": r["command"], "decision":
                     {"accepted": "accept", "rejected": "reject"}.get(r["decision"])}
                    for r in selected
                ],
            }

        def activity(group):
            reads = []
            writes = []
            for event in group:
                if event.get("readPath") and event["readPath"] not in reads:
                    reads.append(event["readPath"])
                paths = list(event.get("paths", ())) if event["type"] == "file_change" else []
                if event.get("writePath"):
                    paths.append(event["writePath"])
                for path in paths:
                    if path not in writes:
                        writes.append(path)
            return {
                "shellUsed": command_counts(self.shell_commands(group)),
                "filesRead": reads, "filesModified": writes,
            }

        def duration(group):
            ends = [event["durationMs"] for event in group
                    if event["type"] == "turn_end" and event.get("durationMs") is not None]
            usages = [event["durationMs"] for event in group
                      if event["type"] == "usage_summary" and event.get("durationMs") is not None]
            return sum(ends or usages) if ends or usages else None

        turn_results = []
        for turn in turns:
            group = turn["events"]
            contexts = [e["contextUsagePercent"] for e in group if e.get("contextUsagePercent") is not None]
            before = turn["contextBefore"]
            change = contexts[-1] - before if contexts and before is not None else None
            token_totals = [e["totals"] for e in group if e["type"] == "token_usage" and e.get("totals")]
            token_before = turn["tokensBefore"]
            token_after = token_totals[-1] if token_totals else {}
            token_increase = {}
            for name, key in TOKEN_FIELDS.items():
                after = token_after.get(key)
                before = 0 if token_before is None else token_before.get(key)
                token_increase[name] = after - before if after is not None and before is not None else None
            prompt = next((e.get("content") for e in group if e["type"] == "input_prompt"), None)
            if prompt is None:
                prompt = next((e.get("content") for e in group if e["type"] == "user"), None)
            turn_results.append({
                "model": turn["model"], "input_prompt": prompt, "startTime": turn["startTime"],
                "startTimeMs": timestamp_ms(turn["startTime"]),
                "contextIncrease": round(change, 2) if change is not None else None,
                "timeElapsedMs": duration(group), "tokenUsageIncrease": token_increase,
                **activity(group), "permissions": permissions(group),
            })

        models = []
        for event in events:
            if event["type"] == "turn_context" and event.get("model"):
                model = {"name": event["model"], "reasoning": event.get("reasoning")}
                if model not in models:
                    models.append(model)
        contexts = [e["contextUsagePercent"] for e in events if e.get("contextUsagePercent") is not None]
        token_history = self.token_usage_history(events)
        token_totals = token_history[-1]["totals"] if token_history else {}
        usage_tokens = {name: token_totals.get(key) for name, key in TOKEN_FIELDS.items()}
        durations = [turn["timeElapsedMs"] for turn in turn_results if turn["timeElapsedMs"] is not None]
        summary_permissions = permissions(events)
        summary_permissions.pop("exactPermissions")
        return {
            "summary": {
                "models": models, "turns": len(turns),
                "startTime": turns[0]["startTime"] if turns else None,
                "startTimeMs": timestamp_ms(turns[0]["startTime"]) if turns else None,
                "contextUsage": contexts[-1] if contexts else None,
                "timeElapsedMs": sum(durations) if durations else duration(events),
                "usageTokens": usage_tokens, **activity(events), "permissions": summary_permissions,
            },
            "turns": turn_results,
        }

    def _turns(self, events):
        latest = {}
        turn = None
        for event in events:
            kind = event["type"]
            if kind == "turn_start":
                if turn is not None:
                    yield turn
                turn = {
                    "id": event.get("turnId"), "events": [], "before": latest,
                    "after": {}, "end": None, "hasPrompt": False,
                }

            totals = event.get("totals") if kind == "token_usage" else None
            if totals:
                latest = totals
            if turn is None:
                continue
            if turn["id"] and event.get("turnId") and event["turnId"] != turn["id"]:
                continue
            if turn["end"] is not None and not totals:
                continue

            if kind in ("user", "input_prompt") and not turn["hasPrompt"]:
                turn["before"] = latest
                turn["hasPrompt"] = True
            if totals:
                turn["after"] = totals
            if kind == "turn_end":
                turn["end"] = event
            turn["events"].append(event)

        if turn is not None:
            yield turn

    def summarize_turns(self, events, *, verbose=False, summary=False):
        for number, turn in enumerate(self._turns(events), start=1):
            turn_events = turn["events"]
            prompts = [event for event in turn_events if event["type"] == "input_prompt"]
            if not prompts:
                prompts = [event for event in turn_events if event["type"] == "user"]
            prompt = prompts[0] if prompts else None
            before, after = turn["before"], turn["after"]

            def token_delta(key):
                if key not in after or (before and key not in before):
                    return "unavailable"
                return after[key] - before.get(key, 0)

            end = turn["end"] or {}
            duration = end.get("durationMs")
            timing = f", {duration} ms" if duration is not None else ""
            yield (
                f"TURN {number}: {token_delta('total_tokens')} total tokens "
                f"({token_delta('input_tokens')} input / {token_delta('output_tokens')} output)"
                f" — {end.get('status', 'incomplete')}{timing}"
            )
            model_calls = 0
            previous = before
            for sample in self.token_usage_history(turn_events):
                totals = sample["totals"]
                # An unchanged cumulative total is a repeat, not a new call.
                if totals.get("total_tokens") != previous.get("total_tokens"):
                    model_calls += 1
                previous = totals

            input_tokens = token_delta("input_tokens")
            cached_input = token_delta("cached_input_tokens")
            average = "unavailable"
            uncached = "unavailable"
            if isinstance(input_tokens, int):
                if model_calls:
                    average = f"{input_tokens / model_calls:,.1f}"
                if isinstance(cached_input, int):
                    uncached = f"{input_tokens - cached_input:,}"
            yield (
                f"Model calls: {model_calls} | Average input per call: {average} "
                f"| Uncached input: {uncached}"
            )
            if summary:
                yield f"Shell command counts: {format_command_counts(self.shell_commands(turn_events))}"
                tools = Counter(event["toolName"] for event in turn_events
                                if event["type"] == "tool_call")
                yield f"Recorded tool calls: {sum(tools.values())}"
            yield f"input prompt: {prompt['content'] if prompt else '(unavailable)'}"
            if summary:
                yield from permission_summary(turn_events)
            for event in turn_events:
                if event is prompt or (
                    event["type"] == "user" and any(event["content"] == p["content"] for p in prompts)
                ):
                    continue
                if verbose:
                    visible = verbose_event(event)
                else:
                    visible = compact_turn_event(event)
                yield json.dumps(visible, ensure_ascii=False)

            if verbose:
                for command in self.shell_commands(turn_events):
                    yield f"$ {command}"
            yield "---"

    def shell_commands(self, events):
        for event in events:
            yield from event.get("commands", ())

    def token_usage_history(self, events):
        """Return chronological token snapshots with the recorded context window."""
        history = []
        context_window = None
        model = None
        for event in events:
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

        for event in events:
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
                if "readPath" in event:
                    files_read.append(event["readPath"])
                if "writePath" in event:
                    files_changed.add(event["writePath"])

        usage = [event for event in events if event["type"] == "usage_summary"]
        usage_lines = []
        if usage:
            reported = Counter(tool for event in usage for tool in event["reportedTools"])
            credits = [event["credits"] for event in usage if "credits" in event]
            if credits:
                usage_lines.append(f"Credits: {sum(credits)}")
            usage_lines.append(f"Reported tools used: {dict(reported)}")
            elapsed = [event['durationMs'] for event in usage if event.get('durationMs') is not None]
            if elapsed:
                usage_lines.append(f"Time elapsed: {sum(elapsed)} ms")
        percentages = [round(e['contextUsagePercent'], 2) for e in events if e.get('contextUsagePercent') is not None]
        if percentages:
            usage_lines.append(f"Context usage: {percentages}")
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
            "Turns: " + ", ".join(
                f"{turns[status]} {status}"
                for status in dict.fromkeys(["completed", "aborted", *turns])
            ),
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
            *usage_lines,
            *permission_summary(events),
        ])


# Legacy import names share the same marker consumer.
KiroV3Summarizer = CodexVSCodeSummarizer = Summarizer
verbose_codex_event = verbose_event
