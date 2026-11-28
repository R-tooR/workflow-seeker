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
    def test_default_paths_use_home_kiro_sessions(self):
        parser = KiroV3CliParser(session_id="sess-1")
        expected_dir = Path.home() / ".kiro" / "sessions" / "cli"
        assert parser.session_path == expected_dir
        assert parser.session_details == expected_dir / "sess-1.jsonl"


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
