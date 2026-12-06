#!/usr/bin/env bash
# shellcheck shell=bash
# Held-PR and sticky-banner logic for `bin/pr-triage`. Pure functions: no gh calls.
# bin/pr-triage fetches the PR list, check-runs and comments and passes them in.
# Fixture-tested by bin/test-pr-triage (cases H1-H13).

# shellcheck source=bin/lib/ci-checks-green.sh
source "$(dirname "${BASH_SOURCE[0]}")/ci-checks-green.sh"

HP_STICKY_MARKER='<!-- pr-ready-verdict -->'

# hp_is_held <pr-json> <viewer-login>: 0 when the PR is the viewer's, not a draft,
# and auto-merge is not enabled. A missing author or an empty login is not held.
hp_is_held() {
    jq -e --arg me "$2" '$me != "" and (.author.login // "") == $me
        and (.isDraft // false) == false and .autoMergeRequest == null' \
        >/dev/null 2>&1 <<< "$1"
}

# hp_pick_sticky: stdin = comments JSON, one or more arrays (gh api --paginate
# concatenates pages). Prints the body of the LAST comment carrying the marker.
hp_pick_sticky() {
    jq -rs --arg m "$HP_STICKY_MARKER" \
        '[ .[][]? | select((.body // "") | contains($m)) ] | last | .body // empty' \
        2>/dev/null || true
}

# hp_verdict_banner <sticky-body>: the sticky's banner, the first line carrying
# `· auto-merge armed` or `· auto-merge held`. Prints nothing when no line matches.
hp_verdict_banner() {
    local line
    while IFS= read -r line; do
        line="${line%$'\r'}"
        case "$line" in
            *"· auto-merge armed"*|*"· auto-merge held"*) printf '%s\n' "$line"; return 0 ;;
        esac
    done <<< "$1"
    return 0
}

# hp_slim_held <sticky-body>: 0 when the sticky's last slim review hold line
# (`<!-- slim-review: v1 important=N degraded=D -->`, ADR-0328) has N > 0 or D = 1.
# A sticky with no slim line is not held, the same as runner._slim_hold.
hp_slim_held() {
    local line last=""
    while IFS= read -r line; do
        line="${line%$'\r'}"
        case "$line" in
            "<!-- slim-review: v1 important="*" degraded="*" -->") last="$line" ;;
        esac
    done <<< "$1"
    [[ "$last" =~ important=([0-9]+)\ degraded=([01]) ]] || return 1
    [ "${BASH_REMATCH[1]}" -gt 0 ] || [ "${BASH_REMATCH[2]}" = 1 ]
}

# hp_check_reasons: stdin = check-runs JSON ({check_runs:[...]}). Drops
# human-signoff first, then reports red and pending checks.
hp_check_reasons() {
    local json failed pending
    json="$(ccg_dedupe '["human-signoff"]' 2>/dev/null)" || return 0
    failed="$(ccg_failed <<< "$json")"
    pending="$(ccg_pending <<< "$json")"
    if [ -n "$failed" ]; then printf 'red checks: %s\n' "$failed"; fi
    if [ -n "$pending" ]; then printf 'pending checks: %s\n' "$pending"; fi
    return 0
}

# hp_live_reasons <mss> <clearance> <holds> <check-runs-json>: live-state reasons.
# <holds> is pr-triage's space-separated HOLDS string ("-" when nothing fired).
hp_live_reasons() {
    local tok
    if [ "$1" = "DIRTY" ]; then echo "merge conflict (DIRTY)"; fi
    if [ "$2" = "HELD" ]; then echo "manual-testing rows unresolved"; fi
    hp_check_reasons <<< "$4"
    # shellcheck disable=SC2086  # deliberate word split of the HOLDS tokens
    for tok in $3; do
        if [ "$tok" != "-" ]; then echo "$tok"; fi
    done
    return 0
}

# hp_dedupe: stdin reason lines -> same order, blank lines and exact repeats dropped.
hp_dedupe() {
    local line seen=$'\n'
    while IFS= read -r line; do
        if [ -z "$line" ]; then continue; fi
        case "$seen" in *$'\n'"$line"$'\n'*) continue ;; esac
        seen="$seen$line"$'\n'
        printf '%s\n' "$line"
    done
    return 0
}

# hp_format_line <num> <url> <title> <reason-lines>: one report line. Columns are
# split by exactly two spaces (pr-triage's awk -F"  +" contract), so runs of spaces
# inside the title and reasons collapse to one. Reasons join with "; ".
# No reasons -> "unknown".
hp_format_line() {
    local r out="" title
    while IFS= read -r r; do
        if [ -n "$r" ]; then out="${out:+$out; }$r"; fi
    done <<< "$(printf '%s\n' "$4" | hp_dedupe)"
    title="$(printf '%s' "$3" | tr -s ' ')"
    out="$(printf '%s' "${out:-unknown}" | tr -s ' ')"
    printf '#%s  %s  %s  %s\n' "$1" "$2" "$title" "$out"
}

# hp_is_draft <pr-json>: true when the PR is a draft. --stuck never lists drafts.
hp_is_draft() {
    jq -e '(.isDraft // false) == true' >/dev/null 2>&1 <<< "$1"
}

# hp_required_reasons <ctx=state lines> [ctx]: one plain reason per required
# context that is failing or cancelled (pending and absent print nothing).
# With [ctx], only that context. States come from pr-triage's state_of, which
# already merges commit statuses, so a human-signoff status counts.
hp_required_reasons() {
    local line ctx st
    while IFS= read -r line; do
        if [ -z "$line" ]; then continue; fi
        ctx="${line%=*}"; st="${line##*=}"
        if [ -n "${2:-}" ] && [ "$ctx" != "$2" ]; then continue; fi
        case "$st" in
            failing) printf '%s check failing\n' "$ctx" ;;
            cancelled) printf '%s check cancelled\n' "$ctx" ;;
        esac
    done <<< "$1"
    return 0
}

# hp_armed_blockers <mss> <thread-note> <ctx=state lines>: reasons an ARMED PR
# cannot merge by waiting. Empty output means waiting may clear it.
hp_armed_blockers() {
    if [ "$1" = "DIRTY" ]; then printf '%s\n' "merge conflict (DIRTY)"; fi
    if [ -n "$2" ]; then printf 'open review thread (%s)\n' "${2//;/,}"; fi
    hp_required_reasons "$3"
    return 0
}
