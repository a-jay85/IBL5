# Shared auto-merge "live hold" predicate — the single source of truth for the
# `/post-plan` Phase 6.5 arming conditions that are derivable from a LIVE PR with
# no post-plan-run-local state. Sourced by both `bin/pr-triage` (cross-PR) and
# `/post-plan` Phase 6.5 (current branch) so the shared logic can never drift.
#
# Usage: source "$(dirname "$0")/lib/pr-armable.sh"
#
# Covers the live-derivable conditions (17: pr_gate_backtest_hold <body>; 18: pr_merge_danger_hold <body>; 20: pr_removed_guards_hold <body> [<flagged_keys>]):
#   (1) Manual-Testing clearance   -> pr_manual_testing_clearance <body>
#   (5) golden-snapshot touch      -> pr_golden_hold <files_json>
#   (6) Depends-on merge-order     -> pr_dep_holds <body>
#   (8) UI floor                   -> pr_ui_hold <rest_files_json> <labels_json>  (REST pulls/N/files, not gh pr view)
#        ui-awaiting-signoff, or ci-awaiting-signoff for a CI definition change;
#        pass labels through pr_owner_labels so only the owner's label counts
#   (7, approval) owner approval  -> pr_owner_approval_hold / pr_owner_approval_live_hold
#   (10) pipeline-authored floor   -> pr_pipeline_authored_hold <labels_json> [head_ref]
#   (11) unresolved review thread  -> pr_unresolved_findings_hold <pr_number>
#   (15) already-red CI checks     -> pr_red_check_hold <pr_number>
#   (7, docs-only-ready) docs-refresh  -> pr_docs_refresh_hold <head_ref> <files_json> <md_state> <verdict>
#        demoted to a warning when  -> pr_aggregator_required  (reads master protection)
#
# Conditions (2) review>=80, (3) MISSING-tests, (4) Phase-5 local verify, (7)
# frontmatter read (the clause evaluation behind `auto_merge: docs-only-ready`
# lives here as pr_docs_refresh_hold), (9) realized-diff verdict are
# deliberately NOT here:
# they are knowable only from a post-plan run's local state (/tmp, the local plan
# file, the realized diff) and cannot be evaluated for an arbitrary PR. Callers
# fail CLOSED on them — a PR is only ARMABLE with a POSITIVE clearance signal
# (pr_manual_testing_clearance == CLEARED), never the mere absence of holds.
# The frontmatter read of (7) stays run-local; the owner-approval half of (7),
# a human-approved label bound to the current diff, lives here.
# (11) is NOT a duplicate of (2): (2) scores findings produced by the current
# post-plan run; (11) reads live GitHub thread state, catching findings left
# unresolved by an earlier run or by a standalone /pr-review or /security-audit.
#
# This file is SOURCED, not executed: no `set -euo pipefail` at file scope.
#
# Test seam: GH_CMD (default `gh`) is a single-token command (a path to a shim in
# tests) invoked as `"$GH_CMD" pr view ...` or `"$GH_CMD" pr checks ...`.
# pr_dep_holds, pr_unresolved_findings_hold, and pr_red_check_hold all touch it.
# pr_aggregator_required also touches GH_CMD via "$GH_CMD" api repos/$REPO_SLUG/branches/master.
# REPO_SLUG (default `a-jay85/IBL5`) is the second seam, consumed only by
# pr_unresolved_findings_hold's GraphQL call; it is the same seam name
# bin/lib/post-review-findings.sh already uses.

GH_CMD="${GH_CMD:-gh}"
REPO_SLUG="${REPO_SLUG:-a-jay85/IBL5}"

# The aggregator context name. bin/check-composite-contracts A2 pins this literal to
# the --context= of .github/workflows/all-checks-settled.yml and to armable.py.
# It is a commit status on the PR head, so condition (15) still reads protection
# contexts, never check-runs.
PR_ARMABLE_AGGREGATOR_CONTEXT='All checks settled'

# pr_manual_testing_clearance <body>
#   The fail-closed positive-clearance axis (Phase 6.5 condition (1), mechanized).
#   Echoes exactly one of:
#     CLEARED  — a `## Manual Testing` section exists AND its body matches
#                `No manual testing needed` (case-insensitive). This is the
#                positive "post-plan evaluated and cleared this" signal.
#     HELD     — a `## Manual Testing` section exists but is NOT the sentinel
#                (it carries real manual rows) -> a human must review. Also HELD
#                when the section carries an UNCHECKED `- [ ]` row even if the
#                sentinel is also present (the row outranks it); and when the
#                sentinel names an explicit type whose matching file is absent
#                from <changed_files> (AND semantics, see tail-clause).
#     UNKNOWN  — there is NO `## Manual Testing` section at all (a hand-made PR,
#                or one post-plan never processed) -> NOT auto-armable.
#   The sentinel prefix `No manual testing needed` covers both the template-
#   generated suffix ("...automated tests") and any historical PR that used the
#   old wording ("...unit and E2E tests"); the tail-clause check (second param)
#   uses AND semantics: each named type must have a matching file; any absent
#   type holds. Type-agnostic wording ("automated tests") always clears.
pr_manual_testing_clearance() {
    local body="$1"
    local changed_files="${2:-}"
    local section content sentinel_line tail
    section=$(printf '%s\n' "$body" | sed -n '/^## Manual Testing/,/^## /p')
    if [ -z "$section" ]; then
        echo "UNKNOWN"
        return
    fi
    # Drop the heading line; inspect the remaining content for the sentinel.
    content=$(printf '%s\n' "$section" | sed '1d')
    # An UNCHECKED box is an outstanding manual step, and it outranks the
    # sentinel: a section carrying both must HOLD, never clear. Without this the
    # sentinel grep below wins on a mixed section and arms auto-merge on a PR
    # with real manual work left. The window is markdown-bounded at the next
    # `## ` heading only when one exists — the LAST section runs to EOF — so a
    # sentinel-looking line in a trailing machine footer lands inside the window
    # of a checkbox-bearing section. Hardening: 0 occurrences across the most
    # recent 200 PR bodies (`gh pr list --state all --limit 200`, 2026-09-07).
    #
    # Deliberately NOT `[[ x]]`: a CHECKED `- [x]` row is completed evidence and
    # legitimately co-occurs with the sentinel ("no manual testing needed" +
    # "- [x] bin/test-check-pr-manual-testing — 19/19 PASS"). Holding on those would block correct
    # PRs. bin/check-pr-manual-testing's shape regex conflates the two on
    # purpose (both shapes are well-formed); this clearance axis must not.
    if grep -qE '^[[:space:]]*- \[ \]' <<< "$content"; then
        echo "HELD"
        return
    fi
    if ! grep -qiE '^[[:space:]]*No manual testing needed' <<< "$content"; then
        echo "HELD"
        return
    fi
    # Sentinel found. Skip tail-clause check when no changed-file list provided.
    if [ -z "$changed_files" ]; then
        echo "CLEARED"
        return
    fi
    # Extract the sentinel line and strip the prefix to isolate the tail clause.
    sentinel_line=$(printf '%s\n' "$content" \
        | grep -iE '^[[:space:]]*No manual testing needed' | head -1)
    tail=$(printf '%s' "$sentinel_line" \
        | sed 's/^[[:space:]]*[Nn]o manual testing needed[[:space:]]*[—–-]*[[:space:]]*//')
    # Keyword → required changed-file pattern table (case-insensitive, \b word boundary).
    # AND semantics: each named type must have a matching file; any absent type holds.
    local held=0
    if grep -qiE '\b(e2e|playwright)\b' <<< "$tail"; then
        if ! grep -qE '^ibl5/tests/e2e/.*\.spec\.ts$' <<< "$changed_files"; then
            held=1
        fi
    fi
    if grep -qiE '\b(unit|phpunit)\b' <<< "$tail"; then
        if ! grep -qE '^ibl5/tests/.*Test\.php$' <<< "$changed_files"; then
            held=1
        fi
    fi
    if grep -qiE '\bintegration\b' <<< "$tail"; then
        if ! grep -qE '^ibl5/tests/DatabaseIntegration/' <<< "$changed_files"; then
            held=1
        fi
    fi
    if [ "$held" -eq 1 ]; then
        echo "HELD"
    else
        echo "CLEARED"
    fi
}

