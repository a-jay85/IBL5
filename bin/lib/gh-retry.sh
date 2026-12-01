# shellcheck shell=bash
#
# gh_retry — rerun a `gh` call when it fails for a transient reason.
#
# Sourced by bin/lib/burndown.sh, bin/merge-line-select, bin/settle-pr-status, bin/check-pr-checks-green and bin/owner-approve. Never executed.
# Defines ten functions and nothing else: no top-level `set`, no `exit`, no
# top-level commands. It reports through return codes only, so it is safe under
# a caller's `set -euo pipefail` with PATH=/usr/bin:/bin.
#
#   gh_retry <cmd> [args...]
#
# Env var IBL5_GH_RETRY_DELAYS: space-separated non-negative integers, the
# sleeps between attempts. Default "5 20 60" (1 initial attempt + 3 retries).
# Unset and empty both select the default. Whitespace-only or any non-integer
# token returns 64 and never runs the command.
#
# Classification order (stderr of the failed attempt):
#   1. exit 0                                    -> done, return 0
#   2. `HTTP 4xx` present                        -> fail at once (never retried)
#   3. 5xx, Bad Gateway, Service Unavailable,
#      Gateway Time-out, timeout, timed out,
#      connection reset, connection refused,
#      unexpected end of JSON input (a truncated
#      body gh could not parse)                  -> retry after the next delay
#   4. anything else (including silent non-zero) -> fail at once
#
# Return codes: the final attempt's exit code, unchanged; 64 for a bad
# IBL5_GH_RETRY_DELAYS; 1 if a temp file cannot be created. Every attempt's
# stderr is replayed to stderr. Only the final attempt's stdout reaches stdout.
#
#   gh_retry_json <cmd> [args...]   (read mode, for idempotent GETs only)
#
# Same IBL5_GH_RETRY_DELAYS schedule and validation (64 on a bad value).
# Classification per attempt:
#   1. exit 0 and the body parses as JSON (jq -e 'true')  -> done, return 0
#   2. exit 0 and the body is empty or not JSON           -> retry
#   3. non-zero and stderr names HTTP 4xx other than 429
#      (a 403 that says "rate limit" counts as 429)       -> fail at once
#   4. any other non-zero (5xx, 429, rate-limit 403, network error,
#      silent non-zero with no stderr)                    -> retry
# Exhaustion: the last attempt's non-zero exit code, or 65 when the last
# attempt exited 0 with an empty or non-JSON body (stdout is then empty).
# Returns 1 without running the command when jq is not on PATH.
# Never use it for a POST that reads its payload from stdin: a retry would
# rerun the command with stdin already consumed.
#
#   gh_retry_rl <cmd> [args...]   (rate-limit wait mode, opt-in)
#
# Env var IBL5_GH_RL_DEADLINE: epoch seconds. Unset or empty means one attempt
# and no wait. Any other non-integer value returns 64 without running the command.
# A failure that gh_retry_rl_kind names a GitHub rate limit (graphql, core or
# secondary) sleeps until the reported reset plus 5s, at least 30s, 60s when the
# reset is unknown, and never past the deadline, then reruns the command. Any
# other failure returns its exit code at once. Optional IBL5_GH_RL_MARK names a
# file created on every wait. Optional IBL5_GH_RL_NOTICE names the file that gets
# the wait notices (stderr when unset). gh_retry and gh_retry_json never read
# these variables.

# _gh_retry_is_transient <stderr-file>: 0 = retry, 1 = do not retry.
_gh_retry_is_transient() {
  # A 4xx is a caller error. It never retries, even when a timeout word also appears.
  if grep -qE 'HTTP 4[0-9][0-9]' "$1"; then
    return 1
  fi
  grep -qiE 'HTTP 5[0-9][0-9]|Bad Gateway|Service Unavailable|Gateway Time-?out|timed out|timeout|connection reset|connection refused|unexpected end of JSON input' "$1"
}

