#!/usr/bin/env bash
# bin/lib/claim-file.sh: sourced. Exclusive file claims and atomic stale reclaim for directory locks.
# uutils mkdir (Ubuntu 26.04) reports success to both of two racing mkdir calls, so a
# lock is owned by whoever creates its claim file under noclobber (bash opens it O_EXCL).
# mkdir only makes room for that file.
[ "${BASH_VERSINFO[0]:-0}" -ge 4 ] || { printf '%s: bash 4+ required (this is bash %s). Run: brew install bash\n' "${0##*/}" "${BASH_VERSION:-?}" >&2; exit 2; }
[ -n "${_CLAIM_FILE_SH_LOADED:-}" ] && return 0
_CLAIM_FILE_SH_LOADED=1

# claim_file <path> [cmd [args...]]: create <path> exclusively, filled with cmd's stdout
# (empty when no cmd). rc 0 = this caller created it and owns the lock. rc 1 = <path>
# already exists (a file, or a directory left by an older lock layout) or the write failed.
# Saves and restores the caller's noclobber state.
claim_file() {
    local f="$1" had_c=0 rc=0
    shift
    case $- in *C*) had_c=1 ;; esac
    set -C
    if [ $# -gt 0 ]; then
        if { "$@" > "$f"; } 2>/dev/null; then rc=0; else rc=1; fi
    else
        if { true > "$f"; } 2>/dev/null; then rc=0; else rc=1; fi
    fi
    [ "$had_c" = 1 ] || set +C
    return "$rc"
}

# claim_reclaim <lockdir> <claim-name> <stale-fn> [cmd [args...]]: atomic stale-lock
# reclaim. Takes the sibling mutex <lockdir>.reclaim.lock (mkdir + claim_file owner),
# re-runs "<stale-fn> <lockdir>" under it, and only when that returns 0 (or <lockdir> is
# gone) removes <lockdir> and re-takes it with claim_file <lockdir>/<claim-name> cmd...
# rc 0 = this caller now owns <lockdir>. rc 1 = refused: a live reclaim holds the mutex,
# the re-check found the lock live, or another caller re-took it first.
# The mutex name ends in .lock so bin/automouse/queue move_sidecars skips it like a run
# lock. A mutex whose owner pid is dead, or older than _CLAIM_RECLAIM_GRACE seconds, was
# left by a run killed mid-reclaim and is reaped once, through claim_clear_orphan, so two
# callers that find the same orphaned mutex cannot both end up owning the lock.
_CLAIM_RECLAIM_GRACE=30

# claim_dir_fresh <dir>: rc 0 when <dir> is no older than _CLAIM_RECLAIM_GRACE seconds. A lock
# dir with no claim yet may have a taker between its mkdir and its claim_file, so a stale
# check treats a fresh one as live. An unreadable or non-numeric mtime counts as new.
claim_dir_fresh() {
    local now age
    now=$(date +%s)
    age=$(stat -c %Y "$1" 2>/dev/null || stat -f %m "$1" 2>/dev/null || echo "$now")
    case "$age" in ''|*[!0-9]*) return 0 ;; esac
    [ $(( now - age )) -le "$_CLAIM_RECLAIM_GRACE" ]
}

# claim_clear_orphan <mutexdir> <orphan-fn>: remove a reclaim mutex left by a killed run.
# rc 0 = this call removed it; the caller still has to take it with mkdir + claim_file.
# rc 1 = left in place: "<orphan-fn> <mutexdir>" says it is live, another clearer holds the
# guard, or perl is missing. The guard is a non-blocking kernel lock on the mutex's parent
# dir, and the orphan check runs again under it, so a slow clearer cannot delete a mutex
# that another caller has cleared and re-taken. The kernel drops the lock when the holder
# dies, so a killed clearer leaves nothing to reap. macOS has no flock(1), hence perl.
claim_clear_orphan() {
    local m="$1" orphaned="$2"
    "$orphaned" "$m" || return 1
    if ! command -v perl >/dev/null 2>&1; then
        printf 'claim_clear_orphan: perl not found, leaving %s in place\n' "$m" >&2
        return 1
    fi
    (
        perl -MFcntl=:flock -e 'open(my $f, "<&=", 9) or exit 2; exit(flock($f, LOCK_EX | LOCK_NB) ? 0 : 1)' || exit 1
        [ -d "$m" ] || exit 1
        "$orphaned" "$m" || exit 1
        rm -rf "$m"
    ) 9<"$(dirname "$m")"
}

# rc 0 = "<owner>" is a pid and that process is gone.
_claim_owner_dead() {
    local o="$1"
    case "$o" in
        ''|*[!0-9]*) ;;
        *) kill -0 "$o" 2>/dev/null || return 0 ;;
    esac
    return 1
}

_claim_reclaim_orphaned() {
    local m="$1" o now age
    o=$(cat "$m/owner" 2>/dev/null) || o=""
    if _claim_owner_dead "$o"; then
        # The holder may have released and exited since the read above, and a new caller's
        # mkdir (which skips the guard) may own <mutexdir> now. Orphaned only if the dead
        # pid is still the one named there.
        [ "$(cat "$m/owner" 2>/dev/null)" = "$o" ]
        return
    fi
    now=$(date +%s)
    age=$(stat -c %Y "$m" 2>/dev/null || stat -f %m "$m" 2>/dev/null || echo "$now")
    # A dir that vanishes and returns between the two stat calls makes Linux "stat -f" print
    # filesystem text. Unreadable age = just made, so never orphaned.
    case "$age" in ''|*[!0-9]*) age="$now" ;; esac
    [ $(( now - age )) -gt "$_CLAIM_RECLAIM_GRACE" ]
}

claim_reclaim() {
    local d="$1" name="$2" stale="$3" m="$1.reclaim.lock" rc=1 take=0
    shift 3
    if ! { mkdir "$m" 2>/dev/null && claim_file "$m/owner" printf '%s\n' "$$"; }; then
        claim_clear_orphan "$m" _claim_reclaim_orphaned || return 1
        { mkdir "$m" 2>/dev/null && claim_file "$m/owner" printf '%s\n' "$$"; } || return 1
    fi
    # Under the mutex, re-judge: another caller may have re-taken the lock since the
    # caller's own probe.
    if [ ! -e "$d" ]; then
        # Gone: remove nothing. A caller that skips the mutex may take it before the mkdir below.
        take=1
    elif "$stale" "$d"; then
        # inline-reclaim-ok: runs under the .reclaim.lock mutex after a second stale check
        rm -rf "$d"
        take=1
    fi
    if [ "$take" = 1 ] && mkdir "$d" 2>/dev/null && claim_file "$d/$name" "$@"; then rc=0; fi
    rm -rf "$m"
    return "$rc"
}

# claim_file_lying_mkdir_stub <dir>: test seam. Writes <dir>/mkdir, a stand-in that makes
# the directory but always exits 0, the worst case of uutils mkdir under a race.
# Harnesses prepend <dir> to PATH.
claim_file_lying_mkdir_stub() {
    command mkdir -p "$1" || return 1
    printf '%s\n' '#!/bin/bash' '/bin/mkdir -p "$@" 2>/dev/null' 'exit 0' >| "$1/mkdir" \
        && chmod +x "$1/mkdir"
}
