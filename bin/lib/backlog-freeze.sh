# shellcheck shell=bash
# bin/lib/backlog-freeze.sh: sourced only, never executed. Answers one question for
# every feeder that picks backlog work: is this backlog issue frozen today?
#
# Frozen = today is before BACKLOG_FREEZE_UNTIL, the issue carries a label in
# BACKLOG_FREEZE_LABELS, it carries neither bug nor security, and it lacks the
# override label. After the end date every function here reports "not frozen"
# and makes no gh call, so the freeze ends with no owner step.
#
# Callers: bin/lib/burndown.sh (bd_issue_skip_label), bin/automouse/run
# (claim_next_plan), .claude/skills/reset-ready/SKILL.md (open-backlog listing).
# Feeders with no wiring: pr-burndown works open PRs; source-ideas and
# fix-and-prevent only file issues; bin/bug-pipeline-tick plans Discord bug
# reports. Any plan they produce still meets the claim-loop park in bin/automouse/run.
#
# Bash 3.2 safe: reset-ready sources it from whatever bash is first on PATH.

BACKLOG_FREEZE_UNTIL="2026-12-12"   # the only copy of the end date
BACKLOG_FREEZE_LABELS="maintenance loop-engineering dev-efficiency"
BACKLOG_FREEZE_NEVER="bug security"
BACKLOG_FREEZE_OVERRIDE="blocks-league-pr"
BACKLOG_FREEZE_REPO="a-jay85/IBL5-backlog"

# freeze_today: BACKLOG_FREEZE_TODAY when set and non-empty (test seam), else the local date.
freeze_today() {
    local t="${BACKLOG_FREEZE_TODAY:-}"
    [ -n "$t" ] || t="$(date +%F)"
    printf '%s' "$t"
}

# freeze_active: 0 while today is before the end date. A malformed today is fail-open (1).
freeze_active() {
    local t
    t="$(freeze_today)"
    [[ "$t" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}$ ]] || return 1
    [[ "$t" < "$BACKLOG_FREEZE_UNTIL" ]]
}

# freeze_labels_frozen <label>...: prints the freezing label and returns 0 when frozen.
freeze_labels_frozen() {
    freeze_active || return 1
    local l hit=""
    for l in "$@"; do
        case " $BACKLOG_FREEZE_NEVER " in *" $l "*) return 1 ;; esac
        [ "$l" != "$BACKLOG_FREEZE_OVERRIDE" ] || return 1
    done
    for l in "$@"; do
        case " $BACKLOG_FREEZE_LABELS " in *" $l "*) hit="$l"; break ;; esac
    done
    [ -n "$hit" ] || return 1
    printf '%s' "$hit"
}

# freeze_skip_line <num> <label>: the one line printed for each frozen issue.
freeze_skip_line() {
    printf 'FROZEN backlog#%s (%s): tooling-only work frozen until %s; label %s lets it through\n' \
        "$1" "$2" "$BACKLOG_FREEZE_UNTIL" "$BACKLOG_FREEZE_OVERRIDE"
}

# freeze_failopen_line <num>: the line printed when an issue's labels cannot be read.
freeze_failopen_line() {
    printf 'FREEZE-CHECK-FAILED backlog#%s: labels unreadable, treated as not frozen (fail-open; freeze ends %s)\n' \
        "$1" "$BACKLOG_FREEZE_UNTIL"
}

# freeze_issue_check <num>: 0 frozen (prints the freezing label), 1 not frozen,
# 2 label lookup failed. A closed issue is never frozen: gh prints a STATE:<state>
# line for any non-open issue. stdin is /dev/null so gh never eats a caller's read loop.
freeze_issue_check() {
    local raw x
    local -a labels=()
    freeze_active || return 1  # after the end date: no gh call
    raw="$("${BACKLOG_GH:-gh}" issue view "$1" -R "$BACKLOG_FREEZE_REPO" --json labels,state \
        --jq '(select(.state != "OPEN") | "STATE:" + .state), .labels[].name' </dev/null 2>/dev/null)" || return 2
    while IFS= read -r x; do
        case "$x" in STATE:*) return 1 ;; esac
        [ -z "$x" ] || labels+=("$x")
    done <<< "$raw"
    freeze_labels_frozen ${labels[@]+"${labels[@]}"}
}

