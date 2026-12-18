import json
import re
import shlex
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

def _without_heredoc_bodies(line):
    """Remove shell heredoc contents while preserving the command lines."""
    token = re.compile(
        r"""'(?:[^']*)'|"(?:\\.|[^"\\])*"|\\[\s\S]"""
        r"""|(?P<heredoc>(?<!<)<<-?(?!<)[ \t]*(?P<delimiter>"""
        r"""(?:'(?:[^']*)'|"(?:\\.|[^"\\])*"|\\[^\n]|[^\s;|&<>'"\\])+))"""
        r"""|(?P<newline>\n)"""
    )
    pending = []
    pieces = []
    pos = 0
    while match := token.search(line, pos):
        pieces.append(line[pos:match.end()])
        pos = match.end()
        if match["heredoc"]:
            try:
                delimiter = shlex.split(match["delimiter"])[0]
            except (ValueError, IndexError):
                continue
            pending.append((delimiter, match["heredoc"].startswith("<<-")))
        elif match["newline"] and pending:
            for delimiter, strip_tabs in pending:
                while pos < len(line):
                    end = line.find("\n", pos)
                    end = len(line) if end < 0 else end
                    body_line = line[pos:end]
                    pos = min(end + 1, len(line))
                    if (body_line.lstrip("\t") if strip_tabs else body_line) == delimiter:
                        break
            pending.clear()
    pieces.append(line[pos:])
    return "".join(pieces)


def extract_commands(line: str):
    """Count command names in a shell command string."""
    line = _without_heredoc_bodies(line)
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

    def parse(self, *, include_prompts=False, preview_size=None):
        """Return marker dictionaries in source order.

        Each marker has a type, a one-based sourceRow, and the recorded timestamp
        string (None if absent). A tool_call has a toolName and an ordered
        commands list, including commands inside wrapper calls. Explicit file
        accesses carry readPath or writePath; file_change carries changed paths.
        Token snapshots (token_usage) and billed usage (usage_summary) measure
        different things. Consumers should only aggregate measurements present.
        """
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
                parsed = self._parse_record(payload, record.get("type"), include_prompts, preview_size)
                if parsed is None:
                    continue
                for event in parsed if isinstance(parsed, list) else [parsed]:
                    if include_prompts and payload.get("turn_id"):
                        event["turnId"] = payload["turn_id"]
                    if event["type"] == "tool_call":
                        commands = [event["command"]] if "command" in event else []
                        commands.extend(call["command"] for call in event.get("toolCalls", ()) if "command" in call)
                        event["commands"] = commands
                    event["timestamp"] = record.get("timestamp")
                    event["sourceRow"] = row_number
                    events.append(event)
        return events

    def _parse_record(self, payload, record_type, include_prompts, preview_size):
        raise NotImplementedError


class KiroV3CliParser(Parser):
    def __init__(self, session_id, full_session_path=None):
        super().__init__(session_id)
        self.session_details = (Path(full_session_path) if full_session_path is not None
                                else KiroV3PathResolver(session_id).resolve_session_path())
        if self.session_details.is_dir():
            self.session_details /= "messages.jsonl"

    def _parse_record(self, payload, record_type, include_prompts, preview_size):
        event_type = payload.get("type")

        fields = {
            "turn_start": (), "turn_end": ("stopReason",), "user": (),
            "assistant": ("operationType",), "steering_inclusion": (),
            "tool_call": ("toolName", "status", "kind", "actionType"),
            "tool_result": ("success", "durationMs"),
            "usage_summary": ("promptTurnSummaries", "elapsedTime", "status"),
            "session_event": ("category", "context"), "session_metadata": ("key", "value"),
            "pending_interaction": ("interactionId", "interactionType", "question", "options", "input", "command"),
            "interaction_resolved": ("interactionId", "interactionType", "outcome", "selectedOption"),
        }
        if event_type not in fields:
            return None
        event = {"type": event_type}
        event.update({field: payload[field] for field in fields[event_type] if field in payload})
        if event_type in ("user", "assistant", "tool_result"):
            content = payload.get("content")
            event["content"] = (content if include_prompts and event_type == "user"
                                else substr_and_length(content, preview_size))
        if event_type in ("user", "steering_inclusion"):
            event["documents"] = substr_and_length(payload.get("documents"), preview_size)
        if event_type == "user":
            event["images"] = substr_and_length(payload.get("images"), preview_size)
        elif event_type == "assistant" and payload.get("operationType") == "Reasoning":
            event["type"] = "reasoning"
        elif event_type == "turn_end":
            reason = payload.get("stopReason")
            event["status"] = {"end_turn": "completed", "cancelled": "aborted"}.get(reason, reason or "unknown")
        elif event_type == "session_metadata" and payload.get("key") == "contextUsage":
            event["contextUsagePercent"] = (payload.get("value") or {}).get("usagePercentage")
        elif event_type == "usage_summary":
            executions = payload.get("promptTurnSummaries") or []
            credits = [e["usage"] for e in executions if e.get("usage") is not None]
            if credits:
                event["credits"] = sum(credits)
            event["reportedTools"] = [tool for e in executions for tool in e.get("usedTools") or []]
            event["durationMs"] = payload.get("elapsedTime")
        elif event_type == "tool_call":
            args = payload.get("args") or {}
            event["args"] = substr_for_obj(args, preview_size, ["command", "path"])
            name = payload.get("toolName")
            if name == "execute_bash" and isinstance(args.get("command"), str):
                event["command"] = args["command"]
            if isinstance(args.get("path"), str):
                if name == "read_file":
                    event["readPath"] = args["path"]
                elif name in ("str_replace", "fs_write"):
                    event["writePath"] = args["path"]
        if payload.get("toolCallId"):
            event["callId"] = payload["toolCallId"]
        return event


