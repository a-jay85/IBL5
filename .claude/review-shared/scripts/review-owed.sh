#!/usr/bin/env bash
# review-owed.sh — decides whether a PR still owes a structured /pr-review after the
# sticky verdict is posted, and fires bin/pr-review-now <N> when it does.
#
# First fact read: a trusted pr-review-done marker comment for the current tree
#   (<!-- pr-review-done: v1 tree=<40-hex> ... -->, written when /pr-review finishes).
#   A marker for the current tree means the review is done: REVIEW-CURRENT, no fire.
#   A marker that holds still counts as done; the post-plan arm gate owns the hold.
#   Any read or parse failure skips this check and the sticky ladder below runs.
# Then reads two facts from the pr-ready sticky comment (<!-- pr-ready-verdict -->):
#   line 1    **Reviewed tree:** <40-hex>              (the tree the fidelity reviewer judged)
#             (line 1 ONLY, by design: this script fails toward firing; the post-plan
#             audit-trail layout is deliberately NOT read here, so a post-plan sticky yields
#             no-tree-line -> owed. skip-review.sh Step 8 is the only widened reader.)
#   any line  REVIEW-COVERAGE: NONE|STALE|CURRENT|UNKNOWN
# and compares the recorded tree to the current HEAD^{tree}. Coverage is current only when
# the marker reads CURRENT AND the recorded tree equals the current tree. Every other state,
# including every parse failure, is REVIEW-OWED: a false "already covered" is the worse
# failure, so ambiguity resolves toward firing.
#
# Usage: bash review-owed.sh <PR-number> [--sticky-file <path>] [--current-tree <40-hex>]
#                             [--current-fp <40-hex>] [--markers-file <path>] [--dry-run]
#   --sticky-file    read the sticky body from a file instead of `gh pr view`.
#   --current-tree   use this SHA instead of `git rev-parse HEAD^{tree}` in cwd.
#   --current-fp     use this PR-diff fingerprint instead of computing it. A value that is
#                    not 40-hex means no fingerprint, so only the tree can match.
#   --markers-file   read the PR's issue comments (REST JSON array) from a file instead of
#                    `gh api`. A dry run without it reads no markers. Offline seam: the
#                    fingerprint then comes only from --current-fp.
#   --dry-run        print the decision and the command; do not execute it.
# Env: REVIEW_OWED_PR_REVIEW_NOW  path to the pr-review-now binary
#      (default: <git toplevel of cwd>/bin/pr-review-now).
#
# stdout (verdict last):
#   REVIEW-DONE-TREE: <40-hex | none>
#   REVIEWED-TREE: <40-hex | unavailable>
#   CURRENT-TREE: <40-hex | unavailable>
#   COVERAGE: NONE|STALE|CURRENT|UNKNOWN
#   FIRED: <bin> <PR> | DRY-RUN: <bin> <PR> | FIRE-FAILED: <reason>   (owed path only)
#   REVIEW-EXEMPT: patch-level dependency bump   (pr-review-now declined; ends REVIEW-CURRENT)
#   REVIEW-OWED <reason> | REVIEW-CURRENT <40-hex>
# Exit: 0 always, except 2 on a usage error (nothing is fired on exit 2).
# Never set -e or set -u: either can abort before a verdict is printed.

set -o pipefail

PR=""; STICKY_FILE=""; CUR_OVERRIDE=""; FP_OVERRIDE=""; DRY_RUN=false; MARKERS_FILE=""
while [ "$#" -gt 0 ]; do
  case "$1" in
    --sticky-file)  STICKY_FILE="${2:-}"; shift 2 ;;
    --current-tree) CUR_OVERRIDE="${2:-}"; shift 2 ;;
    --current-fp) FP_OVERRIDE="${2:-}"; shift 2 ;;
    --markers-file) [ -n "${2:-}" ] || { echo "review-owed.sh: --markers-file requires a path" >&2; exit 2; }
                    MARKERS_FILE="$2"; shift 2 ;;
    --dry-run)      DRY_RUN=true; shift ;;
    -*)             echo "review-owed.sh: unknown flag $1" >&2; exit 2 ;;
    *)              PR="$1"; shift ;;
  esac
done
[[ "$PR" =~ ^[0-9]+$ ]] || { echo "review-owed.sh: PR number required (digits only)" >&2; exit 2; }

