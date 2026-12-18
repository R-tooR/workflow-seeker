python3 llm_usg_stats.py -t codex-vscode -s 01a222ef-5c83-7420-bb3c-fabb875df561 --per-turn --prune-above 40 | head -n 400

PYTHONPATH=/tmp/eval-llm-pytest.HvWynl python3 -m pytest -q tests/test_commands_extraction.py

## JSON summary

Run `python3 llm_usg_stats.py SESSION_ID --json-summary` (add `-t kiro-cli`,
`-t codex-vscode`, or `-t opencode` as appropriate). This prints only one JSON
document to stdout, even when text-output flags are also present. Errors go to
stderr.

The document contains session-wide `summary` and per-turn `turns` entries.
Use `--json-briefing` instead to output the same document without `turns`.
If both JSON flags are supplied, the briefing form takes precedence.
`contextUsage` is the latest recorded context percentage, and `contextIncrease`
is the difference from the preceding recorded percentage. `usage` and
`usageIncrease` are recorded billed credits, not token counts. A missing numeric
measurement is `null`; durations use recorded turn durations, falling back to
usage-summary durations. Session duration sums the available turn durations.
File lists contain distinct explicitly recorded paths, not files inferred from
shell commands. Permission counts include recorded decisions only; unresolved
requests have a `null` decision in `exactPermissions`, so accepted and rejected
need not add up to requested. The first turn's context increase is `null` if
there is no earlier context snapshot.
