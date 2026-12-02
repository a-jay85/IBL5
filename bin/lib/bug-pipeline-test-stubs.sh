#!/usr/bin/env bash
# shellcheck shell=bash
#
# bin/lib/bug-pipeline-test-stubs.sh — shared stub scaffolding for the
# bin/test-bug-pipeline-* harnesses (mirrors the bin/test-adr-check convention:
# temp dir, untracked stub scripts, env seams). NOT a test itself.
#
# Each harness sources this, then per case: bpt_reset; set the actionable set +
# claude/curl/gh stub outputs; bpt_run; assert on the *.log files.

BPT_DRIVER="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/bug-pipeline-tick"

# FAILED / BPT_RC are read by the sourcing harnesses (shellcheck can't see that).
# shellcheck source=bin/lib/harness.sh
. "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/harness.sh"
FAILED=0
bpt_ok()   { h_pass "$1"; }
# shellcheck disable=SC2034  # FAILED consumed by the sourcing harness
bpt_fail() { h_fail "$1"; FAILED=1; }

# bpt_expect_eq <name> <want> <got>
bpt_expect_eq() { if [ "$2" = "$3" ]; then bpt_ok "$1"; else bpt_fail "$1 — want [$2] got [$3]"; fi; }
# bpt_log_has <name> <file> <pattern>
bpt_log_has()   { if grep -qF -- "$3" "$1/$2" 2>/dev/null; then bpt_ok "$4"; else bpt_fail "$4 — '$3' absent from $2"; fi; }
bpt_log_lacks() { if grep -qF -- "$3" "$1/$2" 2>/dev/null; then bpt_fail "$4 — '$3' unexpectedly present in $2"; else bpt_ok "$4"; fi; }
bpt_file_absent() { if [ -e "$1" ]; then bpt_fail "$2 — $1 exists"; else bpt_ok "$2"; fi; }

# bpt_setup — one-time: build the stub tree, export env seams. Sets $STUB (root).
bpt_setup() {
    STUB="$(mktemp -d)"
    mkdir -p "$STUB/bin" "$STUB/scripts" "$STUB/plans"

    # php shim: exec the target script directly (stub .php files are executable bash).
    cat > "$STUB/bin/php" <<'SH'
#!/bin/sh
exec "$@"
SH

    # claude stub: log the call, drop a sentinel, emit whatever the case wrote to claude.out.
    # In STUB_HUNT_MODE it instead impersonates the hunter agent: record the tier (ladder
    # order), optionally emit a usage-limit line, and write a per-tier/default hunt-result.json
    # into the (starved-env cwd) worktree — optionally dirtying a tracked file so the ship path's
    # empty-diff guard sees a real change.
    cat > "$STUB/bin/claude" <<'SH'
#!/usr/bin/env bash
echo "claude $*" >> "$STUB/claude.log"
echo "CLAUDE" >> "$STUB/calls.log"
touch "$STUB/claude.sentinel"
printf '%s\n' "$@" >> "$STUB/claude.args.log"   # one arg per line — lets a case assert --allowedTools '' on the invocation
if [ "${STUB_HUNT_MODE:-0}" = 1 ]; then
    # Parse --model <id> to record ladder order.
    model=""; prev=""
    for a in "$@"; do [ "$prev" = "--model" ] && model="$a"; prev="$a"; done
    echo "$model" >> "$STUB/hunt-models.log"
    # Blanket usage-limit simulation → env-error line, no result written.
    if [ -f "$STUB/envfail-$model" ] || [ -f "$STUB/envfail" ]; then
        echo "API Error: 429 rate_limit_error"; exit 0
    fi
    mkdir -p "$PWD/.bug-pipeline"
    # Verdict source: a SEQUENCE (one token per hunter invocation, for per-attempt control) wins;
    # else per-tier result-<model>.json; else the blanket result.json. Sequence tokens:
    #   fixed | escalate | escalate!(=terminal) | blocked(=usage-limit line, writes no result)
    if [ -f "$STUB/verdicts" ]; then
        idx=$(( $(cat "$STUB/verdict-idx" 2>/dev/null || echo 0) + 1 )); echo "$idx" > "$STUB/verdict-idx"
        tok="$(awk -v n="$idx" 'NR==n{print;exit}' "$STUB/verdicts")"
        case "$tok" in
            blocked) echo "API Error: 429 rate_limit_error"; exit 0 ;;
            *!)      printf '{"verdict":"%s","terminal":true}'  "${tok%!}" > "$PWD/.bug-pipeline/hunt-result.json" ;;
            "")      : ;;   # sequence exhausted (defensive; a well-formed case never exhausts)
            *)       printf '{"verdict":"%s","terminal":false}' "$tok"     > "$PWD/.bug-pipeline/hunt-result.json" ;;
        esac
    elif [ -f "$STUB/result-$model.json" ]; then cp "$STUB/result-$model.json" "$PWD/.bug-pipeline/hunt-result.json"
    elif [ -f "$STUB/result.json" ];        then cp "$STUB/result.json"        "$PWD/.bug-pipeline/hunt-result.json"
    fi
    # Dirty a tracked file so ship_via_cron's empty-diff guard sees a real change.
    [ -f "$STUB/make-dirty" ] && printf 'hunter edit\n' >> "$PWD/hunted.txt"
    exit 0
