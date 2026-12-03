---
impl_model: opus
auto_merge: false
hold_trigger: gate-weakening, bootstrap-hazard
---
# Let owner-approve accept a NOT READY re-review word only for owner-approved kept new scope

> **Shared context:** `/Users/ajaynicolas/claude-plans/owner-approve-kept-scope-tree-word-shared-context.md` — exploration pointers and the owner's resolved design decisions for this single PR.

## Phase 1: Add fixture cases (i)-(vi) and the PR 4214 sticky replay to bin/test-owner-approve

**Tier:** self

Write the tests first so the pre-impl run shows which cases the old code refuses.

**Edit 1: case filter.** Anchor (line ~1066, unique):

```bash
for name in $CASES; do
```

Replace with `for name in ${OA_TEST_CASES:-$CASES}; do`. With `OA_TEST_CASES` unset the harness runs every case, as today. Each mutation check below runs one case through this filter, which keeps it well under the 30 s per-check floor.

**Edit 2: helpers and cases.** Insert this block directly above the unique anchor `verdict_rereview_wins() {` / `    fresh verdict_rereview_wins`. The test hardcodes its own copies of the heading and phrase on purpose. It never sources them from `bin/owner-approve`, so a drifted constant there makes cases (i) and the replay go red.

```bash
KEPT_HEAD='### Kept new scope (you asked for this)'
KEPT_PHRASE='the only blocking findings are new scope you asked for; each one is listed under Kept new scope'
KEPT_ITEM='- `Add the roster export` (you said: `add the export too`)'
seed_raw() { # <author> <body>: posts the body verbatim
    jq -nc --arg u "$1" --arg b "$2" '{user:{login:$u},body:$b}' >> "$FX/comments.ndjson"
}
kept_sticky() { # <banner word> <tree word> <last line before the marker> [middle lines...]
    local banner=$1 tw=$2 last=$3 body
    shift 3
    body="**$banner** (re-review, round 1) — 2026-11-24 12:00 UTC · auto-merge held"$'\n'
    while [ $# -gt 0 ]; do body="$body$1"$'\n'; shift; done
    body="$body**Reviewed tree:** $B40"$'\n'"**Re-reviewed tree:** $(cat "$FX/tree") ($tw)"$'\n'
    body="$body$last"$'\n''<!-- pr-ready-verdict -->'
    seed_raw owner "$body"
}
kept_refused() { # <case> <posted token> <kept_sticky args...>
    local c=$1 tok=$2
    shift 2
    fresh "$c"
    kept_sticky "$@"
    run_oa "$PR" "ok"
    want_rc 4
    want_posted "$tok"
}
kept_scope_accepts() { # (i)
    fresh kept_scope_accepts
    kept_sticky "READY WITH NOTES" "NOT READY" "READY WITH NOTES — $KEPT_PHRASE" \
        "" "$KEPT_HEAD" "$KEPT_ITEM" ""
    run_oa "$PR" "ok"
    want_rc 0
    want_out "RESULT: armed"
}
kept_scope_no_heading() { # (ii) terminal line, no heading
    kept_refused kept_scope_no_heading "not READY" "READY WITH NOTES" "NOT READY" \
        "READY WITH NOTES — $KEPT_PHRASE" "" "$KEPT_ITEM" ""
}
kept_scope_empty_section() { # (iii) heading with no item line under it
    kept_refused kept_scope_empty_section "not READY" "READY WITH NOTES" "NOT READY" \
        "READY WITH NOTES — $KEPT_PHRASE" "" "$KEPT_HEAD" "" "Some other line"
}
kept_scope_no_phrase() { # (iv) bare READY WITH NOTES banner, heading and items, no terminal line
    kept_refused kept_scope_no_phrase "not READY" "READY WITH NOTES" "NOT READY" \
        "Reviewer: opus" "" "$KEPT_HEAD" "$KEPT_ITEM" ""
}
kept_scope_spoof_fence() { # (v-a) heading only inside a fence and inside an item quote
    kept_refused kept_scope_spoof_fence "not READY" "READY WITH NOTES" "NOT READY" \
        "READY WITH NOTES — $KEPT_PHRASE" "" '```' "$KEPT_HEAD" "$KEPT_ITEM" '```' \
        '- `Note` (you said: `### Kept new scope (you asked for this)`)' ""
}
kept_scope_spoof_not_last() { # (v-b) phrase in an item quote and on a mid-body line, not last
    kept_refused kept_scope_spoof_not_last "not READY" "READY WITH NOTES" "NOT READY" \
        "Reviewer: opus" "" "$KEPT_HEAD" \
        '- `Note` (you said: `READY WITH NOTES — '"$KEPT_PHRASE"'`)' "" \
        "READY WITH NOTES — $KEPT_PHRASE" ""
}
kept_scope_unclosed_fence() { # (v-c) a fence opened before the terminal never closes
    kept_refused kept_scope_unclosed_fence "not READY" "READY WITH NOTES" "NOT READY" \
        "READY WITH NOTES — $KEPT_PHRASE" "" "$KEPT_HEAD" "$KEPT_ITEM" "" '```' "quoted text"
}
kept_scope_word_mismatch() { # (vi-a) banner READY WITH NOTES, terminal READY
    kept_refused kept_scope_word_mismatch "not READY" "READY WITH NOTES" "NOT READY" \
        "READY — $KEPT_PHRASE" "" "$KEPT_HEAD" "$KEPT_ITEM" ""
}
kept_scope_tree_word_near_miss() { # (vi-b) full fingerprint, tree word is not exactly NOT READY
    kept_refused kept_scope_tree_word_near_miss "NOT READY YET" "READY WITH NOTES" "NOT READY YET" \
        "READY WITH NOTES — $KEPT_PHRASE" "" "$KEPT_HEAD" "$KEPT_ITEM" ""
}
kept_scope_terminal_near_miss() { # (vi-c) terminal line carries trailing text
    kept_refused kept_scope_terminal_near_miss "not READY" "READY WITH NOTES" "NOT READY" \
        "READY WITH NOTES — $KEPT_PHRASE." "" "$KEPT_HEAD" "$KEPT_ITEM" ""
}
```

**Edit 3: PR 4214 replay.** Add `kept_scope_replay_4214` in the same block. It calls `fresh kept_scope_replay_4214`, then `seed_raw owner "$body"` with a body built by `printf` that mirrors the live PR 4214 sticky's structural line order: banner `**READY WITH NOTES** (re-review, round 1) — <ts> · auto-merge held` on line 1, a findings section, `$KEPT_HEAD` followed directly by two item lines in the `_kept_scope_line` shape, a following section, `**Reviewed tree:** $B40`, more body lines, `**Re-reviewed tree:** $(cat "$FX/tree") (NOT READY)`, more body lines, then the bare terminal line `READY WITH NOTES — $KEPT_PHRASE` as the line directly before `<!-- pr-ready-verdict -->`. Before writing it, fetch the live body once with the row 19 command. Copy the live order of the structural lines, swap both tree SHAs for `$B40` and the fixture tree, and replace every other line with generic text. It asserts `want_rc 0` and `want_out "RESULT: armed"`.

**Edit 4: registration.** Anchor (line ~1049, unique):

```
verdict_unrecorded verdict_no_tree_line verdict_rereview_wins verdict_rereview_suffix verdict_banner_near_miss
```

Add a new line directly below it, inside the same `CASES` string, holding `kept_scope_accepts kept_scope_no_heading kept_scope_empty_section kept_scope_no_phrase kept_scope_spoof_fence kept_scope_spoof_not_last kept_scope_unclosed_fence kept_scope_word_mismatch kept_scope_tree_word_near_miss kept_scope_terminal_near_miss kept_scope_replay_4214`. If the anchor line itself closes the string with `"`, put the names before that quote instead.

