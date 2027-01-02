# shellcheck shell=bash
#
# bin/lib/human-signoff-classifier.sh — single source of truth for the
# .github/workflows/human-signoff.yml UI-PR sign-off classifier (ADR-0062),
# sourced by BOTH the workflow and the regression harness
# bin/test-human-signoff-classifier so the logic cannot drift.
#
# Usage: source "$(dirname "$0")/lib/human-signoff-classifier.sh"
# This file is SOURCED, not executed: no `set -euo pipefail` at file scope.
# It IS, however, sourced INTO a `set -euo pipefail` workflow step, so every
# function must be strict-mode safe.
# The hs_*fingerprint* functions pin human-approved to the PR diff (ADR-0062 Update).

# hs_pr_cleared <ui_verdict> <labels_csv> — 0 if the PR may merge (the UI
# verdict from bin/lib/ui-change-classifier.sh is not-ui, OR the PR carries the
# human-approved label), 1 if it is a UI PR still awaiting sign-off. Arming
# condition (8) and pr-armable.sh pr_ui_hold read the same classifier.
# Comma-wrap both sides so the label match is whole-name, never a substring.
hs_pr_cleared() {
    [ "$1" = not-ui ] && return 0
    case ",$2," in *,human-approved,*) return 0 ;; esac
    return 1
}

# hs_parity_loop_pr <head_ref> <head_repo> <base_repo> — 0 iff the PR is the
# JSB parity loop's day PR: the exact branch jsb-parity-integration, pushed to
# this repository. The owner wants no sign-off on those (ADR-0062 Update,
# backlog#2579). The loop opens no other branch (ADR-0300). A fork may pick any
# branch name, so a different head repo never counts. An empty or missing
# argument returns 1, and the PR is judged like any other.
HS_PARITY_HEAD_REF="jsb-parity-integration"
hs_parity_loop_pr() {
    local head_ref="${1:-}" head_repo="${2:-}" base_repo="${3:-}"
    [ -n "$head_repo" ] && [ -n "$base_repo" ] || return 1
    [ "$head_ref" = "$HS_PARITY_HEAD_REF" ] && [ "$head_repo" = "$base_repo" ]
}

# hs_eval_pull_request <ui_verdict> <labels_csv> — the entry gate. 0 = cleared,
# 1 = needs sign-off (emits the GitHub ::error:: that reds the required check).
hs_eval_pull_request() {
    if hs_pr_cleared "$1" "$2"; then
        echo "Entry gate: PR cleared (UI verdict: $1)"
        return 0
    fi
    echo "::error title=Human sign-off required::This PR changes the UI ($1) and must be manually inspected by a maintainer, who then applies the 'human-approved' label. Auto-merge cannot satisfy this gate."
    return 1
}

# ---- Diff-pinned approval (ADR-0062 Update) ----
# The human-approved label covers one PR diff. The approving `labeled` run
# records the diff's patch-id in a github-actions[bot] comment carrying the
# marker below. Every later run on a UI PR holding the label recomputes the
# id and compares. The id covers changed lines only (no context lines), so a
# clean rebase keeps the id, even when master edits lines next to a hunk. A
# real diff change, a missing record, or any read/compute error drops the
# approval (fail closed).
# Marker value: 40 lowercase hex, or `revoked` (written when an approval drops).
HS_FP_MARKER_RE='\A<!-- hs-approved-diff: (?<v>[0-9a-f]{40}|revoked) -->'

# hs_is_fingerprint <s> — 0 iff <s> is exactly 40 lowercase hex chars.
hs_is_fingerprint() {
    [[ "${1:-}" =~ ^[0-9a-f]{40}$ ]]
}

# hs_diff_fingerprint <base_ref> <head_ref> — print the patch-id of the
# three-dot (merge-base) diff base...head, taken with -U0 so the id covers
# changed lines only. Master edits next to a hunk leave it unchanged, and
# patch-id ignores hunk line numbers, so a shifted hunk keeps its id too.
# --verbatim keeps whitespace in the id. rc 1 on a git error, an EMPTY diff
# (git patch-id prints nothing and exits 0 on empty input), or a malformed id.
hs_diff_fingerprint() {
    local diff id
    if ! diff=$(git diff --no-color --no-ext-diff --no-textconv --binary \
            --no-renames --diff-algorithm=myers -U0 "$1...$2" --); then
        return 1
    fi
    [ -n "$diff" ] || return 1
    if ! id=$(git patch-id --verbatim <<< "$diff"); then
        return 1
    fi
    id="${id%% *}"
    hs_is_fingerprint "$id" || return 1
    printf '%s\n' "$id"
}

