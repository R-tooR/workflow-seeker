import json
import sqlite3

from session_parser.opencode import OpenCodeParser
from session_parser.summarizer import Summarizer


def test_question_markers_come_from_structured_answers(tmp_path):
    path = tmp_path / "opencode.db"
    with sqlite3.connect(path) as db:
        db.executescript("""
            CREATE TABLE session_v2(id, directory);
            CREATE TABLE session_message(id, session_id, type, data, time_created, seq);
            CREATE TABLE session_part(message_id, session_id, type, data, time_created, time_updated, call_id, ordinal);
            INSERT INTO session_v2 VALUES ('ses_test', '/work');
            INSERT INTO session_message VALUES ('m', 'ses_test', 'assistant', '{}', 1000, 0);
        """)
        for index, status in enumerate(("completed", "running")):
            data = {
                "name": "question", "time": {"ran": 1001},
                "state": {"status": status, "input": {"questions": [
                    {"question": "May I run `git status --short`?", "options": [{"label": "Yes"}, {"label": "No"}]},
                ]}},
            }
            if status == "completed":
                data["state"]["metadata"] = {"answers": [["No"]]}
            db.execute("INSERT INTO session_part VALUES ('m', 'ses_test', 'tool', ?, 1000, 1005, ?, ?)",
                       (json.dumps(data), f"call_{index}", index))
    events = OpenCodeParser("ses_test", path).parse()
    asks = [e for e in events if e["type"] == "pending_interaction"]
    reply, = [e for e in events if e["type"] == "interaction_resolved"]
    assert [e["callId"] for e in asks] == ["call_0", "call_1"]
    assert asks[0]["command"] == "git status --short"
    assert reply["callId"] == asks[0]["callId"]
    assert reply["questionIndex"] == 0
    assert reply["selectedOption"] == ["No"]
    assert reply["timestamp"] > asks[0]["timestamp"]
    summary = Summarizer().summarize_events(events)
    assert "Permission requests: 2" in summary
    assert "Permissions rejected: 1\n  - May I run" in summary
    assert "Permissions with outcome N/A:\n  - May I run" in summary
    assert summary.count("    Command: git status --short") == 2


def test_successful_file_changes_are_in_session_and_correct_turn(tmp_path):
    path = tmp_path / "opencode.db"
    with sqlite3.connect(path) as db:
        db.executescript("""
            CREATE TABLE session_v2(id, directory);
            CREATE TABLE session_message(id, session_id, type, data, time_created, seq);
            CREATE TABLE session_part(message_id, session_id, type, data, time_created, time_updated, call_id, ordinal);
            INSERT INTO session_v2 VALUES ('ses_test', '/work');
            INSERT INTO session_message VALUES ('u1', 'ses_test', 'user', '{"text":"one"}', 1000, 0);
            INSERT INTO session_message VALUES ('a1', 'ses_test', 'assistant', '{}', 1001, 1);
            INSERT INTO session_message VALUES ('i1', 'ses_test', 'idle', '{"outcome":"succeeded"}', 1020, 2);
            INSERT INTO session_message VALUES ('u2', 'ses_test', 'user', '{"text":"two"}', 1030, 3);
            INSERT INTO session_message VALUES ('a2', 'ses_test', 'assistant', '{}', 1031, 4);
            INSERT INTO session_message VALUES ('i2', 'ses_test', 'idle', '{"outcome":"succeeded"}', 1050, 5);
        """)
        tools = [
            ("a1", 0, "patch", "completed", {"patchText": "ignored"}, {"files": [
                {"file": "one.py"}, {"file": "two.py"}, {"file": "one.py"},
            ]}),
            ("a1", 1, "patch", "error", {}, {"files": [{"file": "failed.py"}]}),
            ("a2", 0, "write", "completed", {"path": "three.py"}, {}),
            ("a2", 1, "edit", "running", {"filePath": "pending.py"}, {}),
        ]
        for message, ordinal, name, status, args, metadata in tools:
            start = 1002 + ordinal if message == "a1" else 1032 + ordinal
            data = {"name": name, "state": {"status": status, "input": args, "metadata": metadata},
                    "time": {"ran": start, "completed": start + 1}}
            db.execute("INSERT INTO session_part VALUES (?, 'ses_test', 'tool', ?, ?, ?, ?, ?)",
                       (message, json.dumps(data), start, start + 1, f"{message}-{ordinal}", ordinal))
    result = Summarizer().json_summary(OpenCodeParser("ses_test", path).parse())
    assert result["summary"]["filesModified"] == ["one.py", "two.py", "three.py"]
    assert result["turns"][0]["filesModified"] == ["one.py", "two.py"]
    assert result["turns"][1]["filesModified"] == ["three.py"]