RECORDED="unavailable"; CUR="unavailable"; COVERAGE="UNKNOWN"; DONE_TREE="none"

emit_facts() {
  printf 'REVIEW-DONE-TREE: %s\n' "$DONE_TREE"
  printf 'REVIEWED-TREE: %s\n' "$RECORDED"
  printf 'CURRENT-TREE: %s\n' "$CUR"
  printf 'COVERAGE: %s\n' "$COVERAGE"
}

# owed <reason>: print facts, fire (or dry-run), print the verdict, exit 0.
owed() {
  emit_facts
  local bin="${REVIEW_OWED_PR_REVIEW_NOW:-}" root rc out
  if [ -z "$bin" ]; then
    root="$(git rev-parse --show-toplevel 2>/dev/null)"
    bin="${root:-.}/bin/pr-review-now"
  fi
  if [ "$DRY_RUN" = true ]; then
    printf 'DRY-RUN: %s %s\n' "$bin" "$PR"
  elif [ ! -x "$bin" ]; then
    printf 'FIRE-FAILED: missing-pr-review-now %s\n' "$bin"
  else
    # The fired binary's own stdout goes to stderr so this script's stdout stays parseable.
    out="$("$bin" "$PR" 2>&1)"; rc=$?
    printf '%s\n' "$out" >&2
    if [ "$rc" -eq 0 ] && [ "$CUR" != unavailable ] && [[ "$out" == *"is review-exempt"* ]]; then
      printf 'REVIEW-EXEMPT: patch-level dependency bump\n'
      printf 'REVIEW-CURRENT %s\n' "$CUR"
      exit 0
    fi
    if [ "$rc" -eq 0 ]; then
      printf 'FIRED: %s %s\n' "$bin" "$PR"
    else
      printf 'FIRE-FAILED: rc=%s\n' "$rc"
    fi
  fi
  printf 'REVIEW-OWED %s\n' "$1"
  exit 0
}

# Current tree: override wins; otherwise the cwd worktree. Non-hex collapses to unavailable.
if [ -n "$CUR_OVERRIDE" ]; then
  CUR="$CUR_OVERRIDE"
else
  CUR="$(git rev-parse 'HEAD^{tree}' 2>/dev/null)" || CUR="unavailable"
fi
[[ "$CUR" =~ ^[0-9a-f]{40}$ ]] || CUR="unavailable"

# current_pr_fp: the PR-diff fingerprint of HEAD, from the shared lib. The harness runs
# a copy of this script from its run dir, so the lib comes from the cwd worktree.
current_pr_fp() (
  root="$(git rev-parse --show-toplevel 2>/dev/null)" || exit 1
  # shellcheck source=/dev/null
  . "$root/bin/lib/pr-diff-fingerprint.sh" 2>/dev/null || exit 1
  base="$(gh api "repos/{owner}/{repo}/pulls/$PR" \
    --jq '.base.repo.full_name + " " + .base.ref' 2>/dev/null)" || exit 1
  pdf_pr_fingerprint "${base%% *}" "${base#* }" "$(git rev-parse HEAD)" 2>/dev/null
)

# Current PR-diff fingerprint: override wins; empty means only the tree can match.
CUR_FP=""
if [ -n "$FP_OVERRIDE" ]; then
  CUR_FP="$FP_OVERRIDE"
elif [ "$DRY_RUN" = false ] && [ -z "$MARKERS_FILE" ]; then
  CUR_FP="$(current_pr_fp)" || CUR_FP=""
fi
[[ "$CUR_FP" =~ ^[0-9a-f]{40}$ ]] || CUR_FP=""

# pr-review-done marker for the current tree or PR diff (trusted authors only). The regex mirrors
# review_done.MARKER_RE in tools/postplan-harness. Any failure leaves DONE_TREE=none.
# Like review_done.marker_verdict, the newest matching marker decides (the last marker per
# comment, in comment order). It counts only when degraded=0. A degraded=1 marker comes from
# a timeout, a usage limit or a failed post, so the review is still owed and the next run
# retries it, even when an older clean marker matches too.
MJSON=""
if [ -n "$MARKERS_FILE" ]; then
  MJSON="$(cat "$MARKERS_FILE" 2>/dev/null)" || MJSON=""
elif [ "$DRY_RUN" = false ]; then
  MJSON="$(gh api --paginate --slurp "repos/{owner}/{repo}/issues/$PR/comments" 2>/dev/null \
    | jq -c 'add // []' 2>/dev/null)" || MJSON=""
