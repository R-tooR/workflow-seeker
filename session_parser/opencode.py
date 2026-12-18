import json
import os
import re
import sqlite3
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from session_parser.parser import Parser, substr_and_length, substr_for_obj


class OpenCodeParser(Parser):
    """Read OpenCode V2's session_message and session_part projections."""

    def __init__(self, session_id, full_session_path=None):
        super().__init__(session_id)
        data_home = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
        self.session_details = Path(full_session_path or data_home / "opencode/opencode.db").expanduser()

    def parse(self, *, include_prompts=False, preview_size=None):
        size = preview_size if preview_size is not None else (100 if include_prompts else 30)
        uri = self.session_details.resolve().as_uri() + "?mode=ro"
        # A single read transaction includes committed WAL data and keeps the
        # session, messages and parts consistent even while the agent is running.
        with closing(sqlite3.connect(uri, uri=True)) as db:
            db.execute("BEGIN")
            session = db.execute("SELECT directory FROM session_v2 WHERE id=?", (self.session_id,)).fetchone()
            if session is None:
                raise ValueError(f"OpenCode session {self.session_id} not found in {self.session_details}")
            rows = db.execute("""
                SELECT m.type, m.data, m.time_created, NULL, NULL, m.seq, -1 AS ordinal
                FROM session_message m WHERE m.session_id=?
                UNION ALL
                SELECT p.type, p.data, p.time_created, p.time_updated, p.call_id, m.seq, p.ordinal
                FROM session_part p JOIN session_message m ON m.id=p.message_id
                WHERE p.session_id=?
                ORDER BY 6, 7
            """, (self.session_id, self.session_id))
            events = [{"type": "session_metadata", "cwd": session[0], "sourceRow": 1, "timestamp": None}]
            totals = Counter()
            turn_start = None
            for row, (kind, raw, created, updated, call_id, _, _) in enumerate(rows, 2):
                data = json.loads(raw)
                markers = []
                if kind == "user":
                    turn_start = created
                    text = data.get("text", "")
                    markers = [(created, {"type": "turn_start"}), (created, {
                        "type": "user", "content": text if include_prompts else substr_and_length(text, size),
                    })]
                elif kind == "idle":
                    outcome = data.get("outcome")
                    end = {"type": "turn_end", "status": {"succeeded": "completed", "interrupted": "aborted"}
                           .get(outcome, outcome or "unknown")}
                    if turn_start is not None:
                        end["durationMs"] = created - turn_start
                    markers.append((created, end))
                    turn_start = None
                elif kind == "assistant":
                    model_data = data.get("model") or {}
                    model = model_data.get("id")
                    if model:
                        markers.append((created, {"type": "turn_context", "model": model,
                                                  "reasoning": model_data.get("variant")}))
                    tokens = data.get("tokens")
                    completed = data.get("time", {}).get("completed")
                    if tokens and completed is not None:
                        cache = tokens.get("cache", {})
                        usage = {
                            "input_tokens": tokens["input"] + cache.get("read", 0) + cache.get("write", 0),
                            "output_tokens": tokens["output"] + tokens.get("reasoning", 0),
                            "cached_input_tokens": cache.get("read", 0),
                            "cache_write_input_tokens": cache.get("write", 0),
                            "reasoning_output_tokens": tokens.get("reasoning", 0),
                        }
                        usage["total_tokens"] = usage["input_tokens"] + usage["output_tokens"]
                        totals.update(usage)
                        markers.append((completed, {"type": "token_usage", "lastUsage": usage,
                                                    "totals": dict(totals), "source": "assistant"}))
                elif kind == "text":
                    markers.append((created, {"type": "assistant", "content": substr_and_length(data["text"], size)}))
                elif kind == "reasoning":
                    markers.append((created, {"type": "reasoning"}))
                elif kind == "tool":
                    markers = self._tool_markers(data, call_id, created, updated, size)
                for timestamp, marker in markers:
                    marker["sourceRow"] = row  # one-based logical record, shared by derived markers
                    marker["timestamp"] = datetime.fromtimestamp(timestamp / 1000, timezone.utc).isoformat(
                        timespec="milliseconds"
                    )
                    events.append(marker)
        events.sort(key=lambda event: event["timestamp"] or "")
        return events

    @staticmethod
    def _tool_markers(data, call_id, created, updated, size):
        name, state = data["name"], data["state"]
        args = state.get("input") or {}
        if not isinstance(args, dict):
            args = {}
        time = data.get("time", {})
        start = time.get("ran") or created
        call = {"type": "tool_call", "toolName": name, "callId": call_id,
                "args": substr_for_obj(args, size, ["command", "path"]), "commands": []}
        if name == "shell" and isinstance(args.get("command"), str):
            call.update(command=args["command"], commands=[args["command"]])
        if name == "read" and isinstance(args.get("path"), str):
            call["readPath"] = args["path"]
        markers = [(start, call)]
        finished = state["status"] in ("completed", "error")
        end = time.get("completed") or updated
        if state["status"] == "completed" and name in ("patch", "edit", "write"):
            metadata = state.get("metadata") or {}
            files = metadata.get("files") if isinstance(metadata, dict) else None
            paths = [item["file"] for item in files or []
                     if isinstance(item, dict) and isinstance(item.get("file"), str) and item["file"]]
            if not paths and name in ("edit", "write"):
                path = args.get("path") or args.get("filePath")
                if isinstance(path, str) and path:
                    paths = [path]
            if paths:
                markers.append((end, {"type": "file_change", "paths": list(dict.fromkeys(paths)),
                                      "callId": call_id}))
        if name == "question":
            answers = state.get("metadata", {}).get("answers") or []
            for index, question in enumerate(args.get("questions") or []):
                # The question tool also collects preferences. Only classify a
                # confirmation as permission when the form identifies it as such.
                permission = (
                    re.search(r"\b(permission|approval|authorization)\b", question.get("header", ""), re.I)
                    or re.search(r"\b(may I|can I|shall I|should I|do you (allow|approve|authorize))\b"
                                 r"|^\s*(allow|approve|authorize|proceed|commit)\b", question["question"], re.I)
                )
                link = {"interactionType": "permission" if permission else "question",
                        "callId": call_id, "questionIndex": index}
                request = {"type": "pending_interaction", **link, "question": question["question"],
                           "options": question.get("options", [])}
                if permission:
                    request["input"] = question
                    command = question.get("command")
                    if not isinstance(command, str):
                        # The question tool normally embeds the requested command
                        # in the prompt rather than providing a command argument.
                        quoted = re.search(
                            r"\b(?:run|execute)\s+(?:the\s+(?:following\s+)?command\s*:?\s*)?"
                            r"`([^`\n]+)`", question["question"], re.I,
                        )
                        command = quoted.group(1) if quoted else None
                    if command is not None:
                        request["command"] = command
                markers.append((start, request))
                if finished and index < len(answers):
                    markers.append((end, {"type": "interaction_resolved", **link, "outcome": "answered",
                                          "selectedOption": answers[index]}))
        if finished:
            text = "\n".join(part["text"] for part in state.get("content", []) if part.get("type") == "text")
            markers.append((end, {"type": "tool_result", "callId": call_id, "durationMs": end - start,
                                  "success": state["status"] == "completed",
                                  "content": substr_and_length(text or state.get("error", ""), size)}))
        return markers
