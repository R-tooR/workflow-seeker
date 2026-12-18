import pytest

from session_parser.parser import extract_commands


class TestCommands:
    @pytest.mark.parametrize(
        ("line", "expected"),
        [
            ("git status --short", {"git": 1}),
            ("git status; git diff", {"git": 2}),
            ("git status; ls -la", {"git": 1, "ls": 1}),
            ("echo 'left | right'", {"echo": 1}),
            ('echo "|"', {"echo": 1}),
            ("find /home/artur/.codex/sessions -type f -name '*.jsonl' | head -12", {"find": 1, "head": 1, "pipe": True}),
            ("", {}),
            ("rg -n 'payload\[\"input\"\]|commands|tool code|Recorded shell' session_parser tests; git status --short", {"rg": 1, "git": 1}),
            ("PYTHONPATH=/tmp/eval-llm-pytest.HvWynl python3 -m pytest -q tests/test_commands_extraction.py", {"python3": 1}),
            ('CLASSPATH="/opt/my libs/*:." JAVA_HOME=/opt/jdk java Main', {"java": 1}),
            ("./gradle build", {"./gradle": 1}),
            ("JAVA_HOME=/opt/jdk ./gradle test", {"./gradle": 1}),
            ('./gradlew clean build', {"./gradlew": 1}),
            ('../../dir/gradlew clean build', {"../../dir/gradlew": 1}),
            ('python3 - <<\'PY\'\nimport sqlite3,pathlib,os,json\nc=sqlite3.connect(\'file:\'+str(pathlib.Path.home()/\'.local/share/opencode/opencode.db\')+\'?mode=ro\',uri=True); b=sqlite3.connect(\':memory:\');c.backup(b); sid=os.environ[\'OPENCODE_SESSION_ID\']; rows=b.execute(\'select seq,type,data from event where aggregate_id=? order by seq\',(sid,)).fetchall(); print(len(rows));\nfor n,t,s in rows:\n if (\'Permission demo\' in s or \'Yes, commit\' in s or \'form\' in t or \'permission\' in t) and \'reasoning\' not in t and n<1000: print(n,t,s[:350] if \'tool\' in t and (\'\"question\"\' in s or \'User has answered\' in s) else list(json.loads(s)))\nPY', {"python3": 1})
        ],
    )
    def test_extract_commands(self, line, expected):
        assert extract_commands(line) == expected


@pytest.mark.parametrize(("line", "expected"), [
    ("cat <<EOF\nnot | a; command\nEOF\necho done", {"cat": 1, "echo": 1}),
    ("cat <<'EOF' | wc -l\nignored | body\nEOF\npwd", {"cat": 1, "wc": 1, "pwd": 1, "pipe": True}),
    ("cat <<-EOF\n\tignored\n\tEOF\nls", {"cat": 1, "ls": 1}),
    ("cat <<A <<\"B\"\nfirst\nA\nsecond\nB\npwd", {"cat": 1, "pwd": 1}),
    ("echo '<<EOF'\nls", {"echo": 1, "ls": 1}),
    ("cat <<<word\nls", {"cat": 1, "ls": 1}),
    ("cat <<EOF\nunfinished | content", {"cat": 1}),
])
def test_heredocs(line, expected):
    assert extract_commands(line) == expected