fi
if [ "$CUR" != "unavailable" ] && [ -n "$MJSON" ] \
  && jq -e --arg cur "$CUR" --arg fp "$CUR_FP" '[.[]? | select(.author_association == "OWNER" or
    .author_association == "MEMBER" or .author_association == "COLLABORATOR")
    | [(.body // "") | gsub("\r"; "") | split("\n")[]
       | capture("^<!-- pr-review-done: v1 tree=(?<t>[0-9a-f]{40}) important=[0-9]+ unanchored=[0-9]+ degraded=(?<d>[01])( fp=(?<f>[0-9a-f]{40}))? -->$")?]
    | last | select(. != null) | select((.t == $cur) or ($fp != "" and .f == $fp))]
    | (length > 0) and (last.d == "0")' <<< "$MJSON" >/dev/null 2>&1; then
  DONE_TREE="$CUR"
fi
if [ "$DONE_TREE" != "none" ]; then
  emit_facts
  printf 'REVIEW-CURRENT %s\n' "$CUR"
  exit 0
fi

# Sticky body: file seam, else one gh call (same selectors as skip-review.sh Steps 4-7).
BODY=""
if [ -n "$STICKY_FILE" ]; then
  BODY="$(tr -d '\r' < "$STICKY_FILE" 2>/dev/null)" || BODY=""
  [ -n "$BODY" ] || owed "sticky-file-unreadable"
else
  GH_OUT="$(gh pr view "$PR" --json comments 2>/dev/null)" || owed "gh-failed"
  [ -n "$GH_OUT" ] || owed "gh-failed"
  STICKY_COUNT="$(jq '[.comments[]? | select(.authorAssociation == "OWNER" or .authorAssociation == "MEMBER" or .authorAssociation == "COLLABORATOR") | select((.body // "") | sub("\\s*<!-- claude-attribution --><sub>[^\\n]*</sub>\\s*\\z"; "") | test("(\\A|\\n)<!-- pr-ready-verdict -->\\s*\\z"))] | length' <<< "$GH_OUT" 2>/dev/null)" || owed "jq-failed"
  [ "$STICKY_COUNT" -gt 1 ] 2>/dev/null && owed "multiple-sticky-comments"
  [ "$STICKY_COUNT" -eq 0 ] 2>/dev/null && owed "no-verdict-comment"
  BODY="$(jq -r '[.comments[]? | select(.authorAssociation == "OWNER" or .authorAssociation == "MEMBER" or .authorAssociation == "COLLABORATOR") | select((.body // "") | sub("\\s*<!-- claude-attribution --><sub>[^\\n]*</sub>\\s*\\z"; "") | test("(\\A|\\n)<!-- pr-ready-verdict -->\\s*\\z"))][0].body // "" | sub("\\s*<!-- claude-attribution --><sub>[^\\n]*</sub>\\s*\\z"; "")' <<< "$GH_OUT" 2>/dev/null | tr -d '\r')" || owed "jq-failed"
  [ -n "$BODY" ] || owed "no-verdict-comment"
fi

# Facts. Line 1 only for the tree line (parity with skip-review.sh Step 8); first marker wins.
# shellcheck disable=SC2337  # only the captured text is read; `|| true` drops the exit code
TREE_LINE="$(head -1 <<< "$BODY" | grep -m1 -oE '^\*\*Reviewed tree:\*\* [0-9a-f]{40}$')" || true
[ -n "$TREE_LINE" ] && RECORDED="${TREE_LINE##* }"
MARK="$(grep -m1 -oE 'REVIEW-COVERAGE: (NONE|STALE|CURRENT|UNKNOWN)' <<< "$BODY")" || true
[ -n "$MARK" ] && COVERAGE="${MARK##* }"

# Decision ladder: any non-CURRENT coverage owes on its own; then tree evidence.
case "$COVERAGE" in
  NONE)    owed "coverage-none" ;;
  STALE)   owed "coverage-stale" ;;
  UNKNOWN) owed "coverage-unknown" ;;
esac
[ "$RECORDED" != "unavailable" ] || owed "no-tree-line"
[ "$CUR" != "unavailable" ]      || owed "current-tree-unavailable"
[ "$RECORDED" = "$CUR" ]         || owed "tree-changed"

emit_facts
printf 'REVIEW-CURRENT %s\n' "$CUR"
exit 0