# hs_recorded_fingerprint <comments_json_file> — read a flat JSON array of
# issue comments (GitHub REST shape) and print the newest marker value written
# by github-actions[bot]. Comments from any other author are ignored, because
# anyone can comment on a public PR.
#   rc 0: newest marker is a fingerprint (printed)
#   rc 1: no bot marker, or the newest bot marker is `revoked`
#   rc 2: unreadable file, invalid JSON, or not an array
hs_recorded_fingerprint() {
    local val
    if ! val=$(jq -r --arg re "$HS_FP_MARKER_RE" '
            if type != "array" then error("comments payload is not an array") else . end
            | [ sort_by(.created_at // "")[]
                | select(.user.login == "github-actions[bot]" and .user.type == "Bot")
                | (.body // "") | capture($re) | .v ]
            | last // ""' "$1" 2>&1); then
        echo "hs_recorded_fingerprint: cannot read $1: $val" >&2
        return 2
    fi
    if [ -z "$val" ] || [ "$val" = "revoked" ]; then
        return 1
    fi
    hs_is_fingerprint "$val" || return 2
    printf '%s\n' "$val"
}

# hs_fingerprint_matches <current> <recorded> — 0 iff both are well-formed and
# equal. A malformed or empty side never matches.
hs_fingerprint_matches() {
    hs_is_fingerprint "${1:-}" && hs_is_fingerprint "${2:-}" && [ "$1" = "$2" ]
}

# hs_record_comment_body <fingerprint> <head_sha> — the bot comment the
# approving run posts. Its first line is the marker hs_recorded_fingerprint reads.
hs_record_comment_body() {
    hs_is_fingerprint "${1:-}" || return 1
    printf '<!-- hs-approved-diff: %s -->\n' "$1"
    # shellcheck disable=SC2016  # the backticks are literal Markdown, not expansions
    printf 'Recorded the approved diff for `human-approved` at head `%s` (fingerprint `%s`). A push that keeps this diff, such as a clean rebase, keeps the label. A push that changes the diff removes it.\n' "$2" "$1"
}

# hs_drop_comment_body <reason> <head_sha> — the bot comment posted when an
# approval drops. The `revoked` marker makes the drop the newest record, so an
# older fingerprint can never re-validate the label.
hs_drop_comment_body() {
    local why
    case "${1:-}" in
        mismatch) why="the PR diff changed after the label was applied" ;;
        missing) why="no recorded approval fingerprint exists for this label (GitHub may never have started the run that records it)" ;;
        error) why="the diff fingerprint could not be computed or read, so the approval cannot be confirmed" ;;
        *) return 1 ;;
    esac
    printf '<!-- hs-approved-diff: revoked -->\n'
    # shellcheck disable=SC2016  # the backticks are literal Markdown, not expansions
    printf 'Removed `human-approved` at head `%s`: %s. Review the current diff, then re-apply the label to approve it.\n' "$2" "$why"
}

# hs_has_approval_label <labels_csv> — 0 iff the comma list holds the exact
# label human-approved. A near-miss such as human-approved-old never counts.
hs_has_approval_label() {
    [[ ",${1:-}," == *",human-approved,"* ]]
}

# _hs_drop_rc <ui_verdict> — the gate colour of a drop. A UI PR stays red
# (rc 1). A non-UI PR stays green (rc 0): the label and record are gone, and
# the diff never needed sign-off.
_hs_drop_rc() {
    if [ "${1:-}" = not-ui ]; then  # non-UI drop: gate stays green
        HS_GATE_RED=0
        return 0
    fi
    HS_GATE_RED=1
    return 1
}

# hs_eval_approval <action> <event_label> <ui_verdict> <labels_csv> <current_fp> <comments_json_file>
# The workflow's entry gate. Sets HS_VERDICT, HS_DROP_REASON and HS_GATE_RED (globals).
#   pass   (rc 0) non-UI PR without the label; no fingerprint work
#   hold   (rc 1) UI PR without the label; same annotation as today
#   record (rc 0) the event IS the human-approved label being applied (any PR)
#   keep   (rc 0) label held, current fingerprint equals the recorded one (any PR)
#   drop   label held, reason mismatch | missing | error (any PR). A UI drop
#          is rc 1 with HS_GATE_RED=1; a non-UI drop is rc 0 with HS_GATE_RED=0
# Tightening only: every rc-0 path first passes hs_pr_cleared.
hs_eval_approval() {
    local action="$1" event_label="$2" verdict="$3" labels="$4" current="$5" comments="$6"
    local recorded rc=0
    HS_VERDICT=""
    HS_DROP_REASON=""
    HS_GATE_RED=""
    if ! hs_pr_cleared "$verdict" "$labels"; then
        hs_eval_pull_request "$verdict" "$labels" || true
        HS_VERDICT="hold"
        return 1
    fi
    if [ "$verdict" = not-ui ] && ! hs_has_approval_label "$labels"; then
        echo "Entry gate: PR cleared (UI verdict: not-ui)"
        HS_VERDICT="pass"
        return 0
    fi
    if ! hs_is_fingerprint "$current"; then
        _hs_drop error
        _hs_drop_rc "$verdict"
        return
    fi
    if [ "$action" = "labeled" ] && [ "$event_label" = "human-approved" ]; then
        echo "Entry gate: human-approved applied; recording diff fingerprint $current"
        HS_VERDICT="record"
        return 0
    fi
    recorded=$(hs_recorded_fingerprint "$comments") || rc=$?
    case "$rc" in
        0)
            if hs_fingerprint_matches "$current" "$recorded"; then
                echo "Entry gate: diff fingerprint $current matches the approved diff"
                HS_VERDICT="keep"
                return 0
            fi
            _hs_drop mismatch ;;
        1) _hs_drop missing ;;
        *) _hs_drop error ;;
    esac
    _hs_drop_rc "$verdict"
}

