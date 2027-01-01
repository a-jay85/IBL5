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

SLUG="$2"
TMPFILE="/tmp/pr-ready-manual-rows-${1}.txt"
CURL_BODY="/tmp/pr-ready-curl-body-${1}.tmp"
: > "$TMPFILE"

emit_row() {
  echo "$1"
  echo "$1" >> "$TMPFILE"
}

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

# Fetch body fresh
BODY=$(gh pr view "$1" --json body --jq '.body') || { echo "STOP: gh pr view failed for PR #$1"; exit 1; }

# Extract the Manual Testing section. The next other ## heading ends it for good, as in pending_rows.
MARKED=$(printf '%s\n' "$BODY" | mark_hidden_lines) || stop_unmarked $?
SECTION=$(printf '%s\n' "$MARKED" | sed -n 's/^V//p' | awk '
  /^## / { if (/^## Manual Testing/ && !ended) inside = 1; else if (inside) { ended = 1; inside = 0 }; next }
  inside')

while IFS= read -r row; do
  # Only process checkbox rows (both unticked and already-ticked)
  grep -qE '^\- \[[ x]\] \*\*' <<< "$row" || continue

  # Clear body buffer for this iteration
  : > "$CURL_BODY"

  # Extract id and text
  id=$(printf '%s' "$row" | sed 's/^- \[.\] \*\*\([^*]*\)\*\*.*/\1/')
  text=$(printf '%s' "$row" | sed 's/^- \[.\] \*\*[^*]*\*\* — //')

  # Branch 1: already ticked
  if grep -q '^\- \[x\]' <<< "$row"; then
    emit_row "ROW ${id} SKIP-DONE"
    continue
  fi

  # Branch 2: human-perception keywords win immediately
  if grep -qiE 'look|feel|visual|spacing|layout|align|colou?r|readable|intuitive|confusing|aesthetic|ux|design' <<< "$text"; then
    emit_row "ROW ${id} SKIP-HUMAN"
    continue
  fi

  # Branch 3: no /ibl5/... or *.php token in the text
  if ! grep -qE '/ibl5/|[a-zA-Z0-9_-]+\.php' <<< "$text"; then
    emit_row "ROW ${id} SKIP-NOURL"
    continue
  fi

  # Branch 4: no assertion keyword — unclassifiable rows are human-perception
  if ! grep -qiE 'loads|returns|renders|shows|404|500|no PHP error' <<< "$text"; then
    emit_row "ROW ${id} SKIP-HUMAN"
    continue
  fi

  # Extract URL — cover the same token set branch 3 accepted
  url=""
  if grep -qE 'https?://' <<< "$text"; then
    url=$(printf '%s' "$text" | grep -oE 'https?://[^ ]+' | head -1) || url=""
  elif grep -qE '/ibl5/' <<< "$text"; then
    url=$(printf '%s' "$text" | grep -oE '/ibl5/[^ ]+' | head -1) || url=""
  else
    # bare *.php token
    url=$(printf '%s' "$text" | grep -oE '[a-zA-Z0-9_-]+\.php[^ ]*' | head -1) || url=""
  fi

  # Build full URL
  if grep -qE '^https?://' <<< "$url"; then
    full_url="$url"
  elif grep -q '^/' <<< "$url"; then
    full_url="http://${SLUG}.localhost${url}"
  else
    # bare *.php — relative to /ibl5/
    full_url="http://${SLUG}.localhost/ibl5/${url}"
  fi

  # Determine asserted HTTP status (avoid \b — not reliable on Darwin BSD grep)
  expected="200"
  if grep -qE '(^|[^0-9])404([^0-9]|$)' <<< "$text"; then expected="404"; fi
  if grep -qE '(^|[^0-9])500([^0-9]|$)' <<< "$text"; then expected="500"; fi

  # Curl WITHOUT -L: redirects must stay visible, not masquerade as passes
  curl_out=$(curl -sS -o "$CURL_BODY" -w '%{http_code} %{redirect_url}' --max-time 15 "$full_url" 2>/dev/null) || curl_out="000 "
  http_code="${curl_out%% *}"
  redirect_url="${curl_out#* }"

  # Branch 5: 30x redirect whose Location names a login page
  if grep -qE '^3' <<< "$http_code"; then
    if grep -qiE 'login|signin' <<< "$redirect_url"; then
      emit_row "ROW ${id} SKIP-AUTH"
      continue
    fi
  fi

  # Branch 6: HTTP status does not match the asserted one
  if [ "$http_code" != "$expected" ]; then
    emit_row "ROW ${id} FAIL http-${http_code}"
    continue
  fi

  # Branch 7: PHP error signal in response body
  if [ -s "$CURL_BODY" ] && grep -qE 'Fatal error|Parse error|Warning:|Notice:' "$CURL_BODY"; then
    emit_row "ROW ${id} FAIL php-error"
    continue
  fi

  # Branch 8: quoted literal check — grep -qF against response body
  literal=$(printf '%s' "$text" | grep -oE '"[^"]+"' | head -1) || literal=""
  if [ -n "$literal" ]; then
    literal_text="${literal//\"/}"
    if [ -s "$CURL_BODY" ] && ! grep -qF "$literal_text" "$CURL_BODY"; then
      emit_row "ROW ${id} FAIL missing-literal"
      continue
    fi
  fi

  # Branch 9: all checks passed — only branch that ticks
  emit_row "ROW ${id} PASS"

done <<< "$SECTION"

echo "MANUAL-ROWS-COMPLETE"