'''
cat /home/artur/.codex/skills/.system/openai-docs/SKILL.md
printf 'CODEX_HOME=%s\n' "${CODEX_HOME:-<unset>}"
ls -ld /home/artur/.codex/sessions /home/artur/.codex/archived_sessions
find /home/artur/.codex/sessions -type f -name '*.jsonl' -printf '%T@ %p\n' | sort -nr | head -5
rg --files --hidden /home/artur/.vscode/extensions -g 'package.json' -g '*codex*' | rg 'openai' | head -15
jq -c 'select(.type=="session_meta") | .payload | {cwd,originator,source}' /home/artur/.codex/sessions/2026/11/28/rollout-2026-11-28T17-14-01-01a222ef-5c83-7420-bb3c-fabb875df561.jsonl | head -1
rg -l -F 'where r u writing session files' /home/artur/.codex/sessions/2026/11/28
git status --short --untracked-files=all
 git ls-files
ls -la
rg --files --hidden -g AGENTS.md -g .gitignore -g '!.git'
ls -la .agents .aws .codex
rg -n 'Path\(|open\(|\.jsonl|\.csv|environ|tmp_path' llm_usg_stats.py session_parser tests
unzip -Z1 'narzedzie do ewaluacji ai .zip' | head -25
git status --short --ignored --untracked-files=all
git check-ignore -v -- .venv/pyvenv.cfg .env .codex/sessions/sample.jsonl .aws/credentials 'narzedzie do ewaluacji ai .zip'
git check-ignore -n -v -- .env.example tests/fixtures/sample.jsonl pytest.ini llm_usg_stats.py
rg --files --hidden -g '!.git' -g '!*.zip'; git status --short; rg -n '^' llm_usg_stats.py session_parser/*.py tests/*.py pytest.ini
python -m pytest -q; git status --short --branch; ls -la ../AGENTS.md /home/artur/AGENTS.md 2>/dev/null
python3 -m pytest -q; python3 --version; command -v uv
find /home/artur/.codex/sessions -type f -name '*.jsonl' | head -12
command -v pytest pip pip3 python3.14
ls /usr/bin/python* /usr/local/bin/python*
git log -3 --oneline
find /home/artur/.codex/sessions/2026/08 -type f -name '*.jsonl' -exec jq -r '[.type, .payload.type, (.payload.name // ""), (.payload | keys | join(","))] | @tsv' {} + | sort | uniq -c
find /home/artur/.codex/sessions/2026/08 -type f -name '*.jsonl' -exec jq -r 'select(.payload.type=="item_completed") | [.payload.item.type, (.payload.item | keys | join(","))] | @tsv' {} + | sort | uniq -c
find /home/artur/.codex/sessions/2026/07 -type f -name '*.jsonl' -exec jq -r '[.type,.payload.type] | @tsv' {} + | sort | uniq -c
pip cache list | head
find /home/artur/.codex/sessions/2026/08 -type f -name '*.jsonl' -exec jq -c 'select(.payload.item.type=="FileChange") | .payload.item | {status,changes:(.changes | map(keys))}' {} +
jq -r 'select(.type=="token_usage_record" or .payload.type=="token_count") | [.type, (.payload.thread_token_usage.total_tokens // .payload.info.total_token_usage.total_tokens)] | @tsv' /home/artur/.codex/sessions/2026/11/28/*.jsonl | sed -n '1,22p'
pip list --format=freeze
python3 llm_usg_stats.py -t codex-vscode -s 01a222ef-5c83-7420-bb3c-fabb875df561
git diff --check
mktemp -d /tmp/eval-llm-pytest.XXXXXX
python3 -m pip install --no-cache-dir --target /tmp/eval-llm-pytest.HvWynl pytest
python3 -m pip install --no-cache-dir --target /tmp/eval-llm-pytest.HvWynl pytest
PYTHONPATH=/tmp/eval-llm-pytest.HvWynl python3 -m pytest -q; git diff --check
python3 llm_usg_stats.py -t codex-vscode -s /home/artur/.codex/sessions/2026/08/27/rollout-2026-08-27T08-14-52-01a041db-65a5-7632-a2ce-f07972976f35.jsonl
git status --short
mktemp -d /tmp/eval-llm-baseline.XXXXXX
git archive HEAD | tar -x -C /tmp/eval-llm-baseline.V5759Y
cd /tmp/eval-llm-baseline.V5759Y && PYTHONPATH=/tmp/eval-llm-pytest.HvWynl python3 -m pytest -q
rg -n 'payload\["input"\]|commands|tool code|Recorded shell' session_parser tests; git status --short
git diff -- session_parser/summarizer.py; sed -n '98,145p' session_parser/summarizer.py; ls -d /tmp/eval-llm-pytest.*
PYTHONPATH=/tmp/eval-llm-pytest.HvWynl python3 -m pytest -q tests/test_codex_vscode.py && git diff --check
git status --short
sed -n '162,290p' session_parser/parser.py
sed -n '65,170p' session_parser/summarizer.py
sed -n '1,125p' tests/test_codex_vscode.py
sed -n '1,100p' llm_usg_stats.py
command -v node
ls -d /tmp/eval-llm-pytest.*
sed -n '1,10p' session_parser/parser.py
jq -r 'select(.payload.type=="custom_tool_call" and .payload.name=="exec") | .payload.input | scan("tools\\.(exec_command|apply_patch)\\(\\s*(\\{\\s*[a-zA-Z_]+\\s*:)?\\s*([`\\x22\\x27]?)") | @tsv' /home/artur/.codex/sessions/2026/11/28/*.jsonl | sort | uniq -c
PYTHONPATH=/tmp/eval-llm-pytest.HvWynl python3 -m pytest -q tests/test_codex_vscode.py && git diff --check
python3 llm_usg_stats.py -t codex-vscode -s 01a222ef-5c83-7420-bb3c-fabb875df561 | rg '^Recorded shell commands \('
python3 -c 'from collections import Counter; from session_parser.parser import CodexVSCodeParser; print(Counter(call["toolName"] for event in CodexVSCodeParser("01a222ef-5c83-7420-bb3c-fabb875df561").parse() for call in event.get("toolCalls", [])))'
git diff --stat
rg -n 'token_usage|token_count|token_totals|context_window|Tokens:|turn_context' session_parser tests/test_codex_vscode.py
jq -c 'select(.type=="token_usage_record" or (.payload.type=="token_count" and .payload.info != null)) | [.timestamp, .type, (.payload.response_id // null), (.payload.thread_token_usage.total_tokens // .payload.info.total_token_usage.total_tokens)]' /home/artur/.codex/sessions/2026/11/28/*.jsonl | sed -n '1,12p'
sed -n '65,165p' session_parser/summarizer.py; sed -n '211,239p;285,300p' session_parser/parser.py; git status --short; ls -d /tmp/eval-llm-pytest.*
PYTHONPATH=/tmp/eval-llm-pytest.HvWynl python3 -m pytest -q tests/test_codex_vscode.py && git diff --check
python3 -c 'from collections import Counter; from session_parser.parser import CodexVSCodeParser; from session_parser.summarizer import CodexVSCodeSummarizer; events = CodexVSCodeParser("01a222ef-5c83-7420-bb3c-fabb875df561").parse(); history = CodexVSCodeSummarizer().token_usage_history(events); print("Records:", Counter(event["source"] for event in events if event["type"] == "token_usage" and event.get("totals"))); print("Snapshots:", len(history)); print("First and last total_tokens:", history[0]["totals"]["total_tokens"], history[-1]["totals"]["total_tokens"])'
rg -n 'json|token_history|Token usage history|input_tokens' session_parser/summarizer.py tests/test_codex_vscode.py; git status --short
PYTHONPATH=/tmp/eval-llm-pytest.HvWynl python3 -m pytest -q tests/test_codex_vscode.py && git diff --check
rg -n 'for .* in events|timestamp|\.parse\(|token_usage_history' llm_usg_stats.py session_parser tests; git status --short; sed -n '195,225p' session_parser/parser.py
PYTHONPATH=/tmp/eval-llm-pytest.HvWynl python3 -m pytest -q tests/test_codex_vscode.py && git diff --check
'''