# _gh_retry_is_hard_4xx <stderr-file>: 0 when stderr names an HTTP 4xx other than 429.
# A 403 that mentions a rate limit is GitHub's secondary rate limit, so it retries.
_gh_retry_is_hard_4xx() {
  if grep -qE 'HTTP 403' "$1" && grep -qiE 'rate limit' "$1"; then
    return 1
  fi
  grep -qE 'HTTP 4([01][0-9]|2[0-8]|[3-9][0-9])' "$1"
}

# _gh_retry_run <strict|json> <cmd> [args...]: the one retry loop.
_gh_retry_run() {
  local mode="$1"
  shift
  if [ "$mode" = json ] && ! command -v jq >/dev/null 2>&1; then
    printf 'gh-retry: jq not found on PATH; read mode cannot validate the body\n' >&2
    return 1
  fi
  local delays="${IBL5_GH_RETRY_DELAYS:-5 20 60}"
  local -a sched
  read -r -a sched <<< "$delays"
  if [ "${#sched[@]}" -eq 0 ]; then
    printf 'gh-retry: IBL5_GH_RETRY_DELAYS must be space-separated non-negative integers, got: %s\n' "'$delays'" >&2
    return 64
  fi
  local d
  for d in "${sched[@]}"; do
    case "$d" in
      ''|*[!0-9]*)
        printf 'gh-retry: IBL5_GH_RETRY_DELAYS must be space-separated non-negative integers, got: %s\n' "'$delays'" >&2
        return 64 ;;
    esac
  done
  local max=$(( ${#sched[@]} + 1 )) attempt=1 rc out err
  out=$(mktemp "${TMPDIR:-/tmp}/gh-retry.out.XXXXXX") || return 1
  err=$(mktemp "${TMPDIR:-/tmp}/gh-retry.err.XXXXXX") || { rm -f "$out"; return 1; }
  while :; do
    rc=0
    "$@" >"$out" 2>"$err" || rc=$?
    cat "$err" >&2
    if [ "$mode" = strict ]; then
      if [ "$rc" -eq 0 ] || [ "$attempt" -ge "$max" ] || ! _gh_retry_is_transient "$err"; then
        cat "$out"
        rm -f "$out" "$err"
        return "$rc"
      fi
    elif [ "$rc" -eq 0 ]; then
      if jq -e 'true' <"$out" >/dev/null 2>&1; then
        cat "$out"
        rm -f "$out" "$err"
        return 0
      fi
      printf 'gh-retry: attempt %d/%d returned an empty or non-JSON body\n' "$attempt" "$max" >&2
      if [ "$attempt" -ge "$max" ]; then
        rm -f "$out" "$err"
        return 65
      fi
    elif [ "$attempt" -ge "$max" ] || _gh_retry_is_hard_4xx "$err"; then
      cat "$out"
      rm -f "$out" "$err"
      return "$rc"
    fi
    d="${sched[$((attempt - 1))]}"
    printf 'gh-retry: attempt %d/%d failed (transient): sleeping %ss\n' "$attempt" "$max" "$d" >&2
    sleep "$d"
    attempt=$((attempt + 1))
  done
}

# gh_retry <cmd> [args...]: strict mode (see the classification table above).
gh_retry() { _gh_retry_run strict "$@"; }

# gh_retry_json <cmd> [args...]: read mode (see the read-mode table above).
gh_retry_json() { _gh_retry_run json "$@"; }

# gh_retry_rl_kind <stderr-file>: prints graphql, core or secondary and returns 0
# when the failed call hit a GitHub rate limit; returns 1 for anything else.
gh_retry_rl_kind() {
  if grep -qiE 'secondary rate limit' "$1"; then printf 'secondary'; return 0; fi
  if grep -qE 'GraphQL: API rate limit (already )?exceeded' "$1"; then printf 'graphql'; return 0; fi
  if grep -qE 'HTTP 403' "$1" && grep -qiE 'API rate limit exceeded' "$1"; then printf 'core'; return 0; fi
  if grep -qE 'HTTP 429' "$1"; then printf 'secondary'; return 0; fi
  if grep -qE 'HTTP 403' "$1" && grep -qiE 'rate limit' "$1"; then printf 'secondary'; return 0; fi
  return 1
}

# _gh_retry_rl_deadline: 0 = IBL5_GH_RL_DEADLINE holds epoch seconds, 1 = unset or
# empty (no waiting), 64 = any other value (message on stderr).
_gh_retry_rl_deadline() {
  case "${IBL5_GH_RL_DEADLINE:-}" in
    '') return 1 ;;
    *[!0-9]*) printf 'gh-retry: IBL5_GH_RL_DEADLINE must be epoch seconds, got: %s\n' "'$IBL5_GH_RL_DEADLINE'" >&2; return 64 ;;
  esac
  return 0
}

