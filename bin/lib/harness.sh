#!/usr/bin/env bash
# shellcheck shell=bash
#
# Shared helpers for bin/test-* shell harnesses: assertions, counters, the
# RESULT summary, temp dirs, and throwaway git repos. Exercised by
# bin/test-harness-lib.
#
# Source it before any `cd`:
#   # shellcheck source=bin/lib/harness.sh
#   . "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/lib/harness.sh"
#
# Contract:
#   - Every assertion takes the label as $1 and returns 0, so a `set -e`
#     harness keeps running after a failed check. h_done owns the exit code.
#   - Output lines are `ok: <label>`, `FAIL: <label> — <detail>`,
#     `skip: <label>`, and one `RESULT:` line from h_done.
#   - Opt-in knobs, reset to their defaults each time the lib is sourced so
#     an inherited env value never changes output: H_FAIL_FD (1 or 2; where
#     h_fail prints; unset or empty means 1) and H_SKIP_OK (1 lets a run
#     with zero assertions and at least one h_skip exit 0).
#   - h_mark VAR saves the counters into VAR; h_rewind "$VAR" restores
#     them, for a harness that runs a checker against a mutant and must
#     discard what it counted. Both exit 2 on a malformed argument.
#   - h_tmp and h_git_repo exit 2 with `HARNESS-SETUP: <msg>` on stderr when
#     setup breaks. A broken fixture is not an assertion result.
#   - h_tmp must not run in a subshell: the tmpdir registration would be lost.
#   - Nothing here reads HOME or global git identity, so harnesses still run
#     under `env -i PATH=/usr/bin:/bin`.
#   - bash 3.2 safe: no associative arrays, no empty-array expansion.
#   - Sourcing isolates the usage gate: it creates one private dir with h_tmp
#     and calls usage_test_isolate (bin/lib/usage-test-isolation.sh), which
#     exports IBL5_USAGE_GATE_STATE_DIR, IBL5_USAGE_CLAUDE_PROJECTS, and
#     IBL5_USAGE_GATE_TEST_MODE=1. A consumer that runs the automouse runner
#     needs no setup of its own. A consumer may still set its own
#     IBL5_USAGE_GATE_STATE_DIR after sourcing; the later export wins.
#   - Sourcing installs the h_tmp EXIT trap when none is set. A consumer that
#     replaces the trap without calling h_cleanup leaves that one dir behind.
#   - Sourcing unsets GIT_DIR, GIT_WORK_TREE, GIT_INDEX_FILE, GIT_COMMON_DIR
#     and GIT_OBJECT_DIRECTORY. Git exports GIT_DIR to every hook run in a
#     worktree. With it set, `git -C <tmp> init` re-inits the caller's repo
#     and writes core.bare = true into the shared .git/config, which breaks
#     the main checkout. A consumer may set its own value after sourcing.

unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_COMMON_DIR GIT_OBJECT_DIRECTORY
unset IBL5_ERRORS_HANDLER_RUN  # a handler session running tests must not record their stub launches

[ -n "${_H_LOADED:-}" ] && return 0
_H_LOADED=1
H_PASS=0
H_FAIL=0
H_TMPDIRS=""
H_ORIGIN=""
H_SKIP=0
H_SKIP_OK=0
H_FAIL_FD=1

_h_setup_die() {
    printf 'HARNESS-SETUP: %s\n' "$1" >&2
    exit 2
}

h_pass() {
    printf 'ok: %s\n' "$1"
    H_PASS=$((H_PASS + 1))
    return 0
}

h_fail() {
    local fd="${H_FAIL_FD:-1}"
    case "$fd" in
        1 | 2) ;;
        *) _h_setup_die "h_fail: H_FAIL_FD must be 1 or 2, got [$fd]" ;;
    esac
    if [ -n "${2:-}" ]; then
        printf 'FAIL: %s — %s\n' "$1" "$2" >&"$fd"
    else
        printf 'FAIL: %s\n' "$1" >&"$fd"
    fi
    H_FAIL=$((H_FAIL + 1))
    return 0
}

h_skip() {
    printf 'skip: %s\n' "$1"
    H_SKIP=$((H_SKIP + 1))
    return 0
}

h_mark() {
    case "${1:-}" in
        '' | [0-9]* | *[!A-Za-z0-9_]*) _h_setup_die "h_mark: bad variable name [${1:-}]" ;;
    esac
    printf -v "$1" '%s:%s' "$H_PASS" "$H_FAIL"
}