**Reuse:** `fresh`, `run_oa`, `want_rc`, `want_out`, `want_posted`, `$A40` / `$B40`, and the `jq -nc` line from `seed_sticky`. `seed_sticky` itself cannot serve here because it always writes `Reviewer: opus` as the line before the marker, and the fingerprint needs the terminal line in that position.

**Pre-impl check (matrix rows 1, 2):** run `bin/test-owner-approve` on the unchanged `bin/owner-approve`. Every old case passes. `kept_scope_accepts` and `kept_scope_replay_4214` fail with rc 4, and the other nine new cases pass because the old code refuses every `NOT READY` tree word. Record that output in the PR body.

## Phase 2: Add the kept-scope fingerprint check to _oa_verdict in bin/owner-approve

**Tier:** self

**Defense (name it in the PR body):** the post-plan kept-scope fingerprint. Two parts must both hold. (a) The last non-blank line before the sticky's closing `<!-- pr-ready-verdict -->` marker is, as a whole line, exactly `<banner word> — <phrase>`. (b) A whole-line `### Kept new scope (you asked for this)` heading sits outside any fence, and an item line opening with `` - ` `` sits directly under it. Only `_apply_kept_downgrade` (`tools/postplan-harness/runner.py:3442`) writes `posted_verdict`. `owner_scope_terminal` and the kept-scope block in `harness/fidelity.py` render only when `posted_verdict` is READY or READY WITH NOTES and `kept_owner_scope` is non-empty. `_apply_kept_downgrade` already checked the owner evidence: a captured quote, or a `bin/owner-approve` comment on the current diff.

