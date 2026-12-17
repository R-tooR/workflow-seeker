import json
import subprocess
import sys
from pathlib import Path

import pytest

from session_parser.parser import CodexVSCodeParser
from session_parser.path_resolver import CodexVSCodePathResolver
from session_parser.summarizer import CodexVSCodeSummarizer


SESSION_ID = "00000000-0000-0000-0000-000000000001"
ROLLOUT = f"rollout-2026-11-28T17-14-01-{SESSION_ID}.jsonl"


def test_escalated_command_emits_permission_request_only(tmp_path):
    question = "Allow installing pytest in a temporary directory?"
    args = {"justification": question, "sandbox_permissions": "require_escalated", "cmd": "pip install pytest"}
    source = (
        'tools.exec_command({cmd:"echo sandbox_permissions:require_escalated"});'
        f"tools.exec_command({json.dumps(args)})"
    )
    records = [
        {"type": "custom_tool_call", "name": "exec", "call_id": "wrapper", "input": source},
        {"type": "custom_tool_call_output", "call_id": "wrapper", "output": "Script completed"},
        {"type": "function_call", "name": "exec_command", "call_id": "direct", "arguments": json.dumps(args)},
    ]
    path = tmp_path / ROLLOUT
    path.write_text("\n".join(json.dumps({"type": "response_item", "payload": r}) for r in records))
    events = CodexVSCodeParser(SESSION_ID, path).parse(preview_size=1)
    assert [e["type"] for e in events] == [
        "tool_call", "pending_interaction", "tool_result", "tool_call", "pending_interaction",
    ]
    assert events[0]["commands"] == ["echo sandbox_permissions:require_escalated", "pip install pytest"]
    for event, call_id, row in ((events[1], "wrapper", 1), (events[4], "direct", 3)):
        assert event["interactionType"] == "permission"
        assert (event["callId"], event["sourceRow"], event["question"]) == (call_id, row, question)
    summary = CodexVSCodeSummarizer().summarize_events(events)
    for raw_input in (source, json.dumps(args)):
        assert f"Input: {raw_input}\n    Command: pip install pytest" in summary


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
            "total_token_usage": {"total_tokens": 7},
            "last_token_usage": {"input_tokens": 6, "total_tokens": 7},
            "model_context_window": 1000,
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
        ("token_usage_record", {"usage": {"input_tokens": 4, "total_tokens": 5},
                                "thread_token_usage": {"total_tokens": 12}}),
        ("event_msg", {"type": "token_count", "info": {
            "total_token_usage": {"total_tokens": 12},
            "last_token_usage": {"input_tokens": 4, "total_tokens": 5},
            "model_context_window": 1000,
        }}),
        ("event_msg", {"type": "token_count", "info": None}),
    ]
    rollout = tmp_path / ROLLOUT
    rollout.write_text(
        "\n".join(json.dumps({"type": kind, "payload": payload}) for kind, payload in records)
        + '\n{"type":',
        encoding="utf-8",
    )

    events = CodexVSCodeParser(SESSION_ID, full_session_path=rollout).parse()
    summarizer = CodexVSCodeSummarizer()
    summary = summarizer.summarize_events(events)
    history = summarizer.token_usage_history(events)

    assert [sample["totals"]["total_tokens"] for sample in history] == [7, 12]
    assert [sample["lastUsage"]["input_tokens"] for sample in history] == [6, 4]
    assert history[-1]["sources"] == ["token_usage_record", "token_count"]
    assert history[-1]["contextWindow"] == 1000
    assert "Token usage history (2 snapshots):" in summary
    assert "total_tokens: [7, 12]" in summary
    assert "Workspace: /workspace" in summary
    assert "Models: example-model" in summary
    assert "Tokens: total: 12" in summary
    assert "Latest context window: 1000" in summary
    assert "Reasoning records: 1" in summary
    assert "Turns: 1 completed, 1 aborted" in summary
    assert "Turn time: 25 ms across 2 recorded turns" in summary
    assert "Recorded tool calls: 2 (exec (1), exec_command (1))" in summary
    assert "Shell command counts: pwd: 2, ls: 1" in summary
    assert "Files changed (1):\n/workspace/file.py" in summary
    assert "/workspace/failed.py" not in summary


