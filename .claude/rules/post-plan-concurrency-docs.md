---
description: When a change adds or alters concurrency in the post-plan harness, the PR body names the fail-fast change and the tests cover every enabled agent path in submission order.
last_verified: 2026-12-06
paths: "tools/postplan-harness/**"
---

# Post-Plan Harness Concurrency Changes

This rule applies when a change adds or alters concurrency in `tools/postplan-harness/harness/`. That covers a `ThreadPoolExecutor`, a worker pool, or any edit that changes when a failure surfaces. The incident behind it is [backlog#710](https://github.com/a-jay85/IBL5-backlog/issues/710).

## Disclose the fail-fast change in the PR body

The Behavior section of the PR body names the change in failure timing. The diff alone does not show it.

The old Phase 4 review fan-out showed the mechanism before ADR-0328 deleted it. Every agent task is submitted to the executor before any result is read. When one agent raises a terminal `HarnessError`, `f.result()` re-raises it. The exception leaves the `with ThreadPoolExecutor` block only after the executor joins every other worker. So one terminal failure no longer stops the remaining agents. They run to completion and are billed. The old sequential loop stopped at the first terminal error.

Write that consequence in plain words. For example: "A terminal error in one review agent no longer stops the others. All enabled agents run before the error surfaces."

## Cover every enabled agent path in tests

Tests for a concurrent block exercise every enabled agent path. That includes every gated agent. Assert that the aggregate order equals the submission order.

Write one test that enables every agent and checks their order, and one that proves the agents overlap in time. The deleted `test_review_parallel.py` held both shapes, and `git log` still shows it.

Delete a test class scaffolded for an approach you abandoned. A leftover class tests code that no longer ships.

This is a standalone lazy rule. No other rule or doc governs it, and it attaches only when a file under `tools/postplan-harness/` is touched.