h_rewind() {
    case "${1:-}" in
        *[!0-9:]* | *:*:* | :* | *:) _h_setup_die "h_rewind: bad mark [${1:-}]" ;;
        *:*) ;;
        *) _h_setup_die "h_rewind: bad mark [${1:-}]" ;;
    esac
    H_PASS=${1%%:*}
    H_FAIL=${1#*:}
    return 0
}

h_eq() {
    if [ "$2" = "$3" ]; then
        h_pass "$1"
    else
        h_fail "$1" "want [$2] got [$3]"
    fi
    return 0
}

h_contains() {
    case "$2" in
        *"$3"*) h_pass "$1" ;;
        *) h_fail "$1" "missing [$3]" ;;
    esac
    return 0
}

h_not_contains() {
    case "$2" in
        *"$3"*) h_fail "$1" "unexpected [$3]" ;;
        *) h_pass "$1" ;;
    esac
    return 0
}

h_exists() {
    if [ -e "$2" ]; then
        h_pass "$1"
    else
        h_fail "$1" "no such path [$2]"
    fi
    return 0
}

h_absent() {
    if [ ! -e "$2" ]; then
        h_pass "$1"
    else
        h_fail "$1" "path exists [$2]"
    fi
    return 0
}

h_near() {
    if awk -v a="$2" -v b="$3" -v t="$4" 'BEGIN{d=a-b; if(d<0)d=-d; exit !(d<=t)}'; then
        h_pass "$1"
    else
        h_fail "$1" "want [$2]±[$4] got [$3]"
    fi
    return 0
}

_h_cleanup() {
    local d
    while IFS= read -r d; do
        [ -n "$d" ] && rm -rf "$d"
    done <<EOF
$H_TMPDIRS
EOF
    H_TMPDIRS=""
    return 0
}

h_cleanup() {
    _h_cleanup
}

h_tmp() {
    local _h_var="${1:-}" _h_dir
    case "$_h_var" in
        '' | [0-9]* | *[!A-Za-z0-9_]*) _h_setup_die "h_tmp: invalid variable name [$_h_var]" ;;
    esac
    _h_dir=$(mktemp -d "${TMPDIR:-/tmp}/h.XXXXXX") || _h_setup_die "h_tmp: mktemp failed"
    printf -v "$_h_var" '%s' "$_h_dir"
    if [ -n "$H_TMPDIRS" ]; then
        H_TMPDIRS="$H_TMPDIRS
$_h_dir"
    else
        H_TMPDIRS="$_h_dir"
    fi
    if [ -z "$(trap -p EXIT)" ]; then
        trap _h_cleanup EXIT
    fi
    return 0
}

h_git_repo() {
    local dir="" bare_origin=0 no_commit=0 arg origin
    for arg in "$@"; do
        case "$arg" in
            --bare-origin) bare_origin=1 ;;
            --no-commit) no_commit=1 ;;
            -*) _h_setup_die "h_git_repo: unknown flag $arg" ;;
            *)
                [ -z "$dir" ] || _h_setup_die "h_git_repo: extra argument $arg"
                dir="$arg"
                ;;
        esac
    done
    [ -n "$dir" ] || _h_setup_die "h_git_repo: missing DIR"
    mkdir -p "$dir" || _h_setup_die "h_git_repo: mkdir $dir"
    git -C "$dir" init -q || _h_setup_die "h_git_repo: init"
    git -C "$dir" symbolic-ref HEAD refs/heads/master || _h_setup_die "h_git_repo: symbolic-ref"
    git -C "$dir" config user.name "Harness Test" || _h_setup_die "h_git_repo: config user.name"
    git -C "$dir" config user.email harness@example.invalid || _h_setup_die "h_git_repo: config user.email"
    git -C "$dir" config commit.gpgsign false || _h_setup_die "h_git_repo: config commit.gpgsign"
    if [ "$no_commit" -eq 0 ]; then
        git -C "$dir" commit -q --allow-empty -m init || _h_setup_die "h_git_repo: commit"
    fi
    if [ "$bare_origin" -eq 1 ]; then
        origin="${dir%/}-origin.git"
        git init -q --bare "$origin" || _h_setup_die "h_git_repo: init bare origin"
        git -C "$origin" symbolic-ref HEAD refs/heads/master || _h_setup_die "h_git_repo: origin symbolic-ref"
        git -C "$dir" remote add origin "$origin" || _h_setup_die "h_git_repo: remote add"
        if [ "$no_commit" -eq 0 ]; then
            git -C "$dir" push -q origin master || _h_setup_die "h_git_repo: push"
        fi
        # shellcheck disable=SC2034  # read by the sourcing harness
        H_ORIGIN="$origin"
    fi
    return 0
}