fi
if [ "${STUB_CI_AUTOFIX_MODE:-0}" = 1 ]; then
    # CI-autofix agent stub: write a preset result to the first matching worktree.
    # STUB_CI_AUTOFIX_RESULT sets the JSON; default = no_change (safe, never pushes).
    result="${STUB_CI_AUTOFIX_RESULT}"
    # Two-step default avoids ${var:-{...}} brace-counting bug: bash closes ${...}
    # at the first unescaped } in the default value, appending a stray } to the result.
    [ -z "$result" ] && result='{"result":"no_change","commit_sha":null,"changes":[],"reason":"stub"}'
    for wt_candidate in "$STUB"/wt/*/; do
        [ -d "$wt_candidate" ] || continue
        mkdir -p "$wt_candidate/.bug-pipeline"
        printf '%s' "$result" > "$wt_candidate/.bug-pipeline/ci-autofix-result.json"
        break
    done
    exit 0
fi
# Simulate a successful /plan run: drop a new plan file into PLANS_DIR.
case "$*" in
  */plan\ *|*"/plan "*) [ "${STUB_MAKE_PLAN:-0}" = 1 ] && : > "$BUG_PIPELINE_PLANS_DIR/new-feature-plan.md" ;;
esac
[ -f "$STUB/claude.out" ] && cat "$STUB/claude.out"
exit "$(cat "$STUB/claude.rc" 2>/dev/null || echo 0)"
SH

    # curl stub: endpoint-aware bot responder; logs every call.
    cat > "$STUB/bin/curl" <<'SH'
#!/usr/bin/env bash
echo "curl $*" >> "$STUB/curl.log"
case "$*" in *post-with-mention*) echo "$*" >> "$STUB/pwm.log"; echo "POST_WITH_MENTION" >> "$STUB/calls.log";; esac
case "$*" in *post-with-mention*) ;; *create-thread*) echo "CREATE_THREAD" >> "$STUB/calls.log";; *post-to-thread*) echo "POST_TO_THREAD" >> "$STUB/calls.log";; *reply-to-message*) echo "REPLY_TO_MESSAGE" >> "$STUB/calls.log";; *get-message*) echo "GET_MESSAGE" >> "$STUB/calls.log";; *mention*) echo "MENTION" >> "$STUB/calls.log";; esac
case "$*" in
  *post-with-mention*)
    [ "${STUB_PWM_FAIL:-0}" = 1 ] && exit 22
    echo '{"ok":true,"target":"'"${STUB_PWM_TARGET:-thread}"'","message_id":"1420000000000000001"}'
    ;;
  *create-thread*)
    if [ "${STUB_CREATE_THREAD_FAIL:-0}" = 1 ]; then
      echo '{}'   # no thread_id key → bot_create_thread's `jq -r '.thread_id // empty'` yields empty
    else
      echo '{"thread_id":"'"${STUB_THREAD_ID:-880000000000000001}"'"}'
    fi
    ;;
  # Default '{}' — .deleted and .content both null — is what keeps every existing
  # harness byte-identical: the tick falls through on its stored original_text.
  *get-message*)
    if [ "${STUB_GET_MESSAGE_DELETED:-0}" = 1 ]; then
      echo '{"content":null,"deleted":true}'
    elif [ -n "${STUB_GET_MESSAGE_CONTENT:-}" ]; then
      jq -nc --arg c "$STUB_GET_MESSAGE_CONTENT" '{content:$c,deleted:false}'
    else
      echo '{}'
    fi
    ;;
  *reply-to-message*)    [ "${STUB_REPLY_FAIL:-0}" = 1 ] && exit 7; echo '{}' ;;
  *post-to-thread*)      [ -n "${STUB_POST_THREAD_FAIL:-}" ] && exit 1; echo '{}' ;;
  *mention*)             echo '{"message_id":"'"${STUB_MESSAGE_ID:-1420098765432109876}"'"}' ;;
  *get-thread-messages*) cat "$STUB/transcript.json" 2>/dev/null || echo '{"messages":[]}' ;;
  *)                     echo '{}' ;;
