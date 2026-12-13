# Shared auto-merge "live hold" predicate — the single source of truth for the
# `/post-plan` Phase 6.5 arming conditions that are derivable from a LIVE PR with
# no post-plan-run-local state. Sourced by both `bin/pr-triage` (cross-PR) and
# `/post-plan` Phase 6.5 (current branch) so the shared logic can never drift.
#
# Usage: source "$(dirname "$0")/lib/pr-armable.sh"
#
# Covers the live-derivable conditions (17: pr_gate_backtest_hold <body>; 18: pr_merge_danger_hold <body>):
#   (1) Manual-Testing clearance   -> pr_manual_testing_clearance <body>
#   (5) golden-snapshot touch      -> pr_golden_hold <files_json>
#       golden-change guard (Meta) -> pr_golden_reason_hold
#   (6) Depends-on merge-order     -> pr_dep_holds <body>
#   (8) UI floor                   -> pr_ui_hold <rest_files_json> <labels_json>  (REST pulls/N/files, not gh pr view)
#   (10) pipeline-authored floor   -> pr_pipeline_authored_hold <labels_json> [head_ref]
#   (11) unresolved review thread  -> pr_unresolved_findings_hold <pr_number>
#   (15) already-red CI checks     -> pr_red_check_hold <pr_number>
#   (22) outcome verdict          -> pr_outcome_hold <pr_number> <head_sha> <rest_files_json>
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
# The frontmatter read of (7) stays run-local.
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

