#!/usr/bin/env bash
# shellcheck shell=bash
#
# bin/lib/ci-checks-green.sh — pure jq/bash verdict logic for "is this set of
# GitHub check-runs green?". Sourced by bin/check-master-ci-green,
# bin/check-pr-checks-green, and bin/test-ci-checks-green. Never executed.
#
# Each function takes JSON on stdin (or a CSV/array argument) and prints to
# stdout. No I/O, no `set -e` at file scope. Test seams (GH_API_CMD) belong to
# the callers, never to this lib.
#
# One deliberate delta from the verdict jq this was extracted from: a completed
# run with a null conclusion used to print as "<name> ()" (jq concatenates a
# string with null as the empty string); it is still a failure, and is now
# reported as "<name> (unknown)".
#
# ccg_settle_stuck (2026-11-02) is applied only by bin/check-pr-checks-green;
# bin/check-master-ci-green deliberately keeps the strict ccg_pending reading.

# ccg_dedupe <skip-json-array> — drop exact-name matches in $1, keep the latest
#   run per name (sort_by(.completed_at // .started_at) | last). Input/output:
#   {check_runs:[...]} (total_count recomputed). Byte-identical to the former
#   DEDUPE_JQ in bin/check-master-ci-green.
[ "${BASH_VERSINFO[0]:-0}" -ge 4 ] || { printf '%s: bash 4+ required (this is bash %s). Run: brew install bash\n' "${0##*/}" "${BASH_VERSION:-?}" >&2; exit 2; }
ccg_dedupe() { jq --argjson skip "$1" '
  [ .check_runs[] | select(.name | IN($skip[]) | not) ]
  | group_by(.name) | map(sort_by(.completed_at // .started_at) | last)
  | { total_count: length, check_runs: . }'; }

# ccg_pending — names of runs whose .status != "completed", comma+space joined.
ccg_pending() { jq -r '[.check_runs[] | select(.status != "completed")] | map(.name) | join(", ")'; }

# ccg_failed — "name (conclusion)" for every completed run whose conclusion is
#   NOT in the pass set {success, skipped, neutral}. failure, cancelled,
#   timed_out, action_required, stale, startup_failure and null all land here.
ccg_failed() { jq -r '[.check_runs[] | select(.status == "completed" and ((.conclusion // "unknown") | IN("success","skipped","neutral") | not))] | map(.name + " (" + (.conclusion // "unknown") + ")") | join(", ")'; }

# ccg_skip_json <csv> — CSV of exact names -> JSON array, trimming spaces,
#   dropping empties ("" -> []). Former SKIP_JSON derivation.
ccg_skip_json() { printf '%s\n' "$1" | jq -R 'split(",") | map(sub("^ +";"") | sub(" +$";"")) | map(select(length > 0))'; }

# ccg_drop_pending <ignore-json-array> — drop every run whose name is an EXACT
#   match in $1 AND whose .status != "completed". A completed run of a listed
#   name is kept whatever its conclusion, so a red (or cancelled) deploy still
#   fails the verdict. Input/output: {check_runs:[...]} (total_count
#   recomputed). Callers apply it BEFORE ccg_dedupe: dedupe keeps the newest run
#   per name, and a pending re-run is newer than the completed-red run of the
#   same name it would otherwise replace. Dropping the pending re-run first
#   leaves the older red run in place, which is the fail-closed reading.
#   An empty list is a no-op apart from total_count being recomputed.
ccg_drop_pending() { jq --argjson ignore "$1" '
  [ .check_runs[] | select(((.name | IN($ignore[])) and (.status != "completed")) | not) ]
  | { total_count: length, check_runs: . }'; }

# ccg_drop_failed <ignore-json-array> — drop every run whose name is an EXACT
#   match in $1, whose .status == "completed", AND whose conclusion is outside
#   the ccg_failed pass set {success, skipped, neutral}. A null conclusion
#   counts as non-passing, as in ccg_failed. A pending or passing run of a
#   listed name is kept, so a still-running helper still reports as running.
#   Callers apply it AFTER ccg_dedupe so only the newest run per name is
#   judged: a newer pending re-run hides an older red run, which is today's
#   behavior. Input/output: {check_runs:[...]} (total_count recomputed). An
#   empty list is a no-op apart from total_count being recomputed.
ccg_drop_failed() { jq --argjson ignore "$1" '
  [ .check_runs[] | select(((.name | IN($ignore[])) and (.status == "completed")
      and ((.conclusion // "unknown") | IN("success","skipped","neutral") | not)) | not) ]
  | { total_count: length, check_runs: . }'; }

# ccg_ghost_reason <now-epoch> <grace-seconds> — decides whether a workflow run that
#   the runs API still reports as NOT completed is a "ghost": every job of its latest
#   attempt completed inside the pass set, and the run's updated_at has been frozen
#   for longer than the grace window. Input: {run: <workflow_run>, jobs: [<job>...]}
#   (jobs as returned by GET /actions/runs/{id}/jobs, any attempt mix). Output: one
#   line, "settled" or a reason. Every unknown is a reason (fail-closed): a missing
#   id, run_attempt or updated_at, an unparseable date, zero jobs on the latest
#   attempt, a job not completed, a job outside {success, skipped, neutral} (null
#   reads as "unknown"), or an age of grace seconds or less. Only jobs whose
#   run_attempt equals the run's run_attempt count; an older attempt's red job is
#   neither a pass nor a hold here (the check-run verdict V1-V3 still sees it).
#   Age is strictly greater than grace: at exactly grace the run is still "young".
ccg_ghost_reason() { jq -r --argjson now "$1" --argjson grace "$2" '
  .run as $r
  | ($r.updated_at | if type == "string" then (try fromdateiso8601 catch null) else null end) as $upd
  | [ .jobs[] | select(.run_attempt == $r.run_attempt) ] as $jobs
  | if ($r.id | type) != "number" then "no-run-id"
    elif ($r.run_attempt | type) != "number" then "no-run-attempt"
    elif $upd == null then "no-updated-at"
    elif ($jobs | length) == 0 then "zero-jobs"
    elif ([ $jobs[] | select(.status != "completed") ] | length) > 0 then
      "job-pending: " + ([ $jobs[] | select(.status != "completed") | .name ] | join(", "))
    elif ([ $jobs[] | select((.conclusion // "unknown") | IN("success","skipped","neutral") | not) ] | length) > 0 then
      "job-red: " + ([ $jobs[] | select((.conclusion // "unknown") | IN("success","skipped","neutral") | not)
                      | .name + " (" + (.conclusion // "unknown") + ")" ] | join(", "))
    elif ($now - $upd) <= $grace then
      "young: " + (($now - $upd) | tostring) + "s <= " + ($grace | tostring) + "s"
    else "settled" end'; }

# ccg_settle_stuck <now-epoch> <grace-seconds> — normalize a stuck check-run
#   (ADR-0149 addendum 2026-11-02, backlog#1712). GitHub occasionally leaves a
#   check-run at status in_progress with a non-null conclusion and a completed_at
#   that never advances; ccg_pending then holds the verdict forever. A run whose
#   status is not "completed", whose conclusion is a non-empty string, and whose
#   completed_at parses and is strictly older than grace seconds is rewritten to
#   status "completed" and tagged ccg_stuck_from: "<original status>". The
#   conclusion is left untouched so ccg_failed still fails a stuck red run: this
#   filter settles the WAIT, never the verdict. Fail-closed on every unknown: a
#   null, missing, empty or non-string conclusion, a null, missing or unparseable
#   completed_at, or an age of grace seconds or less leaves the run as it was.
#   Input/output: {check_runs:[...]} (total_count recomputed). Callers apply it
#   right after ccg_dedupe, before ccg_failed and any anchor check, so a stuck
#   anchor counts as reported and a stuck red conclusion fails. Only
#   bin/check-pr-checks-green calls it today; bin/check-master-ci-green keeps the
#   strict reading on purpose (master has no sweep to re-settle it).
ccg_settle_stuck() { jq --argjson now "$1" --argjson grace "$2" '
  .check_runs |= map(
    (.completed_at | if type == "string" then (try fromdateiso8601 catch null) else null end) as $done
    | if .status != "completed"
         and (.conclusion | type) == "string" and (.conclusion | length) > 0
         and $done != null
         and ($now - $done) > $grace
      then .ccg_stuck_from = .status | .status = "completed"
      else . end)
  | .total_count = (.check_runs | length)'; }

# ccg_range_verdict <range-json>
# stdin: one workflow's runs, {"workflow_runs":[...]} or a jq -s array of pages.
# <range-json>: JSON array of commit SHAs in production..SHA, newest first.
# Judges the run on the NEWEST range commit that has one (ties: highest run id)
# and never falls back past it. Prints one tab-separated line:
#   none
#   pass <sha> <run_id> <attempt> completed success
#   wait <sha> <run_id> <attempt> <status> <conclusion|null>
#   red  <sha> <run_id> <attempt> completed <conclusion>
# Only completed/success passes; cancelled, timed_out, skipped, neutral and every
# other conclusion is red. The list API returns each run's latest attempt.
ccg_range_verdict() {
    jq -r --argjson range "$1" '
      ($range | to_entries | map({key: .value, value: .key}) | from_entries) as $idx
      | [ (if type == "array" then .[] else . end) | .workflow_runs[]?
          | select($idx[.head_sha] != null)
          | . + {_i: $idx[.head_sha]} ]
      | if length == 0 then "none"
        else (sort_by([._i, -.id]) | .[0]) as $r
          | (if $r.status != "completed" then "wait"
             elif $r.conclusion == "success" then "pass"
             else "red" end) as $v
          | [$v, $r.head_sha, ($r.id | tostring), (($r.run_attempt // 1)|tostring),
             $r.status, ($r.conclusion // "null")] | join("\t")
        end'
}