**Edit 1: constants and predicate.** Insert directly above the unique anchor `_oa_verdict() {` (the line after `_oa_comments`'s closing `}`):

```bash
# post-plan's kept-scope downgrade (_apply_kept_downgrade, tools/postplan-harness/runner.py)
# is the only writer of this shape. tools/postplan-harness/tests/test_owner_approve_kept_scope_coupling.py
# pins both strings to harness/fidelity.py.
OA_KEPT_SCOPE_HEADING='### Kept new scope (you asked for this)'
OA_KEPT_SCOPE_PHRASE='the only blocking findings are new scope you asked for; each one is listed under Kept new scope'
_oa_kept_scope_fingerprint() { # <sticky body> <banner word>; 0 only on post-plan's kept-scope shape
    awk -v word="$2" -v phrase="$OA_KEPT_SCOPE_PHRASE" -v heading="$OA_KEPT_SCOPE_HEADING" \
        -v marker="$HP_STICKY_MARKER" '
        { sub(/\r$/, ""); line[NR] = $0 }
        END {
            last = 0; t = 0; fence = 0; seen = 0; ok_term = 0; ok_head = 0
            for (i = NR; i >= 1; i--) if (line[i] != "") { last = i; break }
            if (last == 0 || line[last] != marker) exit 1
            for (i = last - 1; i >= 1; i--) if (line[i] != "") { t = i; break }
            if (t == 0) exit 1
            for (i = 1; i < t; i++) {
                if (line[i] ~ /^[[:space:]]*(```|~~~)/) { fence = !fence; continue }
                if (fence) continue
                if (line[i] == heading && line[i + 1] ~ /^- `/) seen = 1
            }
            if (fence) exit 1
            ok_term = (line[t] == word " — " phrase)
            if (seen) ok_head = 1
            if (ok_term && ok_head) exit 0
            exit 1
        }' <<< "$1"
}
```

Keep the function's closing `}` at column 0 and no other column-0 `}` inside it. The Phase 3 test and row 19 extract the function with `/^_oa_kept_scope_fingerprint() {/,/^}/`. The herestring avoids a `printf | awk` pipeline, so `bin/check-pipefail-assignment-guard` and SIGPIPE stay out of it. A non-zero awk exit means the check failed, which leads to a refusal.

**Edit 2: the tree-word branch.** Anchor (unique):

```bash
    case "$tree_word" in
        "" | "READY" | "READY WITH NOTES") ;;
        *) _oa_refuse 4 "the re-review of tree $bound says $tree_word, not READY." ;;
```

Insert between the first and second branch:

```bash
        "NOT READY")
            _oa_kept_scope_fingerprint "$sticky" "$verdict_word" \
                || _oa_refuse 4 "the re-review of tree $bound says $tree_word, not READY." ;;
```

`$sticky` holds the body here, after the `sticky=${sticky#*$'\n'}` strip of the author line. `verdict_word` is already set from the banner. The pattern is the exact string `NOT READY`, so `NOT READY YET` still falls to `*`. The refusal text matches the existing message, so `verdict_rereview_suffix`'s `want_posted "not READY"` keeps passing. The `local` list does not change because the branch adds no variable. The bound-tree check below it stays unchanged and still runs on the accepted path.

**Anchoring against spoofed text.** The PR author can influence findings text, kept-item titles and quotes, and fenced blocks in the sticky. The check holds against all of them:
- `_kept_scope_line` collapses whitespace in the title and quote (`" ".join(...split())`), so an item stays on its own `- ` line. Quote text cannot form a whole line that equals the heading or the terminal line. Cases v-a and v-b pin this.
- The terminal line must be the last non-blank line before the final marker, and the marker must be the last non-blank line of the body. `sticky_terminal` writes that line, and no author-supplied text renders there. A full terminal line placed mid-body by author text does not count. Case v-b pins this.
- A heading inside a fenced block is skipped. A fence left open at the terminal line refuses, which fails closed. Cases v-a and v-c pin this.
- Both comparisons are whole-line equality. A substring or prefix match is never used. Case vi-c pins this.

**Negative check (fence state machine):** apply row 7's mutation (delete `if (fence) continue`). Run `OA_TEST_CASES=kept_scope_spoof_fence bin/test-owner-approve` and see it fail. Restore the line and see it pass.

**Post-impl:** run `bin/test-owner-approve` (rows 3 to 14). All cases pass, including `kept_scope_accepts` and `kept_scope_replay_4214`, which failed in Phase 1. Then run `shellcheck --severity=warning --shell=bash --exclude=SC2034,SC1090,SC2207 bin/owner-approve bin/test-owner-approve` (row 20).

## Phase 3: Add the Python string-coupling guard in tools/postplan-harness/tests

**Tier:** self

Create `tools/postplan-harness/tests/test_owner_approve_kept_scope_coupling.py` (Create). It mirrors `test_owner_approval_shell_parity.py`: it uses `Path(__file__).resolve().parents[3]` for the repo root and calls `bash` through `subprocess.run(..., timeout=60, check=False)`.

```python
"""bin/owner-approve's kept-scope fingerprint matches what harness/fidelity.py renders."""
import re
import subprocess
from pathlib import Path

from harness import fidelity

ROOT = Path(__file__).resolve().parents[3]
SRC = (ROOT / "bin" / "owner-approve").read_text()
HELD_PRS = ROOT / "bin" / "lib" / "held-prs.sh"


def _const(name):
    m = re.search(rf"^{name}='([^']*)'$", SRC, re.M)
    assert m, f"{name} is missing from bin/owner-approve"
    return m.group(1)


def _script():
    fn = re.search(r"^_oa_kept_scope_fingerprint\(\) \{.*?^\}$", SRC, re.M | re.S)
    assert fn, "_oa_kept_scope_fingerprint is missing from bin/owner-approve"
    consts = "".join(f"{n}='{_const(n)}'\n" for n in ("OA_KEPT_SCOPE_HEADING", "OA_KEPT_SCOPE_PHRASE"))
    return consts + fn.group(0)


def _fingerprint_rc(body, word):
    return subprocess.run(
        ["bash", "-c", 'source "$0" && eval "$1" && _oa_kept_scope_fingerprint "$2" "$3"',
         str(HELD_PRS), _script(), body, word],
        capture_output=True, text=True, timeout=60, check=False).returncode
```

Build `ITEMS` (two kept items) with the dict shape that `tests/test_kept_downgrade_owner_approval.py` passes as `kept_owner_scope`. Build `_sticky(word, middle, last)` from these lines, in order: the banner `f"**{word}** (re-review, round 1) — 2026-11-24 · auto-merge held"`, `""`, the middle lines, `f"**Re-reviewed tree:** {'a' * 40} (NOT READY)"`, `""`, `last`, and `"<!-- pr-ready-verdict -->"`, joined by `"\n"`.

Tests:
- `test_phrase_matches_renderer`: for both words, `fidelity.owner_scope_terminal({"posted_verdict": w, "kept_owner_scope": ITEMS}) == f"{w} — {_const('OA_KEPT_SCOPE_PHRASE')}"`. The phrase is an inline f-string in `fidelity.py`, so the test renders it by calling the function.
- `test_heading_matches_renderer`: `_const("OA_KEPT_SCOPE_HEADING") == fidelity.KEPT_SCOPE_HEADING`.
- `test_shell_accepts_rendered_sticky`: middle is `[fidelity.KEPT_SCOPE_HEADING, *map(fidelity._kept_scope_line, ITEMS)]` and last is `owner_scope_terminal(fid)`. Assert `_fingerprint_rc(body, "READY WITH NOTES") == 0`. This is the cross-side check: if the harness changes the item-line shape, the shell stops accepting the rendered sticky.
- `test_shell_refuses_phrase_spoofed_mid_body`: one item's quote holds the full terminal text, a standalone copy of the terminal line sits after the items, and last is `"Reviewer: opus"`. Assert rc 1.

**Reuse:** `fidelity.owner_scope_terminal`, `fidelity.KEPT_SCOPE_HEADING`, `fidelity._kept_scope_line`, and `bin/lib/held-prs.sh` for the real `HP_STICKY_MARKER` value.

**Post-impl (rows 15 to 18):** `cd tools/postplan-harness && python3 -m pytest -q tests/test_owner_approve_kept_scope_coupling.py` (Create) passes with 4 tests. Then run the row 19 one-time check against the live PR 4214 sticky.

## Approach

Model choice: `impl_model: opus`, because the diff edits an executable arming gate (`bin/owner-approve` loosens a refusal), which gate 13 reason 2 reserves for Opus. Merge hold: `auto_merge: false` with `hold_trigger: gate-weakening, bootstrap-hazard` (see Automouse Hold Justification).

`bin/owner-approve` gets a new predicate, `_oa_kept_scope_fingerprint`, and one new `case` branch. A `NOT READY` re-review tree word now passes only when the sticky carries the post-plan kept-scope fingerprint and the terminal word equals the banner word. Every other path keeps refusing with rc 4, and the bound-tree check still runs afterwards. The main alternative was to change the harness so it writes the posted word on the tree line. The owner rejected that on 2026-11-24, because the tree line should keep the reviewer's real word for audit. A Python test pins the two shell strings to the renderer in `harness/fidelity.py`, and a fixture modeled on the live PR 4214 sticky proves the real shape passes.

## Design decisions

- **Confirm kept items against the approval comment? Self-resolved: no.** The fingerprint is enough. Three reasons. First, `_apply_kept_downgrade` writes `posted_verdict` only after it has checked owner evidence (a captured quote, or a `bin/owner-approve` comment on the current diff), so the evidence check already ran. Second, a re-match in shell would copy the harness's title-before-the-first-colon matcher into a second implementation that could drift from the first. Third, `bin/owner-approve` runs only when the owner's own words approve the PR, and the sticky-author check plus the bound-tree check tie the verdict to the owner's login and the current head tree.
- **Terminal word versus banner word. Self-resolved: require them equal.** Both come from `posted_verdict` in the same render. A mismatch means the sticky was hand-edited or rendered by an unknown path, so the check refuses. Equality also means `verdict_word` stays the banner word with no new assignment, and the downstream message `the $verdict_word verdict covers tree ...` is unchanged. Case vi-a pins this.
- **Where the terminal line sits. Self-resolved:** it is the last non-blank line before the marker, and the marker is the last non-blank line of the body. This matches the live PR 4214 sticky, where line 73 is the terminal and the marker follows it. A sticky with trailing text after the marker refuses, which fails closed.
- **How lines match. Self-resolved:** whole-line equality after stripping a trailing `\r`. The terminal line must equal `<word> — <phrase>` exactly. The heading must equal `OA_KEPT_SCOPE_HEADING` exactly, sit outside any fence, and have an item line opening with `` - ` `` directly below it. The check never matches a substring, so a kept item's quote text cannot satisfy it.
- **Which side hosts the coupling guard. Self-resolved: pytest in `tools/postplan-harness/tests`.** Only Python can call `owner_scope_terminal`, and the phrase lives only inside that f-string. The pytest also runs the extracted shell predicate on a sticky built from the real renderer pieces, so it covers both sides in one test file.

## Must preserve

- `bin/owner-approve` sticky-author check: `[ "${sticky%%$'\n'*}" = "$me" ] || _oa_refuse 4` stays ahead of the new branch.
- `bin/owner-approve` jq parse failure path: `|| _oa_refuse 4 "could not parse the comments on PR $OA_PR."` stays.
- `bin/owner-approve` banner refire path: `[ "${1:-final}" = refire ] && [ "$OA_KEPT_ACCEPTED" = 1 ] && return 10` stays untouched. The new branch never reads `OA_KEPT_ACCEPTED`.
- `bin/owner-approve` catch-all refusal: `*) _oa_refuse 4 "the re-review of tree $bound says $tree_word, not READY." ;;` stays for every tree word other than the exact `NOT READY`.
- `bin/owner-approve` bound-tree check: `[ "$bound" = "$head_tree" ] || _oa_refuse 4` stays after the tree-word `case` and runs on the accepted path.
- `bin/owner-approve` missing-tree refusal: `[ -n "$bound" ] || _oa_refuse 4 "the verdict names no reviewed tree` stays.
- `bin/test-owner-approve` case `verdict_rereview_suffix`: its `(NOT READY)` sub-case with a bare READY banner still asserts `want_rc 4` and `want_posted "not READY"`.

