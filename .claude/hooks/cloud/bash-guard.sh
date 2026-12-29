#!/bin/bash
# PreToolUse Bash guard for IBL5. Checks:
#  15. `cd`/`pushd` into a sibling worktree (FIRST: see note). Look-only command in bypass mode ->
#      REWRITE to `( ... )` so the folder does not stick. Anything else -> DENY.
#   1. DENY  direct `vendor/bin/phpstan` (allow `clear-result-cache`) -> use `composer run analyse`
#   2. DENY  `main.localhost` while CWD is inside a worktree -> use `<slug>.localhost`
#  16. DENY  `https://` on a `<host>.localhost` URL -> the local stack is HTTP-only (see note)
#  17. DENY  `run_in_background: true` under CLAUDE_HEADLESS -> print mode kills background shells
#  18. DENY  printing a .env / *.config.php with an unredacted reader -> use `show-secrets`
#  19. DENY  local `git merge master` / `git pull` (no --rebase) inside a worktree -> rebase instead
#  20. DENY  bare `--force-with-lease` (no =) on a push with no upstream -> no-ops silently
#  21. DENY  chaining git commit then git push in one command -> commit first, then push separately
#  23. DENY  `gh pr create/edit --body-file` whose body fails bin/check-pr-manual-testing
#  24. DENY  running Infection (directly, via composer mutation, or in a script) -> use bin/mutation-diff
#  25. DENY  silent-wrong zsh/macOS traps: PIPESTATUS, `sed -i 's/..'` (BSD), `VAR="a b"; $VAR` or `for x in $VAR` (no word-split)
#  26. DENY  `gh pr checkout` or `git checkout/switch <non-master>` in the IBL5 main checkout -> use a worktree
#  27. DENY  `ps | grep pogo|skills` in the PoGO repo or its worktrees -> use session.py busy
#  29. DENY  typed `launchctl submit` of anything but a repo bin/ helper -> bin/pr-refire-after-job, or CronCreate / schedule_task (placed right before Check 25)
#   3. WARN  (non-blocking) on `git add .` / `-A` / `--all`
#   4. DENY  host-side `phpunit --group database` from a worktree -> use `bin/db-test-up <slug>`
#   5. DENY  `docker exec ... phpunit` (non-database) -> run PHPUnit on the host
#   6. DENY  rm/mv/unlink targeting ~/claude-plans -> dequeue instead; plans are permanent
#   7. DENY  `git push --force`/-f without --force-with-lease
#   8. DENY  `git stash` (except list/show) inside a worktree -> stash store is shared
#   9. DENY  SSH SQL writes to production -> migrations deploy via commit -> push -> CI
#  10. WARN  (non-blocking) existence check on a repo-root-anchored relative path from a subdir
#  11. DENY  git push / gh run rerun against a branch whose PR already MERGED/CLOSED
#  12. DENY  `gh pr merge --delete-branch` while open child PRs target this branch
#  13. WARN  `gh pr merge --auto` while local master is ahead of origin/master
#  14. WARN  `gh pr merge --delete-branch` inside a worktree (local delete errors; --auto still arms)
# Check 25 is placed right after Check 24 (before the warns). # Check 22 (delegate ship-overreach, exit 2) is positioned before Check 15 so nothing short-circuits it.
# Check 15 is listed first and positioned first in code. Every warn (3, 10, 13, 14) exits early
# with exit 0 and would short-circuit a later deny; Checks 19-21 are placed after Check 18 and
# before all warns so `git add -A && git commit …; git push` is still denied by Check 21.
# Checks 16-21 are positioned right after Check 2 for the same reason (listed at their numbers
# but placed before the first warn). Check numbering is append-only.
# Reads PreToolUse hook JSON on stdin. Emits a permissionDecision (deny) or systemMessage (warn).
# Deny pattern in this file: hookSpecificOutput.permissionDecision + exit 0 (not exit 2).
#
# Registered at USER level (~/.claude/settings.json) so it also fires in worktree-launched
# sessions, which carry no project settings file. Checks 1 and 5 give IBL5-specific advice
# and are therefore gated on $in_ibl5; 2/4/8/14/19 self-scope on $in_worktree; 15 self-scopes
# on git common dir (same repo family only); 27 is PoGO-only ($in_pogo); the rest (3, 6, 7, 9-13, 20, 21) are machine-wide.
# IBL5 ships a cloud copy of this file. After an edit, run bin/cloud-hooks-sync --update in a worktree and commit it.

input=$(cat)
cmd=$(printf '%s' "$input" | jq -r '.tool_input.command // empty')
cwd=$(printf '%s' "$input" | jq -r '.cwd // empty')
bg=$(printf '%s' "$input" | jq -r '.tool_input.run_in_background // false')
[ -z "$cwd" ] && cwd="$PWD"

# --- Shared worktree detection (canonical: ADR-0046 places worktrees at IBL5-worktrees/<slug>) ---
# git toplevel of a worktree is /…/IBL5-worktrees/<slug>; basename is the slug (worktree-hostname.md).
top=$(git -C "$cwd" rev-parse --show-toplevel 2>/dev/null)
in_worktree=0
slug=""
case "$top" in
  */IBL5-worktrees/*) in_worktree=1; slug=$(basename "$top") ;;
esac

# --- IBL5 family detection (registered at USER level, so this runs in every repo) ---
# --git-common-dir is IDENTICAL across the main checkout and all its linked worktrees,
# so one string compare covers the whole family. Checks whose ADVICE is IBL5-specific
# (1, 5) are gated on this; the rest either self-scope on $in_worktree or are machine-wide.
in_ibl5=0
common=$(git -C "$cwd" rev-parse --path-format=absolute --git-common-dir 2>/dev/null)
[ -n "$common" ] && [ "$common" = "$HOME/GitHub/IBL5/.git" ] && in_ibl5=1

# --- Hoisted for Check 15: main-thread-only + session identity ---
agent=$(printf '%s' "$input" | jq -r '.agent_id // .agentId // .agent_type // empty')
sid=$(printf '%s' "$input" | jq -r '.session_id // empty')

# --- Check 22 (folded in from the retired plan-gate-commit.sh): delegate ship-overreach gate ---
# A sub-agent (agent id/type present) may not run git commit / git push / bin/post-plan-now.
# Delegates are execution-only; the main thread or the /post-plan session ships. Exempt when
# CLAUDE_HEADLESS=1 (post-plan's own detached agents commit/push legitimately).
# Unlike every other check in this file this one DENIES via stderr + exit 2 (the original
# plan-gate-commit.sh contract; its self-test asserts exit code 2). Placed FIRST, ahead of
# Check 15, so no earlier exit 0 can short-circuit it. Empty $cmd (malformed / non-Bash
# payload) fails OPEN, exactly as the standalone hook did.
# Match only in COMMAND position (line start or after ; & | ( ` $( plus env/VAR=/timeout-style
# prefixes). 2026-10-22: the old anywhere-match denied `grep -n x bin/post-plan-now`,
# `sed -n 1,9p bin/post-plan-now` and `shellcheck bin/post-plan-now` — ~40% of 166 blocks.
# Heredoc bodies are data, so they are dropped (resuming after the terminator line) unless
# the heredoc feeds a shell (`bash <<EOF` runs its body).
_strip_heredocs() {
  awk -v q="'" '
    skip { t=$0; if (dash) sub(/^\t+/, "", t); if (t == term) skip=0; next }
    { print
      re = "(^|[^<])<<-?[ \t]*[\"" q "]?[A-Za-z_][A-Za-z0-9_]*[\"" q "]?"
      if (match($0, re) && $0 !~ /(^|[^A-Za-z0-9_])(ba|z)?sh([ \t]+-[A-Za-z]+)*[ \t]*<</) {
        s = substr($0, RSTART, RLENGTH); dash = (s ~ /<<-/)
        sub(/^[^<]*<<-?[ \t]*/, "", s); gsub("[\"" q "]", "", s); term = s; skip = 1
      }
    }'
}
_c22_start='(^|[;&|(`]|\$\()[[:space:]]*'
_c22_pre='(([A-Za-z_][A-Za-z0-9_]*=[^[:space:]]*|env|command|exec|nohup|time|sudo|timeout[[:space:]]+[0-9.]+[smhd]?|xargs([[:space:]]+-[^[:space:]]+)*)[[:space:]]+)*'
_c22_git='git([[:space:]]+(-[cC][[:space:]]+[^[:space:]]+|--[a-z-]+(=[^[:space:]]+)?))*[[:space:]]+(commit|push)([[:space:]]|$)'
_c22_ppn='((ba)?sh[[:space:]]+)?[^[:space:];&|()]*post-plan-now([[:space:]]|$)'
if [ -n "$cmd" ] && [ -n "$agent" ] && [ "${CLAUDE_HEADLESS:-}" != "1" ] \
   && printf '%s\n' "$cmd" | _strip_heredocs | grep -qE "${_c22_start}${_c22_pre}(${_c22_git}|${_c22_ppn})"; then
    echo "BLOCKED (delegate ship-overreach gate): a sub-agent may not run git commit, git push, or bin/post-plan-now. Delegates are execution-only — make your edits and return; the main thread (or the /post-plan session) commits, pushes, and ships. This is enforced by the plan-gate-commit.sh Bash hook by design." >&2
    exit 2
fi

# tree_ids <path> — prints "<toplevel>\t<git-common-dir>" for the path's nearest existing
# ancestor directory; non-zero when the path is in no git working tree.
# The common dir is identical across a repo and all its linked worktrees, so it identifies
# the repo FAMILY while the toplevel identifies the individual tree.
# Walks up so a not-yet-created file/dir still resolves. (Shared with plan-gate-edit.sh.)
tree_ids() {
  local d=$1 top common
  [ -d "$d" ] || d=$(dirname "$d")
  while [ "$d" != "/" ] && [ ! -d "$d" ]; do d=$(dirname "$d"); done
  [ -d "$d" ] || return 1
  top=$(git -C "$d" rev-parse --show-toplevel 2>/dev/null) || return 1
  [ -n "$top" ] || return 1
  common=$(git -C "$d" rev-parse --path-format=absolute --git-common-dir 2>/dev/null) || return 1
  printf '%s\t%s\n' "$top" "$common"
}