# pr_golden_hold <files_json>
#   Phase 6.5 condition (5), detection only. Reports the raw FACT that the PR's
#   REST file list touches the engine golden snapshot (new or old path); the CALLER applies
#   the mode policy (Phase 6.5: hold only when headless; pr-triage --arm: always
#   hold). Echoes `golden-changed` when present, nothing otherwise.
#   It also covers golden_seeds.sha256 and raw JSB captures, to match classify.py.
#   The trace-pinned clearance lives only in harness.trace_pinned, so pr-triage --arm still holds every golden change for the owner.
#   Pass the REST list: gh api "repos/{o}/{r}/pulls/N/files?per_page=100" --paginate --slurp | jq -c 'add // []'
#   `gh pr view N --json files` drops a rename's old path and caps at 100, so its shape holds.
pr_golden_hold() {
    local files_json="$1"
    # Wrong shape fails closed: not an array, 3000+ entries (the REST cap), an entry
    # with no string .filename (the `gh pr view --json files` .path shape), or a
    # rename with no old path. The existing token keeps every caller's hold logic.
    if ! jq -e 'type == "array" and length < 3000 and all(.[]; (.filename | type) == "string" and (.status != "renamed" or ((.previous_filename // "") != "")))' \
            <<< "$files_json" >/dev/null 2>&1; then
        echo "golden-changed"
        return
    fi
    if jq -e 'any(.[] | (.filename, (.previous_filename // empty)); . == "engine/internal/sim/testdata/golden.json" or . == "engine/internal/sim/testdata/golden_seeds.sha256" or startswith("engine/testdata/jsb-captures/"))' \
            <<< "$files_json" >/dev/null 2>&1; then
        echo "golden-changed"
    fi
}

# pr_owner_approval_hold <base_ref> <head_ref> <comments_json_file> <labels_json>
#   The owner-approval half of condition (7). Echoes nothing when
#   hs_approval_state says match, `approval-<state>` otherwise, and
#   `approval-error` when the classifier lib cannot load (fail closed).
pr_owner_approval_hold() {
    local labels_csv state
    if ! declare -F hs_approval_state >/dev/null; then
        # shellcheck source=bin/lib/human-signoff-classifier.sh
        source "$(dirname "${BASH_SOURCE[0]}")/human-signoff-classifier.sh" 2>/dev/null || true
    fi
    if ! declare -F hs_approval_state >/dev/null; then
        echo approval-error
        return
    fi
    labels_csv=$(printf '%s' "$4" | jq -r '[.[]?.name // empty] | join(",")' 2>/dev/null) || labels_csv=""
    state=$(hs_approval_state "$1" "$2" "$3" "$labels_csv" 2>/dev/null) || true
    case "$state" in
        match) return ;;
        no-label|no-record|mismatch|error) echo "approval-$state" ;;
        *) echo approval-error ;;
    esac
}

# pr_owner_approval_live_hold <pr_number> <head_oid> <base_ref_name> <labels_json>
#   Cross-PR form for bin/pr-triage. Fetches the base branch and
#   refs/pull/N/head, requires FETCH_HEAD to equal <head_oid>, reads REST issue
#   comments through GH_CMD, then calls pr_owner_approval_hold. Any fetch or
#   read failure echoes approval-error. An unlabeled PR returns
#   approval-no-label before any fetch or GH_CMD call.
pr_owner_approval_live_hold() {
    local num="$1" oid="$2" base="$3" labels_json="$4" tmp out
    if ! printf '%s' "$labels_json" | jq -e 'any(.[]?; .name == "human-approved")' >/dev/null 2>&1; then
        echo approval-no-label
        return
    fi
    tmp=$(mktemp -d) || { echo approval-error; return; }
    if ! { git fetch --no-tags --quiet origin "+refs/heads/$base:refs/remotes/origin/$base" \
            && git fetch --no-tags --quiet origin "refs/pull/$num/head" \
            && [ "$(git rev-parse FETCH_HEAD)" = "$oid" ] \
            && "${GH_CMD:-gh}" api --paginate --slurp "repos/${REPO_SLUG:-a-jay85/IBL5}/issues/$num/comments" > "$tmp/pages.json" \
            && jq 'add // []' "$tmp/pages.json" > "$tmp/comments.json"; } 2>/dev/null; then
        rm -rf "$tmp"
        echo approval-error
        return
    fi
    out=$(pr_owner_approval_hold "origin/$base" "$oid" "$tmp/comments.json" "$labels_json")
    rm -rf "$tmp"
    [ -z "$out" ] || printf '%s\n' "$out"
}