## Critical Files

- `bin/owner-approve` (Phase 2: constants, predicate, new `NOT READY` branch)
- `bin/test-owner-approve` (Phase 1: case filter, helpers, eleven cases, registration)
- `tools/postplan-harness/tests/test_owner_approve_kept_scope_coupling.py` (Create, Phase 3)
- `tools/postplan-harness/harness/fidelity.py` (read-only reference: `KEPT_SCOPE_HEADING`, `owner_scope_terminal`, `_kept_scope_line`)
- `tools/postplan-harness/runner.py` (read-only reference: `_apply_kept_downgrade`)
- `bin/lib/held-prs.sh` (read-only reference: `HP_STICKY_MARKER`, `hp_verdict_banner`)
- `tools/postplan-harness/tests/test_kept_downgrade_owner_approval.py` (read-only reference: kept item dict shape)

## Architectural trade-offs

- **Positional terminal anchor (chosen) versus any whole line that equals the terminal.** The author can place text mid-body through findings or fenced quotes. Only the renderer writes the line before the marker. Requiring the last position closes the mid-body spoof that case v-b pins. The cost is that a sticky with a trailing line after the marker refuses, and that failure is safe.
- **Two-part fingerprint (chosen) versus the terminal line alone.** The terminal line alone already implies non-empty `kept_owner_scope`. The heading part adds depth against a future renderer that prints the phrase on another path, and it is cheap. The owner's design names both parts.
- **awk predicate on a herestring (chosen) versus a chain of `grep` calls.** One awk pass holds the fence state, the position and both checks. Separate greps cannot see fence state or line position, and each pipeline would need pipefail handling.
- **Fixture replay (chosen) versus a new dry-run flag.** No dry-run flag exists, and adding one widens a gate script for a single check. The fixture runs in CI on every PR, and the row 19 one-time check runs the predicate on the live body.

