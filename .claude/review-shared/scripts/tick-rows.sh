#!/usr/bin/env bash
set -euo pipefail
[ -z "${1:-}" ] && { echo "STOP: arg1 (PR number) required — was the site rewritten with the literal?"; exit 1; }
[ -z "${2:-}" ] && { echo "STOP: arg2 (worktree slug) required — was the site rewritten with the literal?"; exit 1; }
WT="/Users/ajaynicolas/GitHub/IBL5-worktrees/$2"
[ -d "$WT" ] || { echo "STOP: worktree $WT does not exist — wrong slug?"; exit 1; }
cd "$WT"

TMPFILE="/tmp/pr-ready-manual-rows-${1}.txt"
BODY_FILE="/tmp/pr-ready-tick-body-${1}.txt"

# Collect PASS ids from the manual-rows output file
PASS_IDS=()
if [ -f "$TMPFILE" ]; then
  while IFS= read -r line; do
    if printf '%s' "$line" | grep -qE '^ROW .+ PASS$'; then
      row_id=$(printf '%s' "$line" | sed 's/^ROW \(.*\) PASS$/\1/')
      PASS_IDS+=("$row_id")
    fi
  done < "$TMPFILE"
fi

count="${#PASS_IDS[@]}"

# Zero PASS ids: no gh pr edit at all
if [ "$count" -eq 0 ]; then
  echo "TICKED: 0"
  echo "TICK-COMPLETE"
  exit 0
fi

# Prefix each stdin line with V, or with H when it is in a code fence or an HTML block.
# GitHub shows such a line as text, so a row in it is an example, not a check to run or tick.
# The harness does the parsing, so this script and pending_rows hide the same lines.
# The harness sets both variables to its own copy. The defaults are for a run by hand.
mark_hidden_lines() {
  (cd "${POSTPLAN_HARNESS_DIR:-/Users/ajaynicolas/GitHub/IBL5/tools/postplan-harness}" &&
    "${POSTPLAN_PYTHON:-python3}" -m harness.hidden_lines)
}

# Re-fetch body fresh — never reuse manual-rows.sh's copy;
# Phase 6.5 step 4 may have already run its own gh pr edit on this body.
BODY=$(gh pr view "$1" --json body --jq '.body') || { echo "STOP: gh pr view failed for PR #$1"; exit 1; }

# Flip - [ ] **<id>** to - [x] **<id>** for each PASS id, on visible lines only.
# Ids go through the environment and match as plain text, so no character in one is special.
MARKED=$(printf '%s\n' "$BODY" | mark_hidden_lines) || { echo "STOP: could not tell example rows from real ones"; exit 1; }
printf '%s\n' "$MARKED" |
  IDS=$(printf '%s\n' "${PASS_IDS[@]}") awk '
    BEGIN { n = split(ENVIRON["IDS"], ids, "\n") }
    {
      hidden = substr($0, 1, 1) == "H"; line = substr($0, 2)
      for (i = 1; i <= n && !hidden; i++) {
        open_box = "- [ ] **" ids[i] "**"
        while (p = index(line, open_box))
          line = substr(line, 1, p - 1) "- [x]" substr(line, p + 5)
      }
      print line
    }' > "$BODY_FILE"

# Write back — || true guards so TICK-COMPLETE always prints even on gh failure
gh pr edit "$1" --body-file "$BODY_FILE" || true

echo "TICKED: ${count}"
echo "TICK-COMPLETE"
