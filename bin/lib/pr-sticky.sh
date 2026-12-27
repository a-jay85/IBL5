#!/usr/bin/env bash
# Canonical find-by-HTML-marker sticky PR comment helpers, sourced by bin/ scripts.
#
# Marker ownership stays with the CALLER: these functions never append the marker
# to the body. Pass a body that already contains it (bin/check-pr-collisions
# concatenates it at the call site).
#
# Honours $GH_CMD so test harnesses can substitute a stub gh.
#
# The marker must be the whole first or last line of the comment, so a comment that
# quotes the marker mid-body is never found (and never edited or deleted).
# One trailing claude-attribution footer is dropped before the test (backlog#2699).
# Only an OWNER/MEMBER/COLLABORATOR or github-actions[bot] comment counts, so a stranger's
# copy of the marker on this public repo is never edited (backlog#2410).

pr_sticky_find() {   # <pr-number> <marker>  -> prints the comment id, or nothing
    local n="$1" marker="$2"
    PR_STICKY_MARKER="$marker" "${GH_CMD:-gh}" api "repos/{owner}/{repo}/issues/$n/comments" --paginate \
        --jq '.[] | select(.author_association == "OWNER" or .author_association == "MEMBER" or .author_association == "COLLABORATOR" or (.user.login == "github-actions[bot]" and .user.type == "Bot")) | select((.body // "") | sub("\\s*<!-- claude-attribution --><sub>[^\\n]*</sub>\\s*\\z"; "") | sub("\\s+\\z"; "") | split("\n") | map(sub("\\r\\z"; "")) | (.[0] == env.PR_STICKY_MARKER or .[-1] == env.PR_STICKY_MARKER)) | .id' | head -1 || true
}

pr_sticky_upsert() { # <pr-number> <marker> <body>
    local n="$1" marker="$2" body="$3" tmpfile existing_id
    tmpfile="$(mktemp)"
    printf '%s\n' "$body" > "$tmpfile"
    existing_id="$(pr_sticky_find "$n" "$marker")"
    if [[ -n "$existing_id" ]]; then
        "${GH_CMD:-gh}" api --method PATCH "repos/{owner}/{repo}/issues/comments/$existing_id" \
            -F body=@"$tmpfile" >/dev/null || true
    else
        "${GH_CMD:-gh}" pr comment "$n" --body-file "$tmpfile" >/dev/null || true
    fi
    rm -f "$tmpfile"
}

pr_sticky_delete() { # <pr-number> <marker>  -- no-op when absent
    local n="$1" marker="$2" existing_id
    existing_id="$(pr_sticky_find "$n" "$marker")"
    [[ -n "$existing_id" ]] || return 0
    "${GH_CMD:-gh}" api --method DELETE "repos/{owner}/{repo}/issues/comments/$existing_id" \
        >/dev/null || true
}