# hs_stale_head_verdict <hs_verdict> <fp> — the verdict for a run whose PR
# head moved during the wait. Prints `record` only when the run's own verdict
# is record (the approving label event) and FP is a 40-hex fingerprint of the
# diff at the label-time head. Everything else prints `superseded`: no status,
# no label change, no drop for the old head (ADR-0062 Update 2026-12-11).
hs_stale_head_verdict() {
    if [ "${1:-}" = record ] && hs_is_fingerprint "${2:-}"; then
        echo record
    else
        echo superseded
    fi
}

# ---- Approval-record wait (ADR-0062 Update 2026-11-02) ----
# A push that lands seconds after the label (an update-branch merge) starts a
# run that can read comments before the approving `labeled` run posts its
# record. These two functions let that run wait a bounded time for the record.
# Waiting never keeps the label by itself: only hs_eval_approval's `keep`, a
# current fingerprint equal to a github-actions[bot] record, does.

# hs_label_newer_than_marker <events_json_file> <comments_json_file> — read a
# flat array of issue events and a flat array of issue comments (GitHub REST
# shapes) and decide whether a would-be `missing` or `mismatch` drop should wait.
#   rc 0: a `labeled` event for human-approved exists, and no github-actions[bot]
#         hs marker (record or revoked) is strictly newer than the newest one
#   rc 1: no such labeled event, or a bot marker is strictly newer
#   rc 2: unreadable file, invalid JSON, not an array, or a bad timestamp
# A same-second tie waits; waiting is safe because keep still needs an FP match.
hs_label_newer_than_marker() {
    local val
    if ! val=$(jq -nr --arg re "$HS_FP_MARKER_RE" \
            --slurpfile ev "$1" --slurpfile cm "$2" '
            def arr: if type != "array" then error("payload is not an array") else . end;
            ($ev[0] | arr) as $e | ($cm[0] | arr) as $c
            | ([ $e[] | select(.event == "labeled" and .label.name == "human-approved")
                 | .created_at | fromdateiso8601 ] | max) as $lab
            | ([ $c[] | select(.user.login == "github-actions[bot]" and .user.type == "Bot")
                 | select((.body // "") | test($re))
                 | .created_at | fromdateiso8601 ] | max) as $mark
            | if $lab == null then "nowait"
              elif $mark == null or $lab >= $mark then "wait"
              else "nowait" end' 2>&1); then
        echo "hs_label_newer_than_marker: cannot read $1 or $2: $val" >&2
        return 2
    fi
    case "$val" in
        wait) return 0 ;;
        nowait) return 1 ;;
        *) return 2 ;;
    esac
}

