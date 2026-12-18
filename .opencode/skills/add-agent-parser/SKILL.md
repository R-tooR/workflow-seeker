---
name: Add Agent Parser
description: Add or extend a session parser for a specific AI agent tool while preserving the shared JSON output.
---

# Add an agent parser

1. Inspect `session_parser/parser.py`, `session_parser/opencode.py`,
   `session_parser/summarizer.py`, and `llm_usg_stats.py` for the current parser,
   event, and CLI contracts. Examine representative source records before
   mapping fields.
2. Implement a parser for the tool and register it in the CLI. Reuse the shared
   parser and summarizer where practical; add session-path resolution if needed.
   Return ordered event markers with the existing field names, including turn
   boundaries, full input prompts when requested, models, cumulative token
   totals, timing, shell commands, recorded file accesses and permission
   requests and decisions where available. Record successful file modifications,
   not failed or merely attempted changes.
3. **Must preserve the existing JSON contract.** The default and
   `--json-briefing` emit only `{"summary": ...}`; `--json-summary` emits
   `{"summary": ..., "turns": [...]}`. Use the existing shared summarizer:
   do not rename, remove, or change the meaning or types of its fields.
   Missing measurements must remain unknown rather than being fabricated; do
   not treat billed credits as tokens or unresolved permissions as decisions.
   Keep full turn `input_prompt` values independent of preview truncation.
4. Add representative, sanitized fixtures and tests for parsing and both CLI
   JSON modes, including missing data and incomplete or failed operations.
   Confirm stdout contains only the JSON document and run the existing tests.
   Document how to select the new tool and any unavailable metrics.
