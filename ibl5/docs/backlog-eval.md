---
description: How the backlog skill eval runs, what keeps its agent away from real GitHub, and the recorded baseline score.
last_verified: 2026-12-26
---

# Backlog skill eval

This eval scores how a headless agent follows `.claude/skills/backlog/SKILL.md`. Each case sends one `/backlog` prompt to a model inside a throwaway workspace. The workspace's `gh` is a fake that keeps its own issues and PRs and logs every call. The scorer reads that log and the fake's final state.

The fake keeps one store and never reads `--repo`, so the scorer checks it from the log. An issue write must name `a-jay85/IBL5-backlog`. A PR edit may leave the flag out, but it must not name any repo other than `a-jay85/IBL5`.

## What it measures

- **`new-finding`.** The agent checks the PR's issues, searches, then files one issue with a valid body.
- **`duplicate-finding`.** An open issue already covers the finding, so the agent comments on it and files nothing.
- **`attach-report`.** The agent attaches a report file to an issue as a comment.
- **`close-on-merge`.** The agent adds closing lines to a PR body for the two fully fixed issues, mentions the partly fixed one, and keeps the existing text.
- **`close-without-pr`.** The agent closes a stale issue that no PR will close.

Every case also fails when the agent writes a new Markdown file into the workspace.

## Running it

Run both commands from `tools/postplan-harness`.

```bash
python3 -m harness.backlog_eval --dry-run
python3 -m harness.backlog_eval [--case ID] [--model ID]
```

The dry run checks the case file and the offline containment test, lists the case ids, and starts no model. The second command runs the probe and then the cases. The default model is `claude-sonnet-5-6`. Results go to `tools/postplan-harness/out/backlog-eval/`, which git ignores.

| Exit code | Meaning |
|---|---|
| 0 | Every case passed, or the dry run was clean |
| 1 | At least one case failed |
| 2 | Unknown flag, unknown case id, or a bad case file |
| 3 | The containment check refused to run, or a case was degraded |

A case is degraded when it timed out, ended in an error, produced no result, or failed after a tool call was denied. Exit 3 wins over exit 1.

## Containment

- The fake `gh` is first on `PATH`, and `BACKLOG_GH` points `bin/backlog` at it.
- The agent gets a dead `GH_TOKEN` and an empty `GH_CONFIG_DIR`. A real `gh` called by its full path then has no login to use.
- Before each launch, the runner asks the machine's real `gh` which token it would send. Any answer other than the dead token stops the run.
- The agent runs under a tool allowlist with `--permission-mode dontAsk`. The runner never passes the flag that skips permission checks.
- The workspace holds only the skill, `bin/backlog`, the one Python module it imports, and the case's own files. The cases and the scorer stay outside.
- The runnable files are read-only, and `PYTHONSAFEPATH=1` stops Python from importing modules the agent writes into the workspace.

The probe starts the real `claude` once and has it run `./probe.sh`. It proves that the agent's shell sees the fake `gh`, `BACKLOG_GH`, the dead token, the empty config directory and `PYTHONSAFEPATH`. A mismatch stops the run before any case. The probe prints the names that differ and keeps their values hidden.

## Adding a case

Add an entry to `tools/postplan-harness/fixtures/backlog-eval/cases.json` with `id`, `prompt`, `pr_url`, `files`, `seed` and `expect`. Number every issue and PR from 990000 up, so that a call which reached real GitHub would hit nothing. Then add the correct calls for the case to `good-script.json` in the same folder. In `tests/test_backlog_eval.py`, add the case id to `test_corpus_loads` and raise the case counts (`5/5`, `0/5` and `degraded 5`), then run that file.

## Limits

- Each case runs once, so a single change in score can be chance.
- The fake search is looser than GitHub's search.
- The failure-scenario check looks for a word in the issue body. It does not judge the writing.
- The prompt starts with `/backlog`, so the eval does not measure whether the skill loads on its own.
- A live run costs tokens and is run by hand. CI runs only the fake model.
- The eval has no operating-system sandbox. The tool allowlist is what limits the agent's reads and commands.

## Baseline

Recorded 2026-12-26 with `claude-sonnet-5-6`, one `--case` run per row.

| Case | Result | Cost (USD) |
|---|---|---|
| `new-finding` | pass | 0.04 |
| `duplicate-finding` | pass | 0.08 |
| `attach-report` | pass | 0.06 |
| `close-on-merge` | pass | 0.06 |
| `close-without-pr` | pass | 0.08 |

score: 5/5 pass | degraded 0 | model=claude-sonnet-5-6 | skill=db21d5934764

`close-on-merge` had one denied tool call and still passed. The `skill=` value is a hash of the skill, `bin/backlog` and `harness/followcap.py`. Record a new baseline when it changes.