esac
SH

    # gh stub: log; emit a fake issue URL on create.
    cat > "$STUB/bin/gh" <<'SH'
#!/usr/bin/env bash
echo "gh $*" >> "$STUB/gh.log"
echo "GH $*" >> "$STUB/calls.log"
printf '%s\n' "$@" >> "$STUB/gh.args.log"   # one arg per line — proves title is a single argv element
case "$*" in
  *"repo view"*) if [ "${STUB_REPO_MISSING:-0}" = 1 ]; then echo "GraphQL: Could not resolve to a Repository with the name '${BUG_PIPELINE_ISSUE_REPO}'. (repository)" >&2; exit 1; fi ;;
  *"issue create"*) [ "${GH_FAIL:-0}" = 1 ] && exit 1; echo "https://github.com/${BUG_PIPELINE_ISSUE_REPO}/issues/${STUB_ISSUE_NUMBER:-4242}" ;;
  *"issue view"*stateReason*)
      # Applies the driver's real --jq filter to a fixture, so a hostile title/comment in the
      # fixture proves the filter (not the stub) keeps it out of the tick.
      [ "${GH_FAIL:-0}" = 1 ] && exit 1
      inum=""; filt=""; prev=""
      for a in "$@"; do [ "$prev" = "view" ] && inum="$a"; [ "$prev" = "--jq" ] && filt="$a"; prev="$a"; done
      [ -f "$STUB/gh-issue-$inum.json" ] || exit 1
      jq -r "$filt" "$STUB/gh-issue-$inum.json" ;;
  *"api graphql"*)
      [ "${GH_FAIL:-0}" = 1 ] && exit 1
      # STUB_CI_LIST_FAIL=1: only the CI scan's graphql read fails, with gh-style text on stderr (backlog#2123)
      if [ "${STUB_CI_LIST_FAIL:-0}" = 1 ]; then echo "HTTP 403: API rate limit exceeded (stub)" >&2; exit 1; fi
      if [ -f "$STUB/gh-graphql-ci.json" ]; then cat "$STUB/gh-graphql-ci.json"; exit 0; fi
      while read -r n b s; do   # no raw page set: build one from the legacy fixtures
          [ -n "$n" ] || continue
          cat "$STUB/gh-pr-checks-$n.out" 2>/dev/null | jq -Rsc --arg n "$n" --arg b "$b" --arg s "$s" \
              --arg m "${STUB_MERGEABLE:-MERGEABLE}" --arg ms "${STUB_MERGE_STATE:-CLEAN}" '
            [split("\n")[] | select(length > 0) | capture("^(?<st>[^ ]+) (?<nm>.*)$")] as $l
            | {number: ($n | tonumber), headRefName: $b, headRefOid: $s, isDraft: false, mergeable: $m, mergeStateStatus: $ms,
               commits: {nodes: [{commit: {statusCheckRollup: {contexts: {pageInfo: {hasNextPage: false},
                 nodes: [range(0; $l | length) as $i | $l[$i] as $c | {__typename: "CheckRun", name: $c.nm, status: "COMPLETED",
                   conclusion: $c.st, startedAt: ("2026-01-01T00:" + ("0\(59 - $i)" | .[-2:]) + ":00Z"),
                   checkSuite: {workflowRun: {event: "pull_request", workflow: {name: "CI"}}}}]}}}}]}}'
      done 2>/dev/null < "$STUB/gh-pr-list-ci.out" \
        | jq -sc '{data: {repository: {pullRequests: {pageInfo: {hasNextPage: false, endCursor: null}, nodes: .}}}}'
      ;;
  *"pr list"*)
      [ "${GH_FAIL:-0}" = 1 ] && exit 1
      # Vary output by --head so a case can encode "this head has no PR, but the legacy
      # head does" (PR #1487 cutover). Falls back to the head-agnostic gh-pr-list.out.
      head=""; prev=""
      for a in "$@"; do [ "$prev" = "--head" ] && head="$a"; prev="$a"; done
      if [ -n "$head" ] && [ -f "$STUB/gh-pr-list-$head.out" ]; then
          cat "$STUB/gh-pr-list-$head.out"
      else
          cat "$STUB/gh-pr-list.out" 2>/dev/null || true   # driver's --jq already applied → emit the final value
      fi
      ;;
  *"pr checks"*)
      # CI-autofix: fixture lines are pre-filtered "STATE name" (stub bypasses jq)
      pr_num=""; prev=""
      for a in "$@"; do [ "$prev" = "checks" ] && pr_num="$a"; prev="$a"; done
      cat "$STUB/gh-pr-checks-${pr_num:-0}.out" 2>/dev/null || true ;;
  *"run list"*)
      # CI-autofix log fetch: driver's --jq already applied → emit the bare run id
      [ "${GH_FAIL:-0}" = 1 ] && exit 1
      cat "$STUB/gh-run-list.out" 2>/dev/null || true ;;
  *"run view"*log-failed*)
      [ "${GH_FAIL:-0}" = 1 ] && exit 1
      cat "$STUB/gh-run-log.out" 2>/dev/null || true ;;
  *"pr comment"*)
      # Best-effort — gh.log already records the full call including body; nothing else needed
      : ;;
  *"pr view"*)      [ "${GH_FAIL:-0}" = 1 ] && exit 1; cat "$STUB/gh-pr-view.out" 2>/dev/null || true ;;
  *) [ "${GH_FAIL:-0}" = 1 ] && exit 1; : ;;