# hs_await_record <attempts> <sleep_s> <refetch_fn> <action> <event_label> <ui_verdict> <labels_csv> <current_fp> <comments_json_file> <events_json_file>
# Call right after hs_eval_approval with the same arguments. Changes nothing
# unless the verdict is `drop missing` or `drop mismatch`. When hs_label_newer_than_marker says
# wait, it re-reads comments up to <attempts> times, <sleep_s> seconds apart,
# by calling "$refetch_fn" <comments_json_file> directly (never in a subshell),
# and re-runs hs_eval_approval after each read.
#   rc 0: verdict became keep (a matching bot record appeared)
#   rc 1: any drop. mismatch if a non-matching record appeared; error on a bad
#         argument, an events/comments read error, or a refetch failure;
#         missing or mismatch (the last re-read's reason) on timeout or when a newer bot marker appears
hs_await_record() {
    local attempts="$1" sleep_s="$2" refetch="$3" action="$4" event_label="$5"
    local verdict="$6" labels="$7" current="$8" comments="$9" events="${10}"
    local hs_await_i=0 nrc=0
    if [ "${HS_VERDICT:-}" != "drop" ] || { [ "${HS_DROP_REASON:-}" != "missing" ] && [ "${HS_DROP_REASON:-}" != "mismatch" ]; }; then
        if [ "${HS_VERDICT:-}" = "drop" ]; then return 1; fi
        return 0
    fi
    if ! [[ "$attempts" =~ ^[0-9]+$ ]] || ! [[ "$sleep_s" =~ ^[0-9]+$ ]]; then
        _hs_drop error
        return 1
    fi
    hs_label_newer_than_marker "$events" "$comments" || nrc=$?
    case "$nrc" in
        0) ;;
        1) echo "Entry gate: a bot marker is newer than the approving label; no wait"
           return 1 ;;
        *) _hs_drop error
           return 1 ;;
    esac
    while [ "$hs_await_i" -lt "$attempts" ]; do
        hs_await_i=$((hs_await_i + 1))
        echo "Entry gate: approving label is newer than every record; re-read $hs_await_i/$attempts in ${sleep_s}s"
        sleep "$sleep_s"
        if ! "$refetch" "$comments"; then
            _hs_drop error
            return 1
        fi
        if hs_eval_approval "$action" "$event_label" "$verdict" "$labels" "$current" "$comments"; then
            if [ "$HS_VERDICT" = "keep" ]; then return 0; fi
            # A non-UI drop is rc 0 (green gate); it falls through as a drop.
            if [ "$HS_VERDICT" != "drop" ]; then
                _hs_drop error
                return 1
            fi
        fi
        if [ "$HS_VERDICT" != "drop" ] || { [ "$HS_DROP_REASON" != "missing" ] && [ "$HS_DROP_REASON" != "mismatch" ]; }; then return 1; fi
        nrc=0
        hs_label_newer_than_marker "$events" "$comments" || nrc=$?
        case "$nrc" in
            0) ;;
            1) echo "Entry gate: a newer bot marker appeared; stop waiting"
               return 1 ;;
            *) _hs_drop error
               return 1 ;;
        esac
    done
    echo "Entry gate: no matching approval record after $attempts re-reads; dropping ($HS_DROP_REASON)"
    return 1
}

# hs_newest_label_at <events_json_file> [max_at] — print created_at of the
# newest `labeled` event for human-approved. With max_at, only events at or
# before max_at count: the approving run passes its stub run's created_at, so
# it gets its own label event and never a later re-add (backlog#2353).
# With one argument the newest event of all wins (hs_drop_hold).
# rc 1: none. rc 2: unreadable, not an array, a bad timestamp, or an empty
# or unparseable max_at.
hs_newest_label_at() {
    local val max_at=""
    if [ "$#" -ge 2 ]; then
        max_at="$2"
        [ -n "$max_at" ] || { echo "hs_newest_label_at: empty bound" >&2; return 2; }
    fi
    if ! val=$(jq -r --arg max "$max_at" '
            if type != "array" then error("events payload is not an array") else . end
            | (if $max == "" then null else ($max | fromdateiso8601) end) as $m
            | [ .[] | select(.event == "labeled" and .label.name == "human-approved")
                    | select($m == null or (.created_at | fromdateiso8601) <= $m) ]
            | sort_by(.created_at | fromdateiso8601) | last | .created_at // ""' "$1" 2>&1); then
        echo "hs_newest_label_at: cannot read $1: $val" >&2
        return 2
    fi
    [ -n "$val" ] || return 1
    printf '%s\n' "$val"
}

# hs_record_write_ok <approved_at> <labels_csv> <events_json_file> <comments_json_file>
# Decide, at write time, whether the approving run may post its record.
#   rc 0: write
#   rc 1: skip. A newer human-approved label event exists (its run owns the
#         record), a github-actions[bot] revoked marker is at or after
#         <approved_at>, or the label is no longer held
#   rc 2: skip on error. Bad <approved_at>, or an unreadable/invalid payload
hs_record_write_ok() {
    local approved_at="$1" labels="$2" val
    if ! val=$(jq -nr --arg at "$approved_at" --arg re "$HS_FP_MARKER_RE" \
            --slurpfile ev "$3" --slurpfile cm "$4" '
            def arr: if type != "array" then error("payload is not an array") else . end;
            ($at | fromdateiso8601) as $t
            | ($ev[0] | arr) as $e | ($cm[0] | arr) as $c
            | ([ $e[] | select(.event == "labeled" and .label.name == "human-approved")
                 | .created_at | fromdateiso8601 | select(. > $t) ] | length) as $newer_labels
            | ([ $c[] | select(.user.login == "github-actions[bot]" and .user.type == "Bot")
                 | (.body // "") as $b | select($b | test($re))
                 | select(($b | capture($re) | .v) == "revoked")
                 | .created_at | fromdateiso8601 | select(. >= $t) ] | length) as $newer_revokes
            | if $newer_labels > 0 then "newer-label"
              elif $newer_revokes > 0 then "revoked"
              else "ok" end' 2>&1); then
        echo "hs_record_write_ok: cannot decide: $val" >&2
        return 2
    fi
    case "$val" in
        ok) ;;
        newer-label|revoked) echo "Record write: skip ($val)"; return 1 ;;
        *) return 2 ;;
    esac
    if ! grep -q ',human-approved,' <<< ",$labels,"; then
        echo "Record write: skip (label no longer held)"
        return 1
    fi
    return 0
}