# pr_ui_hold <files_json> <labels_json>
#   Phase 6.5 condition (8), the UI floor. A PR whose changed paths touch the UI
#   (bin/lib/ui-change-classifier.sh --paths) holds for human sign-off UNLESS the
#   `human-approved` label is already applied (the label flips it). Echoes
#   `ui-awaiting-signoff` when held, nothing otherwise, and
#   `ui-classifier-error` when the classifier cannot decide (fail closed).
#   A non-UI diff that changes a CI definition path (--ci-paths: a workflow
#   file or a composite action) echoes `ci-awaiting-signoff` (backlog#1958).
#   Callers pass labels through pr_owner_labels first.
#   Pass the REST file list and the `.labels` array. The file list MUST come
#   from the REST API, because only it carries a rename's old path:
#     gh api "repos/{o}/{r}/pulls/N/files?per_page=100" --paginate --slurp | jq -c 'add // []'
#   Each entry has `.filename`, `.status` and, for a rename, `.previous_filename`.
#   `gh pr view N --json files` returns `.path` objects with no old path, so an
#   entry without a string `.filename` fails closed.
pr_ui_hold() {
    local files_json="$1" labels_json="$2" rc=0 n
    if printf '%s' "$labels_json" \
        | jq -e 'any(.[]?; .name == "human-approved")' >/dev/null 2>&1; then
        return  # label flips it — not held
    fi
    # Wrong shape (not an array, or an entry with no string .filename): fail closed.
    if ! jq -e 'type == "array" and all(.[]; (.filename | type) == "string")' \
            <<< "$files_json" >/dev/null 2>&1; then
        echo "ui-classifier-error"
        return
    fi
    # The REST list stops at 3000 files: a full list may hide UI paths.
    n="$(jq -r 'length' <<< "$files_json")"
    if [ "$n" -ge 3000 ]; then
        echo "ui-classifier-error"
        return
    fi
    jq -r '.[] | (.filename, .previous_filename // empty)' <<< "$files_json" \
        | bash "$(dirname "${BASH_SOURCE[0]}")/ui-change-classifier.sh" --paths >/dev/null 2>&1 || rc=$?
    if [ "$rc" -eq 0 ]; then
        echo "ui-awaiting-signoff"
    elif [ "$rc" -ne 1 ]; then
        echo "ui-classifier-error"
    elif jq -e 'any(.[]; .status == "renamed" and ((.previous_filename // "") == ""))' \
            <<< "$files_json" >/dev/null 2>&1; then
        # A rename with no old path cannot be judged: the old path may be UI.
        echo "ui-classifier-error"
    else
        local ci_rc=0
        jq -r '.[] | (.filename, .previous_filename // empty)' <<< "$files_json" \
            | bash "$(dirname "${BASH_SOURCE[0]}")/ui-change-classifier.sh" --ci-paths >/dev/null 2>&1 || ci_rc=$?
        if [ "$ci_rc" -eq 0 ]; then
            echo "ci-awaiting-signoff"
        elif [ "$ci_rc" -ne 1 ]; then
            echo "ui-classifier-error"
        fi
    fi
}

# pr_owner_labels <labels_json> <events_json>: labels with human-approved dropped
# unless the newest labeled event is the owner's. Fail closed (backlog#1958).
pr_owner_labels() {
    local labels="$1" events="$2" tmp ok=0 out
    if ! declare -F hs_owner_label_ok >/dev/null; then
        # shellcheck source=bin/lib/human-signoff-classifier.sh
        source "$(dirname "${BASH_SOURCE[0]}")/human-signoff-classifier.sh" 2>/dev/null || true
    fi
    if declare -F hs_owner_label_ok >/dev/null && tmp=$(mktemp); then
        printf '%s' "$events" > "$tmp"
        if hs_owner_label_ok "$tmp" 2>/dev/null; then ok=1; fi
        rm -f "$tmp"
    fi
    if [ "$ok" = 1 ]; then printf '%s\n' "$labels"; return 0; fi
    if out=$(jq -c '[.[]? | select(.name != "human-approved")]' <<< "$labels" 2>/dev/null); then printf '%s\n' "$out"; else printf '[]\n'; fi
}

# pr_gate_backtest_hold <body>
#   Phase 6.5 condition (17). Mirrors harness/gate_backtest.py parse_gate_backtest_state.
#   No '<!-- gate-backtest:begin -->' line -> prints nothing (not a gate PR).
#   Block present: exactly one '<!-- gate-backtest-state: X -->' line between the
#   markers, X in NOT-APPLICABLE|CLEARED -> prints nothing; X in HELD|UNKNOWN ->
#   prints 'gate-backtest:X'. Zero or 2+ state lines, or no end marker -> prints
#   'gate-backtest:UNKNOWN' (fail-closed).
pr_gate_backtest_hold() {
    local body="$1" line inside=0 seen_begin=0 seen_end=0 n=0 state=""
    while IFS= read -r line; do
        case "$line" in
            '<!-- gate-backtest:begin -->') seen_begin=1; inside=1 ;;
            '<!-- gate-backtest:end -->')   [ "$inside" = 1 ] && seen_end=1; inside=0 ;;
            '<!-- gate-backtest-state: '*' -->')
                if [ "$inside" = 1 ]; then
                    n=$((n + 1)); state="${line#<!-- gate-backtest-state: }"; state="${state% -->}"
                fi ;;
        esac
    done <<EOF
$body
EOF
    [ "$seen_begin" = 0 ] && return 0
    if [ "$seen_end" = 0 ] || [ "$n" != 1 ]; then echo "gate-backtest:UNKNOWN"; return 0; fi
    case "$state" in
        NOT-APPLICABLE|CLEARED) ;;
        HELD|UNKNOWN) echo "gate-backtest:$state" ;;
        *) echo "gate-backtest:UNKNOWN" ;;
    esac
}