# _PR_MT_FENCE_AWK: awk function mt_fence(line) shared by the two awk programs
# below. A run of 3+ backticks or tildes opens a fence; only the same character
# with a run at least as long, followed by nothing but whitespace, closes it. So
# a ```bash line inside a ~~~ fence is fence content, not a closer. It returns 1
# on an opening or closing fence line and keeps the state in `fence`. Parity:
# armable.py _fence_step. bin/check-pr-manual-testing carries a copy.
_PR_MT_FENCE_AWK='
function mt_fence(line,   s, c, n) {
    if (!match(line, /^[[:space:]]*(```+|~~~+)/)) return 0
    s = substr(line, RSTART, RLENGTH)
    sub(/^[[:space:]]+/, "", s)
    c = substr(s, 1, 1)
    n = length(s)
    if (!fence) { fence = 1; fch = c; flen = n; return 1 }
    if (c == fch && n >= flen && substr(line, RSTART + RLENGTH) ~ /^[[:space:]]*$/) { fence = 0; return 1 }
    return 0
}
'

# _pr_mt_uncomment <body>: the body with every HTML comment block outside a
# ``` / ~~~ fence blanked, one output line per input line. GitHub hides a
# comment block, so a `## ` line or a box inside one must not open, close or
# clear a window. As in GitHub's Markdown, a block opens only on a line that
# starts with `<!--` (up to 3 spaces first) and hides every line through the
# one holding `-->`; an unclosed one hides the rest of the body. A `<!--` later
# in a line, such as one in backticks, hides nothing. Parity: armable.py
# _uncomment_lines. bin/check-pr-manual-testing carries a copy.
_pr_mt_uncomment() {
    printf '%s\n' "$1" | awk "$_PR_MT_FENCE_AWK"'
    {
        if (incom) { if (index($0, "-->")) incom = 0; print ""; next }
        if (mt_fence($0) || fence) { print; next }
        if ($0 ~ /^ ? ? ?<!--/) {
            if (!index(substr($0, index($0, "<!--") + 4), "-->")) incom = 1
            print ""; next
        }
        print
    }'
}

# _pr_mt_window <body>: every `## Manual Testing` window, heading lines kept.
# Fence state (``` / ~~~, see mt_fence) is tracked across the whole body, and `## ` lines
# inside a fence are ignored. Outside a fence, `## Manual Testing` opens a
# window even while one is open, and any other `## ` line closes it. So a
# fenced `## Manual Testing` example opens nothing, a fenced `## rerun` line
# does not hide the rows after it, and a second heading cannot hide its rows.
# bin/check-pr-manual-testing carries the same awk program; keep them equal.
_pr_mt_window() {
    _pr_mt_uncomment "$1" | awk "$_PR_MT_FENCE_AWK"'
        mt_fence($0) { if (win) print; next }
        !fence && /^## Manual Testing/ { win = 1; print; next }
        !fence && /^## / { win = 0; next }
        win'
}

# _pr_mt_ticked_rows <content>: count of harness-shaped ticked rows
# (`- [x] **<id>** ...`, column 0) outside ``` / ~~~ fences.
_pr_mt_ticked_rows() {
    printf '%s\n' "$1" | awk "$_PR_MT_FENCE_AWK"'
        mt_fence($0) { next }
        fence { next }
        /^- \[x\] \*\*[^*]+\*\*/ { n++ }
        END { print n + 0 }'
}

# pr_manual_testing_clearance <body> [changed_files]
#   The fail-closed positive-clearance axis (Phase 6.5 condition (1), mechanized).
#   Echoes exactly one of:
#     CLEARED  — a `## Manual Testing` section exists, carries no unchecked box,
#                and holds either at least one unfenced `- [x] **<id>**` row or
#                the sentinel `No manual testing needed` (case-insensitive; the
#                tail clause must permit it). This is the positive "post-plan
#                evaluated and cleared this" signal.
#     HELD     — any unchecked box (`- [ ]`, `* [ ]`, `+ [ ]`, `1. [ ]`, `1) [ ]`,
#                also behind `>` quote markers) anywhere in the section (it outranks
#                both the ticked rows and the sentinel); a section with neither
#                a ticked row nor the sentinel; and a sentinel whose tail names
#                an explicit type whose matching file is absent from
#                <changed_files> (AND semantics, see tail-clause) when no row
#                is ticked.
#     UNKNOWN  — there is NO `## Manual Testing` section at all (a hand-made PR,
#                or one post-plan never processed) -> NOT auto-armable.
#   The sentinel prefix `No manual testing needed` covers both the template-
#   generated suffix ("...automated tests") and any historical PR that used the
#   old wording ("...unit and E2E tests"); the tail-clause check (second param)
#   uses AND semantics: each named type must have a matching file; any absent
#   type holds. Type-agnostic wording ("automated tests") always clears.
#   Only the first word is printed; `_pr_mt_classify` also carries the cause
#   (`HELD unchecked|no-rows|tail-clause`) for pr_manual_testing_hold_reason.
pr_manual_testing_clearance() {
    local verdict
    verdict="$(_pr_mt_classify "$@")"
    echo "${verdict%% *}"
}

# pr_manual_testing_hold_reason <body> [changed_files]
#   Echoes one line naming why pr_manual_testing_clearance says HELD, and
#   nothing for CLEARED or UNKNOWN. Both read _pr_mt_classify, so they agree.
pr_manual_testing_hold_reason() {
    case "$(_pr_mt_classify "$@")" in
        "HELD unchecked")   echo "manual-testing rows unticked" ;;
        "HELD no-rows")     echo "manual-testing section has no sentinel and no ticked rows" ;;
        "HELD tail-clause") echo "manual-testing sentinel names a test type the diff lacks" ;;
    esac
    return 0
}

_pr_mt_classify() {
    local body="$1"
    local changed_files="${2:-}"
    local section content sentinel_line tail
    section=$(_pr_mt_window "$body")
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
    if grep -qE '^[[:space:]]*(>[[:space:]]*)*([-*+]|[0-9]+[.)])[[:space:]]+\[ \]' <<< "$content"; then
        echo "HELD unchecked"
        return
    fi
    # All-ticked clear (backlog#2332; parity with armable.py all_rows_ticked).
    # The guard above already returned on any unchecked box, fenced or not, so
    # one unfenced harness-shaped ticked row clears with or without the
    # sentinel. Bare `- [x] foo` bullets never count (unrelated ticked bullets
    # appear in real bodies), and neither does a row inside a ``` or ~~~ fence.
    if [ "$(_pr_mt_ticked_rows "$content")" -gt 0 ]; then
        echo "CLEARED"
        return
    fi
    if ! grep -qiE '^[[:space:]]*No manual testing needed' <<< "$content"; then
        echo "HELD no-rows"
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
        echo "HELD tail-clause"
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

# pr_ui_hold <files_json> <labels_json>
#   Phase 6.5 condition (8), the UI floor. A PR whose changed paths touch the UI
#   (bin/lib/ui-change-classifier.sh --paths) holds for human sign-off UNLESS the
#   `human-approved` label is already applied (the label flips it). Echoes
#   `ui-awaiting-signoff` when held, nothing otherwise, and
#   `ui-classifier-error` when the classifier cannot decide (fail closed).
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
    fi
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
#   <verdict_word> is the slim seat's terminal word (READY or NOT READY; run-local
#   state the caller supplies). Only READY qualifies. Empty reads as <none>.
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

# pr_golden_reason_hold <files_json> <body>
#   Meta checks golden-change guard. Echoes `golden-change-reason-missing` when
#   pr_golden_hold reports a golden/capture change and the body has no
#   start-anchored `Golden-change: <reason of 10+ chars>` line. Always returns 0.
pr_golden_reason_hold() {
    local files_json="$1" body="$2" g
    g="$(pr_golden_hold "$files_json")"  # files-json-ok: callers pass the REST pulls/N/files list
    [ -z "$g" ] && return 0
    printf '%s\n' "$body" \
        | grep -qiE '^[[:space:]]*golden-change:[[:space:]]*[^[:space:]].{9,}' \
        && return 0
    echo "golden-change-reason-missing"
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
pr_pipeline_authored_hold() {
    local labels_json="$1"
    local head_ref="${2:-}"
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
    printf '%s\n' "$axes"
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
            | capture("\\A<!-- label: [a-z-]+ -->\\r?\\n<!-- score: (?<s>[0-9]+) -->") // null)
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

# pr_outcome_hold <pr_number> <head_sha> <rest_files_json>
#   Phase 6.5 condition (22), outcome verdict (ADR-0336). Echoes the verdict state
#   (missing, stale, broken, could-not-check, garbled) when a behavior diff lacks a
#   Works verdict on <head_sha>. Echoes nothing when the diff is docs-only or the
#   verdict is Works. FAIL-CLOSED: an unreadable file list, a failed `needs` call or
#   an empty state echoes a hold token. OUTCOME_VERDICT_BIN overrides the wrapper
#   path; an empty value falls back to bin/outcome-verdict through `:-`.
#   Returns 0 on every path, like pr_red_check_hold.
pr_outcome_hold() {
    local pr="$1" head="$2" files_json="$3"
    local bin paths rc=0 state
    bin="${OUTCOME_VERDICT_BIN:-$(dirname "${BASH_SOURCE[0]}")/../outcome-verdict}"
    # A rename lists its old path too: moving a behavior file into an exempt path
    # still changes behavior (the Python changed_files reads both names).
    if ! paths="$(jq -r '.[] | .filename, (.previous_filename // empty)' <<< "$files_json" 2>/dev/null)" \
        || [ -z "$paths" ]; then
        echo "files-unreadable"
        return 0
    fi
    # shellcheck disable=SC2086
    "$bin" needs $paths >/dev/null 2>&1 || rc=$?
    if [ "$rc" -eq 3 ]; then
        return 0
    fi
    if [ "$rc" -ne 0 ]; then
        echo "needs-failed"
        return 0
    fi
    state="$("$bin" state --pr "$pr" --head "$head" 2>/dev/null)" || true
    state="$(printf '%s' "$state" | tr -d '[:space:]')"
    if [ "$state" != "works" ]; then
        echo "${state:-missing}"
    fi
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
