#!/usr/bin/env bash
# Shared plan-usage fetcher with a persistent cache. Sourced by the usage-gate hook,
# the coordinator, every runner, and the interactive UserPromptSubmit hook.
#
# The cache lives under the project state dir (not /tmp) so the launchd coordinator
# can read usage an interactive or headless session fetched, even when its own keychain
# read fails (the --probe-keychain check in usage-gate-cron-setup is one-shot only).
# Freshness comes from the fetched_at field, never file mtime, because
# `stat -f %m` (BSD) breaks on the Linux CI runner. No `date -d` / `date -v`.
#
# A shared 429 backoff file and a mkdir fetch lock in the state dir keep concurrent
# callers to one live request.
#
# Bash 3.2 / macOS compatible. Sourced library: no `main`, no `set -e`.

[ -n "${_USAGE_FETCH_SH:-}" ] && return 0
_USAGE_FETCH_SH=1

# Fetch backoff and single-flight tunables (seconds). Plain assignments on purpose:
# no environment override, so tests drive expiry by seeding the state files.
USAGE_FETCH_LOCK_STALE=15
USAGE_FETCH_BACKOFF_BASE=30
USAGE_FETCH_BACKOFF_CAP=480
USAGE_FETCH_RETRY_AFTER_CAP=900
# A 429 episode stays live until USAGE_FETCH_EPISODE_QUIET seconds pass with no 429.
# 1800 = 2 x USAGE_FETCH_RETRY_AFTER_CAP: the longest armed wait plus as much again for caller cadence.
USAGE_FETCH_EPISODE_QUIET=1800
# Account-switch fast path: the switch signal stays active for USAGE_SWITCH_WINDOW;
# within it, at most USAGE_SWITCH_RETRY_MAX 429s under the new fingerprint back off
# for min(retry_after, USAGE_SWITCH_RETRY_CAP) instead of the normal arm.
USAGE_SWITCH_WINDOW=1800
USAGE_SWITCH_RETRY_CAP=45
USAGE_SWITCH_RETRY_MAX=3
# A live fetch that finds no login in the keychain, or gets a 401, marks the login dead for
# USAGE_AUTH_DEAD_TTL seconds. The coordinator holds login-switch resumes while it is set.
USAGE_AUTH_DEAD_TTL=900
# usage-gate.log moves to usage-gate.log.1 once it reaches USAGE_LOG_MAX_BYTES (one old file kept).
# Plain assignment like the tunables above: tests drive rotation by seeding an oversized log.
USAGE_LOG_MAX_BYTES=262144

# _usage_lock_hook <event>: a no-op seam the lock code calls at each step. bin/test-usage-gate
# redefines it after sourcing this file, to trace lock events and to hold a process at a barrier.
_usage_lock_hook() { :; }

# usage_state_dir
# Echoes the state dir (creating it and markers/). Honors IBL5_USAGE_GATE_STATE_DIR;
# an empty value falls back to the default.
# Test mode (IBL5_USAGE_GATE_TEST_MODE non-empty; unset or empty = off): an unset/empty
# IBL5_USAGE_GATE_STATE_DIR, or one equal to the default real path, is refused. The
# function then warns on stderr, prints an unwritable sink path, and returns 1, so every
# later write fails and the gate fails open. Callers use $(usage_state_dir) and ignore
# rc, so the sink must never be an empty string.
usage_state_dir() {
    if [ -n "${IBL5_USAGE_GATE_TEST_MODE:-}" ]; then
        local real="${HOME:-}/.claude/projects/-Users-ajaynicolas-GitHub-IBL5/usage-gate"
        local want="${IBL5_USAGE_GATE_STATE_DIR:-}"
        if [ -z "$want" ] || [ "${want%/}" = "$real" ]; then
            echo "USAGE-GATE-TEST: refusing the real state dir $real (set IBL5_USAGE_GATE_STATE_DIR to a temp dir)" >&2
            printf '%s\n' "/dev/null/usage-gate-refused"
            return 1
        fi
    fi
    local d="${IBL5_USAGE_GATE_STATE_DIR:-$HOME/.claude/projects/-Users-ajaynicolas-GitHub-IBL5/usage-gate}"
    mkdir -p "$d/markers" 2>/dev/null
    printf '%s\n' "$d"
}