# hs_drop_hold <reason> <current_fp> <self_run_id> <self_title> <fetch_fn> <work_dir>
# Decide, at write time, whether a drop run must hold its revoke (backlog#2157).
# fetch_fn <kind> <out_file> [since] writes a JSON array for kind labels,
# comments, events, or runs (human-signoff runs created at or after <since>).
# Sets HS_DROP_HOLD to rescued or deferred on rc 0. Sets HS_DROP_NOW to the
# reason the write-time read supports: a "missing" drop that now finds a record
# for another diff reads mismatch, so the revoke comment states the true cause.
#   rc 0: hold. rescued: the label is held and the newest bot record matches
#         <current_fp>. deferred (drop missing only): another unfinished run
#         with this run's title started at or after the newest label event,
#         and no bot marker is newer than that event
#   rc 1: revoke. Any other reason, a label already gone, no match and no
#         run in flight, or an empty <self_title> (a dispatch run never defers)
#   rc 2: error. The caller revokes (fail closed)
hs_drop_hold() {
    local reason="${1:-}" current="${2:-}" self_id="${3:-}" title="${4:-}" fetch="${5:-}" dir="${6:-}"
    local labels recorded since inflight rc=0
    HS_DROP_HOLD=""
    HS_DROP_NOW="$reason"
    case "$reason" in
        missing|mismatch) ;;  # hold-eligible reasons
        *) echo "Drop write: reason '${reason}' never holds"; return 1 ;;
    esac
    if [ -z "$fetch" ] || [ -z "$dir" ] || [ ! -d "$dir" ]; then return 2; fi
    "$fetch" labels "$dir/labels.json" || return 2
    labels=$(jq -r 'if type != "array" then error("labels payload is not an array") else map(.name) | join(",") end' "$dir/labels.json") || return 2
    if ! hs_has_approval_label "$labels"; then
        echo "Drop write: human-approved is already gone; revoke as before"
        return 1
    fi
    "$fetch" comments "$dir/comments.json" || return 2
    recorded=$(hs_recorded_fingerprint "$dir/comments.json") || rc=$?
    case "$rc" in
        0) if hs_fingerprint_matches "$current" "$recorded"; then
               HS_DROP_HOLD=rescued
               echo "Drop write: a matching record now exists; hold (rescued)"
               return 0
           fi
           if [ "$reason" = missing ]; then HS_DROP_NOW=mismatch; fi ;;
        1) ;;
        *) echo "Drop write: comments unreadable"; return 2 ;;
    esac
    if [ "$reason" != missing ]; then
        echo "Drop write: a mismatch never defers"
        return 1
    fi
    if [ -z "$title" ]; then
        echo "Drop write: no run title (dispatch run); never defers"
        return 1
    fi
    case "$self_id" in ''|*[!0-9]*) return 2 ;; esac
    "$fetch" events "$dir/events.json" || return 2
    rc=0
    hs_label_newer_than_marker "$dir/events.json" "$dir/comments.json" || rc=$?
    case "$rc" in
        0) ;;
        1) echo "Drop write: a bot marker is newer than the label; no defer"; return 1 ;;
        *) echo "Drop write: events unreadable"; return 2 ;;
    esac
    since=$(hs_newest_label_at "$dir/events.json") || return 2
    "$fetch" runs "$dir/runs.json" "$since" || return 2
    inflight=$(jq -r --arg since "$since" --arg title "$title" --argjson self "$self_id" '
            if type != "array" then error("runs payload is not an array") else . end
            | ($since | fromdateiso8601) as $t
            | [ .[] | select(.id != $self and .status != "completed"
                             and .display_title == $title
                             and (.created_at | fromdateiso8601) >= $t) ]
            | length' "$dir/runs.json") || return 2
    case "$inflight" in ''|*[!0-9]*) return 2 ;; esac
    if [ "$inflight" -gt 0 ]; then
        HS_DROP_HOLD=deferred
        echo "Drop write: $inflight unfinished run(s) for this PR started after the label; hold (deferred)"
        return 0
    fi
    echo "Drop write: no record and no run in flight; revoke"
    return 1
}

# _hs_drop <reason> — set the drop verdict and emit the annotation that reds
# the required check.
# shellcheck disable=SC2034  # HS_VERDICT and HS_DROP_REASON are read by the sourcing caller
_hs_drop() {
    HS_VERDICT="drop"
    HS_DROP_REASON="$1"
    echo "::error title=Human sign-off required::The 'human-approved' label no longer covers this PR's diff (${1}). The label will be removed; a maintainer must review the current diff and re-apply it."
}