esac
SH

    # list-active-conversations.php stub: emit the case's actionable set.
    cat > "$STUB/scripts/list-active-conversations.php" <<'SH'
#!/usr/bin/env bash
echo "DB_NAME=$DB_NAME" >> "$STUB/env.log"
cat "$STUB/actionable.json" 2>/dev/null || echo '[]'
# LIST_ACTIVE_RC seam: same shape as CLAIM_NEXT_RC — a PHP fatal writes to stdout AND exits non-zero.
if [ -n "${LIST_ACTIVE_RC:-}" ] && [ "$LIST_ACTIVE_RC" != "0" ]; then exit "$LIST_ACTIVE_RC"; fi
SH

    # transition.php stub: log args, echo ok (no DB).
    cat > "$STUB/scripts/transition.php" <<'SH'
#!/usr/bin/env bash
echo "transition $*" >> "$STUB/transition.log"
echo "TRANSITION $*" >> "$STUB/calls.log"
echo '{"ok":true}'
SH

    # claim-next.php stub: log args; --resume=<id> reads a distinct file from the default claim
    # (so maybe_hunt's plain claim and resume_blocked_hunt's --resume claim don't collide).
    cat > "$STUB/scripts/claim-next.php" <<'SH'
#!/usr/bin/env bash
echo "claim-next $*" >> "$STUB/claim-next.log"
case "$*" in
  *--resume*) cat "$STUB/claim-next-resume.out" 2>/dev/null || true ;;
  *)          cat "$STUB/claim-next.out"        2>/dev/null || true ;;
esac
# CLAIM_NEXT_RC seam: reproduce a PHP fatal, which prints to BOTH streams and exits non-zero.
if [ -n "${CLAIM_NEXT_RC:-}" ] && [ "$CLAIM_NEXT_RC" != "0" ]; then exit "$CLAIM_NEXT_RC"; fi
SH

    # list-pr-open.php stub: log; emit the case's pr_open rows (default: empty array).
    cat > "$STUB/scripts/list-pr-open.php" <<'SH'