# gh_retry_rl_sleep <cmd> <stderr-file>: after a rate-limited call, sleeps until the
# reported reset plus 5s, at least 30s, 60s when the reset is unknown, and never past
# IBL5_GH_RL_DEADLINE. Returns 0 after sleeping; 1 when the failure is not a rate
# limit, no deadline is set, or no time is left.
gh_retry_rl_sleep() {
  local cmd="$1" kind now left raw="" reset="" s
  kind=$(gh_retry_rl_kind "$2") || return 1
  _gh_retry_rl_deadline || return 1
  now=$(date +%s)
  left=$((IBL5_GH_RL_DEADLINE - now))
  if [ "$left" -le 0 ]; then
    _gh_retry_rl_note "$(printf 'gh-retry: rate limited (%s); no wait time left before the deadline' "$kind")"
    return 1
  fi
  case "$kind" in
    graphql)
      raw=$("$cmd" api graphql -f 'query={rateLimit{resetAt}}' --jq .data.rateLimit.resetAt 2>/dev/null) || raw=""
      [ -z "$raw" ] || reset=$(jq -rn --arg t "$raw" '$t | fromdateiso8601' 2>/dev/null) || reset="" ;;
    core)
      reset=$("$cmd" api rate_limit --jq .resources.core.reset 2>/dev/null) || reset="" ;;
  esac
  case "$reset" in
    ''|*[!0-9]*) s=60 ;;
    *) s=$((reset - now + 5)); [ "$s" -ge 30 ] || s=30 ;;
  esac
  [ "$s" -le "$left" ] || s=$left
  _gh_retry_rl_note "$(printf 'gh-retry: rate limited (%s): sleeping %ss for the reset (%ss left before the deadline)' "$kind" "$s" "$left")"
  [ -z "${IBL5_GH_RL_MARK:-}" ] || : > "$IBL5_GH_RL_MARK"
  sleep "$s"
  return 0
}

# _gh_retry_rl_note <line>: to IBL5_GH_RL_NOTICE when set, else stderr.
_gh_retry_rl_note() {
  if [ -n "${IBL5_GH_RL_NOTICE:-}" ]; then printf '%s\n' "$1" >> "$IBL5_GH_RL_NOTICE"; else printf '%s\n' "$1" >&2; fi
}

# gh_retry_rl <cmd> [args...]: runs the command; a rate-limit failure waits via
# gh_retry_rl_sleep and reruns it until IBL5_GH_RL_DEADLINE. Any other failure
# returns its exit code at once. 64 (command never run) for a bad deadline.
gh_retry_rl() {
  local rc=0 out err
  _gh_retry_rl_deadline || rc=$?
  [ "$rc" -ne 64 ] || return 64
  out=$(mktemp "${TMPDIR:-/tmp}/gh-retry.out.XXXXXX") || return 1
  err=$(mktemp "${TMPDIR:-/tmp}/gh-retry.err.XXXXXX") || { rm -f "$out"; return 1; }
  while :; do
    rc=0
    "$@" >"$out" 2>"$err" || rc=$?
    cat "$err" >&2
    if [ "$rc" -eq 0 ] || ! gh_retry_rl_sleep "$1" "$err"; then
      cat "$out"
      rm -f "$out" "$err"
      return "$rc"
    fi
  done
}
