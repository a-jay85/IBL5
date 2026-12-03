# shellcheck shell=bash
# Armed-push recheck (backlog#2069). Decides whether a push to an armed PR keeps
# auto-merge armed. Keep needs the PR's own diff fingerprint unchanged
# (hs_diff_fingerprint: -U0 patch-id of base...head) or an arm newer than the
# push. Anything unreadable disarms (fail closed). Never runs PR-head code.
# shellcheck source=bin/lib/human-signoff-classifier.sh
source "$(dirname "${BASH_SOURCE[0]}")/human-signoff-classifier.sh"

apr_sha_ok() { [[ "${1:-}" =~ ^[0-9a-f]{40}$ ]]; }

# apr_epoch <iso8601>: epoch seconds, or "-" when unparseable.
apr_epoch() { jq -rn --arg t "${1:-}" 'try ($t | fromdateiso8601) catch "-"' 2>/dev/null || echo -; }

# apr_fingerprint <base_sha> <head_sha>: the PR's own diff id, or "-".
apr_fingerprint() { hs_diff_fingerprint "$1" "$2" 2>/dev/null || echo -; }

# apr_decide <armed 0|1> <enabled_epoch|-> <event_epoch|-> <fp_before|-> <fp_after|-> <author>
apr_decide() {
    local armed=$1 enabled=$2 event=$3 fpb=$4 fpa=$5 author=$6
    if [ "$armed" != 1 ]; then echo "keep:not-armed"; return 0; fi
    if [ "$author" = "dependabot[bot]" ]; then
        echo "keep:dependabot-author"; return 0
    fi
    if [[ "$enabled" =~ ^[0-9]+$ && "$event" =~ ^[0-9]+$ ]] \
            && [ "$enabled" -gt "$event" ]; then
        echo "keep:rearmed-after-push"; return 0
    fi
    if ! hs_is_fingerprint "$fpb" || ! hs_is_fingerprint "$fpa"; then
        echo "disarm:fingerprint-unavailable"; return 0
    fi
    if hs_fingerprint_matches "$fpa" "$fpb"; then echo "keep:same-diff"; return 0; fi
    echo "disarm:diff-changed"
}

apr_comment_body() {  # <decision> <before> <after>
    printf '<!-- armed-push-recheck -->\nAuto-merge disarmed (%s). Push %s..%s changed this PR diff after it was armed. Run bin/post-plan-now on the branch to review the new head and arm again.\n' \
        "$1" "${2:0:8}" "${3:0:8}"
}

# apr_run_event <pr> <base_ref> <before> <after> <event_at_iso> <author> <mode>
# mode: live | dry-run. rc 0 done, 1 loud failure, 2 usage error.
apr_run_event() {
    local pr=${1:-} base_ref=${2:-} before=${3:-} after=${4:-} event_at=${5:-}
    local author=${6:-} mode=${7:-} view state enabled armed=1 base fpb=- fpa=- decision
    case "$mode" in live|dry-run) ;; *) echo "apr: unknown mode '$mode'" >&2; return 2 ;; esac
    hs_pr_number_ok "$pr" || { echo "apr: bad pr number" >&2; return 2; }
    git check-ref-format --branch "$base_ref" >/dev/null 2>&1 \
        || { echo "apr: bad base ref" >&2; return 2; }
    if ! view=$(gh pr view "$pr" --json state,autoMergeRequest \
            --jq '[.state, (.autoMergeRequest.enabledAt // "-")] | @tsv'); then
        echo "::error::apr: cannot read PR $pr state"; return 1
    fi
    IFS=$'\t' read -r state enabled <<< "$view"
    [ "$enabled" = "-" ] && armed=0
    if apr_sha_ok "$before" && apr_sha_ok "$after" \
            && git fetch --no-tags --quiet origin "refs/heads/$base_ref" \
            && base=$(git rev-parse FETCH_HEAD) \
            && git fetch --no-tags --quiet origin "$before" "$after"; then
        fpb=$(apr_fingerprint "$base" "$before")
        fpa=$(apr_fingerprint "$base" "$after")
    fi
    decision=$(apr_decide "$armed" "$(apr_epoch "$enabled")" "$(apr_epoch "$event_at")" \
        "$fpb" "$fpa" "$author")
    echo "apr: pr=$pr mode=$mode state=$state fp_before=$fpb fp_after=$fpa decision=$decision"
    if [ "$mode" = live ] && [ "$state" = MERGED ] \
            && [[ "$(apr_decide 1 - - "$fpb" "$fpa" "$author")" == disarm:* ]]; then
        echo "::error::apr: PR $pr merged before the recheck ran"; return 1
    fi
    case "$decision" in keep:*) return 0 ;; esac
    [ "$mode" = dry-run ] && return 0
    if ! gh pr merge "$pr" --disable-auto; then
        echo "::error::apr: disarm failed for PR $pr"; return 1
    fi
    gh pr comment "$pr" --body "$(apr_comment_body "$decision" "$before" "$after")" \
        || echo "::warning::apr: disarm comment not posted"
}
