#!/usr/bin/env bash
# Shared rule: does a prior own "Code review" already cover the PR's current head?
#
# prior_review_covers_head PR [GH_CMD]
#   exit 0  a review/comment by the current gh login covers headRefOid
#   exit 1  not covered, or anything failed (fails toward running the review)
#
# A GitHub review covers the head when its commit.oid equals headRefOid. An
# issue comment covers it only when its body carries the hidden reviewed-head
# marker for that head (written by post_review_summary and harness/review.py).
# Legacy unmarked comments never cover a head.
# When the newest own pr-review-done marker says degraded=1, nothing is covered, so a
# review that the time limit cut short can run again on the same head.
#
# Callers: bin/pr-review-now (embedded in the runner with `declare -f`) and
# .claude/skills/pr-review/SKILL.md Step 1 (d) (sources this file).
# This file is SOURCED, not executed.

prior_review_covers_head() {
    local pr="$1" gh="${2:-gh}" me n prog
    me="$("$gh" api user --jq .login 2>/dev/null)" || return 1
    case "$me" in ''|*[!A-Za-z0-9-]*) return 1 ;; esac
    # An issue comment counts only when its LAST non-blank line (CR stripped)
    # is exactly the marker for the current head. Finding text that quotes a
    # marker never sits on that line (IBL5-backlog issue 2095).
    # The gh shim appends an attribution footer below the marker, so both line
    # splits drop one trailing footer first (IBL5-backlog issue 2737). The login
    # select runs before the strip.
    prog='(.headRefOid // "") as $h
      | ([ .comments[]? | select(.author.login == "'"$me"'") | (.body // "")
           | sub("\\s*<!-- claude-attribution --><sub>[^\\n]*</sub>\\s*\\z"; "") | split("\n") | map(select(test("\\S"))) | (.[-1] // "")
           | select(test("\\A<!-- pr-review-done: v1 ")) ]
         | (.[-1] // "") | test("degraded=1")) as $cut
      | if ($h | test("\\A[0-9a-f]{40}\\z")) and ($cut | not) then
          [ (.comments[]?, .reviews[]?)
            | select(.author.login == "'"$me"'")
            | (.body // "") as $b
            | select($b | test("\\A\\s*(#{1,6} +Code review|<details><summary>✅ Code review — no issues found</summary>)"))
            | ($b | sub("\\s*<!-- claude-attribution --><sub>[^\\n]*</sub>\\s*\\z"; "") | gsub("\r"; "") | split("\n") | map(select(test("\\S"))) | (.[-1] // "")) as $last
            | select((.commit.oid // "") == $h
                     or $last == ("<!-- reviewed-head: " + $h + " -->")) ]
          | length
        else 0 end'
    n="$("$gh" pr view "$pr" --json comments,reviews,headRefOid --jq "$prog" 2>/dev/null)" || return 1
    case "$n" in ''|*[!0-9]*) return 1 ;; esac
    [ "$n" -gt 0 ]
}