_JS_STRING = r"""(?:"(?:\\[\s\S]|[^"\\])*"|'(?:\\[\s\S]|[^'\\])*'|`(?:\\[\s\S]|[^`\\])*`)"""
_JS_TOKEN = re.compile(rf"{_JS_STRING}|//[^\r\n]*|/\*[\s\S]*?\*/|[\w$]+|[^\s]")
_CODE_MODE_CALL = re.compile(
    r"\btools\s*\.\s*(?:"
    r"exec_command\s*\(\s*(?P<object>\{)"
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

    def _parse_record(self, payload, record_type, include_prompts, preview_size):
        if record_type == "response_item":
            event = self._parse_response_item(payload, include_prompts, preview_size)
            if not event or event["type"] != "tool_call":
                return event
            markers = [event]
            for index, call in enumerate(event.get("toolCalls", [event])):
                if call.get("sandbox_permissions") == "require_escalated":
                    markers.append({
                        "type": "pending_interaction", "interactionType": "permission",
                        "callId": event["callId"], "questionIndex": index,
                        "question": call.get("justification"), "command": call.get("command"),
                        "input": payload.get("input", payload.get("arguments")),
                    })
            return markers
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
            return {"type": "turn_context", "model": payload.get("model"), "reasoning": payload.get("effort")}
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
            if event["toolName"] in ("exec_command", "shell_command", "shell"):
                args = args if isinstance(args, dict) else {}
                if args.get("sandbox_permissions") == "require_escalated":
                    event.update(sandbox_permissions="require_escalated", justification=args.get("justification"))
                command = args.get("cmd") or args.get("command")
                if isinstance(command, str):
                    event["command"] = command
            if event["toolName"] == "read_file" and isinstance(args, dict) and isinstance(args.get("path"), str):
                event["readPath"] = args["path"]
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
            if match["object"] is not None:
                fields = self._static_exec_fields(source, match.end())
                call = {"toolName": "exec_command"}
                if "cmd" in fields:
                    call["command"] = fields["cmd"]
                if fields.get("sandbox_permissions") == "require_escalated":
                    call.update(sandbox_permissions="require_escalated", justification=fields.get("justification"))
                if len(call) > 1:
                    calls.append(call)
            elif match["patch"] is not None:
                patch = _js_literal_value(match["patch"])
                if patch is not None:
                    calls.append({"toolName": "apply_patch", "patch": patch})
        return calls

    @staticmethod
    def _static_exec_fields(source, start):
        """Read top-level literal string properties without evaluating wrapper code."""
        fields = {}
        property_tokens = []
        depth = 0
        for match in _JS_TOKEN.finditer(source, start):
            token = match[0]
            if token.startswith(("//", "/*")):
                continue
            if depth == 0 and token in (",", "}"):
                if len(property_tokens) == 3 and property_tokens[1] == ":":
                    key, _, literal = property_tokens
                    if literal.startswith(("'", '"', "`")):
                        value = _js_literal_value(literal)
                        if value is not None:
                            fields[key.strip("'\"")] = value
                if token == "}":
                    break
                property_tokens.clear()
            else:
                property_tokens.append(token)
                depth += int(token in ("{", "[", "(")) - int(token in ("}", "]", ")"))
        return fields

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
