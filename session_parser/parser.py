import json
import re
import shlex
from datetime import datetime
from pathlib import Path

from session_parser.path_resolver import CodexVSCodePathResolver, KiroV3PathResolver

def substr_and_length(string, substr_size=30):
    if type(string) is not str:
        string = str(string)
    strlen = len(string)
    if strlen > substr_size:
        return f"{string[:substr_size]}... LENGTH={strlen}"
    else:
        return string

def substr_for_obj(obj, substr_size=30, ignore_fields=None):
    if ignore_fields is None:
        ignore_fields = []
    if obj:  # dict is truthy only when non-empty; also skips None
        obj = {k: substr_and_length(v, substr_size=substr_size) if k not in ignore_fields else v for k, v in obj.items()}
    return obj

def extract_commands(line: str):
    """Count command names in a shell command string."""
    separators = re.compile(r"""'(?:[^']*)'|"(?:\\.|[^"\\])*"|\\[\s\S]|(?P<separator>\|\||&&|[;|\n])""")
    segments = []
    start = 0
    has_pipe = False
    for match in separators.finditer(line):
        separator = match["separator"]
        if separator is None:
            continue
        segments.append(line[start:match.start()])
        start = match.end()
        has_pipe |= separator == "|"

    segments.append(line[start:])
    commands = {}
    for segment in segments:
        try:
            words = shlex.split(segment)
        except ValueError:
            continue
        for word in words:
            if not re.match(r"[A-Za-z_][A-Za-z0-9_]*=", word):
                commands[word] = commands.get(word, 0) + 1
                break
    if has_pipe:
        commands["pipe"] = True
    return commands

class Parser:
    def __init__(self, session_id):
        self.session_id = session_id

    def parse(self):
        return "abstraction. not implemented"


class KiroV3CliParser(Parser):
    def __init__(self, session_id):
        super().__init__(session_id)
        self.session_details = KiroV3PathResolver(session_id).resolve_session_path()

    def parse(self, *, preview_size=30):
        """Extract events from the session's messages.jsonl file.

        Each line is a JSON object whose ``payload`` holds the event data.
        Returns a list of dicts with the keys: ``type``, ``toolName``,
        ``toolResult`` and ``args``. Keys absent from a given event are
        returned as ``None``.
        """
        events = []
        with open(self.session_details, "r") as details:
            for line in details:
                line = line.strip()
                if not line:
                    continue

                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    # Skip malformed lines rather than aborting the whole parse.
                    continue

                payload = record.get("payload", {})

                # The event ``type`` lives inside ``payload``, not at the
                # top level of the record.
                event_type = payload.get("type")

                if event_type in ["turn_start"]:
                    continue
                elif event_type == "user":
                    events.append(
                        {
                            "type": event_type,
                            "content": substr_and_length(payload.get("content"), preview_size),
                            "images": substr_and_length(payload.get("images"), preview_size),
                            "documents": substr_and_length(payload.get("documents"), preview_size),
                        }
                    )
                elif event_type == "steering_inclusion":
                    events.append(
                        {
                            "type": event_type,
                            "documents": substr_and_length(payload.get("documents"), preview_size),
                        }
                    )
                elif event_type == "usage_summary":
                    events.append(
                        {
                            "type": event_type,
                            "promptTurnSummaries": payload.get("promptTurnSummaries"),
                            "elapsedTime": payload.get("elapsedTime"),
                            "status": payload.get("status"),
                        }
                    )
                elif event_type == "session_event":
                    events.append(
                        {
                            "type": event_type,
                            "category": payload.get("category"),
                            "context": payload.get("context"),
                        }
                    )
                elif event_type == "turn_end":
                    events.append(
                        {
                            "type": event_type,
                            "stopReason": payload.get("stopReason"),
                        }
                    )
                elif event_type == "assistant":
                    events.append(
                        {
                            "type": event_type,
                            "content": substr_and_length(payload.get("content"), preview_size),
                            "operationType": payload.get("operationType"),
                        }
                    )
                elif event_type == "session_metadata":
                    events.append(
                        {
                            "type": event_type,
                            "key": payload.get("key"),
                            "value": payload.get("value"),
                        }
                    )
                elif event_type == "pending_interaction":
                    events.append(
                        {
                            "type": event_type,
                            "interactionType": payload.get("interactionType"),
                            "question": payload.get("question"),
                            "options": payload.get("options"),
                        }
                    )
                elif event_type == "interaction_resolved":
                    events.append(
                        {
                            "type": event_type,
                            "outcome": payload.get("outcome"),
                            "selectedOption": payload.get("selectedOption"),
                        }
                    )
                elif event_type == "tool_call":
                    events.append(
                        {
                            "type": event_type,
                            "toolName": payload.get("toolName"),
                            "args": substr_for_obj(payload.get("args"), preview_size, ignore_fields=["command", "path"]),
                            "status": payload.get("status"),
                            "kind": payload.get("kind"),
                            "actionType": payload.get("actionType"),
                        }
                    )
                elif event_type == "tool_result":
                    events.append(
                        {
                            "type": event_type,
                            "content": substr_and_length(payload.get("content"), preview_size),
                            "success": payload.get("success"),
                            "durationMs": payload.get("durationMs"),
                        }
                    )

        return events


