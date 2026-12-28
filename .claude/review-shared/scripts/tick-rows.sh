#!/usr/bin/env bash
set -euo pipefail
[ -z "${1:-}" ] && { echo "STOP: arg1 (PR number) required — was the site rewritten with the literal?"; exit 1; }
[ -z "${2:-}" ] && { echo "STOP: arg2 (worktree slug) required — was the site rewritten with the literal?"; exit 1; }
WT="/Users/ajaynicolas/GitHub/IBL5-worktrees/$2"
[ -d "$WT" ] || { echo "STOP: worktree $WT does not exist — wrong slug?"; exit 1; }
# Resolve before the cd, since $0 can be a relative path.
SCRIPT_DIR=$(cd "$(dirname "$0")" && pwd)
MAIN_HARNESS="/Users/ajaynicolas/GitHub/IBL5/tools/postplan-harness"
cd "$WT"

TMPFILE="/tmp/pr-ready-manual-rows-${1}.txt"
BODY_FILE="/tmp/pr-ready-tick-body-${1}.txt"

# Collect PASS ids from the manual-rows output file
PASS_IDS=()
if [ -f "$TMPFILE" ]; then
  while IFS= read -r line; do
    if grep -qE '^ROW .+ PASS$' <<< "$line"; then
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
# The harness sets both variables to its own copy. With no POSTPLAN_HARNESS_DIR, use the copy
# in this script's own tree, then the main checkout, then origin/master. The last one covers a
# script loaded from origin/master into /tmp while the main checkout is still behind.
# Returns 3 when none of them has the module.
mark_hidden_lines() {
  (
    dir="${POSTPLAN_HARNESS_DIR:-}"
    if [ -z "$dir" ]; then
      tmp=$(mktemp -d) || exit 1
      trap 'rm -rf "$tmp"' EXIT
      for dir in "$SCRIPT_DIR/../../../tools/postplan-harness" "$MAIN_HARNESS" "$tmp/tools/postplan-harness"; do
        [ "$dir" != "$tmp/tools/postplan-harness" ] ||
          git archive origin/master tools/postplan-harness/harness 2>/dev/null | tar -xf - -C "$tmp" 2>/dev/null || true
        [ ! -f "$dir/harness/hidden_lines.py" ] || break
      done
      [ -f "$dir/harness/hidden_lines.py" ] || exit 3
    fi
    cd "$dir" && "${POSTPLAN_PYTHON:-python3}" -m harness.hidden_lines
  )
}

# Say why the body could not be read, and stop. Never treat every line as a real row instead.
stop_unmarked() {
  if [ "$1" -eq 3 ]; then
    echo "STOP: found no harness/hidden_lines.py, so example rows look like real ones. The main checkout is behind. Update /Users/ajaynicolas/GitHub/IBL5 to origin/master, then run this again."
  else
    echo "STOP: could not tell example rows from real ones"
  fi
  exit 1
}

# Re-fetch body fresh — never reuse manual-rows.sh's copy;
# Phase 6.5 step 4 may have already run its own gh pr edit on this body.
BODY=$(gh pr view "$1" --json body --jq '.body') || { echo "STOP: gh pr view failed for PR #$1"; exit 1; }

# Flip - [ ] **<id>** to - [x] **<id>** for each PASS id, on visible lines only.
# Ids go through the environment and match as plain text, so no character in one is special.
MARKED=$(printf '%s\n' "$BODY" | mark_hidden_lines) || stop_unmarked $?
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