# h_shard_init <spec>: opt-in case sharding. An empty or absent spec runs every
# case. "i/N" (0 <= i < N, no leading zeros) makes h_shard_take accept only the
# cases whose ordinal mod N equals i.
h_shard_init() {
    local spec="${1:-}" i n
    H_SHARD_SEQ=0 H_SHARD_I=0 H_SHARD_N=1
    [ -n "$spec" ] || return 0
    case "$spec" in
        */*) i="${spec%%/*}"; n="${spec#*/}" ;;
        *) _h_setup_die "h_shard_init: spec must be i/N with 0 <= i < N, got [$spec]" ;;
    esac
    case "$i" in '' | *[!0-9]* | 0?*) _h_setup_die "h_shard_init: spec must be i/N with 0 <= i < N, got [$spec]" ;; esac
    case "$n" in '' | *[!0-9]* | 0*) _h_setup_die "h_shard_init: spec must be i/N with 0 <= i < N, got [$spec]" ;; esac
    [ "$i" -lt "$n" ] || _h_setup_die "h_shard_init: spec must be i/N with 0 <= i < N, got [$spec]"
    H_SHARD_I="$i" H_SHARD_N="$n"
}

# h_shard_take: advance the case ordinal; succeed when this shard owns the case.
h_shard_take() {
    local k="${H_SHARD_SEQ:-0}"
    H_SHARD_SEQ=$((k + 1))
    [ $((k % ${H_SHARD_N:-1})) -eq "${H_SHARD_I:-0}" ]
}

# h_shard_primary: true when unsharded or on shard 0. Inline cases that are not
# routed through h_shard_take run only here, so each still runs exactly once.
h_shard_primary() { [ "${H_SHARD_I:-0}" -eq 0 ]; }

# harness_bare_path <scratch-dir> — prints "<dir>/hb5-bash:/usr/bin:/bin", where the
# first entry holds only a `bash` symlink to the running interpreter. Use it in place
# of a pinned PATH=/usr/bin:/bin so `env bash` finds bash 4+ and nothing else is added.
harness_bare_path() {
    mkdir -p "$1/hb5-bash" && ln -sf "$BASH" "$1/hb5-bash/bash"
    printf '%s' "$1/hb5-bash:/usr/bin:/bin"
}

h_done() {
    local total=$((H_PASS + H_FAIL)) sfx=""
    if [ "$H_SKIP" -gt 0 ]; then
        sfx=" ($H_SKIP skipped)"
    fi
    if [ "$total" -eq 0 ]; then
        if [ "$H_SKIP_OK" = 1 ] && [ "$H_SKIP" -gt 0 ] && [ "${FAILED:-0}" = 0 ]; then
            printf 'RESULT: all skipped (%s)\n' "$H_SKIP"
            exit 0
        fi
        printf 'RESULT: FAILED (no assertions ran)%s\n' "$sfx"
        exit 1
    fi
    if [ "$H_FAIL" -gt 0 ]; then
        printf 'RESULT: FAILED (%s of %s assertions failed)%s\n' "$H_FAIL" "$total" "$sfx"
        exit 1
    fi
    if [ "${FAILED:-0}" != 0 ]; then
        printf 'RESULT: FAILED (legacy FAILED=%s)%s\n' "${FAILED:-0}" "$sfx"
        exit 1
    fi
    printf 'RESULT: all passed (%s assertions)%s\n' "$total" "$sfx"
    exit 0
}

# Usage-gate isolation for every consumer (see Contract above). Runs once per
# process: the _H_LOADED guard at the top returns before reaching it again.
# shellcheck source=bin/lib/usage-test-isolation.sh
. "$(dirname "${BASH_SOURCE[0]}")/usage-test-isolation.sh"
h_tmp _H_USAGE_DIR
usage_test_isolate "$_H_USAGE_DIR" ||
    _h_setup_die "usage_test_isolate failed for [$_H_USAGE_DIR]"
