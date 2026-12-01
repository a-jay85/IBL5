#!/usr/bin/env bash
# shellcheck shell=bash
#
# bin/lib/bug-pipeline-gh.sh — best-effort GitHub issue-tracking seam (§3f).
#
# A write-only projection of DB state to a PRIVATE tracking repo for root-cause
# analysis. Sourced by bin/bug-pipeline-tick; reused by PR #5b's hunter.
#
# LOAD-BEARING INVARIANTS:
#   1. Best-effort — every function logs a warning and returns 0 on any gh failure;
#      it NEVER aborts a tick, blocks a DB transition, or blocks a Discord post.
#      One exception: bpgh_pr_failing_checks returns 2 when its scan could not read
#      GitHub, so the caller can count failed scans (backlog#2123).
#   2. No-op when BUG_PIPELINE_ISSUE_REPO is empty or gh is unresolvable
#      (guard: bpgh_available). The DB, not the issue, is authoritative.
#   3. Idempotent creation — bpgh_ensure_issue creates only when issue_number IS NULL.
#   4. GM text lives ONLY in the private tracking repo; issue_title is always passed
#      as a single quoted argv arg to gh, never shell-interpolated.
#
# Seams: GH_BIN (default gh), BUG_PIPELINE_ISSUE_REPO. Tests stub GH_BIN + point
# BUG_PIPELINE_ISSUE_REPO at a throwaway repo.

[ "${BASH_VERSINFO[0]:-0}" -ge 4 ] || { printf '%s: bash 4+ required (this is bash %s). Run: brew install bash\n' "${0##*/}" "${BASH_VERSION:-?}" >&2; exit 2; }
: "${GH_BIN:=gh}"
: "${BUG_PIPELINE_ISSUE_REPO:=}"

# STDERR, ALWAYS. Do NOT route this through the driver's log() — that writes to STDOUT,
# and every value-returning function below is consumed by the caller as $( ). A diagnostic
# on stdout IS the captured value: bpgh_ensure_issue's failure line sails past its callers'
# `[ -n "$n" ]` guard and becomes an --issue= argument; bpgh_pr_failing_checks' lines are
# parsed as PR rows. That is the same failure mode that dispatched 84 hunters against
# report id "" on 2026-08-04 (see cli() in bin/bug-pipeline-tick). launchd captures our
# stderr separately (StandardErrorPath), so nothing is lost by keeping diagnostics here.
_bpgh_log() {
    printf '[%s] %s\n' "$(date '+%Y-%m-%dT%H:%M:%S')" "$*" >&2
}

# Returns 0 iff issue tracking is configured and gh is available.
bpgh_available() {
    [ -n "$BUG_PIPELINE_ISSUE_REPO" ] && command -v "$GH_BIN" >/dev/null 2>&1
}

