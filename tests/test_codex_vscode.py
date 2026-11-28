import json

import pytest

from session_parser.parser import CodexVSCodeParser
from session_parser.path_resolver import CodexVSCodePathResolver
from session_parser.summarizer import CodexVSCodeSummarizer


SESSION_ID = "00000000-0000-0000-0000-000000000001"
ROLLOUT = f"rollout-2026-11-28T17-14-01-{SESSION_ID}.jsonl"


def test_resolver_prefers_active_then_falls_back_to_archive(tmp_path, monkeypatch):
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    archive = tmp_path / "archived_sessions" / ROLLOUT
    archive.parent.mkdir()
    archive.touch()
    resolver = CodexVSCodePathResolver(SESSION_ID)
    assert resolver.resolve_session_path() == archive

    active = tmp_path / "sessions" / "2026" / "11" / "28" / ROLLOUT
    active.parent.mkdir(parents=True)
    active.touch()
    assert resolver.resolve_session_path() == active

    with pytest.raises(FileNotFoundError):
        CodexVSCodePathResolver("00000000-0000-0000-0000-000000000002").resolve_session_path()


def test_summary_uses_cumulative_tokens_and_recorded_activity(tmp_path):
    exec_input = "  text(await tools.exec_command({cmd:`pwd\nls`}))\n"
    records = [
        ("session_meta", {"cwd": "/workspace", "source": "vscode"}),
        ("turn_context", {"model": "example-model"}),
        ("response_item", {"type": "reasoning"}),
        ("response_item", {"type": "custom_tool_call", "name": "exec", "input": exec_input}),
        ("response_item", {"type": "function_call", "name": "exec_command",
                           "arguments": json.dumps({"cmd": "pwd"})}),
        ("event_msg", {"type": "token_count", "info": {
            "total_token_usage": {"total_tokens": 7}, "model_context_window": 1000,
        }}),
        ("event_msg", {"type": "task_complete", "duration_ms": 20}),
        ("event_msg", {"type": "turn_aborted", "duration_ms": 5}),
        ("event_msg", {"type": "item_completed", "item": {
            "type": "FileChange", "status": "completed", "changes": {"/workspace/file.py": {}},
        }}),
        ("event_msg", {"type": "patch_apply_end", "status": "completed", "success": True,
                       "changes": {"/workspace/file.py": {}}}),
        ("event_msg", {"type": "patch_apply_end", "status": "failed", "success": False,
                       "changes": {"/workspace/failed.py": {}}}),
        ("token_usage_record", {"usage": {"total_tokens": 5},
                                "thread_token_usage": {"total_tokens": 12}}),
        ("event_msg", {"type": "token_count", "info": None}),
    ]
    rollout = tmp_path / ROLLOUT
    rollout.write_text(
        "\n".join(json.dumps({"type": kind, "payload": payload}) for kind, payload in records)
        + '\n{"type":',
        encoding="utf-8",
    )

    events = CodexVSCodeParser(SESSION_ID, full_session_path=rollout).parse()
    summary = CodexVSCodeSummarizer().summarize_events(events)

    assert "Workspace: /workspace" in summary
    assert "Models: example-model" in summary
    assert "Tokens: total: 12" in summary
    assert "Latest context window: 1000" in summary
    assert "Reasoning records: 1" in summary
    assert "Turns: 1 completed, 1 aborted" in summary
    assert "Turn time: 25 ms across 2 recorded turns" in summary
    assert "Recorded tool calls: 2 (exec (1), exec_command (1))" in summary
    assert "Recorded shell commands and exec inputs (2):\n" + exec_input + "\npwd" in summary
    assert "Files changed (1):\n/workspace/file.py" in summary
    assert "/workspace/failed.py" not in summary