# Trusted-trigger helpers (ADR-0062 Update: the gate runs from workflow_run).
HS_TRIGGER_PATH=".github/workflows/human-signoff-trigger.yml"

# hs_trigger_event <display_title>: prints "<action>\t<label>"; rc 1 on any other shape.
hs_trigger_event() {
  local t="${1:-}" rest action
  case "$t" in
    hs:*:*) ;;
    *) printf 'unknown\t\n'; return 1 ;;
  esac
  rest="${t#hs:}"
  action="${rest%%:*}"
  case "$action" in
    ''|*[!abcdefghijklmnopqrstuvwxyz_]*) printf 'unknown\t\n'; return 1 ;;
  esac
  printf '%s\t%s\n' "$action" "${rest#*:}"
}

# hs_fetch_trigger_event <run_id> <head_sha> <run_fetch_fn> <sleep_fn> <attempts>
# The workflow_run payload carries the PR title as display_title at `requested`
# time, so the stub's run-name is read from the stub run by id (ADR-0062 Update
# for backlog#2028). run_fetch_fn <id> prints GET repos/<repo>/actions/runs/<id>.
# sleep_fn <secs> waits between polls. Only a completed, successful stub run is
# read: an earlier title can still be the PR title, which the PR author picks.
# Prints "<action>\t<label>" rc 0. Prints "unknown\t" rc 1 on bad args, a run from
# another file, event or head, a run that did not succeed, a title of another
# shape, or the poll bound.
hs_fetch_trigger_event() {
  local run_id="${1:-}" sha="${2:-}" fetch_run="${3:-}" nap="${4:-}" tries="${5:-}"
  local json title i
  case "$run_id" in ''|*[!0-9]*) printf 'unknown\t\n'; return 1 ;; esac
  case "$tries" in ''|*[!0-9]*) printf 'unknown\t\n'; return 1 ;; esac
  tries=$((10#$tries))
  for ((i = 1; i <= tries; i++)); do
    if json=$("$fetch_run" "$run_id"); then
      printf '%s' "$json" | jq -e --arg p "$HS_TRIGGER_PATH" --arg s "$sha" '.path == $p and .event == "pull_request" and .head_sha == $s' > /dev/null || { printf 'unknown\t\n'; return 1; }
      if printf '%s' "$json" | jq -e '.status == "completed"' > /dev/null; then
        printf '%s' "$json" | jq -e '.conclusion == "success"' > /dev/null || { printf 'unknown\t\n'; return 1; }
        title=$(printf '%s' "$json" | jq -r '.display_title // ""')
        hs_trigger_event "$title"
        return
      fi
    fi
    if [ "$i" -lt "$tries" ]; then "$nap" 3; fi
  done
  printf 'unknown\t\n'; return 1  # poll bound reached: fail closed
}

# hs_label_event_ignored <action> <label>: rc 0 when the gate ignores this event.
# Only labeled/unlabeled of a named label other than human-approved is ignored.
# An empty label is an unreadable event, so it is never ignored.
hs_label_event_ignored() {
  local action="${1:-}" label="${2:-}"
  case "$action" in labeled|unlabeled) ;; *) return 1 ;; esac
  [ -n "$label" ] || return 1
  [ "${label,,}" != human-approved ]
}

# hs_fetch_ignored_label <run_id> <head_sha> <run_fetch_fn> <sleep_fn> <attempts>
# Runs BEFORE pending is posted. rc 0 and the label name when the stub run is
# completed, was skipped, and its title names an ignored label event. rc 1 for
# everything else, and the caller then runs the full gate. An unfinished run whose
# title already names a real event returns at once, so pending is not delayed.
# That title is untrusted, and trusting it can only cause a full gate run.
hs_fetch_ignored_label() {
  local run_id="${1:-}" sha="${2:-}" fetch_run="${3:-}" nap="${4:-}" tries="${5:-}"
  local json title action label i
  case "$run_id" in ''|*[!0-9]*) return 1 ;; esac
  case "$tries" in ''|*[!0-9]*) return 1 ;; esac
  tries=$((10#$tries))
  for ((i = 1; i <= tries; i++)); do
    if json=$("$fetch_run" "$run_id"); then
      jq -e --arg p "$HS_TRIGGER_PATH" --arg s "$sha" \
        '.path == $p and .event == "pull_request" and .head_sha == $s' <<< "$json" > /dev/null || return 1
      title=$(jq -r '.display_title // ""' <<< "$json") || return 1
      action=""; label=""
      IFS=$'\t' read -r action label < <(hs_trigger_event "$title") || true
      if jq -e '.status == "completed"' <<< "$json" > /dev/null; then
        jq -e '.conclusion == "skipped"' <<< "$json" > /dev/null || return 1
        hs_label_event_ignored "$action" "$label" || return 1
        printf '%s\n' "$label"
        return 0
      fi
      if [ "$action" != unknown ] && ! hs_label_event_ignored "$action" "$label"; then return 1; fi
    fi
    if [ "$i" -lt "$tries" ]; then "$nap" 3; fi
  done
  return 1
}

# hs_ignore_safe <head_sha> <pulls_fetch_fn> <state_fetch_fn>
# rc 0 when ignoring this event cannot strand a held revoke. hs_drop_hold defers
# while another gate run for the PR is unfinished, and an ignored run never judges
# afterwards. A defer needs human-approved on the PR and a pending status, so that
# one combination (or any read failure) returns 1 and the full gate runs.
# pulls_fetch_fn prints GET commits/<sha>/pulls. state_fetch_fn prints the newest
# human-signoff state on the head, or nothing.
hs_ignore_safe() {
  local sha="${1:-}" fetch_pulls="${2:-}" fetch_state="${3:-}" pulls held gate_state
  pulls=$("$fetch_pulls" "$sha") || return 1
  held=$(jq -r '
    if type != "array" then error("pulls payload is not an array") else [.[] | select(.state == "open")] end
    | if length == 0 then error("no open PR on this head") else . end
    | [.[].labels[].name | ascii_downcase]
    | index("human-approved") != null' <<< "$pulls" 2> /dev/null) || return 1
  case "$held" in false) return 0 ;; true) ;; *) return 1 ;; esac
  gate_state=$("$fetch_state" "$sha") || return 1
  case "$gate_state" in success|failure) return 0 ;; esac
  return 1
}