# freeze_plan_issues <plan-file>: backlog issue numbers, one per line. Reads the
# "## Backlog issues" section; a plan without that section falls back to trailing
# 3+ digit groups of its file name (NNN-slug-2172-2183.md gives 2172 and 2183); only
# groups of 3 to 6 digits with no leading zero count, so row ids (0035) and 12-digit timestamps are not issues.
# A parity-port name (-pl-NNNN) carries a row id, never an issue, so it resolves to none.
freeze_plan_issues() {
    local f="$1" name
    if grep -q '^## Backlog issues[[:space:]]*$' "$f" 2>/dev/null; then
        awk '/^## /{ins = ($0 ~ /^## Backlog issues[[:space:]]*$/); next} ins' "$f" \
            | grep -oE 'a-jay85/IBL5-backlog#[0-9]+' | sed -E 's/.*#//' | sort -un || true
        return 0
    fi
    name="$(basename "$f" .md)"
    case "$name" in *-pl-[0-9]*) return 0 ;; esac
    printf '%s\n' "$name" | grep -oE '(-[0-9]{3,})+$' | tr '-' '\n' | grep -E '^[1-9][0-9]{2,5}$' || true
}

# freeze_plan_check <plan-file>: 0 when every resolved issue is frozen (prints one
# FROZEN line naming them all); 1 otherwise. A plan with no resolvable issue is never
# parked. A lookup failure prints its fail-open line and returns 1.
freeze_plan_check() {
    local f="$1" n hit rc nums frozen=""
    freeze_active || return 1
    nums="$(freeze_plan_issues "$f")"
    [ -n "$nums" ] || return 1
    while IFS= read -r n; do
        rc=0
        hit="$(freeze_issue_check "$n")" || rc=$?
        case "$rc" in
            0) frozen="$frozen backlog#$n($hit)" ;;
            2) freeze_failopen_line "$n"; return 1 ;;
            *) return 1 ;;
        esac
    done <<< "$nums"
    printf 'FROZEN %s:%s frozen until %s; label %s on the issue lets it through\n' \
        "$(basename "$f")" "$frozen" "$BACKLOG_FREEZE_UNTIL" "$BACKLOG_FREEZE_OVERRIDE"
}

# freeze_queue_report <queue-dir>: dry run, one PARK or RUN line per queued plan.
freeze_queue_report() {
    local f line
    for f in "$1"/*.md; do
        [ -e "$f" ] || continue
        if line="$(freeze_plan_check "$f")"; then
            printf 'PARK %s\n' "$line"
        else
            printf 'RUN  %s%s\n' "$(basename "$f")" "${line:+ ($line)}"
        fi
    done
}

# freeze_filter_issues_json <file>: reads `gh issue list --json number,title,labels`
# output; prints "backlog#N title" per unfrozen issue and one FROZEN line per frozen one.
freeze_filter_issues_json() {
    local rows n t labels hit
    local -a l
    rows="$(jq -r '.[] | [.number, .title, ([(.labels // [])[].name] | join(","))] | @tsv' "$1")" || {
        printf 'FREEZE-CHECK-FAILED backlog listing: unreadable, freeze not applied (fail-open; freeze ends %s)\n' "$BACKLOG_FREEZE_UNTIL"
        return 0
    }
    while IFS=$'\t' read -r n t labels; do
        [ -n "$n" ] || continue
        l=()
        IFS=',' read -ra l <<< "$labels"
        if hit="$(freeze_labels_frozen ${l[@]+"${l[@]}"})"; then
            freeze_skip_line "$n" "$hit"
        else
            printf 'backlog#%s %s\n' "$n" "$t"
        fi
    done <<< "$rows"
}
