---
description: ADR-0315. Merge-danger holds every bin/discord-dm edit on the path alone; the hand-written bash parser in external_scope.py is deleted.
last_verified: 2026-12-02
---

# ADR-0315: Hold every bin/discord-dm edit on the path alone

**Status:** Accepted
**Date:** 2026-12-02

## Context

`external_scope.py` read each `bin/discord-dm` hunk with a hand-written bash parser. The parser decided whether an edit could reach a recipient. Every review round on PR #4351 found a new bypass shape, so nobody could show the parser was complete. The owner closed #4351 on 2026-11-30 and asked for a redesign. The owner said this is a solved problem and the repo should not build its own solution.

## Decision

`bin/discord-dm` leaves `_NARROWED_EXTERNAL_PATHS` in `tools/postplan-harness/harness/merge_danger.py`. It stays in `_EXTERNAL_PATHS`. `_external_path_fires` therefore returns True on any touch. The same rule already holds `.github/workflows/promote-to-production.yml`. The `_dm_*` parser and its tests are deleted from `tools/postplan-harness/harness/external_scope.py`. `bin/db-sync-prod` keeps its hunk check.

## Alternatives Considered

- Harden the bash parser from PR #4351. Rejected because each review round found a new bypass, and the owner asked for no home-built solution.
- List the script in the human-signoff paths of `bin/lib/ui-change-classifier.sh`. Rejected because that list keys UI holds, merge-danger would still judge the file, and the parser would stay alive.
- Leave the parser in place but unused. Rejected because dead code in an arming path still costs every reviewer a read.

## Consequences

- Positive: every `bin/discord-dm` edit waits for the owner, with no parsing to get wrong.
- Positive: about 500 lines of parser and 350 lines of tests leave the harness.
- Negative: comment-only and sent-log edits to `bin/discord-dm` also wait for the owner. Replaying the 9 master commits that touched the file moved one verdict from quiet to held. That commit is `d05ebfe5e9`, PR #4009.

## References

- `tools/postplan-harness/harness/merge_danger.py`: `_EXTERNAL_PATHS`, `_NARROWED_EXTERNAL_PATHS`, `_external_path_fires`.
- `tools/postplan-harness/harness/external_scope.py`: the module that still decides `bin/db-sync-prod`.
- `tools/postplan-harness/tests/test_merge_danger_external_replay.py`: the replay pins for the held `bin/discord-dm` shapes.
- [backlog#2134](https://github.com/a-jay85/IBL5-backlog/issues/2134)