# hs_trigger_trusted <run_path> <base_dir> <head_dir> [run|dispatch] [head_commit]
# head_commit (default HEAD) is read from head_dir's object store, so head_dir may be the
# base checkout once hs_fetch_head put the PR head there.
# rc 0 trusted; rc 1 the run came from another workflow file; rc 2 the head changed the stub,
# or the head commit cannot be read, or (dispatch mode) the head has no stub, so that PR
# holds until it is updated.
hs_trigger_trusted() {
  local run_path="${1:-}" base_dir="$2" head_dir="$3" mode="${4:-run}" base_blob head_blob head_ref="${5:-HEAD}" head_line
  if [ "$mode" = run ] && [ "$run_path" != "$HS_TRIGGER_PATH" ]; then return 1; fi
  base_blob=$(git -C "$base_dir" rev-parse -q --verify "HEAD:$HS_TRIGGER_PATH" 2>/dev/null) || return 2
  head_line=$(git -C "$head_dir" ls-tree --full-tree "$head_ref" -- "$HS_TRIGGER_PATH" 2>/dev/null) || return 2 # unreadable head holds
  if [ -z "$head_line" ]; then
    if [ "$mode" = run ]; then return 0; fi
    return 2
  fi
  read -r _ _ head_blob _ <<< "$head_line"
  [ "$head_blob" = "$base_blob" ] || return 2
}

# hs_fetch_head <repo_dir> <sha> [nap_fn]: puts the PR head commit into the object store
# of repo_dir and leaves its working tree alone. Tries three times, 5 seconds apart.
# rc 1 for anything but a full 40-hex SHA, or when the commit never arrives. nap_fn
# replaces sleep in tests.
hs_fetch_head() {
  local dir="${1:-}" sha="${2:-}" nap="${3:-sleep}" try depth=""
  [[ "$sha" =~ ^[0-9a-f]{40}$ ]] || return 1
  # A depth-1 fetch cuts the history of a full clone, so only a shallow one gets it.
  if [ "$(git -C "$dir" rev-parse --is-shallow-repository 2>/dev/null)" = true ]; then depth=--depth=1; fi # shallow-ok
  for try in 1 2 3; do
    if git -C "$dir" fetch --no-tags --no-recurse-submodules --quiet ${depth:+"$depth"} origin "$sha" \
       && git -C "$dir" cat-file -e "$sha^{commit}"; then return 0; fi
    if [ "$try" -lt 3 ]; then "$nap" 5; fi
  done
  return 1
}

# hs_head_data <repo_dir> <sha> <out_dir>: writes the PR head's four manifest and lock
# files from git objects to out_dir, which must not exist yet. The Dependabot exemptions
# in bin/lib/ui-change-classifier.sh read them there. Only a regular-file blob is
# written. A symlink, a submodule and a path under a symlinked ibl5 are left out, so the
# exemptions see a missing file and hold. rc 1 on a failed git read, and out_dir is gone.
hs_head_data() {
  local dir="${1:-}" sha="${2:-}" out="${3:-}" p line mode type blob
  if [ -z "$out" ] || [ -e "$out" ]; then return 1; fi
  mkdir -p "$out/ibl5" || return 1
  for p in ibl5/package.json ibl5/bun.lock ibl5/composer.json ibl5/composer.lock; do
    line=$(git -C "$dir" ls-tree --full-tree "$sha" -- "$p") || { rm -rf "$out"; return 1; }
    [ -n "$line" ] || continue
    read -r mode type blob _ <<< "$line"
    case "$mode:$type" in 100644:blob|100755:blob) ;; *) continue ;; esac
    git -C "$dir" cat-file blob "$blob" > "$out/$p" || { rm -rf "$out"; return 1; }
  done
}

