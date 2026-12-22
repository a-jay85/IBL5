#!/bin/bash
# PreToolUse Bash guard: warn (never deny) on unbounded-output command forms that dump
# large blobs into the MAIN session context, which are re-billed as a cache read every
# turn until compaction. Extends the ci-log-guard family — but WARN-ONLY: the four
# targeted categories are broad and each has legitimate unbounded uses, so a systemMessage
# nudge (self-correctable) is right, not a deny.
#
# Scope (measured from this project's transcripts, 27,899 Bash calls / 32 MB results):
#   A  cat  — #1 offender (8.86 MB / 2236 calls). No message since 2026-12-18 (only the
#      user saw it, never the model); a cat >= 8 KB still counts toward Check F.
#   B  git log without -n — task's named example; minor but named. Suggest -n 20.
#   C  find without a limit — 1.19 MB / 925 calls. Suggest -maxdepth / | head.
#   D  playwright test full run — 2.09 MB / 2159 calls. Suggest --reporter=line / spec path (never --grep: it skips the setup project).
#   F  fat-call per-turn tally — DENY the 3rd fat call (Read >= 50 KB, or any A-D Bash
#      form) within one prompt_id, routing the rest to one batched sonnet-5-6 spawn.
# Deliberately NOT guarded: grep/rg (IS the bounded form), phpunit (already ~5 lines),
# git diff (frequently needed whole). See ~/claude-plans/output-guard-hook.md.
#
# First match wins — a command hitting two categories warns once. Checks A-E are
# warn-only and never emit a permissionDecision; Check F is the sole DENY in this
# file, and it must stay ABOVE Checks A-E (each of those exits 0 on a match, so a
# deny placed below them is unreachable). Check F fails open on every error path.
# Check F carries two deny messages, chosen by CLAUDE_HEADLESS: the interactive one
# names a spawn, the headless one names a bounded Read, because headless callers have
# no Agent tool.
# SKIP subagents (their output is discarded at SubagentStop).
# Check H (plan Read DENY: ~/claude-plans/**/*.md > 20000 bytes, no limit) sits ABOVE the subagent
# exemption so it also applies to sub-agents; it must stay above Check E, which exits 0 for every Read.
# Check G (CI-log dump DENY, folded in from the retired ci-log-guard.sh) sits right after the
# subagent exemption, above the T14 nudge and Check F.
# Reads PreToolUse hook JSON on stdin. Emits a systemMessage (warn) or nothing.
# IBL5 ships a cloud copy of this file. After an edit, run bin/cloud-hooks-sync --update in a worktree and commit it.

input=$(cat)
cmd=$(printf '%s' "$input" | jq -r '.tool_input.command // empty')
command -v md5 >/dev/null 2>&1 || md5() { md5sum | cut -d' ' -f1; }

