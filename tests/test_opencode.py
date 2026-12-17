import json
import sqlite3

from session_parser.opencode import OpenCodeParser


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
                    {"question": "Commit?", "options": [{"label": "Yes"}, {"label": "No"}]},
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
    assert asks[0]["question"] == "Commit?"
    assert reply["callId"] == asks[0]["callId"]
    assert reply["questionIndex"] == 0
    assert reply["selectedOption"] == ["No"]
    assert reply["timestamp"] > asks[0]["timestamp"]
