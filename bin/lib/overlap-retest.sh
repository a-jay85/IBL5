# shellcheck shell=bash
# overlap-retest — hold a would-be success when master changed the PR's files after CI ran.
# Sourced by bin/settle-pr-status. The rule itself lives in bin/lib/overlap_retest.py; this
# file only gathers its inputs, builds the hold text and dispatches the branch update.
#
# The caller provides api_get, api_get_paged, master_red_read, pdf_ensure_commit
# (bin/lib/pr-diff-fingerprint.sh), REPO, CONTEXT, GH_API_CMD and DRY_RUN.
# Callers run these under `if`, which turns off `set -e`, so every step carries its own
# `|| return 1`, and the caller sets pipefail. A return of 1 means "state unreadable", never "hold".

OVERLAP_PY="$(dirname "${BASH_SOURCE[0]}")/overlap_retest.py"
OVERLAP_WORKFLOW="overlap-retest.yml"

overlap_on() { [ "${OVERLAP_RETEST-}" != 0 ]; }

# _overlap_decide HOTFIX [decide flags] — runs the rule over OVERLAP_FILES and OVERLAP_LOG.
_overlap_decide() {
    local hotfix="$1" out
    shift
    [ "$hotfix" != true ] || set -- "$@" --hotfix
    out="$(python3 -I "$OVERLAP_PY" decide \
        --pr-files <(printf '%s\n' "$OVERLAP_FILES") \
        --log <(printf '%s\n' "$OVERLAP_LOG") \
        --now "${CCG_NOW_EPOCH:-$(date +%s)}" "$@")" || return 1
    IFS=$'\t' read -r OVERLAP_VERDICT OVERLAP_REASON OVERLAP_SHA OVERLAP_FILE <<<"$out" || return 1
}

# overlap_files PR SHA BASE HOTFIX: git-only first pass. Sets OVERLAP_FILES, OVERLAP_LOG and the verdict.
# A dry run never fetches. It asks origin for master's tip, and a commit missing from this
# clone makes the state unreadable, so a stale clone cannot report a false "clear".
overlap_files() {
    local pr="$1" sha="$2" base="$3" cmp ahead mb tip
    if [ "$base" != master ]; then
        echo "OVERLAP: PR $pr targets $base; only master PRs are retested" >&2
        OVERLAP_VERDICT=clear; OVERLAP_REASON=base; return 0
    fi
    if [ "$DRY_RUN" -eq 1 ]; then
        tip="$(git ls-remote --exit-code origin refs/heads/master)" || return 1
        tip="${tip%%$'\t'*}"
        if ! git cat-file -e "$sha^{commit}" 2>/dev/null || ! git cat-file -e "$tip^{commit}" 2>/dev/null; then
            echo "OVERLAP: dry run does not fetch; run 'git fetch origin' first" >&2
            return 1
        fi
        mb="$(git merge-base "$sha" "$tip")" || return 1
    else
        pdf_ensure_commit "$sha" || return 1
        if [ "$(git rev-parse --is-shallow-repository)" = true ]; then
            cmp="$(api_get "repos/$REPO/compare/$sha...master?per_page=1")" || return 1
            ahead="$(jq -r '.ahead_by' <<<"$cmp")" || return 1
            [[ "$ahead" =~ ^[0-9]+$ ]] && [ "$ahead" -le 500 ] || return 1
            git fetch --quiet --depth="$((ahead + 20))" origin master || return 1  # shallow-ok: already shallow
            tip="$(git rev-parse FETCH_HEAD)" || return 1
            mb="$(jq -r '.merge_base_commit.sha' <<<"$cmp")" || return 1
        else
            git fetch --quiet origin master || return 1
            tip="$(git rev-parse FETCH_HEAD)" || return 1
            mb="$(git merge-base "$sha" "$tip")" || return 1
        fi
    fi
    git merge-base --is-ancestor "$mb" "$tip" || return 1
    # -z keeps git from quoting names. A shell variable cannot hold NUL, so each becomes a newline.
    OVERLAP_FILES="$(git diff --no-renames --name-only -z "$mb" "$sha" | tr '\0' '\n')" || return 1
    OVERLAP_LOG="$(git log --no-renames --name-only -z --format='%x01%H%x09%ct' "$mb..$tip" | tr '\0' '\n')" || return 1
    _overlap_decide "$4"
}