# hs_status_poster <verdict>: which job posts the human-signoff status (backlog#2990).
# evaluate: the evaluate job posts it. after-write: a record or drop waits for the write
# job, then post-status posts it. none: nobody posts. An empty or unknown verdict is
# evaluate, so a crash still turns the head red.
hs_status_poster() {
  case "${1:-}" in
    record|drop) echo after-write ;;
    superseded|skip-merged) echo none ;;
    *) echo evaluate ;;
  esac
}

# hs_resolve_pr <head_sha> <fetch_fn>: fetch_fn <sha> prints GET repos/<repo>/commits/<sha>/pulls.
hs_resolve_pr() {
  local sha="$1" fetch="$2" json n
  json=$("$fetch" "$sha") || return 1
  n=$(printf '%s' "$json" | jq -r --arg s "$sha" '[.[] | select(.state == "open" and .head.sha == $s and .base.ref == "master") | .number] | if length == 1 then .[0] else empty end') || return 1
  [ -n "$n" ] || return 1
  printf '%s\n' "$n"
}

# hs_resolve_moved_pr <old_head_sha> <fetch_fn>: the PR whose head moved off
# <old_head_sha>, for the approving label run only (ADR-0062 Update 2026-12-11).
# fetch_fn <sha> prints GET repos/<repo>/commits/<sha>/pulls, which lists an open
# PR whose branch still holds the commit. Prints the number only for exactly
# one open master PR whose head is now another SHA; rc 1 otherwise.
hs_resolve_moved_pr() {
  local sha="$1" fetch="$2" json n
  json=$("$fetch" "$sha") || return 1
  n=$(printf '%s' "$json" | jq -r --arg s "$sha" 'if type != "array" then error("not a PR list") else [.[] | select(.state == "open" and .base.ref == "master")] | if length == 1 and .[0].head.sha != $s then .[0].number else empty end end') || return 1
  hs_pr_number_ok "$n" || return 1
  printf '%s\n' "$n"
}

# hs_pr_closed <head_sha> <fetch_fn>: fetch_fn <sha> prints GET repos/<repo>/commits/<sha>/pulls.
# Returns 0 only when the read succeeds, no open master PR has this head, and a closed
# (merged or not) master PR does. A failed fetch or a body that is not a JSON array returns 1.
hs_pr_closed() {
  local sha="$1" fetch="$2" pulls verdict
  pulls=$("$fetch" "$sha") || return 1
  verdict=$(printf '%s' "$pulls" | jq -r --arg s "$sha" 'if type != "array" then error("not a PR list") else [.[] | select(.head.sha == $s and .base.ref == "master")] | if any(.[]; .state == "open") then "open" elif length > 0 then "closed" else "none" end end') || return 1
  [ "$verdict" = closed ]
}

# hs_head_pr_merged <sha> <fetch_fn>: rc 0 when a PR whose head is <sha> merged
# into master (ADR-0062 Update 2026-12-20). rc 1 when no such PR exists, the
# fetch fails, or the body is not a JSON array. Reads only the API, never the
# event payload.
hs_head_pr_merged() {
    local sha="$1" fetch="$2" mbody merged
    mbody=$("$fetch" "$sha") || return 1
    merged=$(jq -r --arg sha "$sha" 'if type != "array" then error("merged-lookup body is not an array") else [.[] | select((.merged_at // "") != "" and .base.ref == "master" and .head.sha == $sha)] | length end' <<< "$mbody") || return 1
    [ "${merged:-0}" -ge 1 ]
}

# hs_status_state <verdict> <gate_red>: the commit-status state for a gate verdict.
hs_status_state() {
  case "${1:-}" in
    pass|keep|record) echo success ;;
    drop) if [ "${2:-}" = 0 ]; then echo success; else echo failure; fi ;;
    *) echo failure ;;
  esac
}

hs_pr_number_ok() { case "${1:-}" in ''|*[!0-9]*) return 1 ;; esac; }

# hs_moved_head <recorded_head> <live_head> — rc 0 and prints <live_head> when
# both are 40-char lowercase hex and differ: the PR head moved after this run
# recorded its approval. rc 1 otherwise, so a failed or odd read never
# dispatches (backlog#2250).
hs_moved_head() {
    local rec="${1:-}" live="${2:-}"
    [ "${#rec}" -eq 40 ] && [ "${#live}" -eq 40 ] || return 1
    case "$rec$live" in *[!0-9a-f]*) return 1 ;; esac
    [ "$rec" != "$live" ] || return 1
    printf '%s\n' "$live"
}