_JS_STRING = r"""(?:"(?:\\[\s\S]|[^"\\])*"|'(?:\\[\s\S]|[^'\\])*'|`(?:\\[\s\S]|[^`\\])*`)"""
_CODE_MODE_CALL = re.compile(
    r"\btools\s*\.\s*(?:"
    r"exec_command\s*\(\s*\{\s*(?:cmd|'cmd'|\"cmd\")\s*:\s*"
    rf"(?P<command>{_JS_STRING})\s*(?=[,}}])"
    r"|apply_patch\s*\(\s*"
    rf"(?P<patch>{_JS_STRING})\s*(?=[,)])"
    rf")|//[^\r\n]*|/\*[\s\S]*?\*/|{_JS_STRING}"
)
_JS_ESCAPE = re.compile(r"\\(x[0-9a-fA-F]{2}|u[0-9a-fA-F]{4}|\r\n|[\s\S])")
_JS_ESCAPE_VALUES = {"n": "\n", "r": "\r", "t": "\t", "b": "\b", "f": "\f",
                     "v": "\v", "0": "\0", "\r": "", "\n": "", "\r\n": ""}


def _js_literal_value(literal):
    """Decode a static JavaScript string without evaluating tool code."""
    body = literal[1:-1]
    if literal[0] == "`" and any(
        match.group(1) for match in re.finditer(r"\\[\s\S]|([$]\{)", body)
    ):
        return None

    def decode_escape(match):
        escape = match.group(1)
        if len(escape) > 1 and escape[0] in "xu":
            return chr(int(escape[1:], 16))
        return _JS_ESCAPE_VALUES.get(escape, escape)

    return _JS_ESCAPE.sub(decode_escape, body)