#!/usr/bin/env bash
echo "list-pr-open $*" >> "$STUB/list-pr-open.log"
cat "$STUB/list-pr-open.out" 2>/dev/null || echo '[]'
SH

    # wt-new stub: create the worktree tree ($WT_BASE/<slug>/ibl5) as a real git repo with one
    # committed tracked file, so it starts CLEAN (empty-diff guard testable) and can be dirtied.
    cat > "$STUB/bin/wt-new" <<'SH'
#!/usr/bin/env bash
echo "wt-new $*" >> "$STUB/wt-new.log"
echo "WT_NEW $*" >> "$STUB/calls.log"
[ "${WT_NEW_FAIL:-0}" = 1 ] && exit 1
slug="$1"; root="$BUG_PIPELINE_WT_BASE/$slug"
mkdir -p "$root/ibl5"
git -C "$root" init -q 2>/dev/null
git -C "$root" config user.email t@t; git -C "$root" config user.name t
printf 'base\n' > "$root/ibl5/hunted.txt"
git -C "$root" add -A 2>/dev/null; git -C "$root" commit -qm base 2>/dev/null
exit 0
SH

    # post-plan-now stub: the trusted cron ship trigger — log only (no push).
    cat > "$STUB/bin/post-plan-now" <<'SH'
#!/usr/bin/env bash
echo "post-plan-now $*" >> "$STUB/post-plan-now.log"
echo "POST_PLAN_NOW $*" >> "$STUB/calls.log"
exit 0
SH

    # discord-dm stub: log argv one arg per line and stdin; exit with STUB_DM_RC.
    # Does NOT write to calls.log — dm.args.log / dm.stdin.log are the two seams.
    cat > "$STUB/bin/discord-dm" <<'SH'
#!/usr/bin/env bash
printf '%s\n' "$@" >> "$STUB/dm.args.log"
cat >> "$STUB/dm.stdin.log"
printf '%s\n' '---END---' >> "$STUB/dm.stdin.log"
exit "${STUB_DM_RC:-0}"
SH

    # issue-notice wrapper stubs (Phase 2 CLI): per-issue state lives in $STUB/notices/<n>.state so a
    # claim persists across two tick runs. With no rows.json fixture they are inert (empty list).
    mkdir -p "$STUB/notices"
    cat > "$STUB/notice-lib.sh" <<'SH'
notice_n() { for a in "$@"; do case "$a" in --issue=*) printf '%s' "${a#--issue=}";; esac; done; }
notice_state() { # n -> current state (state file wins over the fixture's .state)
    if [ -f "$STUB/notices/$1.state" ]; then cat "$STUB/notices/$1.state"; return; fi
    jq -r --argjson n "$1" '[.[] | select(.issue_number == $n)][0].state // "pending"' "$STUB/notices/rows.json" 2>/dev/null
}
SH
    cat > "$STUB/scripts/issue-notice-pending.php" <<'SH'
#!/usr/bin/env bash
. "$STUB/notice-lib.sh"
echo "pending $*" >> "$STUB/notice-calls.log"
[ -f "$STUB/notices/rows.json" ] || { echo '[]'; exit 0; }
after=0; limit=25
for a in "$@"; do case "$a" in --after=*) after="${a#--after=}";; --limit=*) limit="${a#--limit=}";; esac; done
out='[]'
while IFS= read -r row; do
    n="$(printf '%s' "$row" | jq -r '.issue_number')"
    [ "$n" -gt "$after" ] || continue
    [ "$(printf '%s' "$out" | jq 'length')" -lt "$limit" ] || break
    [ "$(notice_state "$n")" = pending ] && out="$(printf '%s' "$out" | jq -c --argjson r "$row" '. + [$r | del(.state)]')"
done < <(jq -c 'sort_by(.issue_number) | .[]' "$STUB/notices/rows.json")
printf '%s' "$out"
SH
    cat > "$STUB/scripts/issue-notice-claim.php" <<'SH'