# bpgh_ensure_issue <row_json>
# The create primitive. If the row already has a numeric issue_number, echoes it and
# makes zero gh calls (idempotent). Else creates the tracking issue and echoes the
# NEW number on success (nothing on failure). Reads issue_title/severity from
# caller-scope vars with safe defaults — so #5b's self-heal (no classifier output)
# still creates with a truncated-text title + severity:low. Never fails the caller.
bpgh_ensure_issue() {
    local row_json="$1"
    bpgh_available || return 0

    local existing
    existing="$(printf '%s' "$row_json" | jq -r '.issue_number // empty' 2>/dev/null)"
    if [ -n "$existing" ] && [ "$existing" != "null" ]; then
        printf '%s\n' "$existing"
        return 0
    fi

    local class report_id author original_text thread_id
    class="$(printf '%s' "$row_json" | jq -r '.class // "bug"' 2>/dev/null)"
    report_id="$(printf '%s' "$row_json" | jq -r '.id // "?"' 2>/dev/null)"
    author="$(printf '%s' "$row_json" | jq -r '.discord_author_id // "?"' 2>/dev/null)"
    thread_id="$(printf '%s' "$row_json" | jq -r '.thread_id // "(none)"' 2>/dev/null)"
    original_text="$(printf '%s' "$row_json" | jq -r '.original_text // ""' 2>/dev/null)"

    local class_label="bug"
    [ "$class" = "feature" ] && class_label="enhancement"

    # Advisory fields from caller scope (classifier output) with defaults.
    local title="${issue_title:-}"
    local sev="${severity:-low}"
    if [ -z "$title" ]; then
        # Truncated snapshot of the report text (newlines stripped, <= 70 chars).
        title="$(printf '%s' "$original_text" | tr '\n' ' ' | cut -c1-70)"
        [ -n "$title" ] || title="Bug pipeline report #${report_id}"
    fi

    # Attachment references, plain text only. Both the filename and the URL are
    # attacker-controlled, so emit `- name (type) — url`, never a `[name](url)`
    # markdown link (a crafted filename could close the link and inject markup).
    # Built here, then passed as ONE MORE printf %s ARGUMENT below — never into the
    # format string — so a filename containing `%s%n` cannot corrupt or crash printf.
    local att_block
    att_block="$(printf '%s' "$row_json" | jq -r '
        (.attachments // [])
        | if length > 0
          then "\n---\nAttachments:\n"
               + ( map("- " + (.filename // "(unnamed)")
                        + " (" + (.content_type // "unknown") + ") — "
                        + (.original_url // "(no url)")) | join("\n") )
          else "" end' 2>/dev/null)"

    local body
    body="$(printf 'Class: %s\nSeverity: %s\nReporter (discord_author_id): %s\nReport id: %s\nThread: %s\n\n---\n%s\n%s' \
        "$class" "$sev" "$author" "$report_id" "$thread_id" "$original_text" "$att_block")"

    local url
    if url="$("$GH_BIN" issue create --repo "$BUG_PIPELINE_ISSUE_REPO" \
            --title "$title" --body "$body" \
            --label "$class_label" --label "severity:$sev" --label "gm-reported" 2>/dev/null)"; then
        # gh prints the issue URL; the trailing path segment is the number.
        printf '%s\n' "${url##*/}"
    else
        _bpgh_log "bpgh_ensure_issue: gh issue create failed for report ${report_id} (best-effort, continuing)"
    fi
    return 0
}

# bpgh_ensure_label <label> — create-on-demand for open vocabularies (no-op if exists).
bpgh_ensure_label() {
    local label="$1"
    bpgh_available || return 0
    "$GH_BIN" label create "$label" --repo "$BUG_PIPELINE_ISSUE_REPO" 2>/dev/null || true
    return 0
}

# bpgh_add_label <issue_number> <label>
bpgh_add_label() {
    local issue="$1" label="$2"
    bpgh_available || return 0
    [ -n "$issue" ] && [ "$issue" != "null" ] || return 0
    bpgh_ensure_label "$label"
    "$GH_BIN" issue edit "$issue" --repo "$BUG_PIPELINE_ISSUE_REPO" --add-label "$label" 2>/dev/null \
        || _bpgh_log "bpgh_add_label: failed adding $label to #$issue (best-effort)"
    return 0
}

# bpgh_comment <issue_number> <body>
bpgh_comment() {
    local issue="$1" body="$2"
    bpgh_available || return 0
    [ -n "$issue" ] && [ "$issue" != "null" ] || return 0
    "$GH_BIN" issue comment "$issue" --repo "$BUG_PIPELINE_ISSUE_REPO" --body "$body" 2>/dev/null \
        || _bpgh_log "bpgh_comment: failed commenting on #$issue (best-effort)"
    return 0
}

# bpgh_close <issue_number> — consumed by #5b's fixed-reconcile; defined here so both share the seam.
bpgh_close() {
    local issue="$1"
    bpgh_available || return 0
    [ -n "$issue" ] && [ "$issue" != "null" ] || return 0
    "$GH_BIN" issue close "$issue" --repo "$BUG_PIPELINE_ISSUE_REPO" --reason completed 2>/dev/null || true
    return 0
}

# bpgh_issue_close_state <issue_number> — prints "<STATE> <STATE_REASON>" (e.g. "CLOSED COMPLETED").
# Requests no title, body or comments: the repo is public, so those are untrusted.
bpgh_issue_close_state() {
    bpgh_available || return 1
    "$GH_BIN" issue view "$1" --repo "$BUG_PIPELINE_ISSUE_REPO" \
        --json state,stateReason --jq '[.state, (.stateReason // "")] | join(" ")' 2>/dev/null
}

# bpgh_assign <issue_number> <login> — consumed by #5b's needs-human path.
bpgh_assign() {
    local issue="$1" login="$2"
    bpgh_available || return 0
    [ -n "$issue" ] && [ "$issue" != "null" ] || return 0
    "$GH_BIN" issue edit "$issue" --repo "$BUG_PIPELINE_ISSUE_REPO" --add-assignee "$login" 2>/dev/null || true
    return 0
}

# bpgh_code_repo_available — true when BUG_PIPELINE_CODE_REPO and gh are both present.
bpgh_code_repo_available() {
    [ -n "${BUG_PIPELINE_CODE_REPO:-}" ] && command -v "$GH_BIN" >/dev/null 2>&1
}

# bpgh_pr_comment <pr_number> <body> — post a comment on a code-repo PR (best-effort).
bpgh_pr_comment() {
    local pr="$1" body="$2"
    bpgh_code_repo_available || return 0
    [ -n "$pr" ] && [ "$pr" != "null" ] || return 0
    "$GH_BIN" pr comment "$pr" --repo "$BUG_PIPELINE_CODE_REPO" --body "$body" 2>/dev/null \
        || _bpgh_log "bpgh_pr_comment: failed commenting on PR #$pr (best-effort)"
    return 0
}

_BPGH_CI_PAGE_SIZE=5    # PRs per GraphQL page; GitHub stops a request at about 10 s (a 10-PR page took 7 s, 2026-11-30)
_BPGH_CI_PR_LIMIT=50    # PRs judged per scan, newest first; drafts count, as with the old gh pr list --limit 50
_BPGH_CI_QUERY='query($owner:String!,$name:String!,$first:Int!,$endCursor:String){'\
'repository(owner:$owner,name:$name){pullRequests(states:OPEN,first:$first,after:$endCursor,'\
'orderBy:{field:CREATED_AT,direction:DESC}){pageInfo{hasNextPage endCursor}'\
'nodes{number headRefName headRefOid isDraft mergeable mergeStateStatus '\
'commits(last:1){nodes{commit{statusCheckRollup{contexts(first:100){pageInfo{hasNextPage} '\
'nodes{__typename ... on CheckRun{name status conclusion startedAt checkSuite{workflowRun{event workflow{name}}}} '\
'... on StatusContext{context state}}}}}}}}}}}'
# Slurped pages in. Out, per non-draft PR among the first $limit: NUM, BRANCH, SHA, "mergeable<TAB>mergeStateStatus"
# (empty when both are null), 1 if contexts stopped at 100 else 0, "STATE name" lines joined by \x1e. Fields joined
# by \x1f. STATE, name, dedupe and order follow gh pr checks v2.105.0 (pkg/cmd/pr/checks/aggregate.go).
_BPGH_CI_ROLLUP_JQ='
def st: if (.state // "") != "" then .state
    elif .status == "COMPLETED" then (.conclusion // "")
    else (.status // "") end;
def nm: if (.name // "") != "" then .name else (.context // "") end;
def runkey: "\(nm)\u001f\(.checkSuite.workflowRun.workflow.name // "")\u001f\(.checkSuite.workflowRun.event // "")";
def firstby(f): reduce .[] as $c ({seen: {}, out: []};
    ($c | f) as $k | if .seen[$k] then . else (.seen[$k] = true | .out += [$c]) end) | .out;
if length == 0 or any(.[]; has("errors")) then error("no pages, or GraphQL errors") else . end
| [.[].data.repository.pullRequests.nodes[]] | .[:$limit][]
| select(.isDraft == false)   # drafts count toward the bound
| (.commits.nodes[0].commit.statusCheckRollup.contexts // {}) as $ctx
| ($ctx.nodes // []) as $r
| ($r | map(select(.__typename != "StatusContext")) | sort_by(.startedAt // "") | reverse | firstby(runkey)) as $runs
| ($r | map(select(.__typename == "StatusContext")) | firstby(.context // "")) as $ctxs
| (.mergeable // "") as $m | (.mergeStateStatus // "") as $s
| [(.number | tostring), (.headRefName // ""), (.headRefOid // ""),
   (if $m == "" and $s == "" then "" else "\($m)\t\($s)" end),
   (if $ctx.pageInfo.hasNextPage == true then "1" else "0" end),
   ([$runs[], $ctxs[]] | map("\(st) \(nm)") | join("\u001e"))]
| join("\u001f")'

# _bpgh_ci_verdict NUM BRANCH SHA CHECKS: print the PR row when CHECKS ("STATE name" lines) are settled and
# red. Any check in PENDING, QUEUED, IN_PROGRESS, WAITING, REQUESTED or EXPECTED (human-signoff aside)
# leaves the PR unsettled; other states, STALE and unknown ones included, do not.
_bpgh_ci_verdict() {
    local num="$1" branch="$2" sha="$3" checks="$4" pending failing
    [ -n "$checks" ] || return 0
    # Exclude human-signoff at shell level (case-insensitive); stub bypasses jq
    checks="$(printf '%s\n' "$checks" | grep -viE 'human.?sign.?off' || true)"
    [ -n "$checks" ] || return 0
    pending="$(grep -c '^PENDING ' <<< "$checks")" || pending=0
    # grep -c prints 0 and exits 1 on no match, so "|| true" keeps the single 0.
    pending="$(printf '%s\n' "$checks" | grep -cE '^(PENDING|QUEUED|IN_PROGRESS|WAITING|REQUESTED|EXPECTED) ' 2>/dev/null || true)"
    if [ "${pending:-0}" -gt 0 ]; then
        _bpgh_log "bpgh_pr_failing_checks: PR #$num has $pending pending check(s) — not settled, skipping"
        return 0
    fi
    failing="$(printf '%s\n' "$checks" | sed -n 's/^FAILURE //p' | paste -sd, -)"
    [ -n "$failing" ] || return 0
    printf '%s %s %s %s\n' "$num" "$branch" "$sha" "$failing"
}

# bpgh_pr_failing_checks — emit one line per open, non-draft PR with settled red checks.
# One gh api graphql --paginate call reads every open PR's merge state and latest-commit check contexts;
# a PR whose contexts stopped at 100 is re-read with gh pr checks. Any gh, GraphQL or parse failure prints nothing.
# Returns 0 when the scan ran (rows or none). Returns 2 when it could not read GitHub:
# gh not resolvable, the graphql read failed or did not parse, or no listed PR had a merge
# state. gh's own graphql error text is left on stderr so the caller can log it.
bpgh_pr_failing_checks() {
    [ -n "${BUG_PIPELINE_CODE_REPO:-}" ] || return 0   # scan configured off: not a failure
    command -v "$GH_BIN" >/dev/null 2>&1 || {
        _bpgh_log "bpgh_pr_failing_checks: gh not found ('$GH_BIN'): scan failed"; return 2; }
    local raw rows num branch sha ms more packed checks listed=0 viewed=0
    raw="$("$GH_BIN" api graphql --paginate \
             -f owner="${BUG_PIPELINE_CODE_REPO%%/*}" -f name="${BUG_PIPELINE_CODE_REPO#*/}" \
             -F first="$_BPGH_CI_PAGE_SIZE" -f query="$_BPGH_CI_QUERY")" || {
        _bpgh_log "bpgh_pr_failing_checks: graphql scan failed (best-effort)"; return 2; }
    rows="$(printf '%s\n' "$raw" \
              | jq -rs --argjson limit "$_BPGH_CI_PR_LIMIT" "$_BPGH_CI_ROLLUP_JQ" 2>/dev/null)" || {
        _bpgh_log "bpgh_pr_failing_checks: graphql response parse failed (best-effort)"; return 2; }
    [ -n "$rows" ] || return 0
    while IFS=$'\037' read -r num branch sha ms more packed; do
        [ -n "${num:-}" ] || continue
        listed=$((listed + 1))
        [ -n "$ms" ] && viewed=$((viewed + 1))
        case "$ms" in
          *CONFLICTING*|*DIRTY*|"")  # ci-scan merge-state skip
              _bpgh_log "bpgh_pr_failing_checks: PR #$num merge state '${ms:-unreadable}' — checks unreliable, skipping"
              continue ;;
        esac
        if [ "$more" = 1 ]; then
            _bpgh_log "bpgh_pr_failing_checks: PR #$num has over 100 check contexts, re-reading with gh pr checks"
            checks="$("$GH_BIN" pr checks "$num" --repo "$BUG_PIPELINE_CODE_REPO" \
                        --json name,state --jq '.[] | "\(.state) \(.name)"' 2>/dev/null || true)"
        else
            checks="${packed//$'\036'/$'\n'}"
        fi
        _bpgh_ci_verdict "$num" "$branch" "$sha" "$checks"
    done <<INNER_EOF
$rows
INNER_EOF
    if [ "$listed" -gt 0 ] && [ "$viewed" -eq 0 ]; then
        _bpgh_log "bpgh_pr_failing_checks: no merge state for all $listed listed PR(s): scan failed"
        return 2
    fi
    return 0
}
