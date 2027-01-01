#!/usr/bin/env bash
# shellcheck shell=bash
# shellcheck disable=SC2016  # backticks in regex patterns are literal chars, not substitution
#
# bin/lib/critical-files.sh — the single canonical parser for a plan's
# `## Critical Files` section.
#
# Usage: source "$(git rev-parse --show-toplevel)/bin/lib/critical-files.sh"
#
# Two consumers must agree on "is this entry exempt from must-appear?":
#   1. bin/check-plan            — gates [C] (counting) and [F] (format)
#   2. tools/postplan-harness/harness/planfile.py (conformance.py reads its parse)
# (1) sources THIS file. The skill's Phase 5.0 block also sourced it until it was retired.
# (2) cannot source shell; it mirrors the three patterns below and is pinned to
# them byte-for-byte by tests/test_planfile.py::test_lib_pattern_sync and
# ::test_lib_abs_prefix_pattern_sync.
#
# Two parse entry points (backlog#1211):
#   cf_parse_section_raw  -- paths exactly as written in the plan. Used ONLY by
#                            bin/check-plan gate [F], which must still see an
#                            absolute path in order to reject it at plan time.
#   cf_parse_section      -- raw output with any /.../IBL5/ or
#                            /.../IBL5-worktrees/<slug>/ prefix stripped, the
#                            same normalisation planfile.py::_normalise_cf_path
#                            applies. Every other consumer (Phase 5.0
#                            conformance, CF_PRINT_ONLY, gate [C] counting)
#                            uses this one, so a legacy plan authored with an
#                            absolute path now matches `git diff --name-only`
#                            at Phase 5.0 instead of holding arming
#                            condition (3) forever.
#
# History: before #927-followup these were three divergent parsers. The two
# unanchored keyword EREs matched their tokens anywhere in the annotation
# PROSE, so `— add the context menu helper` silently exempted a real change
# target (the #923 failure mode). Exemption is now PAREN-SCOPED: parentheses
# are the author's explicit "this is a marker, not a description" signal.

# A Critical Files entry: a list bullet whose first token is a backticked path.
# Leading whitespace is tolerated — bin/check-plan's old `^- ` awk was not, and
# that silent fourth divergence made an indented entry invisible to it alone.
CF_LINE_PATTERN='^[[:space:]]*-[[:space:]]*`'

# Absolute-prefix pattern: everything up to and including the LAST
# /IBL5/ or /IBL5-worktrees/<slug>/ root. Case-sensitive (IBL5 is always caps).
# Mirrors planfile.py _ABS_PREFIX_RE with `(?:` written as `(`; pinned by
# tests/test_planfile.py::test_lib_abs_prefix_pattern_sync.
CF_ABS_PREFIX_ERE='^.*/IBL5(-worktrees/[^/]+)?/'