# Checks F and A-D judge $cmd_nh: $cmd minus heredoc BODIES (kept: the `<<` line itself,
# and everything after the terminator line). 2026-10-22: a body quoting `find .` or
# `git log` text was tallied as a fat call. Same awk as bash-guard.sh _strip_heredocs.
cmd_nh=$(printf '%s\n' "$cmd" | awk -v q="'" '
  skip { t=$0; if (dash) sub(/^\t+/, "", t); if (t == term) skip=0; next }
  { print
    re = "(^|[^<])<<-?[ \t]*[\"" q "]?[A-Za-z_][A-Za-z0-9_]*[\"" q "]?"
    if (match($0, re)) {
      s = substr($0, RSTART, RLENGTH); dash = (s ~ /<<-/)
      sub(/^[^<]*<<-?[ \t]*/, "", s); gsub("[\"" q "]", "", s); term = s; skip = 1
    }
  }' 2>/dev/null)
[ -n "$cmd" ] && [ -z "$cmd_nh" ] && cmd_nh=$cmd

# _cat_small: true when EVERY `cat` operand resolves to a regular file (relative ones
# against the payload cwd) and together they are under 8 KB, the line Check F draws for a cat
# (a Read is fat at 50 KB). Any operand it cannot resolve (a glob, $VAR, a path after `cd`) -> false,
# so the call is judged exactly as before.
_cat_small() ( # subshell body: set -f stops `for w in $seg` from globbing
  set -f
  tot=0
  cwd=$(printf '%s' "$input" | jq -r '.cwd // empty' 2>/dev/null)
  while IFS= read -r seg; do
    seg=${seg#*cat}
    for w in $seg; do
      case "$w" in -*) continue ;; *[\*\?\$\`]*) exit 1 ;; esac
      f=${w#[\"\']}; f=${f%[\"\']}
      # The pattern matches a literal leading ~/ on purpose.
      # shellcheck disable=SC2088
      case "$f" in "~/"*) f="$HOME/${f#\~/}" ;; /*) ;; *) [ -n "$cwd" ] || exit 1; f="$cwd/$f" ;; esac
      [ -f "$f" ] || exit 1
      b=$(wc -c < "$f" 2>/dev/null | tr -d '[:space:]')
      tot=$(( tot + ${b:-8192} ))
    done
  done <<EOF
$(printf '%s\n' "$cmd_nh" | grep -oE '(^|[;&|[:space:]])cat[[:space:]]+[^;&|<>()]*')
EOF
  [ "$tot" -lt 8192 ]
)

# --- Check H: whole-file Read of a large plan under ~/claude-plans/ (DENY) ---
# Plans run 58-320 KB (15-80K tokens); workflow-continuity.md says never Read one whole. DENY a
# Read of any ~/claude-plans/**/*.md with no `limit` param when the file is > 20000 bytes.
# Applies to sub-agents too (plans are just as big for them), so it sits ABOVE the subagent
# exemption, and above Check E (which exits 0 for every Read) and Check F. Fails open when the
# file is missing or unsizable. Bash payloads have no tool_name Read, so this is inert for them.
if [ "$(printf '%s' "$input" | jq -r '.tool_name // empty' 2>/dev/null)" = "Read" ]; then
  _h_fp=$(printf '%s' "$input" | jq -r '.tool_input.file_path // empty' 2>/dev/null)
  _h_lim=$(printf '%s' "$input" | jq -r '.tool_input.limit // empty' 2>/dev/null)
  # The pattern matches a literal leading ~/ on purpose.
  # shellcheck disable=SC2088
  case "$_h_fp" in "~/"*) _h_fp="$HOME/${_h_fp#\~/}" ;; esac
  case "$_h_fp" in
    "$HOME"/claude-plans/*.md)
      if [ -z "$_h_lim" ] && [ -f "$_h_fp" ]; then
        _h_b=$(wc -c < "$_h_fp" 2>/dev/null | tr -d '[:space:]')
        printf '%s' "${_h_b:-0}" | grep -Eq '^[0-9]+$' || _h_b=0
        if [ "${_h_b:-0}" -gt 20000 ]; then
          jq -n --arg p "$_h_fp" --arg b "$_h_b" '{hookSpecificOutput:{hookEventName:"PreToolUse",permissionDecision:"deny",permissionDecisionReason:("Plans are large (" + $b + " bytes here); run `bin/plan-index " + $p + "` for section line ranges, then `sed -n '"'"'START,ENDp'"'"' " + $p + "` or Read with offset/limit.")}}'
          exit 0
        fi
      fi
      ;;
  esac
fi

# --- Subagent exemption: skip if any agent identifier is present (main session has none) ---
agent=$(printf '%s' "$input" | jq -r '.agent_id // .agentId // .agent_type // empty')
[ -n "$agent" ] && exit 0

# --- Check G (folded in from ci-log-guard.sh): unbounded CI-log dump (DENY) ---
# DENY  `gh run view … --log[-failed]` unless it pipes to a pattern extractor
#       (grep/rg/sed/awk/wc) OR redirects to a file. A bare `| head`/`| tail` is denied --
#       head-dumps still land ~11k chars and the model re-greps anyway (empirical).
# Measured rationale: a CI-log dump is re-sent as a cache READ every turn until compaction
# (~8x its size over a median 67-turn window); ~42% of the time the model re-greps the SAME
# log. Subagent exemption is inherited from the exit above (their output is discarded at
# SubagentStop). Positioned HERE -- before the T14 nudge and Check F, both of which can
# exit 0 -- so the deny is never short-circuited. Bash only: $cmd is empty for Read.
if [ -n "$cmd" ] \
  && printf '%s' "$cmd" | grep -Eq 'gh[[:space:]]+run[[:space:]]+view' \
  && printf '%s' "$cmd" | grep -q -- '--log' \
  && ! printf '%s' "$cmd" | grep -Eq '\|[[:space:]]*(grep|egrep|fgrep|rg|sed|awk|wc)\b' \
  && ! printf '%s' "$cmd" | grep -Eq '>>?[[:space:]]*[^&[:space:]|]'; then
  jq -n '{hookSpecificOutput:{hookEventName:"PreToolUse",permissionDecision:"deny",permissionDecisionReason:"Dumping a full CI log into the main session is token-expensive: it is re-sent as a cache read every turn until compaction (~8x its size over a typical session), and ~42% of the time the next step is a grep anyway. Extract what you need instead:\n  • grep directly:  gh run view <id> --log-failed | grep -iE \"error|fail|✘\"\n  • or capture then search:  gh run view <id> --log-failed > /tmp/ci.log   then grep /tmp/ci.log\nA bare | head / | tail still lands the dump — pipe to grep/rg/sed/awk, or redirect to a file. If you truly need the whole log in context, redirect to a file and Read it with an offset/limit."}}'
  exit 0
fi

# --- Check S: `sed -n 'A,Bp' FILE` re-read of lines already in context (DENY) ---
# Logic in sed-reread.py (shares the Read ledger with Check E). Positioned with Check G,
# before the T14 nudge and Check F, which can exit 0. Fails open. `# reread` overrides.
if [ -n "$cmd" ] && printf '%s' "$cmd_nh" | grep -Eq 'sed[[:space:]]+-n'; then
  _s=$(printf '%s' "$input" | python3 "$HOME/.claude/hooks/sed-reread.py" 2>/dev/null)
  if [ -n "$_s" ]; then printf '%s\n' "$_s"; exit 0; fi
fi

# --- Context-ceiling nudge (T14): warn once per session at 100K and 125K tokens ---
# Headless-exempt (automouse/plan-now runs have no human to hand off to), but ONLY this
# block. The exemption used to be a bare `exit 0` here, which silently skipped Checks A-E
# too — and that voided Check E for the exact population that motivated it: 8 of the 9
# main-thread _architect-contract.md Reads (41 KB each) came from `entrypoint: sdk-cli`
# sessions, i.e. the detached headless Sonnet /plan orchestrator that bin/plan-now:315
# launches with CLAUDE_HEADLESS=1. Scoping the exemption is strictly additive: the guard
# now fires in more places, never fewer.
tp=$(printf '%s' "$input" | jq -r '.transcript_path // empty')
if [ -z "${CLAUDE_HEADLESS:-}" ] && [ -n "$tp" ] && [ -f "$tp" ]; then
  # Extract last assistant usage: sum input + cache_read + cache_creation
  # tail -n 200 first: seeks from EOF instead of scanning the whole transcript (9 MB
  # files cost 0.1-0.2s per Bash/Read call otherwise). Assistant lines are large, so
  # the last 200 lines reliably contain one. Latency only — output is unchanged.
  ctx=$(tail -n 200 "$tp" \
    | grep '"type":"assistant"' \
    | tail -1 \
    | jq -r '
        (.message.usage.input_tokens // 0)
        + (.message.usage.cache_read_input_tokens // 0)
        + (.message.usage.cache_creation_input_tokens // 0)
      ')
  if [ -n "$ctx" ] && [ "$ctx" -eq "$ctx" ] 2>/dev/null; then
    # State file keyed on session (md5 of transcript path — unique per session on macOS)
    key=$(printf '%s' "$tp" | md5)
    state="/tmp/ctx-guard-${key}.state"
    touch "$state"
    if [ "$ctx" -ge 125000 ] && ! grep -q "125k" "$state"; then
      printf '100k\n125k\n' >> "$state"
      jq -n '{systemMessage:"⚠ Context ≥125K tokens: in the dumb-zone (degradation unmeasured on Opus 5.6; every further call still pays for the whole context). Delegate remaining mechanical work to a Sonnet sub-agent or split/hand off the session — work-triage § execution routing."}'
      exit 0
    fi
    if [ "$ctx" -ge 100000 ] && ! grep -q "100k" "$state"; then
      printf '100k\n' >> "$state"
      jq -n '{systemMessage:"⚠ Context ≥100K tokens: approaching the dumb-zone (unmeasured on Opus 5.6). Delegate mechanical work to a Sonnet sub-agent — work-triage § execution routing."}'
      exit 0
    fi
  fi
fi

# --- Check F: fat verbose-output calls per user turn (the only DENY in this file) ---
# Measured 2026-08-25 over 139 Opus main sessions (8,292 delegatable tool results):
# p50 result 194 tok, p95 2,039 tok (~8 KB); calls >= 2K tok are 5.2% of calls but
# 43.6% of total residue. A sub-agent spawn costs 17-23K tok, so delegating a median
# call is a large net loss and only the fat tail amortises a spawn. Two fat calls per
# user turn pass; the 3rd is denied and routed into ONE batched Agent(model: "haiku")
# digest spawn (sonnet-5-6 when the batch may pass ~100K tokens).
#
# Read threshold raised 8 KB -> 50 KB on 2026-12-18. Over 14 days, 64 denied Reads could be
# sized: under 50 KB, 27 of 36 files were then read >= 90% anyway (~49K tokens skipped in
# total); at 50 KB and up, 9 of 28 were (~658K skipped). The cat line stays at 8 KB.
#
# ORDERING CONSTRAINT: this block must stay AFTER the subagent exemption and the T14
# nudge, and BEFORE Check E and Checks A-D. Every one of those exits 0 on a match
# (first-match-wins) -- Check E exits 0 for ALL Read calls -- so a deny placed below
# them is unreachable for exactly the calls it targets.
#
# FAIL OPEN on every path: no prompt_id, no jq, unwritable /tmp, or non-numeric state
# -> allow. A false deny blocks the user's tool call; a missed deny only costs tokens.
_pid=$(printf '%s' "$input" | jq -r '.prompt_id // empty' 2>/dev/null)
if [ -n "$_pid" ]; then
  # Own locals: tool_name/fp are not defined until Check E, further down this file.
  _tn=$(printf '%s' "$input" | jq -r '.tool_name // empty' 2>/dev/null)
  _fat=0
  if [ -n "$cmd" ]; then
    # Bash: fat == the Check A-D categories. Regexes copied verbatim from below --
    # if you change one there, change it here too, or the two definitions drift.
    if printf '%s' "$cmd_nh" | grep -Eq '(^|[;&|[:space:]])cat[[:space:]]' \
      && ! printf '%s' "$cmd_nh" | grep -q '<<' \
      && ! printf '%s' "$cmd_nh" | grep -Eq '>>?[[:space:]]*[^&[:space:]|]' \
      && ! printf '%s' "$cmd_nh" | grep -Eq '\|[[:space:]]*(grep|egrep|fgrep|rg|sed|awk|head|tail|wc|jq)\b' \
      && ! _cat_small; then
      _fat=1
    elif printf '%s' "$cmd_nh" | grep -Eq 'git[[:space:]]+log\b' \
      && ! printf '%s' "$cmd_nh" | grep -Eq -- '(-n[[:space:]=]|-[0-9]|--max-count|[^[:space:].]\.\.\.?[^[:space:]./]|\|[[:space:]]*(head|tail|grep|rg|sed|awk|wc))'; then
      _fat=1
    elif printf '%s' "$cmd_nh" | grep -Eq '(^|[;&|[:space:]])find[[:space:]]' \
      && ! printf '%s' "$cmd_nh" | grep -Eq -- '(-maxdepth|-exec|-delete|-print0|-i?(name|path)[[:space:]]+["'\'']?[^*"'\''[:space:]]|\|[[:space:]]*(head|tail|grep|rg|sed|awk|wc|xargs))'; then
      _fat=1
    elif printf '%s' "$cmd_nh" | grep -Eq 'playwright[[:space:]]+test' \
      && ! printf '%s' "$cmd_nh" | grep -Eq -- '(--grep|[[:space:]]-g[[:space:]]|--reporter=(dot|line|github|null)|--last-failed|\.spec\.[tj]s)'; then
      _fat=1
    fi
  elif [ "$_tn" = "Read" ]; then
    # Read: fat == file bytes >= 50000 AND no limit parameter. A limit-bounded Read
    # narrows the span the model ingests, so it does not count toward the fat tally.
    _has_limit=$(printf '%s' "$input" | jq -r '.tool_input.limit // empty' 2>/dev/null)
    if [ -z "$_has_limit" ]; then
      _fp=$(printf '%s' "$input" | jq -r '.tool_input.file_path // empty' 2>/dev/null)
      if [ -n "$_fp" ] && [ -f "$_fp" ]; then
        _b=$(wc -c < "$_fp" 2>/dev/null | tr -d '[:space:]')
        printf '%s' "${_b:-0}" | grep -Eq '^[0-9]+$' || _b=0
        [ "${_b:-0}" -ge 50000 ] && _fat=1
      fi
    fi
  fi
  if [ "$_fat" = "1" ]; then
    _state="/tmp/output-fat-${_pid}.count"
    _override="/tmp/output-fat-override-${_pid}"
    # Once per turn (state file not yet created), reap state abandoned by dead turns.
    # `-H` is REQUIRED: /tmp is a symlink to private/tmp and BSD find will not descend
    # a symlink start point, so a bare `find /tmp` reaps nothing, silently, forever.
    # Verified 2026-08-26: bare form -> 0 hits, `-H` -> 41 claude-sweep files, 14 of
    # them past the +2 cutoff (plan-gate-edit.sh carries the bare form and is dead).
    [ -f "$_state" ] || find -H /tmp -maxdepth 1 \
      \( -name 'output-fat-*.count' -o -name 'output-fat-override-*' \) -mtime +2 -delete 2>/dev/null
    if [ ! -f "$_override" ]; then
      _n=$(cat "$_state" 2>/dev/null)
      printf '%s' "${_n:-0}" | grep -Eq '^[0-9]+$' || _n=0   # garbled state -> restart
      _n=$(( ${_n:-0} + 1 ))
      printf '%s' "$_n" > "$_state" 2>/dev/null || true
      if [ "$_n" -ge 3 ]; then
        if [ -n "${CLAUDE_HEADLESS:-}" ] && [ -n "$cmd" ]; then
          # Bash arm. 2026-10-22: the Read wording below was shown for Bash calls too, so
          # 249 headless denies told the model to add a Read limit to a shell command.
          jq -n --arg o "$_override" '{hookSpecificOutput:{hookEventName:"PreToolUse",permissionDecision:"deny",permissionDecisionReason:("BLOCKED (fat-tail delegation gate): this is the 3rd fat verbose-output Bash call in this harness turn — a cat of 8 KB or more (or an operand the gate cannot size), an unbounded git log, a find with no -maxdepth / -name, or a full Playwright run. Bound it instead: Read(file_path, offset, limit) in place of cat; git log -n 20 or a range like origin/master..HEAD; find -maxdepth N or -name <file>; or pipe to grep / head / tail. Bounded forms do not count toward the tally. If this really is a one-off fat call that must run inline: touch \($o) and retry — the override lasts for this turn only.")}}'
        elif [ -n "${CLAUDE_HEADLESS:-}" ]; then
          jq -n --arg o "$_override" '{hookSpecificOutput:{hookEventName:"PreToolUse",permissionDecision:"deny",permissionDecisionReason:("BLOCKED (fat-tail delegation gate): this is the 3rd fat Read call in this harness turn — a Read of >= 50 KB without a limit parameter. Use offset and limit parameters to narrow the span: Read(file_path=\"...\", offset=N, limit=M). Reads with a limit parameter are exempt from this gate and do not count toward the tally. If this really is a one-off large Read that must run inline: touch \($o) and retry — the override lasts for this turn only.")}}'
        else
          jq -n --arg o "$_override" '{hookSpecificOutput:{hookEventName:"PreToolUse",permissionDecision:"deny",permissionDecisionReason:("BLOCKED (fat-tail delegation gate): this is the 3rd fat verbose-output tool call in this user turn — a Read of >= 50 KB, or a cat of 8 KB or more / unbounded git log / unbounded find / full Playwright run. Batch this call and the remaining fat ones into ONE sub-agent: an Agent(model: \"haiku\") digest spawn, or Agent(subagent_type: \"sonnet-5-6\"; a checkout from before the rename has sonnet-5-5) with the model param omitted when the batch may pass ~100K tokens, and have it return a thin summary. Why: the p95 tool result is ~2K tokens while a spawn costs 17-23K, so one spawn amortises several fat results and none of their output enters this session. Sub-agent tool calls are exempt from this gate. See .claude/rules/agent-tiering.md section Fat-tail delegation. If this really is a one-off fat call that must run inline: touch \($o) and retry — the override lasts for this turn only.")}}'
        fi
        exit 0
      fi
    fi
  fi
fi

# --- Check E: Read that injects a large payload into context ---
# Trigger is BYTES, not lines. The files that actually drive this are dense, not long:
# _architect-contract.md is 105 lines / 41 KB, plan/SKILL.md 419 lines / 78 KB. A 7-day
# transcript scan (2026-08-17) found 35 Read results >=30 KB totalling 1.61 MB, ALL on a
# main thread (isSidechain:false) — the old >500-lines-only rule fired on just 1 of them.
# The >500-line clause is KEPT, so the gate is strictly additive: a long file of short
# lines still warns even when it is under the byte threshold.
# offset/limit is no longer a blanket exemption — 4 of those 35 passed limit=300..600 and
# still landed >30 KB. Estimate the requested span's bytes and judge that instead.
# 25000 chosen from the same scan: catches all 35 (smallest was 30,696 B) while firing on
# 9.6% of Reads vs the old rule's 2.8%.
tool_name=$(printf '%s' "$input" | jq -r '.tool_name // empty')
if [ "$tool_name" = "Read" ]; then
  fp=$(printf '%s' "$input" | jq -r '.tool_input.file_path // empty')
  has_off=$(printf '%s' "$input" | jq -r '.tool_input.offset // empty')
  has_lim=$(printf '%s' "$input" | jq -r '.tool_input.limit // empty')
  # Images are billed by PIXELS (~w*h/750 tokens, shrunk to fit 1568 px first), never by
  # bytes, so the byte gate below is meaningless for them: a 150 KB phone screenshot
  # warned as "~150 KB" but measured +500..1,200 tokens (2026-10-22, PoGO transcripts).
  # The largest possible image is ~1,600 tokens, under every threshold here. Stay silent.
  case "$fp" in
    *.[Pp][Nn][Gg]|*.[Jj][Pp][Gg]|*.[Jj][Pp][Ee][Gg]|*.[Gg][Ii][Ff]|*.[Ww][Ee][Bb][Pp]) exit 0 ;;
  esac
  if [ -f "$fp" ]; then
    bytes=$(wc -c < "$fp" 2>/dev/null | tr -d '[:space:]')
    lc=$(wc -l < "$fp" 2>/dev/null | tr -d '[:space:]')
    bytes=${bytes:-0}; lc=${lc:-0}
    # Requested span, in bytes. A whole-file Read is just the file size. For an
    # offset/limit Read, measure the span EXACTLY rather than pro-rating by line count:
    # pro-rating assumes uniform line length and overshoots badly on files with a few huge
    # lines (measured: limit=150 on plan/SKILL.md pro-rates to 27 KB, actual span 19 KB).
    # awk only runs when the whole file could clear the threshold anyway, so a Read of a
    # small file — the common case — still costs nothing beyond the two wc calls.
    # Requested line span. A whole-file Read is [1, WHOLE] so it subsumes every partial
    # read of the same file, and is subsumed by none.
    WHOLE=999999999
    start=1; end=$WHOLE
    if [ -n "$has_off" ] || [ -n "$has_lim" ]; then
      printf '%s' "$has_off" | grep -Eq '^[0-9]+$' && start=$has_off
      [ "$start" -lt 1 ] && start=1
      span=2000   # Read's default line window when offset is given without limit
      printf '%s' "$has_lim" | grep -Eq '^[0-9]+$' && span=$has_lim
      end=$(( start + span - 1 ))
    fi
    est=$bytes
    if [ "$bytes" -gt 25000 ] && [ "$end" -ne "$WHOLE" ]; then
      est=$(awk -v s="$start" -v e="$end" \
        'NR>=s && NR<=e {n+=length($0)+1} NR>e {exit} END{print n+0}' "$fp" 2>/dev/null)
      est=${est:-0}
    fi
    # --- Read ledger: same file, already Read in THIS session, still resident ---
    # Measured 2026-08-17: a duplicate Read is re-billed in full, forever. Two scratch
    # sessions reading one 43,680 B file once vs twice ended at 31,949 vs 45,432 tokens —
    # delta 13,483, exactly one extra copy, and it stays resident on every later turn.
    # The harness does not dedup, elide, or collapse the older copy.
    #
    # Three invalidations, because a warning that suppresses a NEEDED re-read is far worse
    # than a missed warning:
    #   1. compaction   — the payload was dropped, so re-reading is now CORRECT
    #   2. file mutated — different bytes
    #   3. disjoint span — reading 1-100 then 400-500 is the bounded pattern we ask for
    # (1) reads the explicit {"type":"system","subtype":"compact_boundary"} marker rather
    # than inferring from a token drop. Measured over 712 real boundaries: the token-drop
    # heuristic was BLIND on 7 (it reads the last assistant entry, and there are 6-27
    # entries — median 15 — between a boundary and the next one, so it sees a stale
    # pre-compaction number) and false-fired on 116. The marker: 712/712, zero false.
    # Only the bytes appended since the entry was written are scanned — transcripts reach
    # 9 MB, so a full-file grep per Read is not affordable.
    # 98.9% of pre-boundary Reads are dropped by a compaction (median preserved segment:
    # 7 messages), so invalidating the whole ledger at a boundary is the right call.
    dup=""
    if [ -n "$tp" ] && [ -f "$tp" ] && [ "$est" -ge 10000 ]; then
      ledger="/tmp/read-ledger-$(printf '%s' "$tp" | md5).state"
      # Once per session (the ledger does not exist yet), reap abandoned ones.
      [ -f "$ledger" ] || find /tmp -maxdepth 1 -name 'read-ledger-*.state' -mtime +2 -delete 2>/dev/null
      tsize=$(wc -c < "$tp" 2>/dev/null | tr -d '[:space:]'); tsize=${tsize:-0}
      # Fingerprint = mtime AND size. mtime alone is 1-second resolution on macOS, so an
      # edit landing in the same second as the Read would be invisible and we would warn
      # against a re-read that is actually needed — the harmful direction.
      fmtime=$(stat -c '%Y.%s' "$fp" 2>/dev/null || stat -f '%m.%z' "$fp" 2>/dev/null); fmtime=${fmtime:-0}
      if [ -f "$ledger" ]; then
        while IFS="$(printf '\t')" read -r o_tsize o_mtime o_start o_end o_path; do
          [ "$o_path" = "$fp" ] || continue
          [ "$o_mtime" = "$fmtime" ] || continue                        # (2) file changed
          [ "$start" -le "$o_end" ] && [ "$o_start" -le "$end" ] || continue   # (3) disjoint
          [ "$tsize" -lt "$o_tsize" ] && continue                       # transcript rotated
          nb=$(tail -c "+$((o_tsize + 1))" "$tp" 2>/dev/null \
            | grep -c '"subtype":"compact_boundary"')
          [ "${nb:-0}" -gt 0 ] && continue                              # (1) compacted since
          if [ "$o_end" -ge 999999999 ]; then dup="in full"; else dup="lines $o_start-$o_end"; fi
          break
        done < "$ledger"
      fi
      printf '%s\t%s\t%s\t%s\t%s\n' "$tsize" "$fmtime" "$start" "$end" "$fp" >> "$ledger"
    fi

    hit=""
    [ "$est" -gt 25000 ] && hit=size
    [ -z "$has_off" ] && [ -z "$has_lim" ] && [ "$lc" -gt 500 ] && hit="${hit:-lines}"
    if [ -n "$hit" ] || [ -n "$dup" ]; then
      kb=$(( est / 1024 ))
      # A persisted tool-result was ALREADY reduced to a ~2 KB preview to keep it out of
      # context; Reading it whole is the one case that strictly undoes a harness saving.
      case "$fp" in
        */tool-results/*) extra=" This is a persisted tool-result file — the harness already cut it to a ~2 KB preview to keep it OUT of context, and Reading it whole undoes exactly that. grep/rg the path instead." ;;
        *) extra="" ;;
      esac
      if [ -n "$dup" ]; then
        d=" You ALREADY Read this file ($dup) earlier in this session and that copy is STILL in context — the ledger checks for a compaction and would have stayed silent if the payload had been dropped. A duplicate Read is re-billed in full on every turn (measured: +13.5K tokens for a second copy of a 43 KB file). Use the copy you have; if you need a different part, offset+limit to a range you have not read yet."
      else
        d=""
      fi
      jq -n --argjson k "$kb" --arg f "$fp" --arg x "$extra" --arg d "$d" \
        '{systemMessage:("⚠ Reading \($f) injects ~\($k) KB into context — re-billed as a cache read every turn until compaction, and large single payloads walk the session toward the 100K dumb-zone. Narrow it: a tighter offset+limit, grep/rg for the lines you need, an LSP symbol query (lsp-first.md), or a Sonnet Explore sub-agent (its context is discarded at SubagentStop)." + $x + $d)}'
      exit 0
    fi
  fi
  exit 0
fi

[ -z "$cmd" ] && exit 0

# --- Check B: `git log` without a bound ---
# Bounded = -n / -<digits> / --max-count / a revision range (a..b, a...b) / piped to
# head|tail|grep|rg|sed|awk|wc. 2026-10-22: `git log --oneline origin/master..HEAD` lists a
# branch's own commits; it was 27 of the 279 Check F denies.
if printf '%s' "$cmd_nh" | grep -Eq 'git[[:space:]]+log\b' \
  && ! printf '%s' "$cmd_nh" | grep -Eq -- '(-n[[:space:]=]|-[0-9]|--max-count|[^[:space:].]\.\.\.?[^[:space:]./]|\|[[:space:]]*(head|tail|grep|rg|sed|awk|wc))'; then
  jq -n '{systemMessage:"⚠ git log without -n streams unbounded history. Add `-n 20` (or `--oneline`) and widen only if needed."}'
  exit 0
fi

# --- Check C: `find` without a limit ---
# Limited = -maxdepth / -exec / -delete / -print0 / -name|-path whose pattern does not open
# with `*` (a named file, not a whole-tree sweep) / piped to head|tail|grep|rg|sed|awk|wc|xargs.
if printf '%s' "$cmd_nh" | grep -Eq '(^|[;&|[:space:]])find[[:space:]]' \
  && ! printf '%s' "$cmd_nh" | grep -Eq -- '(-maxdepth|-exec|-delete|-print0|-i?(name|path)[[:space:]]+["'\'']?[^*"'\''[:space:]]|\|[[:space:]]*(head|tail|grep|rg|sed|awk|wc|xargs))'; then
  jq -n '{systemMessage:"⚠ find can list a huge tree. Bound it with `-maxdepth N` or pipe to `| head`."}'
  exit 0
fi

# --- Check D: `playwright test` full run (the "minimal reporter" clause) ---
# Scoped = spec path arg / --grep / -g / --reporter=(dot|line|github|null) / --last-failed.
if printf '%s' "$cmd_nh" | grep -Eq 'playwright[[:space:]]+test' \
  && ! printf '%s' "$cmd_nh" | grep -Eq -- '(--grep|[[:space:]]-g[[:space:]]|--reporter=(dot|line|github|null)|--last-failed|\.spec\.[tj]s)'; then
  jq -n '{systemMessage:"⚠ A full Playwright run streams every test line. Add `--reporter=line` (or `dot`) or a spec path to bound the output. Do not use `--grep`: it skips the setup project, so the DB never seeds and pages 500."}'
  exit 0
fi

exit 0