## Principles applied

- Name the data shape first: `harness/fidelity.py` owns the heading and the phrase, and the shell copies are pinned to it by the coupling pytest (Phase 3).
- Smallest change that works: one predicate and one `case` branch, with no new flag, no dry-run mode and no harness change (Phase 2).
- Subtract before you add: the plan reuses the harness's owner-evidence check and does not re-match kept items against the approval comment in shell (Phase 2).
- Prove it on the real artifact: the predicate runs on the live PR 4214 sticky body, and the CI fixture mirrors its line order (Phase 1, row 19).

## Verification Matrix

| # | What to verify | Test type | Timing | Test file / location |
|---|--------|-----------|----------------|----------|
| 1 | Every existing case passes on the unchanged scripts, and `verdict_rereview_suffix` still refuses its `(NOT READY)` sub-case with rc 4 | CLI-executable | pre-impl | `bin/test-owner-approve` |
| 2 | After Phase 1 and before Phase 2, the cases kept_scope_accepts and kept_scope_replay_4214 fail with rc 4 and the other nine new cases pass, because the old code refuses every NOT READY tree word. The printed failure lines go into the PR body (one-time-check: counterfactual run of the new cases against the old refusal code) | CLI-executable | pre-impl | `bin/test-owner-approve # pre-impl run on the Phase 1 tree, expected to fail on two cases` |
| 3 | Case (i): full fingerprint, banner READY WITH NOTES and tree word `NOT READY` arm with rc 0 and `RESULT: armed`. Renaming the `"NOT READY")` branch pattern so the word falls to the catch-all makes it rc 4 | CLI-executable | post-impl | `OA_TEST_CASES=kept_scope_accepts bin/test-owner-approve` |
| 4 | Case (ii): terminal line present and no heading refuses with rc 4 and a posted `not READY`. Deleting the heading check (`if (seen) ok_head = 1` becomes `ok_head = 1`) makes it arm | CLI-executable | post-impl | `OA_TEST_CASES=kept_scope_no_heading bin/test-owner-approve` |
| 5 | Case (iii): heading with no item line directly under it refuses with rc 4. Dropping the `line[i + 1]` item test from the heading match makes it arm | CLI-executable | post-impl | `OA_TEST_CASES=kept_scope_empty_section bin/test-owner-approve` |
| 6 | Case (iv): bare READY WITH NOTES banner with heading and items and no terminal line refuses with rc 4. Deleting the phrase check (`ok_term = 1`) makes it arm | CLI-executable | post-impl | `OA_TEST_CASES=kept_scope_no_phrase bin/test-owner-approve` |
| 7 | Case (v-a): heading only inside a fenced block and inside an item quote refuses with rc 4. Deleting `if (fence) continue` makes it arm | CLI-executable | post-impl | `OA_TEST_CASES=kept_scope_spoof_fence bin/test-owner-approve` |
| 8 | Case (v-b), near-miss input: the phrase sits in an item quote and on a standalone mid-body line, and `Reviewer: opus` is the line before the marker. It refuses with rc 4. Changing the terminal search to take the last line that equals the terminal makes it arm | CLI-executable | post-impl | `OA_TEST_CASES=kept_scope_spoof_not_last bin/test-owner-approve` |
| 9 | Case (v-c): a fence opened before the terminal line and never closed refuses with rc 4. Deleting `if (fence) exit 1` makes it arm | CLI-executable | post-impl | `OA_TEST_CASES=kept_scope_unclosed_fence bin/test-owner-approve` |
| 10 | Case (vi-a): banner READY WITH NOTES over terminal `READY — <phrase>` refuses with rc 4. Comparing the terminal against either word instead of the banner word makes it arm | CLI-executable | post-impl | `OA_TEST_CASES=kept_scope_word_mismatch bin/test-owner-approve` |
| 11 | Case (vi-b), near-miss input: tree word `NOT READY YET` with a full fingerprint refuses with rc 4 and the posted message names `NOT READY YET`. Widening the branch pattern to `"NOT READY"*)` makes it arm | CLI-executable | post-impl | `OA_TEST_CASES=kept_scope_tree_word_near_miss bin/test-owner-approve` |
| 12 | Case (vi-c), near-miss input: a terminal line with a trailing `.` refuses with rc 4. Swapping whole-line equality for a prefix match (`index(...) == 1`) makes it arm | CLI-executable | post-impl | `OA_TEST_CASES=kept_scope_terminal_near_miss bin/test-owner-approve` |
| 13 | The PR 4214 replay fixture arms with rc 0 and `RESULT: armed`. Changing `OA_KEPT_SCOPE_HEADING` to `## Kept new scope (you asked for this)` makes it refuse | CLI-executable | post-impl | `OA_TEST_CASES=kept_scope_replay_4214 bin/test-owner-approve` |
| 14 | The whole harness passes, including `verdict_rereview_suffix` and the eleven new cases (mutation-prose: run-only sweep of the whole harness, and the mutations on rows 3 to 13 already kill each behavior change) | CLI-executable | post-impl | `bin/test-owner-approve` |
| 15 | `test_phrase_matches_renderer`: `owner_scope_terminal` output for both words equals `<word> — OA_KEPT_SCOPE_PHRASE`. Changing one word of `OA_KEPT_SCOPE_PHRASE` in `bin/owner-approve` fails it | CLI-executable | post-impl | `cd tools/postplan-harness && python3 -m pytest -q tests/test_owner_approve_kept_scope_coupling.py -k phrase` |
| 16 | `test_heading_matches_renderer`: `OA_KEPT_SCOPE_HEADING` equals `KEPT_SCOPE_HEADING`. Changing `OA_KEPT_SCOPE_HEADING` fails it | CLI-executable | post-impl | `cd tools/postplan-harness && python3 -m pytest -q tests/test_owner_approve_kept_scope_coupling.py -k heading` |
| 17 | `test_shell_accepts_rendered_sticky`: the extracted shell predicate returns 0 on a sticky built from `_kept_scope_line` and `owner_scope_terminal`. Changing the item-line test from a leading dash to a leading asterisk fails it | CLI-executable | post-impl | `cd tools/postplan-harness && python3 -m pytest -q tests/test_owner_approve_kept_scope_coupling.py -k accepts_rendered` |
| 18 | `test_shell_refuses_phrase_spoofed_mid_body`: the predicate returns 1 when the terminal text appears only in an item quote and on a mid-body line. Changing the terminal search to take the last line that equals the terminal fails it | CLI-executable | post-impl | `cd tools/postplan-harness && python3 -m pytest -q tests/test_owner_approve_kept_scope_coupling.py -k spoofed` |
| 19 | The predicate returns 0 on the live PR 4214 sticky body with word READY WITH NOTES, and the command exits 0. If post-plan re-ran on that PR and the sticky changed, record that in the PR body and rely on row 13 (one-time-check: one read of the live PR 4214 sticky through gh) | CLI-executable | post-impl | `gh api --paginate repos/a-jay85/IBL5/issues/4214/comments \| jq -rs 'add \| map(select((.body // "") \| contains("<!-- pr-ready-verdict -->"))) \| last \| .body' > /tmp/oa-4214-sticky.md && bash -c 'source bin/lib/held-prs.sh; eval "$(sed -n "/^OA_KEPT_SCOPE_HEADING=/p;/^OA_KEPT_SCOPE_PHRASE=/p;/^_oa_kept_scope_fingerprint() {/,/^}/p" bin/owner-approve)"; _oa_kept_scope_fingerprint "$(cat /tmp/oa-4214-sticky.md)" "READY WITH NOTES"'` |
| 20 | Shellcheck reports no warning on both changed scripts (mutation-prose: lint-only row with no behavior, and any warning-producing edit fails the shellcheck run itself) | CLI-executable | post-impl | `shellcheck --severity=warning --shell=bash --exclude=SC2034,SC1090,SC2207 bin/owner-approve bin/test-owner-approve` |

