#!/usr/bin/env bash
# shellcheck shell=bash
# bin/lib/alert-fix-recipes.sh — sourced by bin/alert-fix; defines the recipes only.
#
# A recipe is one kind of owner alert that a headless Claude may try to fix first.
# Each recipe carries six pieces, all keyed by the recipe name:
#   afr_known        is this a recipe name
#   afr_allowed      the --allowedTools string the fixer gets (a fence, not a wish list)
#   afr_prompt       the prompt the fixer reads
#   afr_verify       the machine check the runner runs itself after a FIXED claim
#   afr_verify_desc  one phrase naming what the check proved
#   afr_next_step    what the owner should do when the fix did not work
#   afr_step         the fixed-target action behind `bin/alert-fix step`
#
# The recipes use these helpers from bin/alert-fix: af_meta_get, AF_GH, AF_REGISTRY.
# See .claude/rules/alert-fix.md for how a sender opts in.

afr_known() { case "$1" in pr-refire|wt-gc-unpushed) return 0 ;; *) return 1 ;; esac; }

# Read-only tools every recipe may use. No write, no merge, no push.
# No git log, diff, show or fetch: a prefix grant also admits --output=<file> (which can
# forge step.log) and --upload-pack=<cmd>. History is read through a fixed step instead.
afr_common_allowed() {
    printf '%s' 'Read Grep Glob Bash(git status:*) Bash(git rev-parse:*) Bash(gh pr view:*) Bash(gh pr checks:*) Bash(gh run view:*)'
}

afr_allowed() {
    case "$1" in
        pr-refire)       printf '%s Edit Write Bash(bin/wt-stack start:*) Bash(bin/alert-fix step pr-refire:*)' "$(afr_common_allowed)" ;;
        wt-gc-unpushed)  printf '%s Bash(bin/alert-fix step wt-gc-unpushed:*)' "$(afr_common_allowed)" ;;
        *)               return 1 ;;
    esac
}

# The paragraph that ends every prompt. Text mode returns only the final message,
# so the marker has to be on its last line (.claude/rules/headless-marker-contract.md).
afr_prompt_tail() {
    printf '%s' 'Text mode only returns your final message, so put the marker on its last line: `ALERT_FIX: FIXED <one line on what you did>`, `ALERT_FIX: NOT_FIXED <why>`, or `ALERT_FIX: NEEDS_OWNER <the decision needed>`. Never merge, arm, approve, push or force-push, and never edit hooks, gates or workflows.'
}

# afr_prompt <recipe> <attempt dir>
afr_prompt() {
    local recipe="$1" a="$2" wt pr msg
    wt=$(af_meta_get "$a/meta" wt)
    pr=$(af_meta_get "$a/meta" pr)
    msg=$(cat "$a/msg" 2>/dev/null)
    case "$recipe" in
        pr-refire)
            printf '%s\n\n' "An owner alert fired because post-plan did not ship PR #$pr from the worktree $wt. The alert said:"
            printf '%s\n\n' "$msg"
            printf '%s\n\n' "Find out why post-plan did not fire or exited non-zero (the alert names a log file), repair the worktree so a re-fire can succeed, then run: bin/alert-fix step pr-refire refire. That step re-fires post-plan in the worktree and records the result. If the cause needs a human decision, do not guess."
            ;;
        wt-gc-unpushed)
            printf '%s\n\n' "An owner alert fired because the worktree $wt, on the open PR #$pr, holds commits that are not on the remote branch. The alert said:"
            printf '%s\n\n' "$msg"
            printf '%s\n\n' "Check whether those unpushed commits belong on the PR: run bin/alert-fix step wt-gc-unpushed show, which prints the commits and the diff against the remote branch. If they do, run: bin/alert-fix step wt-gc-unpushed push. That step fast-forwards the PR branch and refuses anything unsafe. If they do not belong, or the remote moved, do not push."
            ;;
        *) return 1 ;;
    esac
    afr_prompt_tail
    printf '\n'
}

# afr_verify <recipe> <attempt dir>: exit 0 only when the fix is proven. The runner
# runs this itself; a FIXED claim from the fixer never counts alone.
afr_verify() {
    local recipe="$1" a="$2" wt br n
    case "$recipe" in
        pr-refire)
            grep -qx 'refire rc=0' "$a/step.log" 2>/dev/null || { echo "no 'refire rc=0' line in step.log"; return 1; }
            ;;
        wt-gc-unpushed)
            wt=$(af_meta_get "$a/meta" wt)
            br=$(git -C "$wt" rev-parse --abbrev-ref HEAD 2>/dev/null) || { echo "cannot read the branch of $wt"; return 1; }
            git -C "$wt" fetch -q origin "$br" 2>/dev/null || { echo "fetch of origin/$br failed"; return 1; }
            n=$(git -C "$wt" rev-list --count "origin/$br..HEAD" 2>/dev/null) || { echo "cannot count commits ahead"; return 1; }
            [ "$n" = 0 ] || { echo "$n commits still ahead of origin/$br"; return 1; }
            ;;
        *) return 1 ;;
    esac
    return 0
}