# cf_normalise_path <path> -> the path with its absolute repo/worktree prefix
# stripped, or unchanged when: it is relative; it is absolute but outside any
# IBL5 root; or stripping would leave an empty string (a bare root directory
# entry). The empty case deliberately diverges from planfile.py, which returns
# "" there: an empty MUST_APPEAR row is skipped by Phase 5.0 (dropping a hold)
# and still counted by gate [C], so the lib keeps the entry as written and
# lets it hold, exactly as it did before #1211.
cf_normalise_path() {
    local stripped
    case "$1" in
        /*) ;;
        *)  printf '%s\n' "$1"; return ;;
    esac
    stripped=$(printf '%s\n' "$1" | sed -E "s#${CF_ABS_PREFIX_ERE}##")
    if [ -z "$stripped" ]; then
        printf '%s\n' "$1"
    else
        printf '%s\n' "$stripped"
    fi
}

# Exempt marker: a parenthesized group whose CONTENTS include a canonical token
# as a WHOLE WORD. Canonical set: reference, read-only, read-only reference,
# verify, verification, template, no-edit, no edit, no-change, no change,
# unchanged, context — plus `conditional`, which is restricted further (below).
# Always applied case-insensitively (grep -iE) so `(Reference)` is exempt.
#
# Two scoping rules, both learned from measuring the 259-plan corpus:
#
#   1. WHOLE WORD. Substring matching exempted declared change targets whose
#      parenthetical merely inflected a token — `(filename references the
#      affected class)` on a `— CHANGE:` entry, `(the referenced file is
#      deleted)` on a `**CHANGE TARGET**` entry. Boundaries are spelled
#      `[^0-9A-Za-z]` rather than `[[:alnum:]]`/`\b`: POSIX classes are absent
#      from Python `re` and `\b` is not portable across BSD/GNU grep, so the
#      literal range keeps this string byte-identical to planfile.py's mirror.
#
#   2. `conditional` MUST BE THE MARKER, not a word in the prose. It only
#      counts when it opens the group and is followed by the close paren or a
#      separator: `(conditional)`, `(conditional — only if …)`. The loose form
#      exempted two real change targets — `(conditional \`AbsFloor\` literal
#      lowering …)` and `(… restructure conditional \`$qdb\` fragments …)` —
#      each the #923 failure mode the conformance check exists to catch.
#      `(conditional Phase 4 only)` is therefore MUST_APPEAR; write
#      `(conditional — Phase 4 only)`.
#
# Measured: vs. the unscoped form these two rules flip exactly 4 of 1578 corpus
# entries, all 4 to the correct verdict, with no other entry changing.
#
# Residual, accepted: a canonical token inside a paren group still exempts even
# when the group is plain prose rather than a marker. Three corpus entries land
# this way — `(edit — status flips…; **change target, not reference**)`,
# `(the auto-merge verification surface)`, `(path template: , per )`. Tightening
# further would need per-token positional rules like `conditional`'s, and these
# three were exempt under the pre-unification rule too, so the change is not a
# regression. Reconsider if a real change target is ever missed this way.
CF_EXEMPT_PATTERN='[(](([^)]*[^0-9A-Za-z])?(reference|read-?only|verif(y|ication)|template|no[- ]edit|no[- ]change|unchanged|context)([^0-9A-Za-z][^)]*)?|conditional([ ]*[-–—:;,][^)]*)?[ ]*)[)]'

# cf_is_exempt <annotation> -> exit 0 exempt, 1 must-appear
cf_is_exempt() {
    printf '%s\n' "$1" | grep -qiE "$CF_EXEMPT_PATTERN"
}

# Gate [CR] support (a-jay85/IBL5-backlog#1830). CF_EXEMPT_PATTERN honors a marker
# only inside parentheses, so an entry written `path`: reference. parses
# MUST_APPEAR, the PR rightly leaves the file alone, and Phase 5.0 holds arming
# condition (3). cf_bare_marker_entries prints the primary path of each
# MUST_APPEAR entry whose annotation LEADS with a bare exempt word followed by a
# separator or end of line. Lead position only: a whole-word match anywhere
# hit 184 entries on the 2026-11-16 corpus (2580 plans, 17610 entries), almost
# all prose such as "consumed unchanged; confirm ...". The lead form hit 15
# entries in 5 plans, every one a real defect. Fences are stripped by
# cf_section. Reads only; never changes how an entry classifies.
CF_BARE_STRIP_PATTERN='^[[:space:]]*-[[:space:]]*(—|–|:|-{1,2})?[[:space:]]*(.*)$'
CF_BARE_LEAD_PATTERN='^(read-?only( reference)?|reference|verif(y|ication)|template|no[- ]edit|no[- ]change|unchanged|context|conditional)([[:space:]]*([:;,.]|—|–|$)|[[:space:]]+-{1,2}([[:space:]]|$))'

cf_bare_marker_entries() {
    local _cf_line _cf_ann _cf_path _cf_nc=0
    shopt -q nocasematch && _cf_nc=1
    shopt -s nocasematch
    while IFS= read -r _cf_line; do
        [[ $_cf_line =~ $CF_LINE_PATTERN ]] || continue
        # Delete every backticked span, as cf_parse_section_raw does for `rest`.
        _cf_ann=$_cf_line
        while [[ $_cf_ann == *'`'*'`'* ]]; do
            _cf_ann=${_cf_ann%%\`*}${_cf_ann#*\`*\`}
        done
        [[ $_cf_ann =~ $CF_BARE_STRIP_PATTERN ]] && _cf_ann=${BASH_REMATCH[2]}
        [[ $_cf_ann =~ $CF_BARE_LEAD_PATTERN ]] || continue
        cf_is_exempt "$_cf_ann" && continue
        _cf_path=${_cf_line#*\`}
        printf '%s\n' "${_cf_path%%\`*}"
    done < <(cf_section "$1")
    [ "$_cf_nc" -eq 1 ] || shopt -u nocasematch
    return 0
}

# Gate [CR] support, spaced clause (a-jay85/IBL5-backlog#2032, #2133).
# CF_EXEMPT_PATTERN honors only read-?only, so an entry written `path` (read only),
# `path` (anchor 12; read only) or `path`: read only. parses MUST_APPEAR and
# Phase 5.0 holds arming condition (3) with MISSING-FILE.
# cf_spaced_readonly_entries prints the primary path of each MUST_APPEAR entry
# that holds "read only" (any case, any whitespace between the words) as a whole
# clause: opened by "(", a separator (: ; , . em-dash en-dash), a spaced hyphen
# or the list bullet when only the path precedes it,
# and closed by ")", a separator or end of line. Prose such as "(make it read
# only the header)" or "(anchor; read only to confirm X)" never fires, because
# the phrase runs on into more words. An entry whose annotation leads with a
# bare exempt word is left to cf_bare_marker_entries, so it gets one message.
# Measured 2026-11-30 on 4584 plans: no corpus entry newly flagged.
# Reads only; never changes how an entry classifies.
CF_SPACED_RO_PATTERN='(^[[:space:]]*-|[(:;,.]|—|–|[[:space:]]-{1,2})[[:space:]]*read[[:space:]]+only[[:space:]]*([)]|[-:;,.]|—|–|$)'

cf_spaced_readonly_entries() {
    local _cfs_line _cfs_ann _cfs_path _cfs_nc=0
    shopt -q nocasematch && _cfs_nc=1
    shopt -s nocasematch # spaced read only scan
    while IFS= read -r _cfs_line; do
        [[ $_cfs_line =~ $CF_LINE_PATTERN ]] || continue
        # Delete every backticked span, as cf_bare_marker_entries does.
        _cfs_ann=$_cfs_line
        while [[ $_cfs_ann == *'`'*'`'* ]]; do
            _cfs_ann=${_cfs_ann%%\`*}${_cfs_ann#*\`*\`}
        done
        [[ $_cfs_ann =~ $CF_SPACED_RO_PATTERN ]] || continue
        cf_is_exempt "$_cfs_ann" && continue
        # Leave a bare-lead entry to cf_bare_marker_entries: one message per entry.
        [[ $_cfs_ann =~ $CF_BARE_STRIP_PATTERN ]] &&
            [[ ${BASH_REMATCH[2]} =~ $CF_BARE_LEAD_PATTERN ]] && continue # bare clause reports it
        _cfs_path=${_cfs_line#*\`}
        printf '%s\n' "${_cfs_path%%\`*}"
    done < <(cf_section "$1")
    [ "$_cfs_nc" -eq 1 ] || shopt -u nocasematch
    return 0
}

# cf_table_detected <section-text> -> exit 0 when a markdown table row is present
cf_table_detected() {
    printf '%s\n' "$1" | grep -qE '^[[:space:]]*\|'
}

# cf_section_named <planfile> <heading> -> the raw named section body
# Width-aware fence stripping: a fenced block inside the section (or before it)
# is skipped so illustrative examples do not yield phantom entries.
# <heading> is matched as the literal text after `## ` (case-sensitive).
#
# Blockquote fence handling: quote markers (> prefixes) are stripped before the
# backtick run is counted, closing the blindspot where `> ``` ` yielded n=0 and
# never opened a fence.  Blockquote fence state (bq_fence / bq_fence_len) is
# deliberately CONFINED and not shared with in_fence: any non->-prefixed line
# (including the blank line that ends a CommonMark blockquote) resets bq state,
# so an unclosed quoted fence cannot swallow the rest of the plan.  Merging the
# two would fail OPEN — one stray `> ``` ` would set in_fence=1, and the blank
# line ending the blockquote would never close it.  This is class consistency
# with bin/check-plan-staleness (PR #1809), not a fix for a live breakage:
# every consumer is ^-anchored, so a >-prefixed line can never satisfy
# CF_LINE_PATTERN or any other downstream pattern today.
cf_section_named() {
    awk -v want="$2" '
        BEGIN { in_fence = 0; fence_len = 0; bq_fence = 0; bq_fence_len = 0 }
        {
            line = $0
            sub(/^[[:space:]]*/, "", line)
            is_bq = (substr(line, 1, 1) == ">")
            if (!is_bq) { bq_fence = 0; bq_fence_len = 0 }
            if (is_bq && !in_fence) {
                sub(/^([[:space:]]*>)+[[:space:]]*/, "", line)
                n = 0
                while (substr(line, n + 1, 1) == "`") n++
                if (n >= 3) {
                    if (!bq_fence) { bq_fence = 1; bq_fence_len = n; next }
                    else if (n >= bq_fence_len) { bq_fence = 0; bq_fence_len = 0; next }
                }
                if (bq_fence) next
            } else {
                n = 0
                while (substr(line, n + 1, 1) == "`") n++
                if (n >= 3) {
                    if (!in_fence) { in_fence = 1; fence_len = n; next }
                    else if (n >= fence_len) { in_fence = 0; next }
                }
            }
        }
        in_fence { next }
        $0 ~ ("^##[[:space:]]*" want) { f=1; next }
        /^## / { f=0 }
        f' "$1"
}