def test_code_mode_commands_and_patch_are_separated_in_verbose_output(tmp_path):
    patch = "*** Begin Patch\n*** Add File: sample.txt\n+example patch content\n*** End Patch"
    source = (
        '// tools.exec_command({cmd: "comment"})\n'
        'const example = \'tools.exec_command({cmd: "example"})\';\n'
        'await tools.exec_command({cmd: "pwd\\nls", workdir: "/workspace"});\n'
        f"await tools.apply_patch({json.dumps(patch)});\n"
        "await tools.exec_command({cmd: `printf 'escaped\\` backtick'`});\n"
    )
    rollout = tmp_path / ROLLOUT
    rollout.write_text("\n" + json.dumps({
        "timestamp": "2026-11-28T16:14:01.123Z",
        "type": "response_item",
        "payload": {"type": "custom_tool_call", "name": "exec", "input": source},
    }), encoding="utf-8")
    event, = CodexVSCodeParser(SESSION_ID, full_session_path=rollout).parse()
    assert event["sourceRow"] == 2
    assert event["timestamp"] == "2026-11-28T16:14:01.123Z"
    assert event["toolCalls"] == [
        {"toolName": "exec_command", "command": "pwd\nls"},
        {"toolName": "apply_patch", "patch": patch},
        {"toolName": "exec_command", "command": "printf 'escaped` backtick'"},
    ]

    cli = Path(__file__).resolve().parents[1] / "llm_usg_stats.py"
    result = subprocess.run(
        [sys.executable, str(cli), "-t", "codex-vscode", "-v", "-s", str(rollout)],
        capture_output=True, text=True, check=True,
    )
    verbose_event = json.loads(result.stdout.splitlines()[1])
    assert verbose_event["timestamp"] == "2026-11-28T16:14:01.123Z"
    assert verbose_event["toolCalls"][1] == {"toolName": "apply_patch"}
    assert "example patch content" not in result.stdout
    assert verbose_event["toolCalls"][0]["command"] == "pwd\nls"
    assert "===== SHELL COMMANDS =====\n$ pwd\nls\n$ printf" in result.stdout
    summary = result.stdout.split("===== SUMMARY =====", 1)[1]
    assert "Shell command counts: pwd: 1, ls: 1, printf: 1" in summary
    assert "escaped" not in summary
def test_per_turn_uses_post_end_tokens_and_scopes_cli_flags(tmp_path):
    def usage(total, input_tokens, output_tokens, **extra):
        return {"type": "token_usage_record", "payload": {"thread_token_usage": {
            "total_tokens": total, "input_tokens": input_tokens, "output_tokens": output_tokens, **extra,
        }}}

    def event(kind, **payload):
        return {"type": "event_msg", "payload": {"type": kind, **payload}}

    command = "printf 'turn one only'"
    patch = "*** Begin Patch\n*** Add File: sample.txt\n+do not print this patch\n*** End Patch"
    records = [
        usage(100, 80, 20, cached_input_tokens=60),
        event("task_started", turn_id="first"),
        event("user_message", message="A full prompt that is longer than the normal preview."),
        {"type": "response_item", "payload": {
            "type": "custom_tool_call", "name": "exec",
            "input": f"tools.exec_command({{cmd: {json.dumps(command)}}}); tools.apply_patch({json.dumps(patch)})",
        }},
        {"type": "response_item", "payload": {"type": "reasoning", "id": "reason-1", "summary": []}},
        {"type": "response_item", "payload": {
            "type": "message", "role": "assistant", "content": [{"text": "x" * 126}],
        }},
        event("patch_apply_end", status="completed", success=True, changes={"sample.txt": {}}),
        usage(115, 90, 25, cached_input_tokens=66),
        usage(115, 90, 25, cached_input_tokens=66),
        event("task_complete", turn_id="first", duration_ms=42),
        usage(120, 93, 27, cached_input_tokens=68),
        event("task_started", turn_id="second"),
        event("user_message", message="Second prompt"),
        usage(150, 120, 30),
    ]
    rollout = tmp_path / ROLLOUT
    rollout.write_text("\n".join(map(json.dumps, records)), encoding="utf-8")
    cli = Path(__file__).resolve().parents[1] / "llm_usg_stats.py"
    invocation = [sys.executable, str(cli), "--per-turn", str(rollout)]
    plain = subprocess.check_output(invocation, text=True)
    custom_preview = subprocess.check_output([*invocation, "--prune-above", "110"], text=True)
    decorated = subprocess.check_output([*invocation, "-v", "-s"], text=True)

    assert plain.startswith("TURN 1: 20 total tokens (13 input / 7 output) — completed, 42 ms\n")
    assert "input prompt: A full prompt that is longer than the normal preview." in plain
    assert "TURN 2: 30 total tokens (27 input / 3 output) — incomplete" in plain
    assert "Model calls: 2 | Average input per call: 6.5 | Uncached input: 5" in plain
    assert "Model calls: 1 | Average input per call: 27.0 | Uncached input: unavailable" in plain
    assert json.dumps(command) in plain
    assert '"input_tokens": 93, "output_tokens": 27' in plain
    assert '"type": "reasoning", "id": "reason-1", "summary": []' in plain
    assert "x" * 100 + "... LENGTH=126" in plain
    assert "x" * 110 + "... LENGTH=126" in custom_preview
    assert "input prompt: A full prompt that is longer than the normal preview." in custom_preview
    assert '{"type": "file_change", "paths": ["sample.txt"]}' in plain
    assert "do not print this patch" not in decorated
    assert "Shell command counts:" not in plain
    first, second, rest = decorated.split("---\n")
    assert "===== SUMMARY =====" not in plain
    assert rest.startswith("===== SUMMARY =====\n")
    assert "Shell command counts: printf: 1" in rest
    assert f"$ {command}" in first
    assert first.splitlines()[1:5] == [
        "Model calls: 2 | Average input per call: 6.5 | Uncached input: 5",
        "Shell command counts: printf: 1",
        "Recorded tool calls: 1",
        "input prompt: A full prompt that is longer than the normal preview.",
    ]
    assert command not in second
    assert "Shell command counts: none" in second