# usage_log <msg...>
# Appends "<ISO-UTC> <pid> <msg>" to usage-gate.log, rotating it first once it has reached
# USAGE_LOG_MAX_BYTES. Never fails the caller.
usage_log() {
    local d
    d=$(usage_state_dir)
    _usage_log_rotate "$d"
    printf '%s %s %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$$" "$*" >> "$d/usage-gate.log" 2>/dev/null
    return 0
}

# _usage_log_size <file>: echoes its byte size, or 0 when it is missing or unreadable.
# The group puts the `<` redirection itself under 2>/dev/null; BSD wc pads with spaces.
_usage_log_size() {
    local n
    n=$( { wc -c < "$1"; } 2>/dev/null )
    n=${n//[!0-9]/}
    printf '%s\n' "${n:-0}"
}

# shellcheck source=bin/lib/claim-file.sh
. "$(dirname "${BASH_SOURCE[0]}")/claim-file.sh"
# 0 when the rotate lock dir <dir> is over a minute old, so its rotator was killed.
_usage_rotate_lock_is_orphan() { [ -n "$(find "$1" -maxdepth 0 -mmin +1 2>/dev/null)" ]; }
# _usage_log_rotate <state_dir>: moves usage-gate.log to usage-gate.log.1 once it reaches
# USAGE_LOG_MAX_BYTES. Never waits and never fails. usage-log-rotate.lock.d serializes
# rotators; a lock dir more than a minute old is an orphan from a killed rotator and is reclaimed.
_usage_log_rotate() {
    local lock="$1/usage-log-rotate.lock.d"
    [ "$(_usage_log_size "$1/usage-gate.log")" -ge "$USAGE_LOG_MAX_BYTES" ] || return 0
    if ! { mkdir "$lock" 2>/dev/null && claim_file "$lock/owner" printf '%s\n' "$$"; }; then
        _usage_rotate_lock_is_orphan "$lock" || return 0
        _usage_lock_hook rotate-orphan-reclaim
        claim_reclaim "$lock" owner _usage_rotate_lock_is_orphan printf '%s\n' "$$" || return 0
    fi
    _usage_lock_hook rotate-lock-won
    _usage_log_rotate_locked "$1"
    rm -rf "$lock"
    return 0
}

# _usage_log_rotate_locked <state_dir>: the caller holds usage-log-rotate.lock.d. The size is
# re-checked under the lock: a peer that saw the same oversized log before this process rotated
# it finds the fresh log here and leaves usage-gate.log.1 alone.
_usage_log_rotate_locked() {
    local log="$1/usage-gate.log"
    [ "$(_usage_log_size "$log")" -ge "$USAGE_LOG_MAX_BYTES" ] || return 0
    _usage_lock_hook rotate-checked
    # Take the log under a private name first. If another rotator already moved the full log,
    # this mv takes only the fresh small one, and its lines go back instead of clobbering log.1.
    mv -f "$log" "$log.rot.$$" 2>/dev/null || return 0
    if [ "$(_usage_log_size "$log.rot.$$")" -ge "$USAGE_LOG_MAX_BYTES" ]; then
        mv -f "$log.rot.$$" "$log.1" 2>/dev/null
        _usage_lock_hook rotate-mv
    else
        cat "$log.rot.$$" >> "$log" 2>/dev/null
        rm -f "$log.rot.$$"
        _usage_lock_hook rotate-putback
    fi
    return 0
}

# usage_episode_start <name> <msg...>: logs <msg> once per episode of <name>.
# The O_EXCL create (set -C) of episode-<name> lets exactly one concurrent caller log the open.
# Always returns 0: a caller's control flow must never depend on whether this call logged.
usage_episode_start() {
    local f
    f="$(usage_state_dir)/episode-$1"
    shift
    ( set -C; printf '%s\n' "$(date +%s)" > "$f" ) 2>/dev/null || return 0
    usage_log "$@"
    return 0
}

# usage_episode_end <name> <msg>: closes the open episode of <name> and logs "<msg> duration=<s>".
# The rename claims the file, as in _usage_fetch_episode_end, so exactly one process logs the close.
# Duration runs to this call, so an idle gap before the closing read is counted in it.
usage_episode_end() {
    local f a now
    f="$(usage_state_dir)/episode-$1"
    [ -f "$f" ] || return 0
    mv "$f" "$f.end.$$" 2>/dev/null || return 0
    read -r a < "$f.end.$$" 2>/dev/null
    rm -f "$f.end.$$"
    now=$(date +%s)
    case "$a" in ''|*[!0-9]*) a=$now ;; esac
    a=$((10#$a))
    usage_log "$2 duration=$((now - a))"
    return 0
}

usage_cache_path() {
    printf '%s/cache.json\n' "$(usage_state_dir)"
}

# _usage_cred_fp
# Echoes a short sha256 of the keychain OAuth access token, or nothing when the
# keychain is unreadable (possible under launchd). Never the token itself. A token
# refresh changes it too, so switch detection pairs it with _usage_acct_fp.
_usage_cred_fp() {
    local tok
    [ -n "${IBL5_USAGE_GATE_TEST_MODE:-}" ] && return 0
    tok=$(security find-generic-password -s "Claude Code-credentials" -w 2>/dev/null \
        | jq -r '.claudeAiOauth.accessToken // empty' 2>/dev/null)
    [ -n "$tok" ] || return 0
    printf '%s' "$tok" | shasum -a 256 2>/dev/null | cut -c1-16
}

# _usage_acct_fp: short sha256 of ~/.claude.json .oauthAccount.accountUuid, or nothing.
# The account id survives a token refresh and changes on /login to another account.
# Plain file, so no keychain needed. Never logged or stored raw.
_usage_acct_fp() {
    local u
    [ -n "${HOME:-}" ] || return 0
    u=$(jq -r '.oauthAccount.accountUuid // empty' "$HOME/.claude.json" 2>/dev/null)
    [ -n "$u" ] || return 0
    printf '%s' "$u" | shasum -a 256 2>/dev/null | cut -c1-16
}

# _usage_switch_signal <state_dir> <fp|-> <kind>: records a detected login switch.
_usage_switch_signal() {
    local f="$1/cred-switch"
    { printf '%s %s 0 %s\n' "$(date +%s)" "${2:--}" "$3" > "$f.tmp.$$" && mv "$f.tmp.$$" "$f"; } 2>/dev/null \
        || rm -f "$f.tmp.$$"
    usage_log "cred-switch signal kind=$3"
}

# usage_switch_active [now]: echoes the switch epoch while a cred-switch signal younger
# than USAGE_SWITCH_WINDOW exists; echoes nothing otherwise.
usage_switch_active() {
    local f at rest now
    f="$(usage_state_dir)/cred-switch"
    [ -f "$f" ] || return 0
    now="${1:-$(date +%s)}"
    read -r at rest < "$f" 2>/dev/null
    case "$at" in ''|*[!0-9]*) return 0 ;; esac
    if [ "$now" -ge "$at" ] && [ $((now - 10#$at)) -lt "$USAGE_SWITCH_WINDOW" ]; then
        printf '%s\n' "$at"
    fi
    return 0
}

# _usage_switch_short_retry <state_dir> <fp> <retry_after|"">: on a 429 inside an active
# switch window, under the switch's fingerprint (or "-"), with short retries left, bumps
# the count and echoes "<capped_retry_after> <count>". Returns 1 for the normal arm.
_usage_switch_short_retry() {
    local f="$1/cred-switch" fp="$2" ra="$3" at sfp n kind now
    [ -f "$f" ] || return 1
    read -r at sfp n kind < "$f" 2>/dev/null
    case "$at" in ''|*[!0-9]*) return 1 ;; esac
    case "$n" in ''|*[!0-9]*) n=0 ;; esac
    now=$(date +%s)
    [ "$now" -ge "$at" ] && [ $((now - 10#$at)) -lt "$USAGE_SWITCH_WINDOW" ] || return 1
    [ "$sfp" = "-" ] || [ "$sfp" = "$fp" ] || return 1
    [ "$n" -lt "$USAGE_SWITCH_RETRY_MAX" ] || return 1
    case "$ra" in ''|*[!0-9]*) ra=0 ;; esac
    if [ "$ra" -eq 0 ] || [ "$ra" -gt "$USAGE_SWITCH_RETRY_CAP" ]; then ra=$USAGE_SWITCH_RETRY_CAP; fi
    n=$((n + 1))
    { printf '%s %s %s %s\n' "$at" "$sfp" "$n" "${kind:--}" > "$f.tmp.$$" && mv "$f.tmp.$$" "$f"; } 2>/dev/null \
        || rm -f "$f.tmp.$$"
    printf '%s %s\n' "$ra" "$n"
}

# usage_auth_dead [now]: echoes the reason (no-token or http-401) and returns 0 when
# the last live fetch, under USAGE_AUTH_DEAD_TTL seconds ago, found the login missing
# or rejected. A later successful fetch clears it. Returns 1 otherwise.
usage_auth_dead() {
    local f now at reason
    f="$(usage_state_dir)/fetch-auth-dead"
    [ -f "$f" ] || return 1
    read -r at reason < "$f" 2>/dev/null
    case "$at" in ''|*[!0-9]*) return 1 ;; esac
    now="${1:-$(date +%s)}"
    [ $((now - 10#$at)) -lt "$USAGE_AUTH_DEAD_TTL" ] || return 1
    printf '%s\n' "${reason:-unknown}"
}

# usage_account_switch_check: keychain-free detection for the coordinator. When the
# cached reading was fetched under another account than ~/.claude.json now names,
# drop the cache and backoff (both belong to the old account) and signal the switch.
# An unknown account on either side does nothing.
usage_account_switch_check() {
    local d old="" new
    d=$(usage_state_dir)
    [ -s "$d/cache.json" ] || return 0
    [ -f "$d/acct-last" ] && read -r old < "$d/acct-last" 2>/dev/null
    [ -n "$old" ] || return 0
    new=$(_usage_acct_fp)
    [ -n "$new" ] && [ "$new" != "$old" ] || return 0
    rm -f "$d/cache.json" "$d/fetch-backoff" "$d/fetch-backoff.logged" "$d"/fetch-backoff.logged.*
    _usage_fetch_episode_end "$d"
    usage_log "account-switch cache-dropped"
    _usage_switch_signal "$d" "-" account
}

# usage_cache_age
# Echoes now - .fetched_at, or -1 when the cache is missing or unparseable.
usage_cache_age() {
    local c fa
    c=$(usage_cache_path)
    [ -s "$c" ] || { echo -1; return 0; }
    fa=$(jq -r '.fetched_at // empty' "$c" 2>/dev/null)
    case "$fa" in
        ''|*[!0-9]*) echo -1; return 0 ;;
    esac
    echo $(( $(date +%s) - fa ))
}

# _usage_fetch_backoff_read <file>: echoes "<until> <step>", "0 0" when absent or garbled.
_usage_fetch_backoff_read() {
    local u="" s=""
    [ -f "$1" ] && read -r u s < "$1" 2>/dev/null
    case "$u" in ''|*[!0-9]*) u=0 ;; esac
    case "$s" in ''|*[!0-9]*) s=0 ;; esac
    printf '%s %s\n' "$u" "$s"
}

# _usage_fetch_backoff_arm <state_dir> <retry_after|""> [<min_step>]: writes the backoff file,
# echoes the delay. The doubling step is the larger of the file's step and min_step.
_usage_fetch_backoff_arm() {
    local f="$1/fetch-backoff" ra="$2" bo s delay i now
    bo=$(_usage_fetch_backoff_read "$f"); s=${bo#* }
    case "${3:-}" in ''|*[!0-9]*) ;; *) [ "$3" -gt "$s" ] && s=$3 ;; esac
    s=$((10#$s))
    case "$ra" in ''|*[!0-9]*) ra="" ;; esac
    [ -n "$ra" ] && [ "$ra" -eq 0 ] && ra=""
    if [ -n "$ra" ]; then
        delay=$((10#$ra))
        [ "$delay" -gt "$USAGE_FETCH_RETRY_AFTER_CAP" ] && delay=$USAGE_FETCH_RETRY_AFTER_CAP
    else
        delay=$USAGE_FETCH_BACKOFF_BASE; i=0
        while [ "$i" -lt "$s" ] && [ "$delay" -lt "$USAGE_FETCH_BACKOFF_CAP" ]; do
            delay=$((delay * 2)); i=$((i + 1))
        done
        [ "$delay" -gt "$USAGE_FETCH_BACKOFF_CAP" ] && delay=$USAGE_FETCH_BACKOFF_CAP
    fi
    now=$(date +%s)
    { printf '%s %s\n' "$((now + delay))" "$((s + 1))" > "$f.tmp.$$" && mv "$f.tmp.$$" "$f"; } 2>/dev/null \
        || rm -f "$f.tmp.$$"
    echo "$delay"
}

# _usage_fetch_episode_read <file>: echoes "<start> <last_429> <attempts>", "0 0 0" when absent or garbled.
_usage_fetch_episode_read() {
    local a="" l="" n=""
    [ -f "$1" ] && read -r a l n < "$1" 2>/dev/null
    case "$a" in ''|*[!0-9]*) a=0 ;; esac
    case "$l" in ''|*[!0-9]*) l=0 ;; esac
    case "$n" in ''|*[!0-9]*) n=0 ;; esac
    printf '%s %s %s\n' "$a" "$l" "$n"
}

# _usage_fetch_episode_end <state_dir> [stale]: ends the 429 episode and logs its summary once.
# With "stale", ends it only when no 429 landed in the last USAGE_FETCH_EPISODE_QUIET seconds.
# The rename claims the file, so exactly one process logs the end, with or without the fetch lock.
_usage_fetch_episode_end() {
    local f="$1/fetch-429-episode" a l n
    [ -f "$f" ] || return 0
    if [ "${2:-}" = stale ]; then
        read -r a l n <<< "$(_usage_fetch_episode_read "$f")"
        [ $(( $(date +%s) - l )) -ge "$USAGE_FETCH_EPISODE_QUIET" ] || return 0
    fi
    mv "$f" "$f.end.$$" 2>/dev/null || return 0
    read -r a l n <<< "$(_usage_fetch_episode_read "$f.end.$$")"
    rm -f "$f.end.$$"
    if [ "$n" -gt 0 ] && [ "$a" -gt 0 ] && [ "$l" -ge "$a" ]; then
        usage_log "429-episode end duration=$((l - a)) attempts=$n"
    fi
    return 0
}

# _usage_fetch_episode_429 <state_dir>: records one normal-arm 429. Ends a stale episode first.
# Echoes "<prior_attempts> new|cont". The caller holds the fetch lock.
_usage_fetch_episode_429() {
    local f="$1/fetch-429-episode" a l n now
    _usage_fetch_episode_end "$1" stale
    now=$(date +%s)
    read -r a l n <<< "$(_usage_fetch_episode_read "$f")"
    if [ "$n" -eq 0 ] || [ "$a" -eq 0 ]; then a=$now; n=0; fi
    { printf '%s %s %s\n' "$a" "$now" "$((n + 1))" > "$f.tmp.$$" && mv "$f.tmp.$$" "$f"; } 2>/dev/null \
        || rm -f "$f.tmp.$$"
    if [ "$n" -eq 0 ]; then echo "0 new"; else echo "$n cont"; fi
}

# _usage_fetch_log_once <marker_file> <key> <msg...>: logs only when key differs from the last logged key.
_usage_fetch_log_once() {
    local f="$1" key="$2" last="" old
    shift 2
    [ -f "$f" ] && read -r last < "$f" 2>/dev/null
    [ "$last" = "$key" ] && return 0
    # Claim the key atomically (O_EXCL) so concurrent callers log it once, not once each.
    ( set -C; : > "$f.$key" ) 2>/dev/null || return 0
    { printf '%s\n' "$key" > "$f"; } 2>/dev/null
    for old in "$f".*; do
        [ "$old" = "$f.$key" ] || rm -f "$old"
    done
    usage_log "$@"
}

# _usage_fetch_lock_acquire <state_dir>: rc 0 when this process now owns fetch.lock.d. Never waits.
_usage_fetch_lock_acquire() {
    local lock="$1/fetch.lock.d" mutex="$1/fetch-reclaim.lock.d" now at="" pid="" rc
    now=$(date +%s)
    if mkdir "$lock" 2>/dev/null; then
        _usage_lock_hook fetch-mkdir-won
        # owner is the O_EXCL claim; a lost claim falls through to the busy path below.
        if claim_file "$lock/owner" printf '%s\n' "$$"; then
            { printf '%s %s\n' "$now" "$$" > "$lock/at"; } 2>/dev/null
            return 0
        fi
    fi
    if [ ! -f "$lock/at" ]; then
        # Orphan from a holder that died between mkdir and its stamp: stamp it so it ages out.
        # noclobber (O_EXCL): never overwrite the real holder's stamp, or its release can't match its pid.
        _usage_lock_hook fetch-orphan-stamp
        ( set -C; printf '%s 0\n' "$now" > "$lock/at" ) 2>/dev/null
        return 1
    fi
    _usage_lock_hook fetch-busy
    { read -r at pid < "$lock/at"; } 2>/dev/null
    case "$at" in ''|*[!0-9]*) at=$now ;; esac
    [ $((now - 10#$at)) -gt "$USAGE_FETCH_LOCK_STALE" ] || return 1
    _usage_lock_hook fetch-reclaim-stale
    # One reclaimer at a time. Without this, a peer's mv can take the lock this reclaim just made.
    if ! { mkdir "$mutex" 2>/dev/null && claim_file "$mutex/owner" printf '%s\n' "$$"; }; then
        # A reclaimer died holding the mutex: once it is over a minute old, remove it and retake it.
        [ -n "$(find "$mutex" -maxdepth 0 -mmin +1 2>/dev/null)" ] || return 1
        # inline-reclaim-ok: the usage mutex keeps its own reclaim on purpose, per the #1855 plan
        rm -rf "$mutex"
        { mkdir "$mutex" 2>/dev/null && claim_file "$mutex/owner" printf '%s\n' "$$"; } || return 1
    fi
    _usage_fetch_lock_reclaim "$lock" "$now" "$at $pid"
    rc=$?
    rm -rf "$mutex"
    return "$rc"
}

# _usage_fetch_lock_reclaim <lock> <now> <judged "at pid">: run only under the reclaim mutex.
# Moves the lock aside only while it still carries the stale stamp judged above, then takes it
# fresh. rc 0 = this process holds the lock.
_usage_fetch_lock_reclaim() {
    local lock="$1" now="$2" judged="$3" at="" pid=""
    { read -r at pid < "$lock/at"; } 2>/dev/null || return 1
    [ "$at $pid" = "$judged" ] || return 1
    mv "$lock" "$lock.stale.$$" 2>/dev/null || return 1
    _usage_lock_hook fetch-reclaim-mv
    at="" pid=""
    { read -r at pid < "$lock.stale.$$/at"; } 2>/dev/null
    if [ "$at $pid" != "$judged" ]; then
        # The lock changed hands between the re-read and the mv: hand it back and lose.
        if [ -e "$lock" ]; then rm -rf "$lock.stale.$$"; else mv "$lock.stale.$$" "$lock" 2>/dev/null; fi
        return 1
    fi
    rm -rf "$lock.stale.$$"
    { mkdir "$lock" 2>/dev/null && claim_file "$lock/owner" printf '%s\n' "$$"; } || return 1
    _usage_lock_hook fetch-reclaim-won
    { printf '%s %s\n' "$now" "$$" > "$lock/at"; } 2>/dev/null
    return 0
}

# _usage_fetch_lock_release <state_dir>: removes fetch.lock.d only when this process owns it.
_usage_fetch_lock_release() {
    local lock="$1/fetch.lock.d" at="" pid=""
    { read -r at pid < "$lock/at"; } 2>/dev/null
    if [ "$pid" = "$$" ]; then _usage_lock_hook fetch-release-rm; rm -rf "$lock"; else _usage_lock_hook fetch-release-skip; fi
    return 0
}

# _usage_fetch_serve_stale <age> <cache>: rc 2 with the cached body, or rc 1 when there is none.
_usage_fetch_serve_stale() {
    if [ "$1" -ge 0 ] && [ -s "$2" ]; then
        jq 'del(.fetched_at, .cred_fp)' "$2" 2>/dev/null
        return 2
    fi
    return 1
}

# usage_fetch <max_age_seconds>
# stdout = usage JSON body (without fetched_at).
# rc 0: fresh (cache hit within max_age, or live fetch succeeded)
# rc 2: no fresh reading (live fetch failed, a 429 backoff is active, or another
#       process holds the fetch lock); stale cache printed (caller decides)
# rc 1: nothing usable; prints nothing
usage_fetch() {
    local max_age="${1:-}"
    case "$max_age" in
        ''|*[!0-9]*)
            echo "usage_fetch: max_age must be an integer" >&2
            return 1
            ;;
    esac

    local cache age fp cfp
    cache=$(usage_cache_path)
    age=$(usage_cache_age)
    # A login switch (`/login` to another account) changes the token. The cached
    # reading and any 429 backoff belong to the old account, so drop both. A cache
    # with no cred_fp, or a caller that cannot read the keychain, keeps today's path.
    fp=$(_usage_cred_fp)
    if [ -n "$fp" ] && [ "$age" -ge 0 ]; then
        cfp=$(jq -r '.cred_fp // empty' "$cache" 2>/dev/null)
        if [ -n "$cfp" ] && [ "$cfp" != "$fp" ]; then
            local sd
            sd=$(usage_state_dir)
            rm -f "$cache" "$sd/fetch-backoff" "$sd/fetch-backoff.logged" "$sd"/fetch-backoff.logged.*
            _usage_fetch_episode_end "$sd"
            usage_log "cred-switch cache-dropped"
            local aold="" anew
            [ -f "$sd/acct-last" ] && read -r aold < "$sd/acct-last" 2>/dev/null
            anew=$(_usage_acct_fp)
            if [ -n "$aold" ] && [ "$aold" = "$anew" ]; then
                usage_log "cred-switch same-account"
            elif [ -n "$aold" ] && [ -n "$anew" ]; then
                _usage_switch_signal "$sd" "$fp" account
            else
                _usage_switch_signal "$sd" "$fp" token
            fi
            age=-1
        fi
    fi
    if [ "$age" -ge 0 ] && [ "$age" -lt "$max_age" ]; then
        jq 'del(.fetched_at, .cred_fp)' "$cache" 2>/dev/null && return 0
    fi

    local d now bo bo_until
    d=$(usage_state_dir)
    now=$(date +%s)
    bo=$(_usage_fetch_backoff_read "$d/fetch-backoff"); bo_until=${bo% *}
    if [ "$now" -lt "$bo_until" ]; then
        _usage_fetch_log_once "$d/fetch-backoff.logged" "$bo_until" "backoff-skip until=$bo_until"
        _usage_fetch_serve_stale "$age" "$cache"; return $?
    fi

    # Test mode never reads the keychain or calls the usage API. A fresh seeded cache was
    # already served above; anything else serves stale (rc 2) or nothing (rc 1).
    if [ -n "${IBL5_USAGE_GATE_TEST_MODE:-}" ]; then
        usage_log "fetch-skipped reason=test-mode"
        _usage_fetch_serve_stale "$age" "$cache"; return $?
    fi

    if ! _usage_fetch_lock_acquire "$d"; then
        usage_episode_start fetch-inflight "fetch-skip reason=in-flight"
        _usage_fetch_serve_stale "$age" "$cache"; return $?
    fi
    usage_episode_end fetch-inflight "in-flight episode end"

    # Re-check under the lock: a peer may have refreshed the cache or armed a backoff.
    age=$(usage_cache_age)
    if [ "$age" -ge 0 ] && [ "$age" -lt "$max_age" ]; then
        _usage_fetch_lock_release "$d"
        jq 'del(.fetched_at, .cred_fp)' "$cache" 2>/dev/null
        return 0
    fi
    bo=$(_usage_fetch_backoff_read "$d/fetch-backoff"); bo_until=${bo% *}
    if [ "$(date +%s)" -lt "$bo_until" ]; then
        _usage_fetch_lock_release "$d"
        _usage_fetch_serve_stale "$age" "$cache"; return $?
    fi

    local reason="" tok="" body="" hdr="$d/fetch.hdr.$$" crc=0 status="" ra="" raw="" src=0 dead=""
    raw=$(security find-generic-password -s "Claude Code-credentials" -w 2>/dev/null); src=$?
    tok=$(printf '%s' "$raw" | jq -r '.claudeAiOauth.accessToken // empty' 2>/dev/null)
    raw=""
    if [ -z "$tok" ]; then
        reason="no-token"
        # 44 is item-not-found and rc 0 is an item with no token: no login. Any other
        # rc (locked keychain, no UI access under launchd) says nothing about the login.
        if [ "$src" -eq 44 ] || [ "$src" -eq 0 ]; then dead="no-token"; fi
    else
        _usage_lock_hook fetch-pre-curl
        rm -f "$hdr"
        body=$(curl -s -m 4 -D "$hdr" https://api.anthropic.com/api/oauth/usage \
            -H "Authorization: Bearer $tok" -H "anthropic-beta: oauth-2025-04-20"); crc=$?
        tok=""
        status=$({ tr -d '\r' < "$hdr"; } 2>/dev/null | awk '/^HTTP\//{s=$2} END{print s}')
        ra=$({ tr -d '\r' < "$hdr"; } 2>/dev/null \
            | awk 'tolower($0) ~ /^retry-after:/{sub(/^[^:]*:[ \t]*/, ""); r=$0} END{print r}')
        rm -f "$hdr"
        case "$status" in [0-9][0-9][0-9]) ;; *) status="" ;; esac
        if [ "$status" = 429 ]; then
            reason="rate-limited"
        elif [ -n "$status" ] && [ "$status" != 200 ]; then
            reason="http-$status"
        elif ! printf '%s' "$body" | jq -e '.seven_day.utilization' >/dev/null 2>&1; then
            if [ "$crc" -ne 0 ] && [ -z "$status" ]; then reason="curl-exit-$crc"; else reason="bad-body"; fi
        fi
    fi

    if [ -z "$reason" ]; then
        local tmp="$cache.tmp.$$"
        if printf '%s' "$body" | jq --argjson t "$(date +%s)" --arg fp "$fp" '. + {fetched_at:$t, cred_fp:$fp}' > "$tmp" 2>/dev/null \
            && mv "$tmp" "$cache"; then
            rm -f "$d/fetch-backoff" "$d/fetch-backoff.logged" "$d"/fetch-backoff.logged.* "$d/fetch-auth-dead"
            _usage_fetch_episode_end "$d" stale
            local acct
            acct=$(_usage_acct_fp)
            if [ -n "$acct" ]; then printf '%s\n' "$acct" > "$d/acct-last" 2>/dev/null; else rm -f "$d/acct-last"; fi
            _usage_fetch_lock_release "$d"
            printf '%s' "$body" | jq 'del(.fetched_at, .cred_fp)'
            return 0
        fi
        rm -f "$tmp"
        reason="bad-body"
    fi

    [ "$reason" = http-401 ] && dead="http-401"
    if [ -n "$dead" ]; then printf '%s %s\n' "$(date +%s)" "$dead" > "$d/fetch-auth-dead" 2>/dev/null; fi
    if [ "$reason" = "rate-limited" ]; then
        local delay sr ep
        if sr=$(_usage_switch_short_retry "$d" "$fp" "$ra"); then
            delay=$(_usage_fetch_backoff_arm "$d" "${sr% *}")
            usage_log "fetch-failed reason=rate-limited retry_after=${ra:-none} backoff=$delay switch-retry=${sr#* }/$USAGE_SWITCH_RETRY_MAX"
        else
            ep=$(_usage_fetch_episode_429 "$d")
            delay=$(_usage_fetch_backoff_arm "$d" "$ra" "${ep% *}")
            [ "${ep#* }" = new ] && usage_log "429-episode start retry_after=${ra:-none} backoff=$delay"
        fi
    else
        usage_log "fetch-failed reason=$reason"
    fi
    _usage_fetch_lock_release "$d"
    _usage_fetch_serve_stale "$age" "$cache"
}
