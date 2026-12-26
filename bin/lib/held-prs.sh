#!/usr/bin/env bash
# shellcheck shell=bash
# Held-PR and sticky-banner logic for `bin/pr-triage`. Pure functions: no gh calls.
# bin/pr-triage fetches the PR list, check-runs and comments and passes them in.
# Fixture-tested by bin/test-pr-triage (cases H1-H13, H25).

# shellcheck source=bin/lib/ci-checks-green.sh
source "$(dirname "${BASH_SOURCE[0]}")/ci-checks-green.sh"

# Read by tools/postplan-harness (test_cifix_ship) as the verdict marker text.
HP_STICKY_MARKER='<!-- pr-ready-verdict -->'

# hp_is_held <pr-json> <viewer-login>: 0 when the PR is the viewer's, not a draft,
# and auto-merge is not enabled. A missing author or an empty login is not held.
hp_is_held() {
    jq -e --arg me "$2" '$me != "" and (.author.login // "") == $me
        and (.isDraft // false) == false and .autoMergeRequest == null' \
        >/dev/null 2>&1 <<< "$1"
}

# hp_pick_sticky: stdin = comments JSON, one or more arrays (gh api --paginate
# concatenates pages). Prints the body of the LAST sticky: a comment whose last line is
# the verdict marker, so a comment quoting the marker is never picked.
# One trailing claude-attribution footer is dropped first: the gh shim adds it (backlog#2699).
# Only an OWNER/MEMBER/COLLABORATOR comment counts; a stranger's sticky is ignored (backlog#2410).
hp_pick_sticky() {
    jq -rs '[ .[][]? | select(.author_association == "OWNER" or .author_association == "MEMBER" or .author_association == "COLLABORATOR") | select((.body // "") | sub("\\s*<!-- claude-attribution --><sub>[^\\n]*</sub>\\s*\\z"; "") | test("(\\A|\\n)<!-- pr-ready-verdict -->\\s*\\z")) ] | last | .body // empty | sub("\\s*<!-- claude-attribution --><sub>[^\\n]*</sub>\\s*\\z"; "")' \
        2>/dev/null || true
}

# hp_banner_utc <banner>: the time in the banner (`**READY** — 2026-12-11 14:58:38 PST ·`)
# as UTC `YYYY-MM-DDTHH:MM:SSZ`. A later edit of the sticky keeps this time, while the
# comment's updated_at moves. Prints nothing when the banner has no time in a known zone.
hp_banner_utc() {
    local re='([0-9]{4}-[0-9]{2}-[0-9]{2}) ([0-9]{2}:[0-9]{2})(:[0-9]{2})? ([A-Z]{3,4})( |$)'
    local off
    [[ "$1" =~ $re ]] || return 0
    case "${BASH_REMATCH[4]}" in
        UTC|GMT) off=0 ;; EDT) off=-4 ;; EST|CDT) off=-5 ;; CST|MDT) off=-6 ;;
        MST|PDT) off=-7 ;; PST) off=-8 ;; *) return 0 ;;
    esac
    jq -nr --arg t "${BASH_REMATCH[1]}T${BASH_REMATCH[2]}${BASH_REMATCH[3]:-:00}Z" --argjson o "$off" \
        '$t | fromdateiso8601 - ($o * 3600) | todateiso8601' 2>/dev/null || true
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

# hp_verdict_holds <sticky-body> [ok|failed]: tokens that keep `--arm` off a PR. Prints
# nothing only when the latest sticky says READY or READY WITH NOTES and is armed.
hp_verdict_holds() {
    local body="$1" banner bare word="" out=""
    if [ "${2:-ok}" = "failed" ]; then printf 'verdict:fetch-failed\n'; return 0; fi
    if [ -z "$body" ]; then printf 'verdict:none\n'; return 0; fi
    banner="$(hp_verdict_banner "$body")"
    bare="${banner//\*/}"
    bare="${bare#LATEST VERDICT: }"
    case "$bare" in
        "NOT READY "*) word="NOT READY" ;;
        "READY WITH NOTES "*) word="READY WITH NOTES" ;;
        "READY "*) word="READY" ;;
    esac
    if [ -z "$word" ]; then printf 'verdict:unreadable\n'; return 0; fi
    if [ "$word" = "NOT READY" ]; then out="verdict:not-ready "; fi
    case "$banner" in
        *"· auto-merge armed"*|*"· auto-merge held (not armed yet)"*) ;;
        *) out="${out}verdict-hold:undecided " ;;
    esac
    if [ -n "$out" ]; then printf '%s\n' "${out% }"; fi
}

