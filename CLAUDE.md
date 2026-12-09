@AGENTS.md

> This file is for Claude Code. OpenCode V2 reads `AGENTS.md` and
> `opencode.json`.

# Claude Code workflow

## Plan first

Always enter Plan Mode before a multi-file refactor, script merge, or
catalogue schema edit.

In Plan Mode, identify the entry points, affected callers, and verification
commands. Check the architecture contract before choosing where new code lives.
Keep the plan scoped to the request and preserve work already in the tree.

For a narrow change, inspect the target and its direct callers first.
Use `rg --files` for discovery and `rg -n` for targeted references.
Read the relevant sections of long files before expanding the search.

## Context budget

Never read `docs/archive/` or `experiments/data/` unless the user explicitly
asks for a historical comparison.

Start with `README.md`, active `docs/*.md` when relevant, and the current
source and tests. Read provider code only when the task crosses the adapter
boundary. Read the catalogue entries for the affected tests or hypotheses
before loading whole YAML or JSON files.

Use focused test runs during iteration. Capture the final test summary
instead of pasting full logs. When a check fails, read the first useful
traceback and follow it to the affected code.

## Catalogue changes

When enriching `knowledge.yaml`, `tests.yaml`, or `probabilities.json`,
always run `python3 scripts/validate_catalogues.py` before finishing.

Check that affected outcome names, likelihood rows, and evidence groups
agree across files. Preserve the distinction between a verified outcome
and a failed or unavailable acquisition.

## Prototype tools & style

- Place modular tool wrappers in `backend/tools/` and LLM orchestration in
  `backend/agent/`. Wrap existing `Core V1` and `lab/` functions rather than
  rewriting `scripts/` or duplicating Bayesian logic.
- Keep responses terse and technical with no preamble before tool calls.

## Handoff

Run the mandatory verification in `AGENTS.md` before reporting completion.
Summarize the change, verification results, and any open checks. Create a
Git commit only when the user explicitly instructs you to commit.
