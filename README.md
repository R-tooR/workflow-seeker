python3 llm_usg_stats.py -t codex-vscode -s 01a222ef-5c83-7420-bb3c-fabb875df561 --per-turn --prune-above 40 | head -n 400

PYTHONPATH=/tmp/eval-llm-pytest.HvWynl python3 -m pytest -q tests/test_commands_extraction.py

## JSON summary

Run `python3 llm_usg_stats.py SESSION_ID` for a JSON briefing (add `-t kiro-cli`,
`-t codex-vscode`, or `-t opencode` as appropriate). This prints only one JSON
document to stdout. Errors go to stderr. Use `--json-summary` to include per-turn details, or `--json-briefing`
to explicitly select the default format.

The full summary contains session-wide `summary` and per-turn `turns` entries.
Each turn's `input_prompt` contains the full recorded prompt, or `null` if absent;
`--prune-above` does not truncate it.
If both JSON flags are supplied, the briefing form takes precedence.
The text output selected by `--show-summary`, `--verbose`, or `--per-turn` is
deprecated and emits a warning on stderr. Explicit JSON flags take precedence
over text flags.
`contextUsage` is the latest recorded context percentage, and `contextIncrease`
is the difference from the preceding recorded percentage. `usageTokens` is the
latest recorded cumulative total token count; per-turn `tokenUsageIncrease` is the
change in that total during the turn. Billed credits are not included. A missing numeric
measurement is `null`; durations use recorded turn durations, falling back to
usage-summary durations. Session duration sums the available turn durations.
File lists contain distinct explicitly recorded paths, not files inferred from
shell commands. Permission counts include recorded decisions only; unresolved
requests have a `null` decision in `exactPermissions`, so accepted and rejected
need not add up to requested. The first turn's context increase is `null` if
there is no earlier context snapshot.