#!/usr/bin/env bash
. "$STUB/notice-lib.sh"
n="$(notice_n "$@")"
echo "claim $n" >> "$STUB/notice-calls.log"
[ -n "${STUB_CLAIM_EMPTY:-}" ] && exit 0
if [ "$(notice_state "$n")" = pending ]; then printf claimed > "$STUB/notices/$n.state"; printf claimed; fi
SH
    cat > "$STUB/scripts/issue-notice-mark.php" <<'SH'
#!/usr/bin/env bash
. "$STUB/notice-lib.sh"
n="$(notice_n "$@")"
echo "mark $*" >> "$STUB/notice-calls.log"
[ "${STUB_MARK_FAIL:-0}" = 1 ] && exit 1
if [ "$(notice_state "$n")" = claimed ]; then
    printf notified > "$STUB/notices/$n.state"
    for a in "$@"; do case "$a" in --reason=*) printf '%s' "${a#--reason=}" > "$STUB/notices/$n.reason";; esac; done
    printf notified
fi
SH
    cat > "$STUB/scripts/issue-notice-release.php" <<'SH'
#!/usr/bin/env bash
. "$STUB/notice-lib.sh"
n="$(notice_n "$@")"
echo "release $n" >> "$STUB/notice-calls.log"
[ "$(notice_state "$n")" = claimed ] || exit 0
a=$(( $(cat "$STUB/notices/$n.attempts" 2>/dev/null || echo 0) + 1 )); echo "$a" > "$STUB/notices/$n.attempts"
if [ "$a" -ge 5 ]; then printf failed > "$STUB/notices/$n.state"; printf failed; else printf pending > "$STUB/notices/$n.state"; printf pending; fi
SH
    cat > "$STUB/scripts/issue-notice-skip.php" <<'SH'
#!/usr/bin/env bash
. "$STUB/notice-lib.sh"
n="$(notice_n "$@")"
echo "skip $n" >> "$STUB/notice-calls.log"
[ "$(notice_state "$n")" = claimed ] && { printf skipped > "$STUB/notices/$n.state"; printf skipped; }
exit 0
SH
    cat > "$STUB/scripts/issue-notice-stale.php" <<'SH'
#!/usr/bin/env bash
cat "$STUB/notices/stale.json" 2>/dev/null || echo '[]'
SH
    cat > "$STUB/scripts/issue-notice-seed.php" <<'SH'
#!/usr/bin/env bash
. "$STUB/notice-lib.sh"
n="$(notice_n "$@")"
[ "$(notice_state "$n")" = pending ] && { printf seeded > "$STUB/notices/$n.state"; printf seeded; }
exit 0
SH
    cat > "$STUB/scripts/issue-notice-upsert.php" <<'SH'