# cf_section <planfile> -> the raw `## Critical Files` section body
# Skips fenced code blocks so embedded fixture content with a ## Critical Files
# heading inside a plan's bash block is not parsed as the real section.
#
# Fence tracking is WIDTH-AWARE. bin/check-plan-staleness's simpler
# `/^[[:space:]]*```/ { in_fence = !in_fence }` toggle — which this function
# originally copied — also matches a 4-backtick fence, this repo's convention
# for an outer block wrapping 3-backtick inner ones. Such a block toggles
# parity once instead of twice, so an odd marker count before the heading
# swallows the entire section. Per CommonMark a closing fence must be at least
# as long as the opening one, so we record the opening run length and close
# only on a run >= it. Measured on the 259-plan corpus: this recovers a plan
# whose 11 entries had silently become 0.
#
# An unclosed fence still leaves in_fence set and swallows every later heading,
# yielding an empty section — but this is now DETECTED by cf_fence_unbalanced
# and reported by bin/check-plan gate [F]. It is no longer a silent pass.
cf_section() { cf_section_named "$1" "Critical Files"; }

# cf_fence_unbalanced <planfile> -> exit 0 when a code fence is still open at EOF.
# Width-aware, exactly as cf_section: an opening run records its length and only
# a run at least that long closes it (CommonMark). An unclosed fence makes
# cf_section swallow every later heading, so the Critical Files section silently
# parses to zero entries — bin/check-plan gate [F] reports that rather than
# passing clean. Measured on the 260-plan corpus: exactly 1 plan trips this
# (sonnet-recipe-completeness-lint.md, already shipped), zero false positives.
#
# The blockquote branch is carried for textual parity with cf_section_named (the
# two machines should stay diffable) and cannot change this function's exit code:
# a >-prefixed line yielded n=0 before (> is not stripped by sub(/^[[:space:]]*/))
# and so never touched in_fence.  A quoted fence left unclosed at EOF is still
# reported as balanced (exit non-zero), deliberately — only a document-level
# unclosed fence is the unbalanced condition this gate detects.
# fence-aware: also fails when gate T's reading (bare closer, same character,
# ``` or ~~~) disagrees with the any-run closer below, so every plan that
# passes reads the same under cf_section_named, gate T and gate P.
# A second argument of `legacy` returns master's any-run verdict alone, for the
# check-plan guards that must keep running when only the new reading fails.
cf_fence_unbalanced() {
    awk -v mode="${2:-}" '
        BEGIN { in_fence = 0; fence_len = 0; bq_fence = 0; bq_fence_len = 0 }
        {
            line = $0
            sub(/^[[:space:]]*/, "", line)
            is_bq = (substr(line, 1, 1) == ">")
            if (!is_bq) { bq_fence = 0; bq_fence_len = 0 }
            if (is_bq && !in_fence) {
                sub(/^([[:space:]]*>)+[[:space:]]*/, "", line)
                n = 0
                while (substr(line, n + 1, 1) == "`") n++
                if (n >= 3) {
                    if (!bq_fence) { bq_fence = 1; bq_fence_len = n }
                    else if (n >= bq_fence_len) { bq_fence = 0; bq_fence_len = 0 }
                }
            } else {
                n = 0
                while (substr(line, n + 1, 1) == "`") n++
                if (n >= 3) {
                    if (!in_fence) { in_fence = 1; fence_len = n }
                    else if (n >= fence_len) { in_fence = 0 }
                }
                c = substr(line, 1, 1); m = 0
                if (c == "`" || c == "~") { while (substr(line, m + 1, 1) == c) m++ }
                if (m >= 3) {
                    if (!t_fence) { t_fence = 1; t_len = m; t_char = c }
                    else if (c == t_char && m >= t_len) {
                        if (substr(line, m + 1) ~ /^[[:space:]]*$/) { t_fence = 0; t_len = 0; t_char = "" }
                        else ambiguous = 1
                    }
                }
            }
        }
        END { if (mode == "legacy") { t_fence = 0; ambiguous = 0 } }
        END { exit !(in_fence || t_fence || ambiguous) }
    ' "$1"
}

# cf_parse_section_raw <planfile> -> one `MUST_APPEAR:<path>` or `EXEMPT:<path>`
# line per entry, in source order, paths exactly as written. Emits nothing when
# the section is absent. Consumers other than bin/check-plan gate [F] must call
# cf_parse_section (below), which normalises absolute paths.
cf_parse_section_raw() {
    cf_section "$1" | grep -E "$CF_LINE_PATTERN" | while IFS= read -r line; do
        file_path=$(printf '%s\n' "$line" | grep -oE '`[^`]+`' | head -1 | tr -d '`')
        [ -z "$file_path" ] && continue
        rest=$(printf '%s\n' "$line" | sed -E 's/`[^`]*`//g')
        if cf_is_exempt "$rest"; then
            printf 'EXEMPT:%s\n' "$file_path"
        else
            printf 'MUST_APPEAR:%s\n' "$file_path"
        fi
    done
}

# cf_parse_section <planfile> -> cf_parse_section_raw with every path passed
# through cf_normalise_path. Same line count, same order, same KIND per line.
cf_parse_section() {
    cf_parse_section_raw "$1" | while IFS= read -r entry; do
        printf '%s:%s\n' "${entry%%:*}" "$(cf_normalise_path "${entry#*:}")"
    done
}
