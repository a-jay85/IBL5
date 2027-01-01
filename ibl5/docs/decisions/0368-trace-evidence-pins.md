---
description: CI checks each engine/trace-evidence entry a PR adds or edits against its test and capture, and fails a PR that replaces a pinned capture without keeping the old bytes under a hex-named copy.
last_verified: 2026-12-31
---

# ADR-0368: Trace evidence pins

**Status:** Accepted
**Date:** 2026-12-22
**Deciders:** repo owner

## Context

An `engine/trace-evidence` entry names a test, a test file hash, a capture and a capture hash. Review threads on several port PRs found entries with a stale `test_blob`, a capture name the test never loads, or a capture that a later refresh overwrote. No CI job compared an entry with the tree. On 2026-12-22 all 10 entries on master had a stale `test_blob`, and 6 had a stale capture sha.

## Decision

**Snapshot.** An evidence entry is a snapshot of the PR that wrote it. `bin/check-trace-evidence-pins` runs in the `static-guards` job.

**Checks 1 to 3.** They run on entries a PR adds or edits, read at the PR head. Check 1 compares `test_blob` with the test file. Check 2 requires the named test to load the pinned capture name. Check 3 compares `capture_sha256` with the capture.

**Check 4.** It runs when a PR replaces or deletes a capture that an entry pins. The old bytes must stay under a `<stem>-<hex>.jsonl` name. The check looks bytes up by sha, so it also protects that kept copy, which no entry names. A later PR may delete or edit the copy only when the pinned path holds the bytes again, another hex-named copy does, or the PR retires the entry.

**Every run.** A capture pinned under a hex name must exist and match its sha.

**Which commits each run reads.**

| Run | Range |
|---|---|
| Pull request, any base branch | `HEAD^1` of the merge commit to its tree, which is every commit of the PR |
| Push after a squash merge | The old branch head to the new one, which is one commit |
| Push after a rebase merge, or a direct push of several commits | The old branch head to the new one, which is every pushed commit |
| Force push | The old branch head to the new one, so bytes that only a dropped commit held count as lost |
| Push that creates a branch, or whose old head GitHub no longer has | No range exists, so the run fails with exit 2 and says why |
| Run by hand with no `--base` | The last commit and the working tree. The OK line says so |

A push run passes `--base=<old head> --push`. It runs check 4 and skips checks 1 to 3 on entries, because master may have moved the test file after the PR passed and the author cannot fix that. It compares the old head and each pushed commit with the new tree. That also catches a pin that one pushed commit adds and a later one overwrites.

## Alternatives Considered

- A hex suffix on every pinned name when the entry is written. Rejected because a port PR may not add a capture, and the newest entries pin plain names, so that rule would stop every port of a plain-named capture.
- Check every entry in the tree. Rejected because all 10 entries fail that today.
- Extend `trace_pinned.py`. Rejected because that module judges one branch at arm time and the CI job has only the standard library.

## Consequences

- Positive: a wrong pin fails in CI, before review.
- Negative: a PR that refreshes a pinned capture must also add the hex-named copy. The failure message prints the command.
- Negative: if a capture refresh lands while a port PR that pins the old bytes is open, neither PR fails.

## References

- `bin/check-trace-evidence-pins`
- `bin/test-check-trace-evidence-pins`
- `.github/workflows/tests.yml`
- `ibl5/docs/decisions/0292-jsb-parity-lane.md`
- `engine/internal/jsbtrace/jsbtrace.go`

## Addendum 2026-12-31: the parity loop keeps the copy itself

The parity loop in jsb-native used to overwrite a pinned capture without a copy, so check 4 failed the next pull request that carried the capture. The loop now saves the old bytes as `<row>-<sha7>.jsonl` and commits that file with the new capture. It does this in two places: when it records a row again, and when it restores a row's capture from the last green head.

The loop looks for the old bytes' sha256 in the entries on `jsb-parity-integration` and on `origin/master`. It reads master too because check 4 compares a pull request with master. When it cannot read an entry, it keeps a copy.

A person who replaces a pinned capture by hand still adds the copy. The failure message prints the command.
