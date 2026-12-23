#!/usr/bin/env bash
# shellcheck shell=bash
# The live facts that decide whether post-plan may fire on a PR. Sourced by
# bin/pr-refire-after-job (the waiter) and bin/pr-next-step, so both read them one way.
# The caller sources launchd-job.sh before it calls run_live. It sets:
#   N            PR number
#   SLUG         ljob_safe_slug of the PR branch
#   HARNESS_DIR  tools/postplan-harness
# Tests: bin/test-pr-refire-after-job, bin/test-pr-next-step.

run_live_label() { # <launchctl list output>: prints the label of a live post-plan run on SLUG or N, else returns 1
  ljob_postplan_now_live "$SLUG" "$1" \
    || awk -F'\t' -v l="com.ibl5.post-plan-fleet-$N" '$3 == l && !f {print l; f=1} END {exit !f}' <<< "$1"
}
run_live() { # true when a post-plan run on this branch or a fleet run on this PR is live right now
  local snap
  snap=$(ljob_snapshot)
  run_live_label "$snap" >/dev/null
}
MD_PY='import sys
sys.path.insert(0, sys.argv[1])
from harness.merge_danger import classify_body
print(classify_body(sys.stdin.read()))'
owner_call() { # prints why the owner must decide, or nothing when post-plan may fire
  local body v
  # -R is required: under launchd the working directory is not a repo.
  body=$(gh pr view "$N" -R a-jay85/IBL5 --json body --jq .body 2>/dev/null) || { echo "could not read the PR body"; return; }
  v=$(printf '%s\n' "$body" | python3 -I -c "$MD_PY" "$HARNESS_DIR" 2>/dev/null) || v=""
  case "$v" in
    TWO-WAY) ;;
    ONE-WAY) echo "Merge danger says Door: one-way" ;;
    SELF-GOVERNING) echo "Merge danger says Self-governing: yes" ;;
    *) echo "could not read one Merge danger line in the PR body" ;;
  esac
}
signoff_state() { # <sha>: prints human-signoff's newest state on it, "missing", or nothing on a failed read
  local s
  s=$(gh api "repos/a-jay85/IBL5/commits/$1/status?per_page=100" \
    --jq '[.statuses[] | select(.context == "human-signoff") | .state][0] // "missing"' 2>/dev/null) || return 0
  case "$s" in failure|error|pending|success|missing) echo "$s" ;; esac
}
