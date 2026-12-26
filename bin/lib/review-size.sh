# shellcheck shell=bash
# review-size.sh: measure a diff the way post-plan's slim review seat does, and compare it with the
# seat's own cap. The cap is imported from slim_review.py, so there is no second copy to drift.
# Every function returns 1 when it cannot measure. A failed read is never printed as a small size.
_REVIEW_SIZE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

review_size_cap() { # prints DIFF_FILE_CAP
  local cap
  cap=$(PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$_REVIEW_SIZE_DIR/../../tools/postplan-harness" \
    python3 -c 'from harness.slim_review import DIFF_FILE_CAP as c; print(int(c))' 2>/dev/null) || return 1
  case "$cap" in ''|0|*[!0-9]*) return 1 ;; esac
  printf '%s\n' "$cap"
}

review_size_line() { # <bytes> <cap>: the text after "size: ". Empty or non-numeric input is unknown.
  case "$1:$2" in
    :*|*:|*:*:*|*[!0-9:]*) echo "unknown (diff not readable)"; return 0 ;;
  esac
  if [ "$1" -gt "$2" ]; then echo "$1 bytes, too big to review (the reviewer stops at $2)"
  else echo "$1 bytes"; fi
}

review_size_commits() { # <git dir> <merge-base sha> <head sha>: prints bytes
  local sha n
  for sha in "$2" "$3"; do
    [[ "$sha" =~ ^[0-9a-f]{40}$ ]] || return 1
    git -C "$1" cat-file -e "$sha^{commit}" 2>/dev/null ||
      GIT_TERMINAL_PROMPT=0 git -C "$1" fetch -q --no-tags --no-write-fetch-head origin "$sha" 2>/dev/null || return 1
  done
  n=$(set -o pipefail; git -C "$1" diff "$2" "$3" 2>/dev/null | wc -c) || return 1
  printf '%s\n' "$((n))"
}

review_size_tree() { # <worktree root> <base ref>: prints bytes, uncommitted and untracked files included
  local mb idx n rc=0
  mb=$(git -C "$1" merge-base "$2" HEAD 2>/dev/null) || return 1
  idx=$(mktemp) || return 1
  # A scratch index with intent-to-add entries shows new files and leaves the real index alone.
  # -p keeps the index mtime: git uses it to spot a same-size edit made in the second it was written.
  n=$(set -o pipefail; exec 2>/dev/null
    cp -p "$(git -C "$1" rev-parse --path-format=absolute --git-path index)" "$idx" &&
    export GIT_INDEX_FILE="$idx" &&
    git -C "$1" add -N -- . &&
    git -C "$1" diff "$mb" | wc -c) || rc=1
  rm -f "$idx"
  [ "$rc" = 0 ] || return 1
  printf '%s\n' "$((n))"
}
