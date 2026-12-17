import json
from pathlib import Path

import pytest

from session_parser.parser import Parser, KiroV3CliParser


# ---------------------------------------------------------------------------
# Base Parser
# ---------------------------------------------------------------------------
class TestParser:
    def test_stores_session_id(self):
        p = Parser("abc-123")
        assert p.session_id == "abc-123"


# ---------------------------------------------------------------------------
# KiroCliParser path construction
# ---------------------------------------------------------------------------
class TestKiroCliParserPaths:
    def test_uses_resolved_v3_messages_file(self, tmp_path, monkeypatch):
        path = tmp_path / "messages.jsonl"
        monkeypatch.setattr("session_parser.parser.KiroV3PathResolver.resolve_session_path", lambda self: path)
        assert KiroV3CliParser("sess-1").session_details == path


# ---------------------------------------------------------------------------
# KiroCliParser.parse
# ---------------------------------------------------------------------------
def _write_jsonl(directory: Path, lines):
    """Write raw string lines to messages.jsonl inside directory."""
    f = directory / "messages.jsonl"
    f.write_text("\n".join(lines))
    return f


def _make_parser(tmp_path):
    return KiroV3CliParser(session_id="s", full_session_path=str(tmp_path))


class TestKiroCliParserParse:
    def test_empty_file_returns_empty_list(self, tmp_path):
        _write_jsonl(tmp_path, [])
        assert _make_parser(tmp_path).parse() == []


def test_kiro_markers_feed_shared_summary(tmp_path):
    from session_parser.summarizer import Summarizer

    payloads = [
        {"type": "turn_start"},
        {"type": "assistant", "operationType": "Reasoning", "content": "thinking"},
        {"type": "tool_call", "toolName": "execute_bash", "args": {"command": "pwd"}},
        {"type": "usage_summary", "promptTurnSummaries": [{"usage": 0.5, "usedTools": ["execute_bash"]}]},
        {"type": "turn_end", "stopReason": "end_turn"},
    ]
    _write_jsonl(tmp_path, [json.dumps({"payload": payload}) for payload in payloads])
    events = _make_parser(tmp_path).parse()
    assert [event["sourceRow"] for event in events] == [1, 2, 3, 4, 5]
    assert events[2]["commands"] == ["pwd"]
    summary = Summarizer().summarize_events(events)
    for metric in ("Turns: 1 completed", "Reasoning records: 1", "Shell command counts: pwd: 1", "Credits: 0.5"):
        assert metric in summary
