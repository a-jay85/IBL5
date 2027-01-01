# shellcheck shell=bash
# bin/lib/master-red-recheck.sh: the one rule for when an E2E Tests red on master is stale.
#
# A push run that failed twice stays the newest push run when the fix touches only files
# outside the workflow's push paths. A rerun re-tests the old commit, so
# bin/master-red-watch --sweep starts a workflow_dispatch run on the new head instead.
# Only a finished, successful run on a later commit clears the red. A running, cancelled or
# failed one leaves it red. Readers: bin/master-red-watch, bin/settle-pr-status.
MRR_WORKFLOW=e2e-tests.yml
MRR_MAX_PER_HEAD=2
# GitHub can leave a dead run unfinished for good (ADR-0149, ghost workflow runs). After this
# many seconds an unfinished run counts as cancelled: it stops blocking the next start and
# still counts toward MRR_MAX_PER_HEAD.
MRR_STUCK_AFTER=10800

# mrr_runs_path <owner/name>: API path of the newest recheck runs.
mrr_runs_path() {
  printf 'repos/%s/actions/workflows/%s/runs?branch=master&event=workflow_dispatch&per_page=30' "$1" "$MRR_WORKFLOW"
}

# mrr_state <red-created-at> <red-sha> [<master-head-sha> [<now-epoch>]]   (run list JSON on stdin)
# Prints cleared, or red when no head is given, or one of same-head|active|spent|start.
# Exits non-zero on an unreadable list or a missing red timestamp; callers keep the red.
mrr_state() {
  jq -er --arg created "$1" --arg red "$2" --arg head "${3:-}" --argjson max "$MRR_MAX_PER_HEAD" \
    --argjson now "${4:-$(date +%s)}" --argjson stuck "$MRR_STUCK_AFTER" '
    if (.workflow_runs | type) != "array" then error("no run list") else . end
    | if $created == "" or $red == "" then error("no red run to compare") else . end
    | [ .workflow_runs[]
        | select(.event == "workflow_dispatch" and .head_branch == "master")
        | select(.head_sha != $red)
        | select((.created_at // "") > $created)
        | if .status != "completed" and $now - (.run_started_at // .created_at | fromdateiso8601) > $stuck
          then .status = "completed" | .conclusion = "cancelled" else . end ]
    | sort_by(.created_at) | reverse
    | . as $r
    | ([ $r[] | select(.status == "completed")
         | select(.conclusion != "cancelled" and .conclusion != "skipped") ][0].conclusion) as $last
    | if $last == "success" then "cleared"
      elif $head == "" then "red"
      elif $head == $red then "same-head"
      elif any($r[]; .status != "completed") then "active"
      elif ([ $r[] | select(.head_sha == $head) ] | length) >= $max then "spent"
      else "start" end'
}
