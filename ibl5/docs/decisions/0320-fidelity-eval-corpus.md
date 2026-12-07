---
description: A mined corpus of paired clean and one-file-omitted cases scores the plan-fidelity reviewer seat offline, in a truncated clone under a non-numeric verdict key, with two rates that gate nothing.
last_verified: 2026-12-03
---

# ADR-0320: Plan-fidelity eval corpus

**Status:** Accepted
**Date:** 2026-12-03
**Deciders:** a-jay85

## Context

The post-plan harness spawns one Opus reviewer, `pr-ready-phase6`, to judge whether a diff delivers its plan. Its verdict word feeds arming. Nothing measured how often that seat passed a diff with a planned file missing, or blocked a diff that had landed clean. The reviewer eval in ADR-0201 scores bug recall for the code reviewer, and the second-reviewer eval in ADR-0247 scores a different seat.

## Decision

`tools/postplan-harness/harness/fidelity_eval.py` scores the seat on `tools/postplan-harness/fixtures/fidelity-eval/corpus.json`.

- **Paired cases.** Each mined PR gives a clean case, which replays the merged diff and expects READY or READY WITH NOTES, and an omit case, which leaves one planned file out of the diff and out of the clone and expects NOT READY. The omit label is certain by construction, because the plan names the file and the replayed tree does not deliver it.
- **Mined cases.** `mine` keeps up to 6 recent PRs from saved review packets. The saved review passed, the PR merged at least 7 days ago without `needs-a-human`, the saved diff has the same patch id as the merged diff, the plan and body pass a token and email screen and hold no decompile token, at least two planned files are in the diff, and no follow-up fix touched them within 14 days. The omitted file is never a test path or a reviewer surface file.
- **Unchanged seat.** The eval calls `fidelity.build_packet` and `fidelity.review`, and reads results only through `fidelity.parse_verdict` and `fidelity.blocking_finding_texts`.
- **Isolation.** Each case runs in a history-truncated clone with no remote and no commit past the case head. The verdict key `fidelity-eval-<hash>-r<token>` is never numeric, so a run cannot overwrite the verdict file of a real PR. The case id is hashed because the key appears in the reviewer prompt. The reviewer gets read-only tools. The replay calls no `gh` and posts nothing. Only `mine` reads GitHub, through a client that refuses writes.
- **Two rates.** A run prints `caught=a/b` over omit cases and `passed=c/d` over clean cases, plus a degraded count. A degraded run enters neither denominator and is never cached. `compare` exits 1 when either rate drops, and exits 2 when the two lines cover different case sets.
- **Manual live runs.** Each uncached case costs one Opus review. CI runs only the unit tests, which use a fake model. Nothing gates on the score.

## Alternatives Considered

- **Owner-outcome labels, as in ADR-0247.** Rejected because few past runs record a wrong fidelity verdict that a person has confirmed.
- **Injected wrong behaviour.** Rejected because the label would rest on a judgment about whether the change breaks the plan. This corpus scores only missing deliverables.
- **Live worktree review.** Rejected because the reviewer could read the later history that contains the answer.
- **The code-reviewer corpus.** Adding cases to `reviewer_eval.py` was rejected because its cases carry line ranges and a recall score, and this seat returns one verdict per PR.
- **A new `bin/` wrapper.** Rejected under the extend-before-add bar, because the module has one caller.

## Consequences

- Positive: a change to the seat prompt, the agent definition, or the procedure docs can be scored before and after on the same cases.
- Positive: cached verdicts make a repeat run on an unchanged surface free.
- Negative: the score says nothing about a diff that delivers every file with the wrong behaviour.
- Negative: `run --base` swaps the surface files the reviewer reads. The Python in `fidelity.py` that drives the run stays at the working tree version.
- Negative: temp paths and the replay commit subject let the reviewer tell it is in a replay. They do not say which answer is expected.
- Negative: the sample is small, so one flipped verdict moves a rate a lot.

## References

- `ibl5/docs/decisions/0201-reviewer-eval-corpus.md`
- `ibl5/docs/decisions/0247-second-reviewer-eval-corpus.md`
- `tools/postplan-harness/harness/fidelity_eval.py`
- `tools/postplan-harness/harness/fidelity.py`
- `tools/postplan-harness/fixtures/fidelity-eval/corpus.json`
- `.claude/agents/pr-ready-phase6.md`
- `ibl5/docs/fidelity-eval.md`