Row 19 command (`row-19`), run from the worktree root:

```bash
gh api --paginate repos/a-jay85/IBL5/issues/4214/comments \
  | jq -rs 'add | map(select((.body // "") | contains("<!-- pr-ready-verdict -->")
      and (contains("<!-- owner-approve") | not))) | last | .body' \
  > /tmp/oa-4214-sticky.md
bash -c 'source bin/lib/held-prs.sh
  eval "$(sed -n "/^OA_KEPT_SCOPE_HEADING=/p;/^OA_KEPT_SCOPE_PHRASE=/p;/^_oa_kept_scope_fingerprint() {/,/^}/p" bin/owner-approve)"
  _oa_kept_scope_fingerprint "$(cat /tmp/oa-4214-sticky.md)" "READY WITH NOTES"; echo "rc=$?"'
```

Expected output: `rc=0`. If the live sticky no longer carries the kept-scope heading because post-plan re-ran on PR 4214, record that in the PR body and rely on row 13.

## Executable Mutations

```mutation
row: 3
file: bin/owner-approve
match: "NOT READY")
replace: "NOT READY-off")
check: OA_TEST_CASES=kept_scope_accepts bin/test-owner-approve
```

```mutation
row: 4
file: bin/owner-approve
match: if (seen) ok_head = 1
replace: ok_head = 1
check: OA_TEST_CASES=kept_scope_no_heading bin/test-owner-approve
```

