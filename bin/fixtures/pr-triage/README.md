---
description: Real compose_sticky slim review stickies that bin/test-pr-triage reads to test how pr-triage names a slim review hold.
last_verified: 2026-12-07
---

# pr-triage sticky fixtures

`bin/test-pr-triage` reads these stickies to test how `bin/lib/held-prs.sh` names a slim review hold.

Each file is the exact body that `compose_sticky` in `tools/postplan-harness/harness/fidelity.py` writes for a slim review hold. `sticky-slim-important.txt` holds two important findings. `sticky-slim-degraded.txt` holds a review that did not complete.

`tools/postplan-harness/tests/test_pr_triage_sticky_fixtures.py` fails when a file no longer matches what `compose_sticky` writes. After a layout change you meant to make, run that test from `tools/postplan-harness` with `PR_TRIAGE_FIXTURE_WRITE=1` to rewrite the files.