# hp_slim_held <sticky-body>: 0 when the sticky's last slim review hold line
# (`<!-- slim-review: v1 important=N degraded=D -->`, ADR-0328) has N > 0 or D = 1.
# A sticky with no slim line is not held here; hp_verdict_holds still reads its verdict.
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

# hp_slim_reasons <sticky-body>: the slim review's hold, as compose_sticky writes it
# (`**Important findings (N):**` then `- <finding>` lines, or `**Important findings:**
# review did not complete (<why>)` for a degraded seat). A NOT READY sticky gets no
# `Auto-merge held:` block, so this is the only place its reason is written. With no
# findings block, a holding slim hold line (hp_slim_held) is named from its counts,
# unless [have-reason] is 1 (an `Auto-merge held:` block already said why).
# Semicolons become commas, since the report joins reasons with "; ".
hp_slim_reasons() {
    local body="$1" line n="" first="" text
    while IFS= read -r line; do
        line="${line%$'\r'}"
        if [ -n "$n" ]; then
            case "$line" in "- "*) first="${line#- }" ;; esac
            break
        fi
        case "$line" in
            "**Important findings:** review did not complete"*)
                text="${line#\*\*Important findings:\*\* }"
                printf 'post-plan held: slim %s\n' "${text//;/,}"
                return 0 ;;
            "**Important findings ("*"):**")
                n="${line#\*\*Important findings (}"; n="${n%%)*}" ;;
        esac
    done <<< "$body"
    if [ -n "$n" ]; then
        if [ "${#first}" -gt 160 ]; then first="${first:0:157}..."; fi
        text="slim review found $n important finding(s)${first:+: $first}"
        printf 'post-plan held: %s\n' "${text//;/,}"
        return 0
    fi
    if [ "${2:-0}" != 1 ] && hp_slim_held "$body"; then
        if [ "${BASH_REMATCH[2]}" = 1 ]; then
            printf 'post-plan held: slim review did not complete\n'
        else
            printf 'post-plan held: slim review found %s important finding(s)\n' "${BASH_REMATCH[1]}"
        fi
    fi
    return 0
}