afr_verify_desc() {
    case "$1" in
        pr-refire)       printf '%s' 'bin/post-plan-now --auto exited 0 in the worktree, recorded by the alert-fix step' ;;
        wt-gc-unpushed)  printf '%s' 'the worktree has 0 commits ahead of its remote branch after a fresh fetch' ;;
        *)               printf '%s' 'unknown recipe' ;;
    esac
}

# afr_next_step <recipe> <pr> <wt>
afr_next_step() {
    case "$1" in
        pr-refire)       printf 'run bin/post-plan-now --auto by hand in %s after reading the log' "${3:-the worktree}" ;;
        wt-gc-unpushed)  printf 'push the branch by hand from %s after checking the remote' "${3:-the worktree}" ;;
        *)               printf 'handle this alert by hand' ;;
    esac
}

# Prints 1 when a live interactive session's repo is <root>, else nothing. A missing or
# unreadable registry prints nothing; the caller decides what that means.
afr_live_session() { # <root>
    python3 - "$AF_REGISTRY" "$1" <<'PY' 2>/dev/null || true
import json, os, subprocess, sys
reg, root = sys.argv[1], os.path.realpath(sys.argv[2])

def headless(pid):
    # A headless run was started as `claude -p ...` or `claude --print ...`.
    # Exact token match only. Anything ps cannot show counts as interactive.
    try:
        r = subprocess.run(["ps", "-ww", "-o", "command=", "-p", str(pid)],
                           capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return False
    if r.returncode != 0:
        return False
    return any(t in ("-p", "--print") for t in r.stdout.split())

for s in json.load(open(reg)).values():
    if os.path.realpath(s.get("repo") or "") != root:
        continue
    try:
        pid = int(s.get("pid"))
        os.kill(pid, 0)
    except (OSError, TypeError, ValueError):
        continue
    if headless(pid):
        continue
    print(1)
    break
PY
}

# afr_step <recipe> <action>: the only things a fixer may run beyond its read-only tools.
# Worktree, branch and PR come from the attempt's meta file, never from arguments.
afr_step() {
    local recipe="$1" action="$2" a="$ALERT_FIX_ATTEMPT_DIR" wt pr br rc state
    wt=$(af_meta_get "$a/meta" wt)
    pr=$(af_meta_get "$a/meta" pr)
    case "$recipe/$action" in
        pr-refire/refire)
            rc=0
            # The fixer runs with CLAUDE_HEADLESS=1, which makes post-plan-now --auto skip and exit 0.
            (cd "$wt" && env -u CLAUDE_HEADLESS ./bin/post-plan-now --auto) || rc=$?
            printf 'refire rc=%s\n' "$rc" >> "$a/step.log"
            return "$rc"
            ;;
        wt-gc-unpushed/show)
            br=$(git -C "$wt" rev-parse --abbrev-ref HEAD 2>/dev/null) || { echo "needs owner: cannot read the branch of $wt"; return 3; }
            git -C "$wt" fetch -q origin "$br" 2>/dev/null || { echo "needs owner: fetch of origin/$br failed"; return 3; }
            git -C "$wt" log --stat --oneline "origin/$br..HEAD" || return 3
            git -C "$wt" diff --no-ext-diff --no-textconv "origin/$br...HEAD" || return 3
            ;;
        wt-gc-unpushed/push)
            br=$(git -C "$wt" rev-parse --abbrev-ref HEAD 2>/dev/null) || { echo "needs owner: cannot read the branch of $wt"; return 3; }
            git -C "$wt" fetch -q origin "$br" 2>/dev/null || { echo "needs owner: fetch of origin/$br failed"; return 3; }
            git -C "$wt" merge-base --is-ancestor "origin/$br" HEAD 2>/dev/null || { echo "needs owner: remote diverged from the local branch"; return 3; }
            [ -r "$AF_REGISTRY" ] || { echo "needs owner: cannot read the session registry"; return 3; }
            if [ -n "$(afr_live_session "$wt")" ]; then echo "needs owner: a live session is open in $wt"; return 3; fi
            state=$("$AF_GH" pr view "$pr" --json state,autoMergeRequest -q '.state + " " + (.autoMergeRequest != null | tostring)' 2>/dev/null) || state=""
            [ "$state" = "OPEN false" ] || { echo "needs owner: PR #$pr is not open and unarmed (gh says: ${state:-nothing}; armed PRs stay with the owner)"; return 3; }
            rc=0
            git -C "$wt" push origin "HEAD:refs/heads/$br" || rc=$?
            printf 'push rc=%s\n' "$rc" >> "$a/step.log"
            return "$rc"
            ;;
        *)
            echo "alert-fix step: unknown step $recipe $action" >&2
            return 2
            ;;
    esac
}