# pr_merge_danger_hold <body>
#   Phase 6.5 condition (18). Mirrors harness/merge_danger.py classify_body and FIELD_RE,
#   including the optional ` · Self-governing: yes` segment before Why (any other value, or a
#   segment inside Why, is MALFORMED).
#   Prints nothing for exactly one well-formed line with Door two-way and no segment; otherwise
#   prints merge-danger:ONE-WAY | merge-danger:SELF-GOVERNING | merge-danger:MISSING |
#   merge-danger:MALFORMED (fail-closed). One-way wins when both signals are present.
pr_merge_danger_hold() {
    local body="$1" n well
    n=$(printf '%s\n' "$body" | grep -cE '^\*\*Merge danger:\*\*' || true)
    [ "$n" = 0 ] && { echo "merge-danger:MISSING"; return 0; }
    [ "$n" != 1 ] && { echo "merge-danger:MALFORMED"; return 0; }
    well=$(printf '%s\n' "$body" | grep -E '^\*\*Merge danger:\*\* Door: (one-way|two-way) · Blast radius: (localized|module|site-wide|external)( · Self-governing: yes)? · Why: .{20,}$' || true)
    [ -z "$well" ] && { echo "merge-danger:MALFORMED"; return 0; }
    local md_head="${well%% · Why: *}"
    local md_why="${well#* · Why: }"
    case "$md_why" in *' · Self-governing:'*) echo "merge-danger:MALFORMED"; return 0 ;; esac
    case "$well" in *'Door: one-way'*) echo "merge-danger:ONE-WAY"; return 0 ;; esac
    case "$md_head" in *' · Self-governing: yes') echo "merge-danger:SELF-GOVERNING"; return 0 ;; esac
}

# pr_removed_guards_hold <body> [<flagged_keys>]
#   Phase 6.5 condition (20). Mirrors harness/removed_guards.py classify_body.
#   <flagged_keys> is the newline-separated run-local detector key list; bin/pr-triage omits it.
#   1. Counts the whole-line '<!-- removed-guards:begin -->' / '<!-- removed-guards:end -->' markers.
#   2. No begin and no end marker: prints nothing without keys; with keys, 'removed-guards:UNLISTED:<key>' per key.
#   3. Begin or end count != 1, end before begin, no '- ' bullet, or a bad bullet -> 'removed-guards:MALFORMED' (fail-closed).
#   4. Each bullet whose trimmed reason is empty, a none/n/a/tbd/todo word, or '<...>' -> 'removed-guards:UNFILLED:<key>';
#      any other trimmed reason under 15 chars -> 'removed-guards:UNJUSTIFIED:<key>'.
#      A leading '(harness-written, checker-approved) ' marker is stripped first (HARNESS_MARKER in
#      removed_guards.py), so a marked reason is judged on its own words.
#   5. Each flagged key with no bullet -> 'removed-guards:UNLISTED:<key>', after every UNFILLED or UNJUSTIFIED line.
pr_removed_guards_hold() {
    local body="$1" flagged="${2:-}" line k reason lc nl='
'
    local nb=0 ne=0 order_bad=0 inside=0 nbul=0 bad=0 keys="" out=""
    local bullet_re='^- `([a-z-]+@[^`#[:space:]]+#[0-9a-f]{8})` — Reason: (.*)$'
    local filler_re='^(none|n/?a|tbd|todo|unknown|no reason|-+|\.+)\.?$'
    local placeholder_re='^<.*>$'
    while IFS= read -r line; do
        line="${line%$'\r'}"
        case "$line" in
            '<!-- removed-guards:begin -->') nb=$((nb + 1)); inside=1; continue ;;
            '<!-- removed-guards:end -->')   ne=$((ne + 1)); [ "$nb" = 0 ] && order_bad=1; inside=0; continue ;;
        esac
        [ "$inside" = 1 ] || continue
        case "$line" in
            '- '*)
                nbul=$((nbul + 1))
                if [[ "$line" =~ $bullet_re ]]; then
                    k="${BASH_REMATCH[1]}"; reason="${BASH_REMATCH[2]}"
                    reason="${reason#"${reason%%[![:space:]]*}"}"; reason="${reason%"${reason##*[![:space:]]}"}"
                    reason="${reason#'(harness-written, checker-approved) '}"
                    reason="${reason#"${reason%%[![:space:]]*}"}"
                    if [ "$reason" = '(harness-written, checker-approved)' ]; then reason=""; fi
                    keys="$keys$nl$k"
                    lc=$(printf '%s' "$reason" | tr '[:upper:]' '[:lower:]')
                    if [ -z "$reason" ] || [[ "$lc" =~ $filler_re ]] || [[ "$reason" =~ $placeholder_re ]]; then
                        out="$out${nl}removed-guards:UNFILLED:$k"
                    elif [ "${#reason}" -lt 15 ]; then
                        out="$out${nl}removed-guards:UNJUSTIFIED:$k"
                    fi
                else
                    bad=1
                fi ;;
        esac
    done <<EOF
$body
EOF
    if [ "$nb" = 0 ] && [ "$ne" = 0 ]; then
        while IFS= read -r k; do
            [ -n "$k" ] && echo "removed-guards:UNLISTED:$k"
        done <<EOF
$flagged
EOF
        return 0
    fi
    if [ "$nb" != 1 ] || [ "$ne" != 1 ] || [ "$order_bad" = 1 ] || [ "$nbul" = 0 ] || [ "$bad" = 1 ]; then
        echo "removed-guards:MALFORMED"; return 0
    fi
    while IFS= read -r k; do
        [ -z "$k" ] && continue
        case "$keys$nl" in
            *"$nl$k$nl"*) ;;
            *) out="$out${nl}removed-guards:UNLISTED:$k" ;;
        esac
    done <<EOF
$flagged
EOF
    [ -n "$out" ] && printf '%s\n' "${out#"$nl"}"
    return 0
}

# pr_docs_refresh_path_ok <repo-relative path>
#   True (rc 0) when the path is a documentation file the stale-docs refresh
#   pipeline may auto-merge: a `.md` file under ibl5/docs/, a class README at
#   ibl5/classes/*/README.md, or the root README.md. Everything else (any
#   .claude/ path, bin/, .github/, tests, code, config, a non-.md file under
#   ibl5/docs/) is rc 1. Default-deny: a path has to match the allowlist to pass.
#   Mirrors harness/armable.py docs_refresh_path_ok; the parity test pins both.
pr_docs_refresh_path_ok() {
    case "$1" in
        *.md) ;;
        *) return 1 ;;
    esac
    case "$1" in
        ibl5/docs/*)              return 0 ;;
        ibl5/classes/*/README.md) return 0 ;;
        README.md)                return 0 ;;
        *)                        return 1 ;;
    esac
}