```mutation
row: 5
file: bin/owner-approve
match: if (line[i] == heading && line[i + 1] ~ /^- `/) seen = 1
replace: if (line[i] == heading) seen = 1
check: OA_TEST_CASES=kept_scope_empty_section bin/test-owner-approve
```

```mutation
row: 6
file: bin/owner-approve
match: ok_term = (line[t] == word " — " phrase)
replace: ok_term = 1
check: OA_TEST_CASES=kept_scope_no_phrase bin/test-owner-approve
```

```mutation
row: 7
file: bin/owner-approve
match: if (fence) continue
replace: fence = fence
check: OA_TEST_CASES=kept_scope_spoof_fence bin/test-owner-approve
```

```mutation
row: 8
file: bin/owner-approve
match: if (line[i] != "") { t = i; break }
replace: if (line[i] == word " — " phrase) { t = i; break }
check: OA_TEST_CASES=kept_scope_spoof_not_last bin/test-owner-approve
```

```mutation
row: 9
file: bin/owner-approve
match: if (fence) exit 1
replace: fence = 0
check: OA_TEST_CASES=kept_scope_unclosed_fence bin/test-owner-approve
```

```mutation
row: 10
file: bin/owner-approve
match: ok_term = (line[t] == word " — " phrase)
replace: ok_term = (line[t] == "READY — " phrase || line[t] == "READY WITH NOTES — " phrase)
check: OA_TEST_CASES=kept_scope_word_mismatch bin/test-owner-approve
```

```mutation
row: 11
file: bin/owner-approve
match: "NOT READY")
replace: "NOT READY"*)
check: OA_TEST_CASES=kept_scope_tree_word_near_miss bin/test-owner-approve
```

```mutation
row: 12
file: bin/owner-approve
match: ok_term = (line[t] == word " — " phrase)
replace: ok_term = (index(line[t], word " — " phrase) == 1)
check: OA_TEST_CASES=kept_scope_terminal_near_miss bin/test-owner-approve
```

```mutation
row: 13
file: bin/owner-approve
match: OA_KEPT_SCOPE_HEADING='### Kept new scope (you asked for this)'
replace: OA_KEPT_SCOPE_HEADING='## Kept new scope (you asked for this)'
check: OA_TEST_CASES=kept_scope_replay_4214 bin/test-owner-approve
```

```mutation
row: 15
file: bin/owner-approve
match: OA_KEPT_SCOPE_PHRASE='the only blocking findings are
replace: OA_KEPT_SCOPE_PHRASE='the only blocking finding are
check: cd tools/postplan-harness && python3 -m pytest -q tests/test_owner_approve_kept_scope_coupling.py -k phrase
```

```mutation
row: 16
file: bin/owner-approve
match: OA_KEPT_SCOPE_HEADING='### Kept new scope (you asked for this)'
replace: OA_KEPT_SCOPE_HEADING='### Kept new scope (you asked)'
check: cd tools/postplan-harness && python3 -m pytest -q tests/test_owner_approve_kept_scope_coupling.py -k heading
```

```mutation
row: 17
file: bin/owner-approve
match: line[i + 1] ~ /^- `/
replace: line[i + 1] ~ /^\* `/
check: cd tools/postplan-harness && python3 -m pytest -q tests/test_owner_approve_kept_scope_coupling.py -k accepts_rendered
```

```mutation
row: 18
file: bin/owner-approve
match: if (line[i] != "") { t = i; break }
replace: if (line[i] == word " — " phrase) { t = i; break }
check: cd tools/postplan-harness && python3 -m pytest -q tests/test_owner_approve_kept_scope_coupling.py -k spoofed
```

## Out of Scope

- Re-running `bin/owner-approve` on PR 4214 and PR 4202 after merge. The parent session does that by hand, and this plan does not mechanize it.
- Changing the `**Re-reviewed tree:**` line in `tools/postplan-harness/harness/fidelity.py`. It keeps the reviewer's real word.
- A `--dry-run` flag for `bin/owner-approve`.
- Re-matching kept items against the owner's approval comment inside `bin/owner-approve` (see Design decisions).
- Updating the owner-approve mechanics paragraph in `.claude/rules/auto-commit-detail.md`. It describes the banner-level kept path, which this PR leaves unchanged.

## Automouse Hold Justification

**Category:** intrinsic — self-gating change to the merge-gate machinery. It is a gate weakening, because `bin/owner-approve` now arms on a `NOT READY` re-review tree word it refused before. It is also a bootstrap hazard, because `bin/owner-approve` arms PRs, this one included.

**Decision:** Merge if you accept that owner-approve may arm a PR whose re-review said NOT READY when post-plan's kept-scope downgrade wrote the verdict for new scope you asked for.

**Discharged by matrix rows:** 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 15, 16, 17, 18, 19

The tests show the loosening is as narrow as designed, but whether to loosen the script that arms PRs at all is the owner's call, and that call cannot be mechanized.
