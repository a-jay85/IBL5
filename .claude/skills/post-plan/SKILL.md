---
description: Retired /post-plan skill (ADR-0284). bin/post-plan-now runs the compiled harness only; this stub keeps path citations resolving.
last_verified: 2026-12-07
---

# /post-plan (retired)

bin/post-plan-now ships every run through the compiled harness in tools/postplan-harness/. A harness crash posts a failure comment on the PR, sends the crash DM and stops. The retired skill never runs `gh pr merge`, and no runner invokes it.

If this skill loads, stop and tell the user to run bin/post-plan-now from the worktree.

Tests and docs still cite the sibling files in this directory, so they stay.

Since ADR-0328 the harness reviews each PR with one read-only seat (`tools/postplan-harness/harness/slim_review.py`). It runs no Phase 4 fan-out, no nit round and no Phase 6.5 fix round. The seat posts its findings in the sticky `<!-- pr-ready-verdict -->` comment and files important findings in one backlog issue. An important finding or a degraded seat leaves the PR unarmed with one DM. There is no plan-fidelity review, no remediation round and no verdict condition. Auto-merge arms when the seat ran on the head and does not hold the PR. The other hold conditions on the sticky are advisory and do not stop the arm.