# pr_docs_refresh_rules_date_only <repo-relative path> <diff_file>
#   rc 0 only when <path> is a .md under .claude/rules/ or engine/.claude/rules/
#   AND its section of the unified diff in <diff_file> is one strictly advancing
#   `last_verified:` bump inside the YAML frontmatter. Mirrors harness/armable.py
#   docs_refresh_rules_date_only; checks adapted from bin/docfix-check-veronly
#   check_steering_date_only. Fail-closed (rc 1): empty or unreadable
#   <diff_file>, no section, duplicate section, any header other than
#   `index X..Y 100644` / `--- a/<p>` / `+++ b/<p>`, a hunk not starting at line 1,
#   a second hunk, any non-` `/-/+ body line, a second changed line, a date line
#   outside the frontmatter, a non-date line, an equal or backward date.
pr_docs_refresh_rules_date_only() {
    local path="$1" diff_file="$2" line tag text in_sec=0 seen=0 hunk=0 n=0
    local minus=0 plus=0 prev="" old_line="" new_line="" have_new=0
    local fm_open=0 fm_closed=0 in_fm=0 old_date new_date
    local date_re='^last_verified: [0-9]{4}-[0-9]{2}-[0-9]{2}$'
    local index_re='^index [0-9a-f]+\.\.[0-9a-f]+ 100644$'
    local hunk_re='^@@ -1(,[0-9]+)? \+1(,[0-9]+)? @@'
    case "$path" in
        *.md) ;;
        *) return 1 ;;
    esac
    case "$path" in
        .claude/rules/*|engine/.claude/rules/*) ;;
        *) return 1 ;;
    esac
    { [ -n "$diff_file" ] && [ -r "$diff_file" ]; } || return 1
    while IFS= read -r line || [ -n "$line" ]; do
        case "$line" in
            "diff --git "*)
                if [ "$line" = "diff --git a/$path b/$path" ]; then
                    [ "$seen" -eq 1 ] && return 1
                    in_sec=1; seen=1
                else
                    in_sec=0
                fi
                continue ;;
        esac
        [ "$in_sec" -eq 1 ] || continue
        if [ "$hunk" -eq 0 ]; then
            if [[ "$line" =~ $index_re ]] || [ "$line" = "--- a/$path" ] || [ "$line" = "+++ b/$path" ]; then
                continue
            fi
            [[ "$line" =~ $hunk_re ]] || return 1
            hunk=1; continue
        fi
        tag="${line:0:1}"; text="${line:1}"
        case "$tag" in
            " ")
                if [ "$n" -eq 0 ] && [ "$text" = "---" ]; then fm_open=1
                elif [ "$text" = "---" ]; then fm_closed=1; fi ;;
            "-")
                minus=$(( minus + 1 ))
                if [ "$minus" -eq 1 ]; then
                    old_line="$text"
                    if [ "$fm_open" -eq 1 ] && [ "$fm_closed" -eq 0 ]; then in_fm=1; fi
                fi ;;
            "+")
                plus=$(( plus + 1 ))
                if [ "$prev" = "-" ] && [ "$have_new" -eq 0 ]; then new_line="$text"; have_new=1; fi ;;
            *) return 1 ;;
        esac
        prev="$tag"; n=$(( n + 1 ))
    done < "$diff_file"
    { [ "$seen" -eq 1 ] && [ "$hunk" -eq 1 ]; } || return 1
    if [ "$minus" -ne 1 ] || [ "$plus" -ne 1 ]; then return 1; fi
    [ "$have_new" -eq 1 ] || return 1
    [ "$in_fm" -eq 1 ] || return 1
    { [[ "$old_line" =~ $date_re ]] && [[ "$new_line" =~ $date_re ]]; } || return 1
    old_date="${old_line#last_verified: }"; new_date="${new_line#last_verified: }"
    if [[ ! "$new_date" > "$old_date" ]]; then return 1; fi
    return 0
}

# pr_docs_refresh_hold <head_ref> <files_json> <merge_danger_state> <verdict_word>
#   Phase 6.5 condition (7) when the plan's frontmatter reads
#   `auto_merge: docs-only-ready`. Mirrors harness/armable.py docs_refresh_holds.
#   Prints nothing when every clause passes. Otherwise prints one line per
#   FAILED clause, in this fixed order (fail-closed; the caller holds on any line):
#     docs-refresh:branch:<head_ref>       head ref lacks the docs-stale-refresh- prefix
#     docs-refresh:paths:empty             the PR changed no files at all
#     docs-refresh:paths:<path>            first changed path pr_docs_refresh_path_ok rejects
#     docs-refresh:merge-danger:<STATE>    state is anything other than TWO-WAY
#     docs-refresh:verdict:<word>          selected verdict is anything other than READY
#   <files_json> is the REST pulls/N/files list (same shape pr_golden_hold reads).
#     docs-refresh:paths:bad-shape         the list is not the REST shape (fail closed)
#   <diff_file> (optional 5th arg) is a path to the PR's unified diff (any context
#   width, e.g. `gh pr diff` output). A rules path passes the paths clause only
#   when pr_docs_refresh_rules_date_only accepts it; absent, empty, or unreadable
#   <diff_file> holds every rules path with the same docs-refresh:paths:<path>.
#   <merge_danger_state> is TWO-WAY, or the suffix of pr_merge_danger_hold's
#   output (ONE-WAY | MISSING | MALFORMED); an empty argument reads as MISSING.
#   <verdict_word> is the SELECTED Phase 5.5 verdict (run-local state the caller
#   supplies); READY WITH NOTES does not qualify, by decision. Empty reads as <none>.
pr_docs_refresh_hold() {
    local head_ref="$1" files_json="$2" md_state="$3" verdict="$4" diff_file="${5:-}" paths p bad=""
    case "$head_ref" in
        docs-stale-refresh-*) ;;
        *) echo "docs-refresh:branch:${head_ref:-<empty>}" ;;
    esac
    # `|| true`: jq exits non-zero on malformed JSON; an empty path list holds below.
    # Wrong shape fails closed (same check as pr_golden_hold): gh's .path objects
    # carry no rename old path, so a rename away from a non-docs path would pass.
    local shape_ok=1
    jq -e 'type == "array" and length < 3000 and all(.[]; (.filename | type) == "string" and (.status != "renamed" or ((.previous_filename // "") != "")))' \
        <<< "$files_json" >/dev/null 2>&1 || shape_ok=0
    paths=$(printf '%s' "$files_json" | jq -r '.[]? | (.filename // empty), (.previous_filename // empty)' 2>/dev/null || true)
    if [ "$shape_ok" -eq 0 ]; then
        echo "docs-refresh:paths:bad-shape"
    elif [ -z "$paths" ]; then
        echo "docs-refresh:paths:empty"
    else
        while IFS= read -r p; do
            [ -z "$p" ] && continue
            if ! pr_docs_refresh_path_ok "$p" && ! pr_docs_refresh_rules_date_only "$p" "$diff_file"; then bad="$p"; break; fi
        done <<< "$paths"
        [ -n "$bad" ] && echo "docs-refresh:paths:$bad"
    fi
    [ "$md_state" != "TWO-WAY" ] && echo "docs-refresh:merge-danger:${md_state:-MISSING}"
    verdict=$(printf '%s' "$verdict" | sed -E 's/^[[:space:]]+//; s/[[:space:]]+$//')
    [ "$verdict" != "READY" ] && echo "docs-refresh:verdict:${verdict:-<none>}"
    # REQUIRED for the same reason pr_dep_holds documents: the `[ ... ] && echo`
    # above is the last command, so a passing verdict leaves rc 1 and a
    # `set -euo pipefail` caller would abort on the qualifying PR.
    return 0
}

# pr_dep_holds <body>
#   Phase 6.5 condition (6), merge-order. For each anchored `Depends-on: #N` line
#   (start-of-line only, so an inline prose mention of the marker is ignored),
#   query the predecessor's state and echo `depends-on:#N` for any that is not
#   yet MERGED. `while read` (not a `for` loop) splits per-line in bash AND zsh.
pr_dep_holds() {
    local body="$1" nums d st
    # `|| true`: grep exits 1 on no-match, which would abort a `set -o pipefail`
    # caller (this file is sourced into one) when the result is captured.
    nums=$(printf '%s\n' "$body" \
        | grep -iE '^[[:space:]]*depends-on:' \
        | grep -oE '[0-9]+' || true)
    [ -z "$nums" ] && return 0
    printf '%s\n' "$nums" | while read -r d; do
        st=$("$GH_CMD" pr view "$d" --json state 2>/dev/null | jq -r '.state // empty')
        [ "$st" != "MERGED" ] && echo "depends-on:#$d"
    done
    # REQUIRED, same reason as pr_unresolved_findings_hold's: the `[ ... ] && echo`
    # above is the LAST command in the `while` body, so a predecessor that IS merged
    # makes the test false -> body rc 1 -> while rc 1 -> pipeline rc 1 -> function
    # rc 1. bin/pr-triage captures this as `deps="$(pr_dep_holds ... | tr ...)"` under
    # `set -euo pipefail`, so without this line the whole report ABORTS silently on
    # the first PR whose Depends-on: predecessor has already merged — no stderr, a
    # truncated table that looks complete. Observed live: 5 of 30 PRs reported.
    return 0
}

# pr_pipeline_authored_hold <labels_json> [head_ref]
#   Phase 6.5 condition (10), the two-axis pipeline floor. Holds any PR opened by
#   the Discord bug/feature pipeline from auto-merge, unconditionally. Two
#   independent axes — either can hold:
#
#   Axis 1 (label): echoes `pipeline-authored` when the `.labels` array contains
#     the `pipeline-authored` label. Pass the `.labels` array, e.g.
#     `gh pr view N --json labels --jq '.labels'`.
#
#   Axis 2 (branch name): echoes `pipeline-branch` when head_ref is non-empty and
#     matches `^bug-[0-9]+(-|$)`. This axis exists because the `pipeline-authored`
#     label is applied by reconcile_pr_open_rows() in bin/bug-pipeline-tick on a
#     LATER cron tick than ship_via_cron() which arms auto-merge — so at arming
#     time the PR is unlabeled and label-alone cannot hold it. The branch name is
#     deterministic (from bug_slug() in bin/bug-pipeline-tick: `bug-<id>-<desc>`
#     or bare `bug-<id>`). The digit anchor (`[0-9]+`) is load-bearing: the human
#     branch `bug-pipeline-reproduce-gate` must NOT be caught by this predicate.
#
#   UNCONDITIONAL: unlike pr_ui_hold there is NO override label; a pipeline PR
#   ALWAYS holds for a human merge regardless of commit type.
#   head_ref is optional — an absent/empty second arg behaves exactly as today
#   (backward compatible; use ${2:-} to avoid an unbound-variable error).
#
#   Second-reviewer clear (twin of armable.second_review_candidates for condition 10):
#   optional args 3 to 5 are verdict_file, current_tree, files_file (one changed path per
#   line). A fired axis stays silent only when pr_second_review_clears_10 passes. Any missing
#   arg keeps the hold, so every two-arg caller behaves as before.
pr_pipeline_authored_hold() {
    local labels_json="$1"
    local head_ref="${2:-}"
    local verdict_file="${3:-}"
    local current_tree="${4:-}"
    local files_file="${5:-}"
    local axes=""
    if printf '%s' "$labels_json" \
        | jq -e 'any(.[]?; .name == "pipeline-authored")' >/dev/null 2>&1; then
        axes="pipeline-authored"
    fi
    if [ -n "$head_ref" ] && grep -qE '^bug-[0-9]+(-|$)' <<< "$head_ref"; then
        axes="${axes:+$axes
}pipeline-branch"
    fi
    [ -n "$axes" ] || return 0
    if pr_second_review_clears_10 "$verdict_file" "$current_tree" "$files_file"; then
        return 0
    fi
    printf '%s\n' "$axes"
}

# Copies of armable.UI_PATH_PREFIXES and armable.UI_PATH_SUFFIXES. A parity test pins them.
PR_ARMABLE_UI_PREFIXES=(
    "ibl5/design/"
    "ibl5/themes/"
    "ibl5/templates/"
    "ibl5/jslib/"
    "ibl5/modules/"
    "ibl5/images/"
)
PR_ARMABLE_UI_SUFFIXES=(
    ".css"
    ".js"
    ".html"
    ".twig"
    "View.php"
)

# pr_second_review_clears_10 <verdict_file> <current_tree> <files_file>
#   Returns 0 only for a fresh CLEAN verdict that clears condition 10 on a PR with no UI
#   file. Every other shape returns 1, including any missing arg.
pr_second_review_clears_10() {
    local verdict_file="${1:-}" current_tree="${2:-}" files_file="${3:-}"
    [ -n "$verdict_file" ] && [ -n "$current_tree" ] && [ -n "$files_file" ] || return 1
    [ -f "$verdict_file" ] && [ -f "$files_file" ] || return 1
    local recorded last
    # fidelity.record_reviewed_tree writes the file's last line; read_reviewed_tree parses it.
    recorded="$(awk 'NF { line = $0 } END { print line }' "$verdict_file")"
    [ "$recorded" = "REVIEWED_TREE=$current_tree" ] || return 1
    grep -qE '^REVIEWED_TREE=[0-9a-f]{40}$' <<< "$recorded" || return 1
    last="$(awk 'NF && !/^REVIEWED_TREE=/ { line = $0 } END { print line }' "$verdict_file")"
    [ "$last" = "VERDICT: CLEAN" ] || return 1
    grep -qE '^CLEARS 10: .{10,}$' "$verdict_file" || return 1
    local path entry
    while IFS= read -r path || [ -n "$path" ]; do
        for entry in "${PR_ARMABLE_UI_PREFIXES[@]}"; do
            case "$path" in "$entry"*) return 1 ;; esac
        done
        for entry in "${PR_ARMABLE_UI_SUFFIXES[@]}"; do
            case "$path" in *"$entry") return 1 ;; esac
        done
    done < "$files_file"
    return 0
}

# pr_unresolved_findings_hold <pr_number>
#   Phase 6.5 condition (11), the unresolved-thread floor. EVERY unresolved review
#   thread holds auto-merge: scored (`<!-- score: N -->`, any N), unscored (human or
#   bot prose), outdated, or root-comment-deleted. Author and trust are NOT consulted
#   here; list_trusted_open_threads decides which threads a run may action, and
#   this predicate decides whether the PR may merge. Complements (2), which sees only
#   THIS run's scores: (11) reads live GitHub thread state, so a thread from an
#   earlier run, a standalone /pr-review or /security-audit, or a human question
#   still blocks. Resolved threads NEVER block.
#   FAIL-CLOSED on every error path. Echoes one `unresolved-finding:SCORE` line per
#   scored unresolved thread, `unresolved-finding:-` per unscored one, or one of
#   `unresolved-findings-cap` / `-api-error`, or nothing.
#   History: until 2026-09 only N >= 80 held; the widening is additive.
#   Exception (2026-10): a thread whose FIRST comment begins with
#   `<!-- label: nit -->` or `<!-- label: pre-existing -->` AND whose first-comment
#   author is trusted (a-jay85, a GitHub Bot, or a `[bot]` login) never holds. The
#   marker is written only by the posting code; an untrusted author, a marker not on
#   line 1, or any other label word holds as before. Skipped threads go to stderr.
#   Post-plan Phase 4.5 / 4.5b now disposition trusted nit / pre-existing threads too, so
#   this exemption covers only their residue. bin/pr-triage's OPEN-THREAD bucket names it.
pr_unresolved_findings_hold() {
    local pr="$1"
    local owner="${REPO_SLUG%%/*}" repo="${REPO_SLUG##*/}"
    local raw rc=0
    raw=$("$GH_CMD" api graphql \
        -F owner="$owner" -F repo="$repo" -F pr="$pr" \
        -f query='
        query($owner:String!, $repo:String!, $pr:Int!) {
          repository(owner:$owner, name:$repo) {
            pullRequest(number:$pr) {
              reviewThreads(first:100) {
                nodes {
                  isResolved
                  comments(first:1) { nodes { databaseId body author { login __typename } } }
                }
              }
            }
          }
        }' 2>/dev/null) || rc=$?
    [ "$rc" -ne 0 ] && { echo "unresolved-findings-api-error"; return 0; }
    # GraphQL protocol errors return HTTP 200 with a top-level `errors` array, so a
    # zero exit status alone does NOT mean the payload is usable.
    if printf '%s' "$raw" | jq -e '.errors' >/dev/null 2>&1; then
        echo "unresolved-findings-api-error"; return 0
    fi
    if ! printf '%s' "$raw" \
            | jq -e '.data.repository.pullRequest.reviewThreads.nodes != null' \
            >/dev/null 2>&1; then
        echo "unresolved-findings-api-error"; return 0
    fi
    local count
    count=$(printf '%s' "$raw" \
        | jq '.data.repository.pullRequest.reviewThreads.nodes | length' 2>/dev/null) \
        || { echo "unresolved-findings-api-error"; return 0; }
    # first:100 is unpaginated: a full page means threads 101+ are invisible, so hold.
    [ "$count" -eq 100 ] && { echo "unresolved-findings-cap"; return 0; }
    # A trusted first comment that opens with a nit / pre-existing label marker is
    # non-holding (see header Exception). Shared by the stdout and stderr passes.
    local nonholding_def='
        def nonholding:
            ((.comments.nodes[0].body // "") | test("^<!-- label: (nit|pre-existing) -->")) and
            (((.comments.nodes[0].author.login // "") == "a-jay85")
             or ((.comments.nodes[0].author.__typename // "") == "Bot")
             or ((.comments.nodes[0].author.login // "") | endswith("[bot]")));'
    local findings
    findings=$(printf '%s' "$raw" | jq -r "$nonholding_def"'
        .data.repository.pullRequest.reviewThreads.nodes[]
        | select(.isResolved == false)
        | select(nonholding | not)
        | "unresolved-finding:" +
          (((.comments.nodes[0].body // "")
            | capture("<!-- score: (?<s>[0-9]+) -->") // null)
           | if . == null then "-" else .s end)
    ' 2>/dev/null) || { echo "unresolved-findings-api-error"; return 0; }
    # Skipped threads are logged to stderr only: any stdout line holds.
    printf '%s' "$raw" | jq -r "$nonholding_def"'
        .data.repository.pullRequest.reviewThreads.nodes[]
        | select(.isResolved == false)
        | select(nonholding)
        | "pr_unresolved_findings_hold: non-holding thread "
          + ((.comments.nodes[0].databaseId // "-") | tostring) + " ("
          + ((.comments.nodes[0].body // "") | capture("^<!-- label: (?<l>[a-z-]+) -->").l)
          + ")"
    ' >&2 2>/dev/null || true
    [ -n "$findings" ] && printf '%s\n' "$findings"
    # REQUIRED: without it the clear path returns 1 and aborts bin/pr-triage
    # (set -euo pipefail) on the first clear PR. Every predicate in this file must
    # return 0 on its clear path; pr_dep_holds violated that until 2026-08-22, so
    # treat a trailing bare `[ ... ] && cmd` in any predicate here as a live bug.
    return 0
}

# pr_open_review_threads <pr_number>
#   GitHub's conversation-resolution view of a PR: echoes one `open-thread:<databaseId>`
#   line per review thread with isResolved == false, whatever its label, author, or
#   outdated state. It holds nothing by itself. bin/pr-triage reads it for the
#   OPEN-THREAD bucket. Condition (11) stays in pr_unresolved_findings_hold.
#   FAIL-CLOSED: echoes `open-threads-api-error` on any gh, GraphQL, or jq failure and
#   `open-threads-cap` on a full 100-thread page. Returns 0 on every path.
pr_open_review_threads() {
    local pr="$1"
    local owner="${REPO_SLUG%%/*}" repo="${REPO_SLUG##*/}"
    local raw rc=0
    raw=$("$GH_CMD" api graphql \
        -F owner="$owner" -F repo="$repo" -F pr="$pr" \
        -f query='
        query($owner:String!, $repo:String!, $pr:Int!) {
          repository(owner:$owner, name:$repo) {
            pullRequest(number:$pr) {
              reviewThreads(first:100) {
                nodes {
                  isResolved
                  comments(first:1) { nodes { databaseId body author { login __typename } } }
                }
              }
            }
          }
        }' 2>/dev/null) || rc=$?
    if [ "$rc" -ne 0 ]; then echo "open-threads-api-error"; return 0; fi
    if printf '%s' "$raw" | jq -e '.errors' >/dev/null 2>&1; then
        echo "open-threads-api-error"; return 0
    fi
    if ! printf '%s' "$raw" \
            | jq -e '.data.repository.pullRequest.reviewThreads.nodes != null' \
            >/dev/null 2>&1; then
        echo "open-threads-api-error"; return 0
    fi
    local count
    count=$(printf '%s' "$raw" \
        | jq '.data.repository.pullRequest.reviewThreads.nodes | length' 2>/dev/null) \
        || { echo "open-threads-api-error"; return 0; }
    # first:100 is unpaginated: a full page means threads 101+ are invisible.
    if [ "$count" -eq 100 ]; then echo "open-threads-cap"; return 0; fi
    local open
    open=$(printf '%s' "$raw" | jq -r '
        .data.repository.pullRequest.reviewThreads.nodes[]
        | select(.isResolved == false)
        | "open-thread:" + ((.comments.nodes[0].databaseId // "-") | tostring)
    ' 2>/dev/null) || { echo "open-threads-api-error"; return 0; }
    if [ -n "$open" ]; then printf '%s\n' "$open"; fi
    return 0
}

# pr_red_check_hold <pr_number>
#   Phase 6.5 condition (15), already-red CI check floor. Echoes the name of each
#   check that is already in gh's `fail` bucket on the PR's current head, minus
#   `human-signoff` (which is red-by-design on every feat: PR and is reported by
#   condition (8) instead). Echoes nothing when no qualifying failure is found.
#
#   FAIL-OPEN ON PENDING CHECKS: an empty result means "no failure proven at this
#   moment", never "all checks are green". A check that has not yet reported is
#   invisible to the probe and therefore clears (15). `gh pr checks` exit 8 with
#   only pending rows still returns an empty list. Any `gh` error also returns
#   nothing (fail-open), so a network hiccup at arm time does not block the merge.
#
#   Condition (19) exec-mutations is run-local too (it applies edits in the
#   post-plan worktree), so it has no twin here either.
#   Why (15) lives in this shared predicate while the run-local conflict-resolved
#   hold does not: the conflict-resolved hold's evidence is a run-local flag in a
#   /tmp directory keyed to the current branch, invisible to any other checkout.
#   A red CI check is live-derivable for any PR number, so cross-PR consumers such
#   as bin/pr-triage can call this predicate directly without run-local state.
#
#   EXIT 8 IS THE HOLD CASE, NOT AN ERROR: `gh pr checks` exits 8 precisely when a
#   check is failing, which is the state this predicate exists to detect. Treating
#   any non-zero rc as an error would make this function a no-op in production
#   while still passing a shim-based test that exits 0. Accept 0 and 8; bail only
#   on anything else (1 = no checks reported yet, 2+ = a real gh/auth failure).
#   This mirrors `probe_failed_checks` in tools/postplan-harness/harness/ciwatch.py,
#   which gates on `returncode not in (0, 8)` for the same reason.
#
#   REQUIRED trailing `return 0`: capturing output with `|| rc=$?` and returning 0
#   on the clear path keeps this predicate from aborting a `set -euo pipefail`
#   caller. Every predicate in this file must return 0 on its clear path.
pr_red_check_hold() {
    local pr="$1"
    local raw rc=0
    raw=$("$GH_CMD" pr checks "$pr" --json name,bucket 2>/dev/null) || rc=$?
    # Fail-open on a genuine gh error; rc 8 carries the payload we want.
    if [ "$rc" -ne 0 ] && [ "$rc" -ne 8 ]; then
        return 0
    fi
    printf '%s' "$raw" | jq -r '.[] | select(.bucket == "fail") | select(.name != "human-signoff") | .name' \
        2>/dev/null || true
    return 0
}

# pr_aggregator_required
#   Returns 0 iff master's live branch protection lists $PR_ARMABLE_AGGREGATOR_CONTEXT
#   as a required status check; 1 otherwise. FAIL-CLOSED: any gh error, a missing
#   .protection object, or an empty contexts list returns 1, which keeps condition
#   (15) BLOCKING exactly as before this predicate existed. Uses the public
#   branches endpoint (.protection is populated for the repo owner's token; the
#   .../protection endpoint needs admin and is deliberately not used).
#   Boolean predicate: call it in an `if`, never capture it under set -e.
pr_aggregator_required() {
    local ctxs
    ctxs=$("$GH_CMD" api "repos/$REPO_SLUG/branches/master" \
        --jq '.protection.required_status_checks.contexts[]?' 2>/dev/null) || return 1
    grep -qxF -- "$PR_ARMABLE_AGGREGATOR_CONTEXT" <<< "$ctxs"
}