class CodexVSCodeParser(Parser):
    def __init__(self, session_id, full_session_path=None):
        super().__init__(session_id)
        self.session_details = (
            Path(full_session_path).expanduser() if full_session_path is not None
            else CodexVSCodePathResolver(session_id).resolve_session_path()
        )

    def parse(self, *, include_prompts=False, preview_size=None):
        """Return (one-based source row, datetime or None, event) tuples."""
        if preview_size is None:
            preview_size = 100 if include_prompts else 30
        events = []
        with self.session_details.open(encoding="utf-8") as details:
            for row_number, line in enumerate(details, start=1):
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(record, dict) or not isinstance(record.get("payload"), dict):
                    continue
                payload = record["payload"]
                event = self._parse_record(payload, record.get("type"), include_prompts, preview_size)
                if event is not None:
                    if include_prompts and payload.get("turn_id"):
                        event["turnId"] = payload["turn_id"]
                    timestamp = record.get("timestamp")
                    event["timestamp"] = timestamp
                    try:
                        event_datetime = datetime.fromisoformat(timestamp)
                    except (TypeError, ValueError):
                        event_datetime = None
                    events.append((row_number, event_datetime, event))
        return events

    def _parse_record(self, payload, record_type, include_prompts, preview_size):
        if record_type == "response_item":
            return self._parse_response_item(payload, include_prompts, preview_size)
        if record_type == "event_msg":
            if include_prompts and payload.get("type") == "user_message":
                return {"type": "input_prompt", "content": payload.get("message") or ""}
            return self._parse_event(payload)
        if record_type == "session_meta":
            return {
                "type": "session_metadata",
                "cwd": payload.get("cwd"),
                "source": payload.get("source"),
                "contextWindow": payload.get("context_window"),
            }
        if record_type == "turn_context":
            return {"type": "turn_context", "model": payload.get("model")}
        if record_type == "token_usage_record" and isinstance(payload.get("thread_token_usage"), dict):
            return {
                "type": "token_usage",
                "source": "token_usage_record",
                "totals": payload["thread_token_usage"],
                "lastUsage": payload.get("usage"),
            }

    def _parse_response_item(self, payload, include_prompts, preview_size):
        item_type = payload.get("type")
        if item_type == "message" and payload.get("role") in ("user", "assistant"):
            content = "\n".join(
                part["text"] for part in payload.get("content") or []
                if isinstance(part, dict) and isinstance(part.get("text"), str)
            )
            if include_prompts and payload["role"] == "user":
                return {"type": "user", "content": content}
            return {"type": payload["role"], "content": substr_and_length(content, preview_size)}
        if item_type == "reasoning":
            event = {"type": "reasoning"}
            if include_prompts:
                event.update({key: payload[key] for key in ("id", "status", "summary") if key in payload})
            return event
        if item_type in ("function_call", "custom_tool_call", "web_search_call"):
            args = payload.get("arguments", {})
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except json.JSONDecodeError:
                    args = {}
            event = {
                "type": "tool_call",
                "toolName": payload.get("name") or item_type,
                "callId": payload.get("call_id"),
                "args": substr_for_obj(args, preview_size, ignore_fields=["command", "cmd", "path"])
                if isinstance(args, dict) else {},
            }
            if isinstance(payload.get("input"), str):
                event["input"] = payload["input"]
                if event["toolName"] == "exec":
                    event["toolCalls"] = self._parse_code_mode_calls(event["input"])
                elif event["toolName"] == "apply_patch":
                    event["patch"] = event.pop("input")
            return event
        if item_type in ("function_call_output", "custom_tool_call_output") and payload.get("call_id"):
            return {
                "type": "tool_result",
                "callId": payload["call_id"],
                "content": substr_and_length(payload.get("output"), preview_size),
            }

    def _parse_code_mode_calls(self, source):
        calls = []
        for match in _CODE_MODE_CALL.finditer(source):
            if match["command"] is not None:
                command = _js_literal_value(match["command"])
                if command is not None:
                    calls.append({"toolName": "exec_command", "command": command})
            elif match["patch"] is not None:
                patch = _js_literal_value(match["patch"])
                if patch is not None:
                    calls.append({"toolName": "apply_patch", "patch": patch})
        return calls

    def _parse_event(self, payload):
        event_type = payload.get("type")
        if event_type == "token_count" and isinstance(payload.get("info"), dict):
            info = payload["info"]
            return {
                "type": "token_usage",
                "source": "token_count",
                "totals": info.get("total_token_usage"),
                "lastUsage": info.get("last_token_usage"),
                "contextWindow": info.get("model_context_window"),
            }
        if event_type == "task_started":
            return {"type": "turn_start", "contextWindow": payload.get("model_context_window")}
        if event_type in ("task_complete", "turn_aborted"):
            return {
                "type": "turn_end",
                "status": "completed" if event_type == "task_complete" else "aborted",
                "durationMs": payload.get("duration_ms"),
            }
        change = payload.get("item") if event_type == "item_completed" else payload
        if (
            isinstance(change, dict)
            and (event_type == "patch_apply_end" or change.get("type") == "FileChange")
            and change.get("status") == "completed"
            and change.get("success") is not False
            and isinstance(change.get("changes"), dict)
        ):
            return {"type": "file_change", "paths": list(change["changes"])}