# overlap_read PR SHA BASE HOTFIX — the full verdict. Each API read happens only while the
# verdict is still `hold`.
overlap_read() {
    local sha="$2" hotfix="$4" body tested held_at now since updates
    local -a flags
    overlap_files "$1" "$2" "$3" "$4" || return 1
    [ "$OVERLAP_VERDICT" = hold ] || return 0

    # CI base: the earliest pull_request run on the head. No run at all is unreadable.
    body="$(api_get_paged "repos/$REPO/actions/runs?head_sha=$sha&event=pull_request&per_page=100")" || return 1
    tested="$(jq -er '[.[].workflow_runs[]?.created_at]
        | if length == 0 then error("no runs") else min | fromdateiso8601 end' <<<"$body")" || return 1
    flags=(--tested-at "$tested")
    _overlap_decide "$hotfix" "${flags[@]}" || return 1
    [ "$OVERLAP_VERDICT" = hold ] || return 0

    # Hold age: the oldest overlap hold ever posted on this head.
    body="$(api_get_paged "repos/$REPO/commits/$sha/statuses?per_page=100")" || return 1
    held_at="$(jq -r --arg ctx "$CONTEXT" '[.[][]
        | select(.context == $ctx and ((.description // "") | startswith("OVERLAP: "))) | .created_at]
        | if length == 0 then empty else min | fromdateiso8601 end' <<<"$body")" || return 1
    [ -z "$held_at" ] || flags+=(--hold-since "$held_at")

    # Updates: master merges into the branch in the last 24 hours.
    now="${CCG_NOW_EPOCH:-$(date +%s)}"
    since="$(jq -rn --argjson n "$now" '($n - 86400) | todate')" || return 1
    body="$(api_get_paged "repos/$REPO/commits?sha=$sha&since=$since&per_page=100")" || return 1
    updates="$(jq -er --arg p "Merge branch 'master' into " '[.[][]
        | select((.parents | length) == 2 and ((.commit.message // "") | startswith($p)))]
        | length' <<<"$body")" || return 1
    flags+=(--updates "$updates")
    _overlap_decide "$hotfix" "${flags[@]}"
}

# overlap_hold_text — sets DESC and OVERLAP_UPDATE for a `hold` verdict.
# Updating onto a red master would leave the PR red with nobody to rerun it, so a known-red
# master waits. An unreadable master counts as not red.
overlap_hold_text() {
    DESC="OVERLAP: master ${OVERLAP_SHA:0:7} changed $OVERLAP_FILE"
    if master_red_read && [ "$MASTER_RED" = red ]; then
        DESC="$DESC; update waits for green master"
        OVERLAP_UPDATE=0
    else
        DESC="$DESC; updating branch"
        OVERLAP_UPDATE=1
    fi
}

# overlap_dispatch PR SHA — ask overlap-retest.yml to merge master into the branch. A failed
# dispatch only warns: the sweep and the push scan both dispatch again.
overlap_dispatch() {
    local pr="$1" sha="$2" payload
    payload="$(jq -n --arg pr "$pr" --arg sha "$sha" '{ref: "master", inputs: {pr: $pr, head_sha: $sha}}')"
    if [ "$DRY_RUN" -eq 1 ]; then
        printf '%s\n' "$payload"
        echo "would POST repos/$REPO/actions/workflows/$OVERLAP_WORKFLOW/dispatches"
        return 0
    fi
    if ! printf '%s' "$payload" | bash -c "$GH_API_CMD -X POST \"repos/$REPO/actions/workflows/$OVERLAP_WORKFLOW/dispatches\" --input -" >/dev/null; then
        echo "::warning::OVERLAP: update dispatch failed for PR $pr"
    fi
    return 0
}
