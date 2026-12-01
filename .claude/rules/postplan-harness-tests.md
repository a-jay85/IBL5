---
description: Run only the post-plan harness test files you changed; CI runs the whole suite on every PR that touches the harness.
last_verified: 2026-11-30
paths:
  - "tools/postplan-harness/**"
  - "bin/post-plan-now"
  - "bin/lib/pr-armable.sh"
  - "bin/lib/post-review-findings.sh"
  - "bin/lib/branch-base.sh"
  - "bin/lib/usage-gate.sh"
  - "bin/lib/pr-sticky.sh"
  - "bin/lib/current-models"
  - "bin/normalize-manual-testing"
  - "bin/check-*"
  - "bin/gate-backtest"
  - ".claude/review-shared/scripts/lostwork.sh"
  - ".github/workflows/python-tests.yml"
---

# Post-Plan Harness Tests: Run Only the Files You Changed

Never run the whole harness suite on the Mac. That means `./run test`, a bare `python3 -m pytest` from `tools/postplan-harness`, or `python3 -m pytest tools/postplan-harness/tests/` from the repo root. A whole-suite run gets 8 xdist workers from `tests/parallel_default.py`, and many tests start real `bin/post-plan-now` scripts. On 2026-11-12 one such run took over 9 minutes while the Mac's load average sat at 96 and free memory fell to about 116 MB.

CI's `Python tests (post-plan harness)` job in `.github/workflows/python-tests.yml` already runs the whole suite. Its trigger filter covers every path in the `paths:` list above and more (all of `bin/`, all of `.claude/`, every workflow, and single files the tests read), so CI also runs the suite on some PRs that never load this rule.

Run only the test files you added or changed, from `tools/postplan-harness`:

```bash
python3 -m pytest -q tests/test_armable.py tests/test_runner_review_depth.py
```

`bin/lib/prefire-verify` runs the same targeted selection at the fire point through its `pytest` stage, so `bin/post-plan-now` exits 9 when a mapped harness test fails. Run the stage by hand with `bin/lib/prefire-verify --stage pytest`. For a changed `bin/` script, the stage also runs each harness test file that names the script's file name. A script whose tests would put the local selection over 25 files defers to CI on its own, and the rest of the selection still runs.

A file or nodeid argument keeps the run serial, so it starts no worker pool. When you change a shell script with no matching test file, find its tests with `grep -l <script-name> tests/*.py` and run those. When a change touches shared code such as `conftest.py` or `harness/state.py`, push and let CI run the whole suite.

A plan's `check:` row follows the same rule. `.claude/skills/plan/_architect-contract-detail.md` § Slow checks says why.

## Replay specs for a new gate

A new `bin/check-*` gate declares its replay spec in a `# gate-backtest-argv:` header in the script. Add a `REPLAY_SPECS` entry to `tools/postplan-harness/harness/gate_backtest.py` only when the spec needs `env`, `stdin`, `timeout`, `ok_exits` or `needs_plan` without a `{plan_file}` argv token, or when the backtest cannot replay the gate. `test_replay_specs_gains_no_header_expressible_key` in `tests/test_gate_backtest.py` fails on any other new `bin/check-*` entry. A new gate under `bin/lib/` still needs its entry, because the backtest finds a lib gate only through `REPLAY_SPECS`.
