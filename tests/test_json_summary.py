import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from session_parser.summarizer import Summarizer


ROOT = Path(__file__).resolve().parents[1]


def test_structured_summary_and_unresolved_permissions():
    events = [
        {"type": "session_metadata", "contextUsagePercent": 10},
        {"type": "token_usage", "totals": {"total_tokens": 100}},
        {"type": "turn_start"},
        {"type": "turn_context", "model": "model-a"},
        {"type": "tool_call", "commands": ["sed file | wc", "sed other"], "readPath": "file"},
        {"type": "pending_interaction", "interactionType": "permission", "callId": "a", "command": "ls"},
        {"type": "pending_interaction", "interactionType": "permission", "callId": "b", "command": "pwd"},
        {"type": "interaction_resolved", "callId": "a", "outcome": "approved"},
        {"type": "file_change", "paths": ["changed"]},
        {"type": "session_metadata", "contextUsagePercent": 14.33},
        {"type": "token_usage", "totals": {"total_tokens": 150}},
        {"type": "turn_end", "durationMs": 100, "status": "completed"},
        {"type": "usage_summary", "credits": 1.22, "durationMs": 100},
        {"type": "turn_start"},
        {"type": "turn_end", "status": "aborted"},
    ]
    result = Summarizer().json_summary(events)
    assert result["summary"] == {
        "models": ["model-a"], "turns": 2, "contextUsage": 14.33,
        "timeElapsedMs": 100, "usageTokens": 150,
        "shellUsed": {"sed": 2, "wc": 1}, "filesRead": ["file"],
        "filesModified": ["changed"], "permissions": {"requested": 2, "accepted": 1, "rejected": 0},
    }
    first, second = result["turns"]
    assert first["contextIncrease"] == 4.33
    assert first["tokenUsageIncrease"] == 50
    assert first["permissions"]["exactPermissions"] == [
        {"command": "ls", "decision": "accept"}, {"command": "pwd", "decision": None},
    ]
    assert second["model"] == "model-a"
    assert second["contextIncrease"] is None
    assert second["tokenUsageIncrease"] is None
    assert second["timeElapsedMs"] is None
    assert second["input_prompt"] is None


def test_token_totals_use_cumulative_snapshots_not_credits():
    events = [
        {"type": "turn_start"},
        {"type": "token_usage", "totals": {"total_tokens": 25}},
        {"type": "token_usage", "totals": {"total_tokens": 25}},
        {"type": "turn_end", "status": "completed"},
        {"type": "turn_start"},
        {"type": "token_usage", "totals": {"total_tokens": 40}},
        {"type": "usage_summary", "credits": 3},
    ]
    result = Summarizer().json_summary(events)
    assert result["summary"]["usageTokens"] == 40
    assert [turn["tokenUsageIncrease"] for turn in result["turns"]] == [25, 15]
    assert Summarizer().json_summary([{"type": "usage_summary", "credits": 3}])["summary"]["usageTokens"] is None


def test_input_prompt_prefers_explicit_prompt_over_user_message():
    events = [
        {"type": "turn_start"}, {"type": "user", "content": "fallback"},
        {"type": "input_prompt", "content": "exact\nprompt"},
        {"type": "turn_start"}, {"type": "user", "content": ""},
    ]
    assert [turn["input_prompt"] for turn in Summarizer().json_summary(events)["turns"]] == [
        "exact\nprompt", "",
    ]


@pytest.mark.parametrize("tool", ["kiro-cli", "codex-vscode", "opencode"])
def test_cli_json_only_for_each_tool(tmp_path, tool):
    env = os.environ.copy()
    prompt = "Full prompt with unicode: żółć\n" + "long " * 40
    if tool == "opencode":
        db_path = tmp_path / "opencode" / "opencode.db"
        db_path.parent.mkdir()
        with sqlite3.connect(db_path) as db:
            db.executescript("""
                CREATE TABLE session_v2(id, directory);
                CREATE TABLE session_message(id, session_id, type, data, time_created, seq);
                CREATE TABLE session_part(message_id, session_id, type, data, time_created, time_updated, call_id, ordinal);
                INSERT INTO session_v2 VALUES ('ses_test', '/work');
                INSERT INTO session_message VALUES ('m2', 'ses_test', 'idle', '{"outcome":"succeeded"}', 2000, 1);
            """)
            db.execute("INSERT INTO session_message VALUES ('m1', 'ses_test', 'user', ?, 1000, 0)",
                       (json.dumps({"text": prompt}),))
        env["XDG_DATA_HOME"] = str(tmp_path)
        session = "ses_test"
    else:
        path = tmp_path / "session.jsonl"
        if tool == "kiro-cli":
            records = [{"payload": {"type": "turn_start"}}, {"payload": {"type": "user", "content": prompt}},
                       {"payload": {"type": "turn_end"}}]
        else:
            records = [
                {"type": "event_msg", "payload": {"type": "task_started"}},
                {"type": "event_msg", "payload": {"type": "user_message", "message": prompt}},
                {"type": "event_msg", "payload": {"type": "task_complete", "duration_ms": 10}},
            ]
        path.write_text("\n".join(json.dumps(record) for record in records))
        session = str(path)
    process = subprocess.run(
        [sys.executable, str(ROOT / "llm_usg_stats.py"), session, "-t", tool,
         "--json-summary", "--verbose", "--per-turn", "--show-summary", "--prune-above", "4"],
        capture_output=True, text=True, env=env, check=True,
    )
    result = json.loads(process.stdout)
    assert set(result) == {"summary", "turns"}
    assert result["summary"]["turns"] == len(result["turns"]) == 1
    assert result["turns"][0]["input_prompt"] == prompt
    assert process.stderr == ""

    briefing = subprocess.run(
        [sys.executable, str(ROOT / "llm_usg_stats.py"), session, "-t", tool,
         "--json-briefing", "--json-summary", "--verbose", "--per-turn", "--show-summary"],
        capture_output=True, text=True, env=env, check=True,
    )
    assert json.loads(briefing.stdout) == {"summary": result["summary"]}
    assert briefing.stderr == ""

    default = subprocess.run(
        [sys.executable, str(ROOT / "llm_usg_stats.py"), session, "-t", tool],
        capture_output=True, text=True, env=env, check=True,
    )
    assert json.loads(default.stdout) == {"summary": result["summary"]}
    assert default.stderr == ""

    text = subprocess.run(
        [sys.executable, str(ROOT / "llm_usg_stats.py"), session, "-t", tool, "--show-summary"],
        capture_output=True, text=True, env=env, check=True,
    )
    assert "===== SUMMARY =====" in text.stdout
    assert "deprecated" in text.stderr