# --- Check 15: a persisting `cd`/`pushd` into a sibling worktree: rewrite or deny ---
# Placed FIRST because every warn (Checks 3, 10, 13, 14) exits early with exit 0 and would
# short-circuit a later deny on the exact commands (cd <wt> && git add …) that straddle trees.
# Looking is free; changing files needs that tree's rules. Neither `cd` nor reading a file there
# loads the other tree's .claude/rules. EnterWorktree does, and it keeps the old tree's copies too
# (tested on Claude Code 2.1.348, 2026-12-16; ADR-0046 addendum).
# So a look-only command (cd_look_only.py allowlist) runs in brackets, and the rest is denied.
# The rewrite re-runs this script on the bracketed command (BASH_GUARD_C15_NESTED=1 skips Check 15),
# so every later check still applies: a deny is passed through, a warn's text is kept in the note.
# Claude Code ignores updatedInput unless the hook says "allow", which skips the permission prompt,
# so the rewrite runs only in bypassPermissions mode, where there is no prompt to skip.
# Deny pattern: hookSpecificOutput.permissionDecision "deny" + exit 0 (not exit 2).
# Invariant: never write /tmp/claude-trees-<sid>; writing it would disarm plan-gate-edit Check 3.
if [ -n "$cmd" ] && [ -z "$agent" ] && [ -n "$cwd" ] && [ -n "$sid" ] && [ "${BASH_GUARD_C15_NESTED:-}" != 1 ]; then
  _c15_override="/tmp/claude-tree-override-${sid}"
  if [ ! -f "$_c15_override" ]; then
    # Detect a persisting cd/pushd at paren depth 0.
    # awk globals persist across input records, so depth carries over multi-line commands.
    # Subshell form `(cd X && cmd)` increments depth before reaching `cd`; depth stays > 0.
    # Compound form `cd X && cmd` hits `cd` at depth 0 → persisting → extracted.
    # Quote-stripping handles `cd "path"` and `cd 'path'`.
    _c15_tgt=$(printf '%s' "$cmd" | awk '
BEGIN { depth = 0 }
{
  n = length($0)
  for (i = 1; i <= n; i++) {
    c = substr($0, i, 1)
    if (c == "(") { depth++ }
    else if (c == ")") { if (depth > 0) depth-- }
    if (depth == 0) {
      prev = (i > 1) ? substr($0, i-1, 1) : " "
      bnd = (prev == " " || prev == "\t" || prev == "\n" || \
             prev == ";" || prev == "&" || prev == "|" || i == 1)
      if (!bnd) continue
      tok_len = 0
      if (substr($0, i, 2) == "cd") tok_len = 2
      else if (substr($0, i, 5) == "pushd") tok_len = 5
      if (tok_len > 0) {
        nxt = substr($0, i + tok_len, 1)
        if (nxt == " " || nxt == "\t") {
          j = i + tok_len + 1
          while (j <= n && (substr($0, j, 1) == " " || substr($0, j, 1) == "\t")) j++
          tgt = ""
          while (j <= n) {
            ch = substr($0, j, 1)
            if (ch == " " || ch == "\t" || ch == "\n" || ch == ";" || ch == "&" || ch == "|") break
            tgt = tgt ch
            j++
          }
          if (length(tgt) > 0) { print tgt; exit 0 }
        }
      }
    }
  }
}' 2>/dev/null)

    if [ -n "$_c15_tgt" ]; then
      # Strip surrounding quotes; fail open for any unresolved variable form (e.g. `cd $WT`)
      _c15_tgt=$(printf '%s' "$_c15_tgt" | sed "s/^['\"]//; s/['\"]$//")
      case "$_c15_tgt" in '$'*) true ;;  # shell variable — skip, can't resolve
      *)
        # Resolve ~ and relative paths
        _c15_path="$_c15_tgt"
        case "$_c15_path" in
          '~'/*) _c15_path="$HOME${_c15_path#\~}" ;;
          '~')   _c15_path="$HOME" ;;
          /*)    ;;
          *)     _c15_path="$cwd/$_c15_path" ;;
        esac

        # Compare repo family (common dir) and tree (toplevel) for cwd and target.
        # tree_ids walks up from the nearest existing ancestor, so a not-yet-created
        # path still resolves. Fail open on any git error.
        _c15_cwd_ids=$(tree_ids "$cwd") && {
          _c15_cwd_top=${_c15_cwd_ids%%$'\t'*}
          _c15_cwd_common=${_c15_cwd_ids#*$'\t'}

          _c15_tgt_ids=$(tree_ids "$_c15_path") && {
            _c15_tgt_top=${_c15_tgt_ids%%$'\t'*}
            _c15_tgt_common=${_c15_tgt_ids#*$'\t'}

            # Fire only when: same repo family, different tree, target not already resident.
            if [ "$_c15_tgt_common" = "$_c15_cwd_common" ] \
               && [ "$_c15_tgt_top" != "$_c15_cwd_top" ] \
               && ! grep -qxF "$_c15_tgt_top" "/tmp/claude-trees-${sid}" 2>/dev/null; then

              # Look-only in bypass mode: run it in brackets instead of denying.
              if [ "$(printf '%s' "$input" | jq -r '.permission_mode // empty')" = bypassPermissions ] \
                 && printf '%s' "$cmd" | python3 "$(dirname "$0")/cd_look_only.py" 2>/dev/null; then
                # The nested run gets the target as cwd, because that is where the command runs.
                _c15_at=$cwd; [ -d "$_c15_path" ] && _c15_at=$_c15_path
                _c15_new=$(printf '%s' "$input" | jq -c --arg at "$_c15_at" '.cwd = $at | .tool_input.command = "(\n" + .tool_input.command + "\n)"')
                _c15_out=$(printf '%s' "$_c15_new" | BASH_GUARD_C15_NESTED=1 "$0")
                if printf '%s' "$_c15_out" | jq -e '.hookSpecificOutput.permissionDecision == "deny"' >/dev/null 2>&1; then
                  printf '%s\n' "$_c15_out"
                  exit 0
                fi
                _c15_extra=$(printf '%s' "$_c15_out" | jq -r '.hookSpecificOutput.additionalContext // empty' 2>/dev/null)
                _c15_note="The cd hook ran this command in brackets. It looked in $_c15_tgt_top, and your folder is still $cwd. Looking there is fine. Do not change files there from here: that worktree's rules are not loaded."
                [ -n "$_c15_extra" ] && _c15_note="$_c15_note
$_c15_extra"
                printf '%s' "$_c15_new" | jq --arg n "$_c15_note" \
                  '{hookSpecificOutput:{hookEventName:"PreToolUse",permissionDecision:"allow",updatedInput:.tool_input,additionalContext:$n}}'
                exit 0
              fi

              # Branch deny message on cwd type, then on target type.
              # cwd_common == cwd_top/.git  → main checkout (one-step EnterWorktree)
              # cwd_common != cwd_top/.git  → linked worktree, and then:
              #   target IS the main checkout → NO re-root exists. EnterWorktree
              #     rejects it outright ("is the main working tree, not a linked
              #     worktree") — verified 2026-09-04. Never suggest it here.
              #   target is a sibling worktree → two-step (Exit then Enter), and
              #     only when THIS session was created by EnterWorktree; a session
              #     merely launched inside a worktree gets a no-op from ExitWorktree.
              if [ "$_c15_cwd_common" = "$_c15_cwd_top/.git" ]; then
                _c15_remedy="  EnterWorktree(path: \"$_c15_tgt_top\")"
              elif [ "$_c15_tgt_common" = "$_c15_tgt_top/.git" ]; then
                _c15_remedy="  (none — EnterWorktree rejects the main working tree:
   \"is the main working tree, not a linked worktree\")
  Use an alternative below, or relaunch the session from $_c15_tgt_top."
              else
                _c15_remedy="  ExitWorktree(action: \"keep\")        # back to the launch directory
  EnterWorktree(path: \"$_c15_tgt_top\")
(Worktree-to-worktree EnterWorktree is rejected — exit the current tree first.
 ExitWorktree only acts if THIS session called EnterWorktree. A session merely
 launched inside a worktree gets a no-op and cannot move; relaunch it from
 ${_c15_cwd_common%/.git} instead.)"
              fi

              _c15_reason="BLOCKED (cd-into-sibling-worktree gate): \`cd\` does not load the other worktree's rules, and this command may change files there (or is a bare cd). Commands that only look are let through.

Session tree: $_c15_cwd_top
Target tree:  $_c15_tgt_top

If the rest of this session's work belongs there, move the session (loads that tree's rules; the old copies stay in context):
$_c15_remedy

Alternatives (session cwd does not change):
  One-off that edits no files by hand (commit, ship, tests): (cd $_c15_tgt_top && <cmd>)   # cwd does not persist
  Git only: git -C $_c15_tgt_top …

Escape hatch (state reason out loud, then):
  touch $_c15_override"

              jq -n --arg r "$_c15_reason" \
                '{hookSpecificOutput:{hookEventName:"PreToolUse",permissionDecision:"deny",permissionDecisionReason:$r}}'
              exit 0
            fi
          }
        }
      esac
    fi
  fi
fi

# --- Check 1: direct vendor/bin/phpstan (clear-result-cache is the one allowed subcommand) ---
if [ "$in_ibl5" = 1 ] && printf '%s' "$cmd" | grep -q 'vendor/bin/phpstan' && ! printf '%s' "$cmd" | grep -q 'clear-result-cache'; then
  jq -n '{hookSpecificOutput:{hookEventName:"PreToolUse",permissionDecision:"deny",permissionDecisionReason:"Never call vendor/bin/phpstan directly — use `composer run analyse` (or `analyse:tests`). The composer scripts set --memory-limit=1G and the custom-rules bootstrap; direct calls OOM and skip rules. See .claude/rules/phpstan-invocation.md. (`vendor/bin/phpstan clear-result-cache` is allowed.)"}}'
  exit 0
fi

# --- Check 24: Infection run outside bin/mutation-diff (DENY) ---
# 2026-11-13: an agent wrote /tmp/p3868/run.sh with its own infection config at threads=10
# and ran it on the host; load hit ~94 on a 14-core Mac and froze the owner's machine.
# bin/mutation-diff runs Infection with CI's flags and the repo config (threads 4) under a
# lock, so it is the only allowed local entry point. Scans each command segment (split on
# ; & | && ||) whose first word runs something, plus any script file that a segment executes
# (`./x.sh`, `bash x.sh`, `zsh x.sh`, `source x.sh`). Repo-tracked scripts under bin/ and
# .github/ are exempt (bin/mutation-diff itself, its self-test). Read-only first words
# (grep, sed, cat, ...) are skipped so `grep -n vendor/bin/infection` still runs.
_c24_runs_infection() {
  # stdin: shell text. exit 0 when some segment runs infection or composer mutation.
  awk '{gsub(/&&|\|\||;|\||&/,"\n"); print}' | sed -E 's/^[[:space:]]*//; s/^\(+//; s/^([A-Za-z_][A-Za-z0-9_]*=[^[:space:]]*[[:space:]]+)+//; s/^(timeout|nice|nohup|time|exec|env)([[:space:]]+-?[^[:space:]]*)?[[:space:]]+//' |
  while IFS= read -r seg; do
    first=${seg%%[[:space:]]*}
    case "$first" in ''|'#'*|grep|rg|ugrep|sed|awk|cat|head|tail|less|wc|ls|find|git|echo|printf|jq|diff|shellcheck|test|'[') continue ;; esac
    if printf '%s' "$seg" | grep -qE '(^|[[:space:]/])vendor/bin/infection([[:space:]]|$)|(^|[[:space:]])composer([[:space:]]+-[^[:space:]]+)*[[:space:]]+(run[[:space:]]+)?mutation'; then
      echo HIT; break
    fi
  done | grep -q HIT
}
_c24_scripts() {
  # stdin: shell text. prints each script path a segment executes.
  set -f
  awk '{gsub(/&&|\|\||;|\||&/,"\n"); print}' | sed -E 's/^[[:space:]]*//; s/^\(+//' |
  while IFS= read -r seg; do
    set -- $seg
    [ $# -eq 0 ] && continue
    case "$1" in
      bash|zsh|sh|source|.) shift; while [ $# -gt 0 ] && [ "${1#-}" != "$1" ]; do shift; done; [ $# -gt 0 ] && printf '%s\n' "$1" ;;
      */*|*.sh) printf '%s\n' "$1" ;;
    esac
  done
}
if [ -n "$cmd" ]; then
  _c24_hit=""
  _c24_text=$(_strip_heredocs <<<"$cmd" 2>/dev/null || printf '%s' "$cmd")
  if printf '%s\n' "$_c24_text" | _c24_runs_infection; then
    _c24_hit="the command"
  else
    while IFS= read -r _c24_f; do
      _c24_f=$(printf '%s' "$_c24_f" | tr -d "\"'")
      case "$_c24_f" in /*) ;; ~/*) _c24_f="$HOME/${_c24_f#\~/}" ;; *) _c24_f="$cwd/$_c24_f" ;; esac
      [ -f "$_c24_f" ] || continue
      case "$_c24_f" in
        "$HOME"/GitHub/IBL5/bin/*|"$HOME"/GitHub/IBL5/.github/*|"$HOME"/GitHub/IBL5-worktrees/*/bin/*|"$HOME"/GitHub/IBL5-worktrees/*/.github/*) continue ;;
      esac
      if _c24_runs_infection < "$_c24_f"; then _c24_hit="script $_c24_f"; break; fi
    done < <(printf '%s\n' "$_c24_text" | _c24_scripts)
  fi
  if [ -n "$_c24_hit" ] && { [ "$in_ibl5" = 1 ] || printf '%s' "$cmd" | grep -q 'IBL5' || [ "$_c24_hit" != "the command" ]; }; then
    jq -n --arg hit "$_c24_hit" '{hookSpecificOutput:{hookEventName:"PreToolUse",permissionDecision:"deny",permissionDecisionReason:("Blocked: \($hit) runs Infection outside bin/mutation-diff. Do not run Infection locally unless CI'"'"'s `Infection PHP (per-PR diff)` check failed on this PR. bin/mutation-diff itself refuses (exit 6) until that check has failed; only a human may override with --force. Then run `bin/mutation-diff <base-ref>` from the worktree root: it uses CI'"'"'s flags and the repo config (4 threads) under a lock. A custom config or thread count froze the owner'"'"'s Mac on 2026-11-13. Do not wrap Infection in a script to get around this.")}}'
    exit 0
  fi
fi

# --- Check 29: hand-written launchctl submit waiter (DENY, machine-wide) ---
# `launchctl submit` makes a KeepAlive job: launchd re-runs the program each time it exits, even
# with status 0. A hand-written waiter script has no once-guard, so it re-fires its follow-ups about
# once a minute (wait4442.sh, 2026-12-01: 62 runs, a fresh prep-job pair each minute). Repo bin/
# helpers submit through ljob_submit (bin/lib/launchd-job.sh), which adds the once-guard, so a typed
# submit may run only a repo bin/ helper. Heredoc bodies are skipped unless they feed a shell
# (_strip_heredocs); `bash -c "..."` is unwrapped; the match is at command position, so
# `echo "launchctl submit"` and `grep 'launchctl submit' f` pass.
if [ -n "$cmd" ]; then
  _c29_text=$(_strip_heredocs <<<"$cmd" 2>/dev/null || printf '%s' "$cmd")
  _c29_bad=$(printf '%s\n' "$_c29_text" | perl -ne '
    while (/(?:^|[;&|(`]|\$\(|sh\s+(?:-\w+\s+)*-\w*c\s+["\x27])\s*(?:(?:\w+=\S*|env|command|exec|nohup|time|sudo|timeout\s+[\d.]+[smhd]?)\s+)*(?:\S*\/)?launchctl\s+submit\b([^;&|\n]*)/g) {
      my $seg = $1; my $prog = "";
      if ($seg =~ /\s--\s+(\S+)/) { $prog = $1 } elsif ($seg =~ /\s-p\s+(\S+)/) { $prog = $1 }
      $prog =~ s/["\x27]//g;
      unless ($prog =~ m{^(?:\./)?bin/\w[\w.-]*$} || $prog =~ m{/IBL5(?:-worktrees/[^/\s]+)?/bin/\w[\w.-]*$}) { print "1"; exit }
    }' 2>/dev/null)
  if [ -n "$_c29_bad" ]; then
    _c29_msg='Blocked: a typed `launchctl submit` makes a KeepAlive job. launchd re-runs the program each time it exits, so a hand-written waiter re-fires its follow-ups about once a minute. For a prep-job follow-up, run bin/pr-refire-after-job N --launch PROMPT.txt and then its waiter call. To act after PR X merges, schedule a one-shot CronCreate (or schedule_task) task that checks the merge and acts once. Submitting a repo bin/ helper directly is allowed: launchctl submit -l <label> -- <repo>/bin/<helper>.'
    jq -n --arg m "$_c29_msg" '{hookSpecificOutput:{hookEventName:"PreToolUse",permissionDecision:"deny",permissionDecisionReason:$m}}'
    exit 0
  fi
fi

# --- Check 25: silent-wrong zsh/macOS traps (DENY, machine-wide) ---
# The Bash tool runs zsh on macOS. Three mistakes that do not error loudly:
#  a. $PIPESTATUS / ${PIPESTATUS[..]}: zsh spells it `pipestatus` (lowercase, 1-indexed); the bash
#     name expands to nothing, so exit-code checks silently pass.
#  b. BSD `sed -i` followed directly by a script or a flag: BSD sed treats the next arg as the backup
#     suffix, so `sed -i 's/a/b/' f` errors or eats the script. `sed -i ''`, `-i.bak`, `gsed -i` are fine.
#  c. VAR="word word ..." then `$VAR args` (or `${VAR} args`) as a segment's first word: zsh does not
#     word-split unquoted expansions, so the whole string is one command name. `${=VAR}` is fine. The same holds for
#     `for x in $VAR`, which runs once. Text for another shell (`bash -c`, ssh, heredocs) passes.
#     On 2026-12-24 such a loop fed `$(...)` redirect targets and left 14 empty files in the main
#     checkout.
# Heredoc bodies are skipped (_strip_heredocs). Command-position match for (b) so `echo "sed -i ..."`
# and `grep 'sed -i' f` pass. Placed right after Check 24, before every warn (3, 10, 13, 14), so no
# warn's `exit 0` short-circuits it.
# Skipped in a Claude cloud session, whose Bash tool is bash on Linux.
if [ -n "$cmd" ] && [ "${CLAUDE_CODE_REMOTE:-}" != "true" ]; then
  _c25_text=$(_strip_heredocs <<<"$cmd" 2>/dev/null || printf '%s' "$cmd")
  _c25_msg=""
  if printf '%s' "$_c25_text" | grep -qE '\$\{?PIPESTATUS'; then
    _c25_msg='Blocked: PIPESTATUS is a bash name; zsh (the Bash tool shell) leaves it empty, so the check silently passes. Use ${pipestatus[1]} (lowercase, 1-indexed in zsh), or write the pipeline output to a file and check $? instead.'
  elif printf '%s\n' "$_c25_text" | grep -qE "(^|[;&|(\`]|\\$\\(|-exec|-execdir)[[:space:]]*${_c22_pre}([^[:space:];&|()]*/)?sed[[:space:]]+(-[^[:space:]]+[[:space:]]+)*-[A-Za-z]*i[[:space:]]+(-[A-Za-z]|'[^']|\"[^\"])"; then
    _c25_msg="Blocked: BSD sed (macOS) takes the arg after -i as the backup suffix, so \`sed -i 's/a/b/' f\` (or \`sed -i -e ...\`) breaks. Pass an empty suffix: sed -i '' 's/a/b/' f. (\`sed -i.bak ...\` and \`gsed -i ...\` are also fine.)"
  else
    _c25_var=$(printf '%s\n' "$_c25_text" | perl -0777 -ne '
      my $t = $_; my %v;
      while ($t =~ /(?:^|[\s;&|(])([A-Za-z_]\w*)=(?:"[^"]*\S[ \t]+\S[^"]*"|\x27[^\x27]*\S[ \t]+\S[^\x27]*\x27)/g) { $v{$1}=1 }
      for my $n (sort keys %v) { if ($t =~ /(?:^|[;&|(\n])[ \t]*\$\{?\Q$n\E\}?(?:[ \t]|$)/m) { print $n; last } }' 2>/dev/null)
    if [ -n "$_c25_var" ]; then
      _c25_msg="Blocked: \$$_c25_var holds a multi-word command string, and zsh (the Bash tool shell) does not word-split unquoted variables, so \`\$$_c25_var ...\` fails with 'command not found'. Write the command out in full, or use an array (${_c25_var}=(word word); \"\${${_c25_var}[@]}\" ...), or split explicitly with \${=$_c25_var}."
    fi
    # Loop form of (c). A small scanner walks the command as zsh would. Quoted text and heredoc bodies
    # belong to another shell (bash -c, ssh), so only their $(...) parts are read. A missed loop is
    # better than a false deny here.
    if [ -z "$_c25_var" ] && [[ "$_c25_text" == *for* ]]; then
      # Reads the raw $cmd: a second strip over $_c25_text would pair an opener with a later delimiter.
      _c25_loop=$(printf '%s\n' "$cmd" | perl -0777 -ne '
        no warnings;
        # Rule 1: only a word at the start of a command, or an argument of export/local/typeset, assigns.
        # Rule 2: only a bare $V, ${V}, ${V[@]}, ${V:-x} or a cut like ${V%.php} keeps the whole string.
        # A cut of other text can eat a whole word.
        # Anything the scanner cannot place ends the scan with nothing printed, so the command passes.
        # Rule 3: a loop found inside an open { ( if do case waits in $hit until every one has closed. When
        # one never closes, the scanner lost count, so the command passes. The zsh form if ... { } does that.
        # Rule 4: a command that can set a variable whose name the scanner cannot read (read $n, export $(cat f),
        # ${(P)n::=x}) may have set any of them, so every value is dropped and the loop passes (lose).
        # %v: variable => value, each run of non-space cut to "x". Not in %v: an array, or not known.
        # A key "F#" marks a number or a tied name (integer F, typeset -T F f), whose value is never the text given to it.
        # %n: names a function body sets, never flagged again, since a later call may set them. "*" is every name.
        # $ext: the command is an outside program, so its redirects and file patterns expand in a child and set nothing here.
        our $t = $_; our ($self, $depth, $frames, $stray, $infn, $ext, $hit, $blind) = ("", 0, 0, 0, 0, 0); my (%v, %n, %touch, $seq, @hd);
        my $N = qr/[A-Za-z_]\w*/; my $end = qr/(?=[\s;&|()<>]|\z)/;
        sub squash { my $s = shift; $s =~ s/\S+/x/g; $s =~ s/\s+/ /g; $s =~ /x x/ ? "x x" : $s }
        sub forget { for (@_) { delete $v{$_}; $touch{$_} = ++$seq } }
        sub lose { forget(grep { !/#/ } keys %v); $n{"*"} = 1 if $infn && !$_[0] } # lose(1): only names local to the function
        # Arithmetic sets a name with F = 1, F += 1, F++ or ++F.
        sub math { forget($_[0] =~ /(?<!\w)([A-Za-z_]\w*+)\s*+(?:(?:<<|>>|\*\*|&&|\|\||\^\^|[-+*\/%&|^])?=(?!=)|\+\+|--)/g, $_[0] =~ /(?:\+\+|--)\s*($N)/g) }
        # The e qualifier of a file pattern runs code: *(e:F=1:).
        sub quals { while (!$ext && $_[0] =~ /\([^\s|()]*e[^\w\s|)]([^()]*)\)/g) { forget($1 =~ /(?<![\w\/.|-])($N)\+?=/g) } }
        sub value { my $s = $n{"*"} || $n{$_[0]} ? undef : $v{$_[0]}; $s eq "" && (!defined $s || $_[0] eq $self) ? "x" : $s }
        sub skip_to { # past the closer of an open bracket
          my ($open, $close, $d) = (@_, 1);
          while ($d) {
            if ($t =~ /\G[^\\\x27"\$\x60(){}#]+/gc || $t =~ /\G\\./gcs || $t =~ /\G(?<=[\s(])#[^\n]*/gc || $t =~ /\G\x27[^\x27]*\x27/gc) { next }
            if ($t =~ /\G"/gc) { dq() } elsif ($t =~ /\G\$/gc) { expand() } elsif ($t =~ /\G\x60/gc) { tick() }
            elsif ($t =~ /\G(.)/gcs) { $d++ if $1 eq $open; $d-- if $1 eq $close } else { exit }
          }
        }
        # $(echo $V | tr " " "\n" | sort) prints every word of $V, so the result is still one long string.
        sub output {
          my $s = shift; my $q = qr/["\x27]/;
          length $s < 2000 && $s =~ /^[\s(]*(?:echo|print|printf)(?:\s+-\w+)*(?:\s+$q%s(?:\\n)?$q)?\s+"?\$\{?($N)\}?"?[\s)]*((?:\|\s*(?:sort(?:\s+-\w+)*|uniq|cat|xargs\s+-n\s*1|tr(?:\s+-s)?\s+(?:$q[^"\x27]+$q|[^\s"\x27-][^\s"\x27]*)\s+$q(?:\\n|\\t|\\012|\s)$q)[\s)]*)*)$/ ? value($1) : "x"
        }
        sub sub_shell { my ($b, %s) = (pos $t, %v); local ($self, $infn, $ext) = ("", 0, 0); list(")"); %v = %s; output(substr $t, $b, pos($t) - $b - 1) }
        sub tick {
          my $b = pos $t; until ($t =~ /\G\x60/gc) { $t =~ /\G[^\x60\\]+/gc || $t =~ /\G\\./gcs or exit }
          my $s = substr $t, $b, pos($t) - $b - 1;
          if ($s !~ /\\[\x60\$\\"]/) { my %s = %v; { local ($t, $self, $infn, $ext) = ($s, "", 0, 0); list("") } %v = %s }
          output($s)
        }
        sub expand { # after a $; returns the text and the variable when the whole string comes through
          if ($t =~ /\G\(\(/gc) { # $(( F = 1 )) and F++ set the name too
            my $b = pos $t; skip_to("(", ")"); $t =~ /\G\)/gc or exit;
            math(substr $t, $b, pos($t) - $b); return "x";
          }
          math($1) if $t =~ /\G(?:[A-Za-z_]\w*+)?\[(?!\()([^\]"]*)\]/; # $[F = 1] and $a[F = 1]
          return sub_shell() if $t =~ /\G\(/gc;
          if ($t =~ /\G\{/gc) {
            my $b = pos $t; $t =~ /\G#/gc;
            while ($t !~ /\G\}/gc) {
              if ($t =~ /\G[^\\"\$\x60}]+/gc || $t =~ /\G\\./gcs) { next }
              if ($t =~ /\G"/gc) { dq() } elsif ($t =~ /\G\$/gc) { expand() } elsif ($t =~ /\G\x60/gc) { tick() } else { exit }
            }
            my $s = substr $t, $b, pos($t) - $b - 1;
            # ${F::=x} always sets F. ${(P)n::=x} sets the name n holds, and (e) runs any ${...} in the value.
            my ($flags, $rest) = $s =~ /^(?:\(([^)]*)\))?(.*)/s; $flags =~ s/([^\w\s#@~^%-]).*?\1//gs;
            lose() if $flags =~ /e/ || $flags =~ /P/ && $rest =~ /::=/;
            forget($1) if $rest =~ /^($N)(?:\[[^\]]*\])?::=/;
            # A subscript and an offset are arithmetic: ${a[F = 1]}, ${a: F = 1}.
            math($1) if $rest =~ /^[#^=~+]*$N\[(?!\()([^\]]*)\]/;
            math($1) if $rest =~ /^$N(?:\[[^\]]*\])?:(?=[\s\d(])(.*)/s;
            return $s =~ /^($N)(?:\[[@*]\])?(?:$|:?[-=?]|(?:##?|%%?)[.\/][\w.\/-]*$|\/\/?[#%]?\.[\w.-]*(?:\/|$))/ ? (value($1), $1) : "x";
          }
          return $t =~ /\G(?:\[|:[A-Za-z])/ ? "x" : (value($1), $1) if $t =~ /\G($N)/gc;
          $t =~ /\G(?:\w+|[?!#*@\$-])/gc ? "x" : "\$"
        }
        sub dq {
          my $s = "";
          until ($t =~ /\G"/gc) {
            if ($t =~ /\G([^"\\\$\x60]+)/gc) { $s .= squash($1) } elsif ($t =~ /\G\\\n/gc) { } elsif ($t =~ /\G\\./gcs) { $s .= "x" }
            elsif ($t =~ /\G\$/gc) { $s .= (expand())[0] } elsif ($t =~ /\G\x60/gc) { $s .= tick() } else { exit }
          }
          $s
        }
        sub word { # one shell word: its value, and the variables that stand in it unquoted and whole
          # A word with a literal / builds a path from the value, so it may hold spaces on purpose.
          # $stray: the word ends in a bare } with no { before it, as in { echo a}. zsh reads that as a closer.
          my ($s, $glob, $path, $deep, $glue, @use) = ("", 0, 0, 0, 0);
          while (1) {
            my $was = $glue; $glue = 0;
            if ($t =~ /\G([^\s;&|()<>\\\x27"\$\x60]+)/gc) {
              my $p = $1; $s .= "x"; $glob ||= $p =~ /[*?\[]/; $path ||= index($p, "/") >= 0;
              for ($p =~ /[{}]/g) { $glue = 0; if ($_ eq "{") { $deep++ } elsif ($deep) { $deep-- } else { $glue = 1 } }
              $glue = 0 if $p !~ /\}\z/;
            }
            elsif ($t =~ /\G\\\n/gc) { }
            elsif ($t =~ /\G\\(.)/gcs) { $path ||= $1 eq "/"; $s .= "x" }
            elsif ($t =~ /\G\x27([^\x27]*)\x27/gc) { $path ||= index($1, "/") >= 0; $s .= squash($1) }
            elsif ($t =~ /\G\$\x27/gc) { until ($t =~ /\G\x27/gc) { if ($t =~ /\G([^\x27\\]+)/gc) { $path ||= index($1, "/") >= 0; $s .= squash($1) } elsif ($t =~ /\G\\./gcs) { $s .= "x" } else { exit } } }
            elsif ($t =~ /\G\$?"/gc) { my $b = pos $t; $s .= dq(); $path ||= index(substr($t, $b, pos($t) - $b), "/") >= 0 }
            elsif ($t =~ /\G\$/gc) { my ($x, $u) = expand(); $s .= $x; push @use, $u if defined $u }
            elsif ($t =~ /\G\x60/gc) { $s .= tick() }
            elsif ($t =~ /\G[<>]\(/gc) { sub_shell(); $s .= "x" }
            elsif ($t !~ /\G\([ \t]*\)/ && $t =~ /\G\(/gc) {
              my $b = pos($t) - 1; skip_to("(", ")"); $s .= "x"; $glob = 1; quals(substr $t, $b, pos($t) - $b);
            }
            else { $stray = $was; last }
          }
          $s = squash($s); ($s, $glob || $path ? () : @use)
        }
        sub list { # commands up to $stop, or to the end of the text
          my $stop = shift; exit if ++$depth > 50;
          my ($start, $redir, $decl, $cmd, $fn, $maybe, $more, $closed, @pend, @st) = (1, 0, 0, "", 0, 0, 0);
          # For the command being read: %was holds the values before it, $mod a word like noglob came first, $dyn its
          # name is an expansion, $num it makes numbers or tied names, $fmt it has a number format, $opts its options
          # may go on, $argn counts its arguments, $prev is the last one, $named a plain name was among them, $global it sets names outside the function.
          my %was = %v; my ($mod, $dyn, $num, $fmt, $opts, $argn, $prev, $named, $global) = (0, 0, 0, 0, 1, 0, "", 0, 0);
          # A command ended. An assignment counts only when no command word followed it. A part of a pipe
          # that is not the last one, and a background job, run in a subshell and set nothing here. One
          # that may not run (after && or ||, in an if, a loop or a case) cannot flag a name last seen as not a
          # string. A newline right after && || or | does not end the command ($more).
          my $done = sub {
            forget("REPLY", "reply") if $cmd eq "read" && !$named;
            if ($_[0]) { if (defined $closed) { forget(grep { $touch{$_} > $closed } keys %touch) } else { %v = %was } }
            else {
              for (@pend) {
                my ($name, $add, $s) = @$_; my $seen = $touch{$name} && !defined $v{$name}; $touch{$name} = ++$seq if $cmd ne "private";
                if (!defined $s || $v{"$name#"} || $seen && ($maybe || grep { $_->[4] } @st)) { delete $v{$name} }
                elsif (!$add) { $v{$name} = $s }
                elsif (defined $v{$name}) { $v{$name} = squash($v{$name} . $s . ((grep { $_->[0] eq "do" } @st) ? $s : "")) }
              }
            }
            @pend = (); ($start, $redir, $decl, $cmd, $closed) = (1, 0, 0, "", undef); %was = %v;
            ($mod, $dyn, $num, $fmt, $opts, $argn, $prev, $named, $global, $ext) = (0, 0, 0, 0, 1, 0, "", 0, 0, 0);
          };
          # Both record the pending assignment first, so it lands in the scope it was written in.
          my $open = sub { my $kind = shift; $done->(0); $frames++; push @st, [$kind, $fn, $seq, {%v}, $maybe || $kind =~ /if|do|case/ ? 1 : 0]; if ($fn) { %v = (); $fn = 0; $infn++ } %was = %v };
          my $close = sub {
            $done->(0); my $f = pop @st; exit if !$f || $f->[0] ne $_[0];
            $infn-- if $f->[1];
            my @set = grep { $touch{$_} > $f->[2] } keys %touch;
            %v = %{$f->[3]} if $f->[1] || $_[0] eq "(";
            if ($f->[1] && $_[0] ne "(") { forget(@set); $n{$_} = 1 for @set }
            $closed = $f->[2];
            if (!--$frames && defined $hit) { print $hit; exit }
          };
          while (1) {
            next if $t =~ /\G[ \t\r]+/gc || $t =~ /\G\\\n/gc || $t =~ /\G#[^\n]*/gc || $t =~ /\G\d+(?=[<>])/gc;
            if ($t =~ /\G\z/gc) { exit if $stop || @st; $done->(0); last }
            if ($t =~ /\G\n/gc) {
              if (!$more) { $done->(0); $maybe = 0 }
              while (my $h = shift @hd) { while (1) { $t =~ /\G([^\n]*)(?:\n|\z)/gc or exit; my $l = $1; $l =~ s/^\t+// if $h->[0]; last if $l eq $h->[1]; exit if $t =~ /\G\z/;
                next if $h->[2]; forget($l =~ /\$\{($N)::=/g); math($_) for $l =~ /\$\(\((.*?)\)\)/g } }
              next;
            }
            $more = 0;
            if ($t =~ /\G<<(-?)(?!<)/gc) {
              my $tab = $1; $t =~ /\G[ \t]*((?:\\.|\x27[^\x27\n]*\x27|"[^"\n]*"|[^\s;&|<>()\x27"\\])+)/gc or exit;
              # A quoted end word, or an outside program, means the body sets nothing here.
              my $w = $1; my $q = $w =~ s/[\\\x27"]//g; push @hd, [$tab, $w, $q || $ext]; next;
            }
            # exec {F}>file puts a number in F.
            if (!$start && $t =~ /\G\{($N)\}(?=[<>])/gc) { forget($1) if !$ext; next }
            if ($t !~ /\G[<>]\(/ && $t =~ /\G(?:<<<|&>>?[|!]?|[<>][<>]?[&|!]?)/gc) { $redir = 1; next }
            if ($t =~ /\G(&&|\|\||;[;&|]?)/gc) { my $op = $1; $done->(0); $maybe = $more = $op !~ /^;/; next }
            if ($t =~ /\G([&|])[&|!]?/gc) {
              # A compound command before the | may have reset $maybe for its own inner commands.
              if ($1 eq "|") { $more = 1; $maybe = 1 if defined $closed }
              $done->(1); next;
            }
            if ($t =~ /\G\)/gc) {
              $done->(0);
              if (@st && $st[-1][0] eq "case") { next } elsif (@st) { $close->("(") } elsif ($stop) { last } else { exit }
              next;
            }
            if ($t =~ /\G\([ \t]*\)/gc) { @pend = (); ($fn, $start, $cmd) = (1, 1, ""); $t =~ /\G\s+/gc; next if $t =~ /\G[({]/; exit }
            if ($start && !$redir) {
              if ($t =~ /\G(?:for\s*)?\(\(/gc) { my $b = pos $t; skip_to("(", ")"); $t =~ /\G\)/gc or exit; forget(substr($t, $b, pos($t) - $b) =~ /($N)/g); next }
              if ($t =~ /\G\[\[(?=\s)/gc) { # up to ]], where then, do or a closer may follow with no ;
                my $from = pos $t;
                until ($t =~ /\G\]\](?=[\s;&|()<>}]|\z)/gc) { next if $t =~ /\G[\s;&|()<>]+/gc; my $b = pos $t; word(); exit if pos($t) == $b }
                my $s = substr $t, $from, pos($t) - $from;
                forget(qw(MATCH MBEGIN MEND match mbegin mend)) if $s =~ /=~|\(#[mb]/;
                while ($s =~ /(\S+)\s+-(?:eq|ne|lt|le|gt|ge)\s+(?=(\S+))/g) { my ($l, $m) = ($1, $2); math($l); math($m) }
                next;
              }
              if ($t =~ /\G\(/gc) { $open->("("); next }
              if ($t =~ /\G(?:then|else|elif|while|until|time|always|coproc|!)$end/gc) { $done->(0); next }
              if ($t =~ /\G(\{|(?:do|if)$end)/gc) { $open->($1); next }
              if ($t =~ /\G(\}|(?:done|fi|esac)(?=[\s;&|()<>}]|\z))/gc) { $close->({"}" => "{", done => "do", fi => "if", esac => "case"}->{$1}); next }
              if ($t =~ /\Gcase\s+/gc) { word(); $t =~ /\G\s+in$end/gc or exit; $open->("case"); next }
              if ($t =~ /\Gfunction\s+[\w.:-]+\s*(?:\(\s*\)\s*)?(?=\{)/gc) { $fn = 1; next }
              if ($t =~ /\Grepeat\s+(?=\S)/gc) { word(); $blind = 1; next }
              if ($t =~ /\Gfor\s+((?:(?!in\s)$N\s+)+?)\(/gc) { my @names = split " ", $1; skip_to("(", ")"); forget(@names); next }
              if ($t =~ /\Gfor\s+((?:$N\s+)+?)in(?=\s)/gc) {
                my @names = split " ", $1;
                while (1) {
                  next if $t =~ /\G[ \t\r]+/gc || $t =~ /\G\\\n/gc || $t =~ /\G#[^\n]*/gc;
                  last if $t =~ /\G(?:[;\n]|\z)/;
                  my $b = pos $t; my ($s, @use) = word(); exit if pos($t) == $b;
                  for (@use) { if (!$blind && value($_) eq "x x") { $hit //= $_; if (!$frames) { print $hit; exit } } }
                }
                forget(@names); $start = 0; $cmd = "for"; next;
              }
            }
            if (($start && !$mod || $decl) && !$redir) {
              if ($t =~ /\G($N)\+?=\(/gc) { my ($name, $b) = ($1, pos $t); skip_to("(", ")"); quals(substr $t, $b, pos($t) - $b - 1); push @pend, [$name, 0, undef]; next }
              if ($t =~ /\G($N)(\+?)=/gc) {
                my ($name, $add) = ($1, $2); local $self = (grep { $_->[0] eq "do" } @st) ? $name : "";
                my $b = pos $t; push @pend, [$name, $add, (word())[0]];
                # integer G=F=3 is arithmetic, and sets F too.
                if ($num) { $v{"$name#"} = 1; math(substr $t, $b, pos($t) - $b) }
                next;
              }
            }
            # zsh reads a bare } as a closer after the arguments too, at the start of a word or at the end of one.
            if (!$start && !$redir && $t =~ /\G\}/gc) { $close->("{"); next }
            # After eval, emulate and the like no loop can be judged, but the scan goes on to count the closers.
            my $b = pos($t) // 0; my %old = %v; word(); my $w = substr $t, $b, pos($t) - $b; exit if $w eq "";
            $blind = 1 if $w =~ /sh_?word_?split|\bemulate\b|^functions\[/i;
            my $shut = $stray; chop $w if $shut;
            if ($redir) { $redir = 0; %v = %old if $ext; $close->("{") if $shut; next }
            # zsh drops quotes and backslashes anywhere in a word: \typeset, read F\?p, read "F"?p, unset \F.
            (my $u = $w) =~ tr/"\x27\\//d;
            my $open_name = $w !~ /^\x27/ && $w =~ /^[^=?]*[\$\x60]/; # an expansion stands where a name would
            if ($start) {
              # The word after these is still the command, but only nocorrect may stand before a plain F=x.
              if ($u =~ /^(?:builtin|noglob|nocorrect|-)$/ && !$shut) { $mod = 1 if $w ne "nocorrect"; next }
              if ($w =~ /^($N)\[([^\]]*)/) { forget($1); math($2); next if $w =~ /\]\+?=/ }
              $dyn = $w =~ /^"?[\$\x60]/;
              # F=x $C sets F for good when $C is empty.
              forget(map { $_->[0] } @pend) if $dyn;
              ($start, $cmd) = (0, $u); @pend = ();
              $decl = $cmd =~ /^(?:export|readonly|local|typeset|declare|private|integer|float)$/;
              $num = $cmd =~ /^(?:integer|float)$/;
              $ext = $cmd =~ /\/|^(?:awk|cat|curl|cut|docker|find|gh|git|grep|head|jq|ls|perl|python3?|rg|sed|sort|ssh|tail|tee|tr|uniq|wc|xargs)$/;
              $blind = 1 if $cmd =~ /^(?:eval|source|\.|foreach|select)$/;
            }
            else {
              $argn++;
              my $o = $opts && $u =~ /^[-+]./ && $u !~ /^--$/;
              # let takes arithmetic, so any name in it may be set.
              if ($cmd eq "let") { forget($w =~ /($N)/g); lose() if $w =~ /\$\{?\w+\}?\s*(?:[-+*\/%&|^]?=(?!=)|\+\+|--)/ }
              # set -y turns word splitting on, and set $x may do so.
              elsif ($cmd =~ /^(?:set|setopt)$/) {
                $blind = 1 if $opts && ($u =~ /^-[A-Za-z]*y/ || $w =~ /^(?:-[^\x27]*|")?[\$\x60]/);
                forget($1) if $o && $u =~ /^[-+][A-Za-z]*?A($N)$/;
                forget($1) if $u =~ /^($N)$/;
              }
              else {
                # A trap on every command may set anything.
                $blind = 1 if $cmd eq "trap" && $u =~ /^(?:DEBUG|ERR|ZERR)$/;
                math($u) if $cmd =~ /^(?:shift|return|exit|break|continue)$/;
                # echo and print show their words, so only an outer pair of quotes comes off there.
                my $e = $u; if ($cmd =~ /^(?:echo|print)$/) { ($e = $w) =~ s/^(["\x27])(.*)\1$/$2/s }
                # A command handed the name may set it, quoted or not: read F, unset F, printf -v "F", read "F?prompt".
                if ($e =~ /^($N)(?:\?|$)/) { $named = 1; forget($1) if $cmd !~ /^(?:export|readonly)$/ }
                if ($decl) {
                  $num = 1 if $o && $u =~ /^-[A-Za-z]*[iEFT]/;
                  if ($num && $u =~ /^($N)(?:=(.*))?$/s) { my $x = $2; $v{"$1#"} = 1; forget($1); math($x) }
                  # export "F=x": the quotes hide the assignment from the match above.
                  forget($1) if $u =~ /^($N)\+?=/;
                  forget($1 =~ /$N/g) if $u =~ /^([^=]*\{[^=]*)/;
                  # In a function these set a local name, unless -g or export is there.
                  $global = 1 if $cmd eq "export" || $o && $u =~ /^-[A-Za-z]*g/;
                  lose(!$global) if $open_name;
                }
                elsif ($dyn) { forget($1) if $u =~ /^($N)\+?=/ }
                elsif ($cmd =~ /^printf?$/) {
                  # print -vF x: the name is stuck to the flag. printf has no such form in zsh.
                  forget($1) if $o && $cmd eq "print" && $u =~ /^-[A-Za-z]*?v($N)$/;
                  lose() if $opts && $prev =~ /^-[A-Za-z]*v$/ && $open_name;
                  # printf %d F=3 reads its argument as arithmetic.
                  math($u) if $fmt; $fmt ||= $u =~ /%[^a-zA-Z%]*[diouxXeEfFgG]/;
                }
                elsif ($cmd =~ /^(?:read|unset|vared|getopts)$/) {
                  forget("OPTARG", "OPTIND") if $cmd eq "getopts";
                  delete $v{"$u#"} if $cmd eq "unset";
                  lose() if $cmd eq "unset" && $o && $u =~ /m/;
                  lose() if $open_name && ($cmd eq "getopts" ? $argn == 2 : $prev !~ /^-[A-Za-z]*[dkptu]$/);
                  # read {F,G} and read "F[1,3]"
                  forget($1 =~ /$N/g) if $u =~ /^([^?]*(?:\{|\[[^\]]*,)[^?]*)/;
                }
                # Module commands that store a result: strftime -sF, zstat -A F, zparseopts v=F.
                elsif ($cmd =~ /^(?:z?stat|strftime|sys(?:read|open|write)|z(?:select|style|format|parseopts|socket|system|regexparse)|pcre_match)$/) {
                  forget("REPLY") if $cmd eq "zsocket";
                  if ($u =~ /^-[A-Za-z](\w{1,99})$/) { my $x = $1; forget(map { substr $x, $_ } 0 .. length($x) - 1) }
                  forget($1) if $u =~ /=($N)$/;
                  lose() if $w =~ /=[\$\x60]/ || $open_name && $prev =~ /^-[A-Za-z]*[AHacfosuv]$/;
                }
              }
              # Options end at -- or at the first plain word that is not the value of a flag.
              $opts = 0 if $u =~ /^--?$/ || $u !~ /^[-+]/ && $prev !~ /^-[A-Za-z]*[CfouvxX]$/;
              $prev = $u;
            }
            $close->("{") if $shut;
          }
          $depth--;
        }
        pos($t) = 0; list("");' 2>/dev/null)
      if [ -n "$_c25_loop" ]; then
        _c25_msg="Blocked: \`for ... in \$$_c25_loop\` runs once, because \$$_c25_loop holds several words and zsh (the Bash tool shell) does not word-split unquoted variables. Split it with \${=$_c25_loop}, or use an array: ${_c25_loop}=(word word); for x in \"\${${_c25_loop}[@]}\". If one pass is intended, quote it: \"\$$_c25_loop\"."
      fi
    fi
  fi
  if [ -n "$_c25_msg" ]; then
    jq -n --arg m "$_c25_msg" '{hookSpecificOutput:{hookEventName:"PreToolUse",permissionDecision:"deny",permissionDecisionReason:$m}}'
    exit 0
  fi
fi

# --- Check 26: moving the IBL5 main checkout off master (DENY) ---
# On 2026-11-21 a headless /pr-review session (fired by bin/pr-review-now, which runs from the
# main checkout) ran `gh pr checkout 4174 --detach` there to test the PR. That left
# ~/GitHub/IBL5 on a detached PR commit for 6 minutes, under every job that reads master from it
# (the post-plan harness, wt-sync, automouse). Denies, when the command's effective dir is the
# main checkout: `gh pr checkout`, and `git checkout`/`git switch` to anything except `master`.
# Allowed: path restores (`git checkout [<ref>] -- <path>`), a bare `git checkout`, and
# `git checkout/switch [-q] master`. Effective dir follows `cd X` segments and `git -C X`.
# Heredoc bodies are skipped. Scripts that switch branches internally are out of reach.
if [ -n "$cmd" ]; then
  _c26_text=$(_strip_heredocs <<<"$cmd" 2>/dev/null || printf '%s' "$cmd")
  _c26_main="$HOME/GitHub/IBL5"
  _c26_hit=""
  while IFS=$'\t' read -r _c26_dir _c26_what; do
    [ -n "$_c26_what" ] || continue
    _c26_dir="${_c26_dir/#\~/$HOME}"
    _c26_dir="${_c26_dir//\$HOME/$HOME}"
    _c26_abs=$(cd "$cwd" 2>/dev/null && cd "${_c26_dir:-.}" 2>/dev/null && pwd -P)
    [ -n "$_c26_abs" ] || continue
    _c26_top=$(git -C "$_c26_abs" rev-parse --show-toplevel 2>/dev/null)
    _c26_mainp=$(cd "$_c26_main" 2>/dev/null && pwd -P)
    if [ -n "$_c26_top" ] && [ "$_c26_top" = "$_c26_mainp" ]; then
      _c26_hit="$_c26_what"; break
    fi
  done < <(printf '%s\n' "$_c26_text" | perl -ne '
    BEGIN { our $dir = "." }
    for my $seg (split /&&|\|\||[;&|\n()]/) {
      $seg =~ s/^\s+|\s+$//g;
      $seg =~ s/^(?:[A-Za-z_]\w*=\S*\s+)+//;
      $seg =~ s/^command\s+//;
      if ($seg =~ /^(?:cd|pushd)\s+(\S+)\s*$/) { ($dir = $1) =~ s/^["\x27]|["\x27]$//g; next }
      if ($seg =~ /^gh\s+pr\s+checkout\b/) { print "$dir\tgh pr checkout\n"; next }
      if ($seg =~ /^git\s+(?:-C\s+(\S+)\s+)?(?:-c\s+\S+\s+)*(checkout|switch)\b(.*)$/) {
        my ($c, $verb, $rest) = ($1, $2, $3);
        my $d = $dir; if (defined $c) { ($d = $c) =~ s/^["\x27]|["\x27]$//g }
        next if $rest =~ /(?:^|\s)--(?:\s|$)/;
        my @t = split " ", $rest;
        my $bad = grep { /^-(?:[bBc]|-detach|-orphan|-create|-force-create)$/ } @t;
        my @refs = grep { !/^-/ } @t;
        next if !$bad && (!@refs || !grep { $_ ne "master" } @refs);
        print "$d\tgit $verb $rest\n";
      }
    }' 2>/dev/null)
  if [ -n "$_c26_hit" ]; then
    jq -n --arg hit "$_c26_hit" --arg main "$_c26_main" '{hookSpecificOutput:{hookEventName:"PreToolUse",permissionDecision:"deny",permissionDecisionReason:("Blocked: `\($hit)` would move the main checkout (\($main)) off master. Background jobs (post-plan, wt-sync, automouse) read master from it, and the main-checkout guard DMs the owner when it drifts. To run or read a PR'"'"'s code: use its worktree if one exists (`git worktree list | grep <branch>`, then run there with `cd <path> && ...` or `git -C <path> ...`), or make a throwaway one: `git fetch origin pull/<N>/head && git worktree add --detach /tmp/pr-<N> FETCH_HEAD` (remove it after with `git worktree remove /tmp/pr-<N>`). To read one file at a ref: `git show <ref>:<path>`.")}}'
    exit 0
  fi
fi

# --- Check 27: PoGO phone-busy check by `ps | grep` (DENY) ---
# 2026-11-22 audit (last 40 PoGO sessions): 105 `ps`/`pgrep` phone checks printed 140.6k chars,
# 10 of them over 4 KB, because `pogo|skills` matched every Claude process and shell wrapper.
# `python3 skills/shared/session.py busy` reads the phone locks instead (~50 chars, no phone touched).
# Only in the PoGO repo and its worktrees ($in_pogo). Heredoc bodies skipped.
# Fires when one pipeline starts with `ps` and pipes into a grep whose own arguments name
# pogo/skills/a PoGO script, or when a `pgrep` names one. Quotes are read whole, so a `;` or `|`
# inside a pattern doesn't split it. `docker ps` and a grep in another command don't count
# (2026-12-20: `grep x .claude/skills/f; docker ps; launchctl list | grep y` was denied).
in_pogo=0
[ -n "$common" ] && [ "$common" = "$HOME/PoGO-inventory-scripts/.git" ] && in_pogo=1
if [ "$in_pogo" = 1 ] && [ -n "$cmd" ]; then
  _c27=$(_strip_heredocs <<<"$cmd" 2>/dev/null || printf '%s' "$cmd")
  if printf '%s' "$_c27" | perl -0777 -ne '
      my $word  = qr/pogo|skills|caffeinate|watch\\?\.py|run\\?\.py|gift|pvpc|ivc|tradeable|dex\\?\.py/i;
      my $arg   = qr/(?:\x27[^\x27]*\x27|"(?:\\.|[^"\\])*"|\\.|[0-9]?>&[0-9]|&>|[^;&|\x27"\\\n])/s;
      my $start = qr/(?:^|[;&|(`\n{!]|\b(?:do|then|else|if|while|until)\s)\s*(?:(?:\w+=\S*|sudo|command|env|time|exec)\s+)*(?:\/\S*\/)?/;
      while (/${start}pgrep\s($arg*)/g) { exit 0 if $1 =~ $word }
      while (/${start}ps\s$arg*((?:\|(?!\|)&?\s*$arg*)+)/g) {
        my $rest = $1;
        while ($rest =~ /\G\|&?\s*($arg*)/g) {
          my $stage = $1;
          exit 0 if $stage =~ /^(?:\w+=\S*\s+|command\s+)*(?:\/\S*\/)?[ef]?grep\s/ && $stage =~ $word;
        }
      }
      exit 1' 2>/dev/null \
    && ! printf '%s' "$_c27" | grep -q 'session.py busy'; then
    jq -n '{hookSpecificOutput:{hookEventName:"PreToolUse",permissionDecision:"deny",permissionDecisionReason:"Use `python3 ~/PoGO-inventory-scripts/skills/shared/session.py busy` to see what is using each phone (one line per phone plus any skill script running). A `ps | grep pogo|skills` matches every Claude process and printed 10-15 KB. For a process that is not a PoGO phone script, grep for its exact name (not pogo/skills)."}}'
    exit 0
  fi
fi

# --- Check 2: main.localhost while inside a worktree ---
if [ "$in_worktree" = 1 ] && printf '%s' "$cmd" | grep -q 'main\.localhost'; then
  jq -n --arg slug "$slug" '{hookSpecificOutput:{hookEventName:"PreToolUse",permissionDecision:"deny",permissionDecisionReason:("You are inside a worktree but the command targets main.localhost (the MAIN repo Docker stack). Use \($slug).localhost instead. See .claude/rules/worktree-hostname.md.")}}'
  exit 0
fi

# --- Check 16: https:// on a `<host>.localhost` URL (the local stack is HTTP-only) ---
# Traefik binds 127.0.0.1:80 only — there is no TLS entrypoint, so https://<slug>.localhost
# fails at connect (curl exit 7). The failed curl is self-correcting and cheap; the costly case
# is the scheme leaking into AUTHORED TEXT, because every authoring path is a Bash command:
# the plan-architect appends its Verification Matrix via a `cat >>` heredoc, and /post-plan
# copies Truly-manual rows VERBATIM into the PR body via `gh pr create/edit --body`. PR #1903
# shipped `https://draft-class-csv-uploader.localhost/...` to a human reviewer, who could not
# reach the page. One check covers plan authoring, PR body writes, and curl alike.
# Matches the SUBDOMAIN form only. Bare `https://localhost:PORT` is a legitimate pattern in
# other repos on this machine (this guard is registered at USER level, so it fires everywhere)
# and is deliberately left alone; the census found zero non-transcript hits at this pattern.
# Also derefs `--body-file <path>` so a file-based `gh pr create/edit` body is scanned too.
_c16_hay="$cmd"
for _c16_f in $(printf '%s' "$cmd" | grep -oE -- '--body-file[= ]+[^[:space:]]+' | sed -E 's/^--body-file[= ]+//' | tr -d "\"'"); do
  if [ -f "$_c16_f" ]; then
    _c16_hay="$_c16_hay
$(cat "$_c16_f")"
  fi
done
if printf '%s' "$_c16_hay" | grep -Eq 'https://[a-z0-9-]+\.localhost'; then
  jq -n '{hookSpecificOutput:{hookEventName:"PreToolUse",permissionDecision:"deny",permissionDecisionReason:"The local Docker stack is HTTP-only — traefik binds 127.0.0.1:80 with no TLS entrypoint, so an https:// URL on a <host>.localhost address fails at connect and a reviewer following it hits a dead link (PR #1903). Use http:// instead. This fires on the command text itself, so it also catches the scheme leaking into a plan Verification Matrix (cat >> heredoc) or a PR body (gh pr create/edit --body/--body-file). If you genuinely need the literal string (searching for offenders, writing this guard test), express the host part as a character class so it does not match, or use the Grep tool instead of Bash."}}'
  exit 0
fi

# --- Check 23: drifted ## Manual Testing in a `gh pr create/edit --body-file` body ---
# CI runs bin/check-pr-manual-testing on the live PR body, and /post-plan runs it before the
# first create. A later `gh pr edit --body-file` rewrite skipped both and only failed in CI
# (PR #3467: prose-only section, no sentinel). Run the same checker on the file before it
# leaves the machine. Only exit 1 (drifted) denies; exit 0 (absent/well-formed) and exit 2
# (usage, missing file) pass, so the checker can never block an unrelated edit.
# Inline `--body '...'` is not parsed (shell quoting); --body-file / -F is the multi-section path.
if printf '%s' "$cmd" | grep -Eq '(^|[^[:alnum:]_-])gh[[:space:]]+pr[[:space:]]+(create|edit)([[:space:]]|$)'; then
  _c23_top=$(git -C "${cwd:-.}" rev-parse --show-toplevel 2>/dev/null)
  _c23_chk="$_c23_top/bin/check-pr-manual-testing"
  [ -x "$_c23_chk" ] || _c23_chk="$HOME/GitHub/IBL5/bin/check-pr-manual-testing"
  if [ -x "$_c23_chk" ]; then
    for _c23_f in $(printf '%s' "$cmd" | grep -oE -- '(--body-file[= ]+|-F[ ]+)[^[:space:]]+' | sed -E 's/^(--body-file[= ]+|-F[ ]+)//' | tr -d "\"'"); do
      [ -f "$_c23_f" ] || continue
      _c23_out=$("$_c23_chk" --body-file "$_c23_f" 2>&1 >/dev/null); _c23_rc=$?
      if [ "$_c23_rc" -eq 1 ]; then
        jq -n --arg out "$_c23_out" '{hookSpecificOutput:{hookEventName:"PreToolUse",permissionDecision:"deny",permissionDecisionReason:("bin/check-pr-manual-testing rejects this PR body, so the Meta checks CI job would fail after it lands (PR #3467). Fix the body file, then rerun.\n\n" + $out)}}'
        exit 0
      fi
    done
  fi
fi

# --- Check 17: run_in_background under CLAUDE_HEADLESS ---
# Print mode (`claude -p`) sweeps and kills background work whenever the main thread goes idle
# and nothing "awaitable" is left. Decompiled from the harness binary (2.1.241): the sweep
# predicate counts ONLY `local_agent` and `local_workflow` tasks as awaitable —
#   I2e(e){ if(e.type==="local_agent") return !cR(e); return e.type==="local_workflow" }
# A backgrounded Bash shell is `local_bash`, so it is never awaited. After a 5000ms grace the
# harness logs `print wind-down: killing background shell <id>` and exits. CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS=0
# does NOT cover this: it only disables the *ceiling* disjunct, not the "nothing awaitable left" one.
# Cost of the gap: the 2026-08-24 automouse impl of team-page-expiring-players-faded had all its
# Agent delegates land green, backgrounded three verification gates, went quiet, and was killed at
# 22:45:41 with two gates `stopped` — no handoff file, "Genuine impl failure (attempt 1/3)".
# Interactive sessions are unaffected (they re-invoke on completion), hence the CLAUDE_HEADLESS gate.
# Escape hatch: `bin/e2e-wt` legitimately exceeds the Bash tool's 600s cap and /post-plan Phase 5
# documents a mandatory in-turn BashOutput drain barrier for it; that one command stays allowed.
if [ "$bg" = "true" ] && [ -n "${CLAUDE_HEADLESS:-}" ] \
  && ! printf '%s' "$cmd" | grep -qE '(^|[^[:alnum:]_./-])(bin/)?e2e-wt([^[:alnum:]_-]|$)'; then
  jq -n '{hookSpecificOutput:{hookEventName:"PreToolUse",permissionDecision:"deny",permissionDecisionReason:"run_in_background is unsafe in a headless `claude -p` run. Print mode only waits on Agent/Task background work (`local_agent`/`local_workflow`); a backgrounded Bash shell is `local_bash` and is NEVER waited for — the moment you stop making foreground tool calls the harness kills every background shell after a 5s grace and exits, discarding their results and any handoff you had not written yet. Run this in the FOREGROUND instead: pass `timeout: 600000` (the Bash tool max, 10 min) and read the result in-turn. If the command genuinely cannot finish in 600s, split it (per-suite / per-directory) rather than backgrounding it. NOTE: this does NOT apply to Agent()/Task delegates — those ARE awaited across turns, and ending your turn to wait on one remains correct."}}'
  exit 0
fi

# --- Check 18: printing a secrets file without redaction (DENY) ---
# Trigger: 2026-09-08. A hand-rolled redaction over ibl5/IBLbot/.env used `\|` alternation
# in a BSD sed BRE, where `\|` is a GNU-only extension. It matched nothing, printed the file
# verbatim, and exited 0 — a live Discord bot token landed in the session transcript with no
# error to notice. Two root causes: wrong regex flavor, and ALLOW-LISTING which keys are
# secret (it guarded TOKEN/KEY only). A secrets file is entirely secret.
# Fix shape: one blessed reader (~/.claude/bin/show-secrets, redacts every value with sed -E),
# and this gate so the ad-hoc form is not reachable. There is no "careful enough" sed here —
# the failure mode is silent success, which discipline cannot detect.
# SCOPE: only fires when a PRINTING reader targets a secrets-family path. ls/test/cp/chmod/mv
# on a .env pass through (they do not put values in the transcript).
# ALLOWED IDIOMS (no deny): `show-secrets`; capture into a shell variable (`VAR=$(...)`, the
# value never reaches stdout); a full-value redaction (`s/=.*/`); key-names-only extraction
# (`cut -d= -f1`). Example/sample/template/dist files are stripped before matching, so
# .env.example and discord.config.example.php are always fine.
# ESCAPE HATCH: `touch /tmp/bash-guard-secrets-override` — ONE-SHOT, consumed on use.
# Like Check 6 this guards against accidents, not adversaries: `X=$(true); cat .env` slips
# through. Accepted — the allow-marker hole costs a contrived command, and denying the
# legitimate `VAR=$(grep ... .env | cut -d= -f2-)` capture idiom would cost real friction.
if [ -f /tmp/bash-guard-secrets-override ]; then
  rm -f /tmp/bash-guard-secrets-override
else
  # Strip example/sample/template/dist path tokens before matching — those are committed,
  # placeholder-only, and safe to print.
  _c18_scrub=$(printf '%s' "$cmd" | sed -E 's#[A-Za-z0-9_./~-]*\.(example|sample|template|dist)(\.php)?##g')
  # Path and reader must share one command SEGMENT (split on ; && || newline; a pipe stays
  # in-segment so `cat .env | x` still trips). 2026-10-22: the whole-command match denied
  # `ls .env*; sed -n 1,25p playwright.config.ts`. Exceptions to the split:
  #   - interpreters (awk/jq/perl/python) and quoted sub-shells (ssh, sh -c) are judged on
  #     the whole command, since a quoted program like `python3 -c "a; open('.env')"` or
  #     `ssh h 'f=x.config.php; grep k $f'` contains its own `;`;
  #   - a grep/rg segment with -l/-L/-c/-q and no pipe prints names or counts, never values.
  _c18_pathre='(^|[^A-Za-z0-9_.-])\.env([^A-Za-z0-9_-]|$)|(^|[^A-Za-z0-9_.-])\.env\.[A-Za-z0-9_.-]+|\.config\.php'
  _c18_readre='(^|[[:space:];&|(])(cat|bat|less|more|head|tail|nl|tac|xxd|od|strings|sed|grep|egrep|fgrep|rg|cut)([[:space:]]|$)'
  _c18_interpre='(^|[[:space:];&|(])(awk|jq|perl|python3?|ssh)([[:space:]]|$)|(^|[^A-Za-z0-9_])(ba|z)?sh[[:space:]]+-c([[:space:]]|$)'
  _c18_path=0; _c18_reader=0
  if printf '%s' "$_c18_scrub" | grep -Eq "$_c18_pathre" \
     && printf '%s' "$_c18_scrub" | grep -Eq "$_c18_interpre"; then
    _c18_path=1; _c18_reader=1
  fi
  while IFS= read -r _c18_seg; do
    [ "$_c18_reader" = 1 ] && break
    printf '%s' "$_c18_seg" | grep -Eq "$_c18_pathre" || continue
    printf '%s' "$_c18_seg" | grep -Eq "$_c18_readre" || continue
    if ! printf '%s' "$_c18_seg" | grep -q '|' \
       && printf '%s' "$_c18_seg" | grep -Eq '^[[:space:](]*(grep|egrep|fgrep|rg)[[:space:]]' \
       && ! printf '%s' "$_c18_seg" | sed -E 's/^[[:space:](]*(grep|egrep|fgrep|rg)[[:space:]]//' | grep -Eq "$_c18_readre" \
       && printf '%s' "$_c18_seg" | grep -Eq '[[:space:]](-[A-Za-z]*[lLcq][A-Za-z]*|--(files-with-matches|files-without-match|count|quiet))([[:space:]]|$)'; then
      continue
    fi
    _c18_path=1; _c18_reader=1
  done <<EOF
$(printf '%s\n' "$_c18_scrub" | awk '{ gsub(/&&|\|\||;/, "\n"); print }')
EOF
  _c18_allow=0
  printf '%s' "$cmd" | grep -Eq 'show-secrets' && _c18_allow=1
  printf '%s' "$cmd" | grep -Eq '[A-Za-z_][A-Za-z0-9_]*=\$\(' && _c18_allow=1
  printf '%s' "$cmd" | grep -Eq 's[^A-Za-z0-9]=\.\*' && _c18_allow=1
  printf '%s' "$cmd" | grep -Eq 'cut[[:space:]]+-d.?=.?[[:space:]]+-f1([^0-9-]|$)' && _c18_allow=1
  if [ "$_c18_path" = 1 ] && [ "$_c18_reader" = 1 ] && [ "$_c18_allow" = 0 ]; then
    jq -n '{hookSpecificOutput:{hookEventName:"PreToolUse",permissionDecision:"deny",permissionDecisionReason:"Reading a secrets file (.env family / *.config.php) with a printing reader — its values would land verbatim in the session transcript. Use the blessed reader instead: `~/.claude/bin/show-secrets <file>` redacts EVERY value (sed -E, no key-name allow-list). Do NOT hand-roll a redaction: on 2026-09-08 `sed -e '\''s/\\(TOKEN\\|KEY\\)=.*/…/'\''` silently no-opped because BSD sed has no `\\|` in BRE, and a live bot token was written to the transcript with exit 0. If you only need one value in a variable, capture it — `VAR=$(grep -m1 ^KEY= <file> | cut -d= -f2-)` — that idiom is already allowed. Genuinely need the raw file printed? `touch /tmp/bash-guard-secrets-override` (one-shot, consumed on use) and retry."}}'
    exit 0
  fi
fi

# --- Check 19: DENY local merge of master into a worktree branch ---
# Scope: $in_worktree = 1 only.
# Fires on: git [-C dir] merge <args> referencing master/origin/master, UNLESS --ff-only/--abort/
#   --continue/--quit is present (those are safe: ff-only, metadata-only, or a no-op).
# Fires on: git [-C dir] pull without --rebase/-r (any non-rebasing pull does a merge commit).
# Reason: a merge of master false-fails bin/pre-commit-hook's doc gate — HEAD is still the old tip
# after the merge, so every doc master brings in demands a last_verified bump.
if [ "$in_worktree" = 1 ]; then
  _c19_fire=0
  if printf '%s' "$cmd" | grep -Eq 'git([[:space:]]+-C[[:space:]]+[^[:space:]]+)?[[:space:]]+merge[[:space:]]' \
    && printf '%s' "$cmd" | grep -Eq '(^|[[:space:]])(origin/)?master([[:space:]]|$)' \
    && ! printf '%s' "$cmd" | grep -Eq -- '(--ff-only|--abort|--continue|--quit)([[:space:]]|$)'; then
    _c19_fire=1
  fi
  if [ "$_c19_fire" = 0 ] \
    && printf '%s' "$cmd" | grep -Eq 'git([[:space:]]+-C[[:space:]]+[^[:space:]]+)?[[:space:]]+pull([[:space:]]|$)' \
    && ! printf '%s' "$cmd" | grep -Eq -- '(--rebase|-r)([[:space:]]|$)'; then
    _c19_fire=1
  fi
  if [ "$_c19_fire" = 1 ]; then
    jq -n '{hookSpecificOutput:{hookEventName:"PreToolUse",permissionDecision:"deny",permissionDecisionReason:"A local merge of master into a PR branch false-fails bin/pre-commit-hook'\''s doc gate (HEAD is still the old tip, so every doc master brings in demands a last_verified bump). Rebase instead: git rebase --onto origin/master \"$(git merge-base HEAD origin/master)\" then push with an explicit lease: git push --force-with-lease=\"refs/heads/$br:$(git rev-parse origin/$br)\" origin \"HEAD:refs/heads/$br\". GitHub'\''s Update-branch button is fine (server-side), except while bin/post-plan-now is running on that branch."}}'
    exit 0
  fi
fi

# --- Check 20: DENY bare --force-with-lease that will no-op for lack of an upstream ---
# Machine-wide. Fires when ALL hold:
#   (a) command is a git push
#   (b) it contains --force-with-lease with NO = (i.e. not --force-with-lease=...)
#   (c) the push has no explicit refspec (no colon in the push arguments)
#   (d) the target branch has no upstream configured and fetchable
# Fail-open when the -C dir is an unexpanded variable or a nonexistent path.
# ALLOW: git push --force-with-lease origin HEAD:mybranch (explicit refspec with colon).
if printf '%s' "$cmd" | grep -Eq 'git([[:space:]]+-C[[:space:]]+[^[:space:]]+)?[[:space:]]+push' \
  && printf '%s' "$cmd" | grep -q -- '--force-with-lease' \
  && ! printf '%s' "$cmd" | grep -q -- '--force-with-lease='; then
  # Condition (c): explicit refspec contains a colon (e.g. HEAD:refs/heads/branch)
  if ! printf '%s' "$cmd" | grep -Eq 'push[^|&;]*:'; then
    # No explicit refspec — check upstream in the target directory
    _c20_dir="$cwd"
    _c20_c_arg=$(printf '%s' "$cmd" | grep -oE 'git[[:space:]]+-C[[:space:]]+[^[:space:]]+' | head -1 | sed -E 's/git[[:space:]]+-C[[:space:]]*//')
    if [ -n "$_c20_c_arg" ]; then
      case "$_c20_c_arg" in
        *'$'*) _c20_dir="" ;;   # unexpanded shell variable — fail open
        *)
          if [ -d "$_c20_c_arg" ]; then
            _c20_dir="$_c20_c_arg"
          else
            _c20_dir=""          # nonexistent path — fail open
          fi
          ;;
      esac
    fi
    if [ -n "$_c20_dir" ]; then
      # @{u} is git's upstream syntax, so the braces are literal.
      # shellcheck disable=SC1083
      _c20_upstream=$(git -C "$_c20_dir" rev-parse --abbrev-ref --symbolic-full-name @{u} 2>/dev/null)
      if [ -z "$_c20_upstream" ]; then
        jq -n '{hookSpecificOutput:{hookEventName:"PreToolUse",permissionDecision:"deny",permissionDecisionReason:"Bare --force-with-lease with no upstream fails with '\''no upstream configured'\'' and pushes nothing. Use: git push --force-with-lease=\"$b:$(git rev-parse origin/$b)\" -u origin \"HEAD:refs/heads/$b\" and then verify git rev-parse HEAD == origin/$b after a fetch."}}'
        exit 0
      fi
    fi
    # else: dir unresolvable — fail open (allow)
  fi
fi

# --- Check 21: DENY chaining git commit then git push in one command ---
# Machine-wide. Fires when git...commit appears before git...push in the same command string
# AND something other than && sits between them: ;, ||, |, a lone &, or a newline. A pure
# && chain is allowed: a failed commit exits non-zero and && never runs the push (2026-10-20:
# the && form was ~400 denies per 2 weeks, all of them safe). Does NOT fire on git push alone,
# git commit alone, or git push appearing before git commit. Strips quoted commit messages
# (-m "..." / -m '...') first to avoid false-positives on messages like git commit -m "fix push bug".
# Reason: if the pre-commit doc gate fails, no commit is made and the push sends bare
# origin/master to the branch; GitHub then auto-closes the PR.
# Heredoc bodies and quoted strings are replaced by Q (not deleted, so `git -C "$WT" commit`
# keeps an arg for -C) — test fixtures, echo text, and commit messages must not trip this.
_c21_stripped=$(printf '%s' "$cmd" | perl -0777 -pe 's/<<-?\s*([\x27"]?)(\w+)\1.*?\n\s*\2(?=\n|$)/Q/sg; s/\x27[^\x27]*\x27/Q/g; s/"(?:[^"\\]|\\.)*"/Q/g')
_c21_marked=$(printf '%s' "$_c21_stripped" \
  | sed -E 's/git[[:space:]]+(-C[[:space:]]+[^[:space:]]+[[:space:]]+)?commit([[:space:]]|$)/GITCOMMIT /g; s/git[[:space:]]+(-C[[:space:]]+[^[:space:]]+[[:space:]]+)?push([[:space:]]|$)/GITPUSH /g')
# Text between the last commit before the first push and that push. Empty = push-before-commit.
_c21_between=$(printf '%s' "$_c21_marked" | perl -0777 -ne 'print "[$1]" if /.*GITCOMMIT(.*?)GITPUSH/s')
if [ -n "$_c21_between" ]; then
  # Unsafe when any connector other than && survives between them (fd dups like 2>&1 removed first).
  if printf '%s' "$_c21_between" | sed -E 's/[0-9]*>&[0-9-]+//g; s/&>>?//g; s/&&//g' | tr '\n' ';' | grep -q '[;|&]'; then
    jq -n '{hookSpecificOutput:{hookEventName:"PreToolUse",permissionDecision:"deny",permissionDecisionReason:"If the pre-commit doc gate fails, no commit is made and the push sends bare origin/master to the branch; GitHub then auto-closes the PR. Commit in its own call, or chain commit and push with && only (a failed commit then stops the push). Before pushing, confirm git rev-list --count origin/master..HEAD >= 1 (run bin/check-docs --fix-dates --since=origin/master first if the gate complains)."}}'
    exit 0
  fi
fi

# --- Check 3: git add . / -A / --all (warn, non-blocking) ---
if printf '%s' "$cmd" | grep -Eq 'git[[:space:]]+add[[:space:]]+(-A|--all|\.)([[:space:]]|$)'; then
  jq -n '{systemMessage:"⚠ git add -A/./--all stages files you may not have authored. Stage explicit paths only.",hookSpecificOutput:{hookEventName:"PreToolUse",additionalContext:"Reminder: stage only files you personally modified; avoid git add . / -A / --all."}}'
  exit 0
fi

# --- Check 4: host-side `phpunit --group database` from a worktree ---
# Only ibl5-mariadb (main stack) publishes 0.0.0.0:3306; worktree DB containers are unpublished,
# so a host --group database run from a worktree silently hits the MAIN DB. `bin/db-test-up <slug>`
# runs phpunit INSIDE the worktree php container (via docker exec — excluded below).
if [ "$in_worktree" = 1 ] \
  && printf '%s' "$cmd" | grep -q 'phpunit' \
  && printf '%s' "$cmd" | grep -Eq -- '--group[= ]+database' \
  && ! printf '%s' "$cmd" | grep -q 'docker[[:space:]]\+exec'; then
  jq -n --arg slug "$slug" '{hookSpecificOutput:{hookEventName:"PreToolUse",permissionDecision:"deny",permissionDecisionReason:("Host-side `phpunit --group database` from a worktree hits the MAIN DB — only ibl5-mariadb publishes :3306; the worktree DB container is unpublished. Run `bin/db-test-up \($slug)` instead (drops/recreates ibl5_test and runs the DB group INSIDE the worktree php container). See worktree-setup memory.")}}'
  exit 0
fi

# --- Check 5: `docker exec ... phpunit` for a non-database group ---
# tests/Cli/* resolve script paths via realpath(__DIR__/…/bin/<script>); the container mounts only
# ./ibl5, so repo-root bin/ is absent inside → phantom failures. The one legit docker-exec phpunit is
# the DB group (excluded above via --group database), which bin/db-test-up drives.
if [ "$in_ibl5" = 1 ] \
  && printf '%s' "$cmd" | grep -q 'docker[[:space:]]\+exec' \
  && printf '%s' "$cmd" | grep -q 'phpunit' \
  && ! printf '%s' "$cmd" | grep -Eq -- '--group[= ]+database'; then
  jq -n '{hookSpecificOutput:{hookEventName:"PreToolUse",permissionDecision:"deny",permissionDecisionReason:"Do not run PHPUnit via `docker exec` — tests/Cli/* realpath repo-root bin/ scripts that are unmounted in the container, causing phantom failures. Run on the host instead: `cd ibl5 && vendor/bin/phpunit …`. (The only in-container run is the DB group, via `bin/db-test-up <slug>`.)"}}'
  exit 0
fi

# --- Check 6: deleting/moving plan files (~/claude-plans is a permanent archive) ---
# Matches rm/unlink/mv/git-rm commands that reference the plans dir. Read-only access (ls/cat/grep)
# passes through. To cancel a queued plan, remove the queue SYMLINK, never the source plan.
# SEGMENT-SCOPED: the destructive verb and the claude-plans token must appear in the SAME
# command segment (split on ; && || | and newlines). The three greps used to run independently
# over the whole command string, so any compound line pairing an unrelated rm with a read-only
# claude-plans reference false-denied — e.g. /post-plan's own Phase 1 block, which does
# `rm -f /tmp/claude-plan-active-$PPID` and then reads ~/claude-plans/<slug>.md (3 hits in the
# week of 2026-07-20 alone). Trade-off: an indirected form (`X=~/claude-plans; rm -rf $X`) no
# longer matches. Accepted — this guards against accidents, not adversaries, and the FP fired
# on the pipeline's own documented commands.
plan_archive_hit=0
while IFS= read -r seg; do
  printf '%s' "$seg" | grep -Eq 'claude-plans' || continue
  printf '%s' "$seg" | grep -Eq 'claude-plans/\.drafts' && continue
  if printf '%s' "$seg" | grep -Eq '(^|[[:space:];&|])(rm|unlink|mv)[[:space:]]|git[[:space:]]+rm[[:space:]]'; then
    plan_archive_hit=1
    break
  fi
done <<EOF
$(printf '%s' "$cmd" | tr ';&|' '\n\n\n')
EOF
if [ "$plan_archive_hit" = 1 ]; then
  jq -n '{hookSpecificOutput:{hookEventName:"PreToolUse",permissionDecision:"deny",permissionDecisionReason:"~/claude-plans/ is a PERMANENT archive — never rm/mv/unlink plan files, even redundant or superseded ones. To cancel a queued plan: `bin/automouse/queue remove <slug>` (removes the queue symlink, leaves the plan). If a plan is wrong/stale, annotate its status inside the file instead of deleting."}}'
  exit 0
fi

# --- Check 7: bare force-push (require --force-with-lease) ---
# `--force-with-lease` does not match: the regex requires -f/--force followed by space or EOL.
if printf '%s' "$cmd" | grep -Eq 'git[[:space:]]+push' \
  && printf '%s' "$cmd" | grep -Eq '(^|[[:space:]])(-f|--force)([[:space:]]|$)'; then
  jq -n '{hookSpecificOutput:{hookEventName:"PreToolUse",permissionDecision:"deny",permissionDecisionReason:"Bare `git push --force` can clobber a concurrent session'\''s commits (automouse runs push to shared branches). Use `git push --force-with-lease` — it fails if the remote moved since your last fetch, which is exactly the contamination signal you want to see."}}'
  exit 0
fi

# --- Check 8: git stash inside a worktree (stash store is shared across all worktrees) ---
# The stash lives in the common .git — a pop here can land ANOTHER run's stash (merge conflicts,
# stray files from an unrelated plan). Read-only `stash list` / `stash show` are allowed.
if [ "$in_worktree" = 1 ] \
  && printf '%s' "$cmd" | grep -Eq 'git[[:space:]]+stash' \
  && ! printf '%s' "$cmd" | grep -Eq 'git[[:space:]]+stash[[:space:]]+(list|show)'; then
  jq -n '{hookSpecificOutput:{hookEventName:"PreToolUse",permissionDecision:"deny",permissionDecisionReason:"git stash is SHARED across all worktrees (it lives in the common .git) — a stash/pop here can collide with a concurrent run'\''s nightly-autostash entries. To temporarily revert: `git checkout HEAD -- <file>` then re-edit, or cp the file to /tmp and restore. (`git stash list`/`show` are allowed.)"}}'
  exit 0
fi

# --- Check 9: SSH SQL writes to production ---
# Rule: migrations reach prod ONLY via commit → push → CI deploy; never run SQL on prod manually.
# Prod host derived at runtime from .env (REMOTE_HOST, PROD_SSH_HOST) — not hardcoded.
# DENY: mysql/mariadb via stdin redirect; write SQL verbs in -e; invoking migrations/ paths.
# ALLOW: mysqldump, mariadb-dump, mysql -e SELECT/SHOW/DESCRIBE, plain ssh shells, non-prod hosts.
if printf '%s' "$cmd" | grep -Eq 'ssh[[:space:]]'; then
  _c9_main=$(git -C "${top:-.}" worktree list --porcelain 2>/dev/null \
    | awk '/^worktree /{print $2; exit}')
  _c9_env=""
  for _c in "$_c9_main/.env" "$HOME/GitHub/IBL5/.env"; do
    [ -n "$_c" ] && [ -f "$_c" ] && { _c9_env="$_c"; break; }
  done

  _c9_prod=0
  if [ -n "$_c9_env" ]; then
    _c9_rh=$(grep -m1 '^REMOTE_HOST=' "$_c9_env" | cut -d= -f2- | sed "s/[\"' ]//g")
    _c9_ph=$(grep -m1 '^PROD_SSH_HOST=' "$_c9_env" | cut -d= -f2- | sed "s/[\"' ]//g")
    _c9_hn="${_c9_ph##*@}"
    for _h in "$_c9_rh" "$_c9_ph" "$_c9_hn"; do
      [ -n "${_h:-}" ] && printf '%s' "$cmd" | grep -qF "$_h" && { _c9_prod=1; break; }
    done
  fi

  if [ "$_c9_prod" = 1 ]; then
    _c9_write=0
    # (a) mysql/mariadb (not dump) with < redirect but no -e: 'mysql db < file.sql'
    # Excludes -e to avoid false-positives on SQL comparison: 'mysql -e "WHERE x < 5"'
    if printf '%s' "$cmd" | grep -Eq '(mysql|mariadb)[[:space:]]' \
      && ! printf '%s' "$cmd" | grep -Eq '(mysqldump|mariadb-dump)' \
      && ! printf '%s' "$cmd" | grep -q ' -e ' \
      && printf '%s' "$cmd" | grep -q '<'; then
      _c9_write=1
    fi
    # (b) mysql/mariadb (not dump) -e with write SQL verbs; excludes SHOW CREATE TABLE (read-only)
    if [ "$_c9_write" = 0 ] \
      && printf '%s' "$cmd" | grep -Eq '(mysql|mariadb)[[:space:]]' \
      && ! printf '%s' "$cmd" | grep -Eq '(mysqldump|mariadb-dump)' \
      && ! printf '%s' "$cmd" | grep -iEq 'SHOW[[:space:]]+CREATE' \
      && printf '%s' "$cmd" | grep -iEq '\b(INSERT|UPDATE|DELETE|ALTER|CREATE|DROP|source)\b'; then
      _c9_write=1
    fi
    # (c) invoking anything under migrations/: executing or streaming a migrations file
    if [ "$_c9_write" = 0 ] \
      && printf '%s' "$cmd" | grep -Eq '(bash|sh|php|source)[[:space:]].*migrations/|<[[:space:]]*.*migrations/'; then
      _c9_write=1
    fi

    if [ "$_c9_write" = 1 ]; then
      jq -n '{hookSpecificOutput:{hookEventName:"PreToolUse",permissionDecision:"deny",permissionDecisionReason:"Migrations deploy via commit → push → CI (never run SQL on prod by hand). Commit the migration and push; CI applies it."}}'
      exit 0
    fi
  fi
fi

# --- Check 10: existence check on a repo-root-anchored RELATIVE path from a subdir (WARN) ---
# A bare `ls bin/foo` (or test -f / stat / cat / head / file) run from a repo SUBDIR resolves the
# path against $cwd, not the repo root — silently missing a file that exists at root and producing
# false "not shipped / does not exist" conclusions (real 2026-07-21 miss: `ls bin/check-rules-byte-budget`
# run from .claude/rules read as "not on master"). Non-blocking nudge to anchor the path. Only fires
# inside the repo (top set), in a subdir (cwd != top), on a relative bin/ ibl5/ .claude/ .github/ token.
if [ -n "$top" ] && [ "$cwd" != "$top" ] \
  && printf '%s' "$cmd" | grep -Eq '(^|[[:space:];&|(])(ls|stat|file|cat|head|test)[[:space:]]' \
  && printf '%s' "$cmd" | grep -Eq '(^|[[:space:]])(bin|ibl5|\.claude|\.github)/'; then
  rel=$(printf '%s' "$cmd" | grep -Eo '(^|[[:space:]])(bin|ibl5|\.claude|\.github)/[^[:space:]"'"'"']*' | head -1 | sed 's/^[[:space:]]*//')
  jq -n --arg cwd "$cwd" --arg top "$top" --arg rel "$rel" '{systemMessage:("⚠ cwd is " + $cwd + " (not repo root " + $top + "). Relative path `" + $rel + "` resolves to " + $cwd + "/" + $rel + ", NOT the repo-root path. For a ship/existence check use an absolute path or `git cat-file -e <ref>:<path>` — a cwd-relative false negative can misread a shipped file as missing."),hookSpecificOutput:{hookEventName:"PreToolUse",additionalContext:("Existence check on a repo-root-anchored relative path from a subdir (cwd=" + $cwd + ", repo root=" + $top + "). Anchor the path (absolute, or `git cat-file -e <ref>:<path>`) to avoid a cwd-relative false negative.")}}'
  exit 0
fi

# --- Check 11: push / rerun against an already-merged (or closed) PR ---
# Auto-merge can fire silently the instant required checks go green — even while non-required
# jobs (Visual Regression, full E2E) are still flaking. After that, a follow-up `git push` lands
# commits on a dead/deleted branch (orphaned), and a `gh run rerun` chases a phantom failure on a
# job that no longer gates anything. Gate both actions: check PR state, deny if MERGED/CLOSED.
# Only fires inside a git repo (top set); no-PR branches yield empty state and fall through.
if [ -n "$top" ] \
  && printf '%s' "$cmd" | grep -Eq 'git[[:space:]]+push|gh[[:space:]]+run[[:space:]]+rerun'; then
  _c11_state=$(cd "$cwd" && gh pr view --json state -q .state 2>/dev/null)
  if [ "$_c11_state" = MERGED ] || [ "$_c11_state" = CLOSED ]; then
    jq -n --arg s "$_c11_state" '{hookSpecificOutput:{hookEventName:"PreToolUse",permissionDecision:"deny",permissionDecisionReason:("This branch'"'"'s PR is already \($s). Do NOT push here — follow-up commits land on a dead/deleted branch and are orphaned; create a NEW branch for the remaining changes. Do NOT `gh run rerun` — auto-merge already fired the instant required checks passed, so any still-failing job (Visual Regression, full E2E) is non-required and gates nothing. Stop investigating that PR'"'"'s CI.")}}'
    exit 0
  fi
fi

# --- Check 12: gh pr merge --delete-branch with open child PRs on this branch (DENY) ---
# Merging a stacked PARENT with --delete-branch permanently CLOSES any open child PR whose base is
# the deleted branch — GitHub's deletion races the auto-retarget and closure wins; a closed PR
# cannot be reopened (2026-07-13: #1437 merge closed #1439). Gate: if the current branch has open
# child PRs, DENY the --delete-branch merge. Only runs when --delete-branch is explicitly passed.
if printf '%s' "$cmd" | grep -Eq 'gh[[:space:]]+pr[[:space:]]+merge' \
  && printf '%s' "$cmd" | grep -Eq -- '--delete-branch([[:space:]]|$)'; then
  _c12_br=$( cd "$cwd" 2>/dev/null && git branch --show-current 2>/dev/null )
  if [ -n "$_c12_br" ] && [ "$_c12_br" != master ] && [ "$_c12_br" != main ]; then
    _c12_kids=$( cd "$cwd" 2>/dev/null && gh pr list --base "$_c12_br" --state open --json number -q '.[].number' 2>/dev/null | tr '\n' ' ' )
    if [ -n "$_c12_kids" ]; then
      jq -n --arg kids "$_c12_kids" --arg br "$_c12_br" '{hookSpecificOutput:{hookEventName:"PreToolUse",permissionDecision:"deny",permissionDecisionReason:("Open child PR(s) target this branch (\($br)): \($kids)— merging with --delete-branch PERMANENTLY CLOSES them (GitHub deletion races the auto-retarget; a closed PR cannot be reopened). Retarget children FIRST: `gh pr edit <n> --base master`, then merge — or merge WITHOUT --delete-branch and delete the branch after all children are retargeted.")}}'
      exit 0
    fi
  fi
fi

# --- Check 13: arming auto-merge while local master is ahead of origin/master (WARN) ---
# If the user committed directly to local master and this branch was rebased onto that unpushed
# commit, the PR diff (origin/master...HEAD) CARRIES it — a squash auto-merge absorbs the user's
# commit and their later `git push` of master rejects non-fast-forward. Proxy: local master ahead
# of origin/master. Non-blocking (the rebase link can't be confirmed deterministically). Local-only.
if printf '%s' "$cmd" | grep -Eq 'gh[[:space:]]+pr[[:space:]]+merge' \
  && printf '%s' "$cmd" | grep -Eq -- '--auto([[:space:]]|$)'; then
  _c13_ahead=$( cd "$cwd" 2>/dev/null && git rev-list --count origin/master..master 2>/dev/null )
  if printf '%s' "$_c13_ahead" | grep -Eq '^[1-9][0-9]*$'; then
    jq -n --arg n "$_c13_ahead" '{systemMessage:("⚠ local master is \($n) commit(s) ahead of origin/master. If this branch was rebased onto an unpushed local-master commit, the PR diff (origin/master...HEAD) CARRIES it and a squash auto-merge absorbs it — a later push of master then rejects non-fast-forward. Before arming --auto: confirm the PR diff is only your changes, or HOLD and have the user push master first."),hookSpecificOutput:{hookEventName:"PreToolUse",additionalContext:("Arming auto-merge while local master is \($n) commit(s) ahead of origin/master — verify the PR diff does not carry the user unpushed commit before squash-merging.")}}'
    exit 0
  fi
fi

# --- Check 14: gh pr merge --delete-branch inside a worktree (WARN) ---
# --delete-branch triggers a local checkout switch to master to delete the feature branch; in a
# multi-worktree setup where master is checked out elsewhere this errors `fatal: master already
# used by worktree` — but --auto STILL arms server-side and auto-delete-head-branches cleans up.
# Non-blocking nudge to omit the flag and not misread the local error as a merge failure.
if [ "$in_worktree" = 1 ] \
  && printf '%s' "$cmd" | grep -Eq 'gh[[:space:]]+pr[[:space:]]+merge' \
  && printf '%s' "$cmd" | grep -Eq -- '--delete-branch([[:space:]]|$)'; then
  jq -n '{systemMessage:"⚠ --delete-branch in a worktree errors `fatal: master already used by worktree` (the local checkout switch fails) — but --auto STILL arms GitHub-side and auto-delete-head-branches removes the branch after merge. Omit --delete-branch here. If the command exits non-zero, confirm via `gh pr view --json state,autoMergeRequest` before assuming the merge failed.",hookSpecificOutput:{hookEventName:"PreToolUse",additionalContext:"gh pr merge --delete-branch in a worktree: the local delete step errors but --auto arms server-side; omit --delete-branch and verify state before assuming failure."}}'
  exit 0
fi

# --- Check 28: `@dependabot rebase` on a PR that has non-Dependabot commits (DENY) ---
# The merge line (update-behind-prs.yml) and the Update-branch button push a-jay85 merge commits
# onto Dependabot PRs. Dependabot then refuses `@dependabot rebase` ("edited by someone other than
# Dependabot") and nothing moves. Gate: read the PR's commit authors; deny when any author is not
# dependabot[bot]. Fails open when the PR number or the gh call can't be resolved.
if printf '%s' "$cmd" | grep -Eq 'gh[[:space:]]+pr[[:space:]]+comment' \
  && printf '%s' "$cmd" | grep -Eq '@dependabot[[:space:]]+rebase'; then
  _c28_tail=$( printf '%s' "$cmd" | sed -E 's/.*gh[[:space:]]+pr[[:space:]]+comment//' )
  _c28_n=$( printf '%s' "$_c28_tail" | grep -oE '(^|[[:space:]]|/pull/)[0-9]+([[:space:]]|$)' | head -1 | tr -dc '0-9' )
  _c28_repo=$( printf '%s' "$_c28_tail" | grep -oE '(-R|--repo)[[:space:]=]+[^[:space:]]+' | head -1 | sed -E 's/^(-R|--repo)[[:space:]=]+//' )
  if [ -n "$_c28_n" ]; then
    if [ -n "$_c28_repo" ]; then
      _c28_others=$( cd "$cwd" 2>/dev/null && gh pr view "$_c28_n" -R "$_c28_repo" --json commits --jq '[.commits[].authors[].login | select(. != "dependabot[bot]")] | unique | join(" ")' 2>/dev/null )
    else
      _c28_others=$( cd "$cwd" 2>/dev/null && gh pr view "$_c28_n" --json commits --jq '[.commits[].authors[].login | select(. != "dependabot[bot]")] | unique | join(" ")' 2>/dev/null )
    fi
    if [ -n "$_c28_others" ]; then
      jq -n --arg n "$_c28_n" --arg who "$_c28_others" '{hookSpecificOutput:{hookEventName:"PreToolUse",permissionDecision:"deny",permissionDecisionReason:("PR #\($n) has commits by \($who), so Dependabot will refuse `@dependabot rebase` (\"edited by someone other than Dependabot\"). Run `gh pr update-branch \($n)` instead; an approval carries. Use `@dependabot recreate` only for a fresh bump (it can change versions and drops the approval). Done when the PR head SHA changes. Detail: .claude/rules/ci-gotchas.md § Dependabot.")}}'
      exit 0
    fi
  fi
fi

exit 0