#!/usr/bin/env bash
echo "upsert $*" >> "$STUB/notice-calls.log"
SH

    chmod +x "$STUB"/bin/* "$STUB"/scripts/*.php

    export STUB
    export PHP_BIN="$STUB/bin/php"
    export CLAUDE_BIN="$STUB/bin/claude"
    export CURL_BIN="$STUB/bin/curl"
    export GH_BIN="$STUB/bin/gh"
    export BUG_PIPELINE_DM_BIN="$STUB/bin/discord-dm"
    export BUG_PIPELINE_SCRIPTS_DIR="$STUB/scripts"
    export BUG_PIPELINE_NOTICE_CURSOR="$STUB/notices/cursor"  # bpt_reset clears notices/
    export BUG_PIPELINE_PLANS_DIR="$STUB/plans"
    export BUG_PIPELINE_ISSUE_REPO="test/bugs-fake"
    export BUG_BOT_AUTO_REBUILD=0   # the real tick must never build or restart the live bot; the rebuild cases opt back in
    export BUG_PIPELINE_FILE_ISSUES_ONLY=''  # normal mode; per-case tests set to 1
    export BUG_PIPELINE_APPROVER_ID="770000000000000007"
    export BUG_PIPELINE_IDLE_SECS=100
    export BUG_PIPELINE_BACKOFF_SECS=100
    # Hunter seams (#5b) — point the driver at the stub worktree tooling + tree.
    export BUG_PIPELINE_WT_NEW_BIN="$STUB/bin/wt-new"
    export BUG_PIPELINE_POST_PLAN_NOW_BIN="$STUB/bin/post-plan-now"
    export BUG_PIPELINE_WT_BASE="$STUB/wt"
    export BUG_PIPELINE_HUNT_LOG="$STUB/hunt.log"
    export BUG_PIPELINE_CODE_REPO="test/code-fake"
    mkdir -p "$STUB/wt"
    # ── CI-autofix seams (ADR-0099) ──────────────────────────────────────────────
    # Default DISABLED so the six existing suites (tick/classify/feature/park/issue/hunt)
    # don't emit gh pr list calls. test-bug-pipeline-ci-autofix overrides to 1 after bpt_setup.
    export BUG_PIPELINE_CI_AUTOFIX_ENABLED=0
    export BUG_PIPELINE_CI_AUTOFIX_LEDGER="$STUB/ledger.json"
    export BUG_PIPELINE_CI_AUTOFIX_LOG="$STUB/ci-autofix.log"
    export BUG_PIPELINE_CI_AUTOFIX_LOCK="$STUB/ci-autofix.lock"
    export BUG_PIPELINE_CI_AUTOFIX_IDLE_SECS=1
    export BUG_PIPELINE_CI_AUTOFIX_BACKOFF_SECS=0
    # fake-repo: minimal git repo so ci_wt_for_branch has a real worktree list to walk
    mkdir -p "$STUB/fake-repo"
    git -C "$STUB/fake-repo" init -q 2>/dev/null || true
    git -C "$STUB/fake-repo" config user.email t@t 2>/dev/null || true
    git -C "$STUB/fake-repo" config user.name t 2>/dev/null || true
    printf 'x\n' > "$STUB/fake-repo/f"
    git -C "$STUB/fake-repo" add -A 2>/dev/null || true
    git -C "$STUB/fake-repo" commit -qm base 2>/dev/null || true
    export BUG_PIPELINE_CI_AUTOFIX_WT_REPO="$STUB/fake-repo"
    trap 'rm -rf "$STUB"' EXIT
}

# bpt_reset — clear per-case logs / stub outputs.
bpt_reset() {
    rm -f "$STUB/gh-graphql-ci.json"
    rm -f "$STUB"/*.log "$STUB"/claude.sentinel "$STUB"/claude.out "$STUB"/claude.rc \
          "$STUB"/actionable.json "$STUB"/transcript.json "$STUB"/claim-next.out \
          "$STUB"/claim-next-resume.out "$STUB"/list-pr-open.out "$STUB"/plans/*.md \
          "$STUB"/result*.json "$STUB"/envfail* "$STUB"/make-dirty \
          "$STUB"/verdicts "$STUB"/verdict-idx \
          "$STUB"/gh-pr-list.out "$STUB"/gh-pr-list-*.out "$STUB"/gh-pr-view.out \
          "$STUB"/gh-pr-list-ci.out "$STUB"/gh-pr-checks-*.out \
          "$STUB"/ledger.json "$STUB"/ci-autofix-scan-state* 2>/dev/null
    rm -rf "$STUB"/wt/* 2>/dev/null
    rm -rf "$STUB"/notices "$STUB"/gh-issue-*.json 2>/dev/null
    mkdir -p "$STUB/notices"
    # ci-autofix.lock is a directory (mkdir-based); rm -f silently fails on it
    rm -rf "$STUB"/ci-autofix.lock 2>/dev/null
    # prune worktrees from fake-repo added by ci-autofix wire tests
    git -C "$STUB/fake-repo" worktree prune 2>/dev/null || true
    printf '[]' > "$STUB/actionable.json"
    unset GH_FAIL STUB_THREAD_ID STUB_MESSAGE_ID STUB_ISSUE_NUMBER WT_NEW_FAIL STUB_CREATE_THREAD_FAIL \
          CLAIM_NEXT_RC LIST_ACTIVE_RC \
          STUB_MERGE_STATE STUB_MERGEABLE \
          STUB_DM_RC STUB_POST_THREAD_FAIL STUB_PWM_FAIL STUB_PWM_TARGET STUB_MARK_FAIL STUB_CLAIM_EMPTY \
          BUG_PIPELINE_FILE_ISSUES_ONLY STUB_REPLY_FAIL
}

bpt_set_actionable()  { printf '%s' "$1" > "$STUB/actionable.json"; }
# Wrap a result object in the claude --output-format json envelope.
bpt_set_claude_result() { printf '{"type":"result","is_error":false,"result":%s}' "$(printf '%s' "$1" | jq -Rs .)" > "$STUB/claude.out"; }
bpt_set_claude_raw()    { printf '%s' "$1" > "$STUB/claude.out"; }
bpt_set_claude_rc()     { printf '%s' "$1" > "$STUB/claude.rc"; }
bpt_set_transcript()    { printf '%s' "$1" > "$STUB/transcript.json"; }

# ── Hunter (#5b) per-case setters ─────────────────────────────────────────────
bpt_set_claim()        { printf '%s' "$1" > "$STUB/claim-next.out"; }
bpt_set_resume()       { printf '%s' "$1" > "$STUB/claim-next-resume.out"; }  # --resume=<id> claim
bpt_set_list_pr_open() { printf '%s' "$1" > "$STUB/list-pr-open.out"; }
bpt_set_result()       { printf '%s' "$1" > "$STUB/result.json"; }            # verdict for every tier
bpt_set_result_for()   { printf '%s' "$2" > "$STUB/result-$1.json"; }         # <model> <json>
bpt_set_verdicts()     { printf '%s\n' "$@" > "$STUB/verdicts"; }             # one token per hunter call
bpt_hunt_dirty()       { : > "$STUB/make-dirty"; }                            # ship path sees a real diff
bpt_envfail()          { : > "$STUB/envfail${1:+-$1}"; }                      # [model] usage-limit at a tier
bpt_set_gh_pr_list()   { printf '%s' "$1" > "$STUB/gh-pr-list.out"; }
bpt_set_gh_pr_list_for() { printf '%s' "$2" > "$STUB/gh-pr-list-$1.out"; }   # <head> <value>
bpt_set_gh_pr_view()   { printf '%s' "$1" > "$STUB/gh-pr-view.out"; }
# ── CI-autofix fixture setters ─────────────────────────────────────────────────
# bpt_set_gh_pr_list_ci <lines> — set "NUM BRANCH SHA" lines for headRefOid detection
bpt_set_gh_pr_list_ci()  { printf '%s\n' "$1" > "$STUB/gh-pr-list-ci.out"; }
# bpt_set_gh_graphql_ci <json> — raw gh api graphql --paginate stdout for the CI scan (one JSON document per page)
bpt_set_gh_graphql_ci() { printf '%s\n' "$1" > "$STUB/gh-graphql-ci.json"; }
# bpt_set_gh_pr_checks_for <pr_num> <lines> — pre-filtered "STATE name" lines for a PR
bpt_set_gh_pr_checks_for() { printf '%s\n' "$2" > "$STUB/gh-pr-checks-$1.out"; }
# bpt_set_gh_run_log <run_id> <log_text> — CI-autofix log fetch: the run id `gh run list`
# resolves to, and the body `gh run view --log-failed` returns for it.
bpt_set_gh_run_log() { printf '%s\n' "$1" > "$STUB/gh-run-list.out"; printf '%s\n' "$2" > "$STUB/gh-run-log.out"; }
# bpt_count <name> <want> <file>  — assert a stub log has exactly <want> non-blank lines
# (grep -c prints 0 and exits 1 on no-match, so read its stdout and default empty→0; no `|| echo`).
bpt_count() { local got; got="$(grep -c . "$3" 2>/dev/null)"; bpt_expect_eq "$1" "$2" "${got:-0}"; }

# bpt_run — run the real driver; sets BPT_RC.
# BUG_PIPELINE_PLAN_REVIEW_DRAIN_ENABLED=0 keeps the harness hermetic: the driver's
# plan-review drain hook ssh's to the production bot, and $PATH here still carries the
# real `ssh` (the stub dir is PREPENDED, not substituted). Without the kill switch every
# bpt_run would reach the network. The hook itself is asserted by bin/test-plan-review-seam
# (seam_case_tick_hook), and the drain's own behaviour by that suite's other cases.
# shellcheck disable=SC2034
bpt_run() {
    BUG_PIPELINE_PLAN_REVIEW_DRAIN_ENABLED=0 "$BPT_DRIVER" > "$STUB/tick.out" 2>&1
    BPT_RC=$?
}
