import json
from pathlib import Path

from session_parser.path_resolver import KiroV3PathResolver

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

class Parser:
    def __init__(self, session_id):
        self.session_id = session_id

    def parse(self):
        return "abstraction. not implemented"


class KiroV3CliParser(Parser):
    def __init__(self, session_id):
        super().__init__(session_id)
        self.session_details = KiroV3PathResolver(session_id).resolve_session_path()

    def parse(self):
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
                            "content": substr_and_length(payload.get("content")),
                            "images": substr_and_length(payload.get("images")),
                            "documents": substr_and_length(payload.get("documents")),
                        }
                    )
                elif event_type == "steering_inclusion":
                    events.append(
                        {
                            "type": event_type,
                            "documents": substr_and_length(payload.get("documents")),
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
                            "content": substr_and_length(payload.get("content")),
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
                            "args": substr_for_obj(payload.get("args"), ignore_fields=["command", "path"]),
                            "status": payload.get("status"),
                            "kind": payload.get("kind"),
                            "actionType": payload.get("actionType"),
                        }
                    )
                elif event_type == "tool_result":
                    events.append(
                        {
                            "type": event_type,
                            "content": substr_and_length(payload.get("content")),
                            "success": payload.get("success"),
                            "durationMs": payload.get("durationMs"),
                        }
                    )

        return events