# hp_sticky_held_reasons <sticky-body> [ok|failed]: why post-plan left the PR unarmed,
# one "post-plan held: <why>" line per entry of the sticky's first `Auto-merge held:`
# block (list form `- (N) why`, or one-line form `Auto-merge held: why`, which the
# harness can repeat on the next lines), then the
# slim review's hold (hp_slim_reasons). The "(N)" hold code is dropped. With neither,
# it still names the state, never nothing: no sticky, a held banner with no list, an
# armed banner, or an unreadable banner. A failed comments read prints nothing here;
# pr-triage prints "could not read PR comments" for it in both --held and --stuck.
hp_sticky_held_reasons() {
    local body="$1" line in_list=0 one_line=0 found=0 banner slim
    if [ "${2:-ok}" = "failed" ]; then return 0; fi
    if [ -z "$body" ]; then printf 'no post-plan verdict on this PR\n'; return 0; fi
    while IFS= read -r line; do
        line="${line%$'\r'}"
        if [ "$in_list" = 1 ]; then
            case "$line" in
                "- "*)
                    line="${line#- }"
                    if [[ "$line" =~ ^\([0-9]+\)\ (.*)$ ]]; then line="${BASH_REMATCH[1]}"; fi
                    printf 'post-plan held: %s\n' "${line//;/,}"
                    found=1
                    continue ;;
                *) break ;;
            esac
        fi
        case "$line" in
            "Auto-merge held:") in_list=1 ;;
            "Auto-merge held: "*)
                line="${line#Auto-merge held: }"
                printf 'post-plan held: %s\n' "${line//;/,}"
                found=1 one_line=1 ;;
            *) if [ "$one_line" = 1 ]; then break; fi ;;
        esac
    done <<< "$body"
    slim="$(hp_slim_reasons "$body" "$found")"
    if [ -n "$slim" ]; then printf '%s\n' "$slim"; found=1; fi
    if [ "$found" = 1 ]; then return 0; fi
    banner="$(hp_verdict_banner "$body")"
    banner="${banner//\*/}"
    # The pending banner contains the held text, so its arm sits above the held arm.
    # `<!-- postplan-armed -->` is fidelity.ARM_DONE_MARKER, written only by a real arm.
    case "$banner" in
        *"· auto-merge held (not armed yet)"*)
            local why=""
            while IFS= read -r line; do
                case "$line" in
                    "Auto-merge not armed: "*) why="${line#Auto-merge not armed: }"; why="${why//;/,}"; break ;;
                esac
            done <<< "$body"
            printf 'post-plan has not armed it yet: %s\n' "${why:-no reason recorded}" ;;
        *"· auto-merge held"*) printf 'post-plan held it and listed no reason (%s)\n' "$banner" ;;
        *"· auto-merge armed"*)
            if grep -qxF '<!-- postplan-armed -->' <<< "$body"; then
                printf 'post-plan armed it, but auto-merge was turned off after\n'
            else
                printf "post-plan's banner reads armed, but post-plan recorded no arm (check the PR timeline)\n"
            fi ;;
        *) printf 'post-plan verdict unreadable\n' ;;
    esac
    return 0
}

# hp_check_reasons [extra-context]: stdin = check-runs JSON ({check_runs:[...]}).
# Drops human-signoff (and [extra-context] when given) first, then reports red and
# pending checks.
hp_check_reasons() {
    local json failed pending drop='["human-signoff"]'
    if [ -n "${1:-}" ]; then drop="$(jq -cn --arg a "$1" '["human-signoff", $a]')"; fi
    json="$(ccg_dedupe "$drop" 2>/dev/null)" || return 0
    failed="$(ccg_failed <<< "$json")"
    pending="$(ccg_pending <<< "$json")"
    if [ -n "$failed" ]; then printf 'red checks: %s\n' "$failed"; fi
    if [ -n "$pending" ]; then printf 'pending checks: %s\n' "$pending"; fi
    return 0
}

# hp_live_reasons <mss> <clearance> <holds> <check-runs-json> [<mt-reason>] [<brake-description>]: live-state reasons.
# <mt-reason> is pr_manual_testing_hold_reason's line; a caller that omits it gets a generic line.
# A MASTER-RED: brake description names the brake and drops All checks settled from the pending list.
# <holds> is pr-triage's space-separated HOLDS string ("-" when nothing fired).
hp_live_reasons() {
    local tok
    if [ "$1" = "DIRTY" ]; then echo "merge conflict (DIRTY)"; fi
    if [ "$2" = "HELD" ]; then echo "${5:-manual-testing held}"; fi
    if [[ "${6:-}" == "MASTER-RED: "* ]]; then
        echo "merge brake: master is red (lifts when master goes green)"
        hp_check_reasons "${PR_ARMABLE_AGGREGATOR_CONTEXT:-All checks settled}" <<< "$4"
    else
        hp_check_reasons <<< "$4"
    fi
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
# No reasons -> "no hold reason found".
hp_format_line() {
    local r out="" title
    while IFS= read -r r; do
        if [ -n "$r" ]; then out="${out:+$out; }$r"; fi
    done <<< "$(printf '%s\n' "$4" | hp_dedupe)"
    title="$(printf '%s' "$3" | tr -s ' ')"
    out="$(printf '%s' "${out:-no hold reason found}" | tr -s ' ')"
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
