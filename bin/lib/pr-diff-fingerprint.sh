# shellcheck shell=bash
# pr-diff-fingerprint — one owner of the PR diff fingerprint (ADR-0332 addendum 2026-12-10).
# Sourced by bin/settle-pr-status, bin/lib/post-review-findings.sh, the review-owed.sh
# script, and the post-plan harness (review_done.py). CI and the Mac run the same code.
# It reports through return codes and stdout only.
#
# Three context lines stay in the hash, so an added line moved elsewhere changes it only when
# the lines around it differ. `git patch-id` ignores line numbers: a move between two places
# with the same three context lines on each side keeps the fingerprint.
PDF_DIFF_FLAGS=(--no-color --no-ext-diff --no-textconv --binary --no-renames --diff-algorithm=myers -U3)
: "${GH_API_CMD:=gh api}"

# pdf_ensure_commit SHA — rc 0 when the commit object is present, fetching it if needed.
# A depth-1 fetch into a full clone would make that clone shallow, so ask git first.
# PDF_NO_FETCH=1 (a dry run) never fetches: an absent commit is rc 1.
pdf_ensure_commit() {
    git cat-file -e "$1^{commit}" 2>/dev/null && return 0
    [ "${PDF_NO_FETCH:-0}" = 1 ] && return 1
    if [ "$(git rev-parse --is-shallow-repository 2>/dev/null)" = true ]; then
        git fetch --quiet --no-tags --depth=1 origin "$1" 2>/dev/null || return 1  # shallow-ok
    else
        git fetch --quiet --no-tags origin "$1" 2>/dev/null || return 1
    fi
    git cat-file -e "$1^{commit}" 2>/dev/null
}

# pdf_diff_fingerprint MB HEAD — the 40-hex patch-id; rc 1 on an empty diff or an error.
pdf_diff_fingerprint() {
    local fp
    fp="$(git diff "${PDF_DIFF_FLAGS[@]}" "$1" "$2" | git patch-id --verbatim | awk 'NR==1{print $1}')" || return 1
    [[ "$fp" =~ ^[0-9a-f]{40}$ ]] || return 1
    printf '%s\n' "$fp"
}

# pdf_pr_fingerprint REPO BASE_REF HEAD_SHA — 40-hex; rc 1 and empty stdout on any failure.
pdf_pr_fingerprint() {
    local repo="$1" base="$2" head="$3" mb
    [[ "$repo" =~ ^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$ ]] || return 1
    [[ "$base" =~ ^[A-Za-z0-9._/-]+$ ]] || return 1
    [[ "$head" =~ ^[0-9a-f]{40}$ ]] || return 1
    mb="$(bash -c "$GH_API_CMD \"repos/$repo/compare/$base...$head?per_page=1\"" 2>/dev/null \
        | jq -er '.merge_base_commit.sha' 2>/dev/null)" || return 1
    [[ "$mb" =~ ^[0-9a-f]{40}$ ]] || return 1
    pdf_ensure_commit "$mb" && pdf_ensure_commit "$head" || return 1
    pdf_diff_fingerprint "$mb" "$head"
}
