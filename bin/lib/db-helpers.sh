# shellcheck shell=bash
# Shared database helper functions for Docker MariaDB interactions.
# Source this from scripts that exec commands in DB containers.
#
# Usage: source "$(dirname "$0")/lib/db-helpers.sh"

# Local Docker dev credentials and default database. Plain (non-exported)
# shell variables, env-overridable under their own names. DB_DEFAULT_NAME is
# deliberately NOT DB_NAME: DB_NAME is an ambient exported variable in the
# bug-pipeline scripts and CI jobs, and reading it here would retarget
# bin/db-sync-prod and bin/db-migrate from a developer's shell.
DB_ROOT_USER="${DB_ROOT_USER:-root}"
DB_ROOT_PASS="${DB_ROOT_PASS:-root}"
DB_DEFAULT_NAME="${DB_DEFAULT_NAME:-iblhoops_ibl5}"

# Wrapper to suppress MariaDB "password on command line" warning.
# Preserves the real exit code from docker exec.
db_exec() {
    local output rc=0
    output=$(docker exec "$@" 2>&1) || rc=$?
    [ -n "$output" ] && printf '%s\n' "$output" | grep -v '\[Warning\].*password' || true
    return $rc
}

# Stdin variant that preserves exit code. Buffers output in a subshell —
# suitable for small inputs (individual migrations).
db_exec_stdin() {
    local output rc=0
    output=$(docker exec -i "$@" 2>&1) || rc=$?
    [ -n "$output" ] && printf '%s\n' "$output" | grep -v '\[Warning\].*password' || true
    return $rc
}

# Streaming stdin variant: pipes stdin to docker exec, filters the password
# warning, and prints everything else as it arrives. Use for large imports.
# Returns docker exec's own exit code, so a failed import or a container that
# dies midway is non-zero. grep's status is ignored: it exits 1 whenever the
# import prints nothing, which is the normal case.
db_exec_stdin_stream() {
    local stream_st
    # The if keeps `set -e` with pipefail from aborting before the status is read.
    if docker exec -i "$@" 2>&1 | grep -v '\[Warning\].*password'; then
        stream_st=("${PIPESTATUS[@]}")
    else
        stream_st=("${PIPESTATUS[@]}")
    fi
    return "${stream_st[0]}"
}

# Stream-preserving client wrapper: runs <client> (mariadb or mariadb-dump)
# in <container> as the root dev user. Unlike db_exec it does NOT merge stderr
# into stdout and does NOT filter warnings, so a caller may redirect stdout to
# a file (bin/db-sync-prod's preserved-tables dump) without stderr text landing
# in it, and a probe failure stays visible on stderr. The exit code is docker's.
# Credentials use the single-token -uUSER -pPASS form so the argv stays
# byte-identical to the former inline calls.
#
# Usage: db_cmd <container> <client> [client-args...]
db_cmd() {
    local container="$1" client="$2"
    shift 2
    docker exec "$container" "$client" -u"$DB_ROOT_USER" -p"$DB_ROOT_PASS" "$@"
}

# Print, one per line and sorted, the basename of every NNN_*.sql in <dir> that holds a
# line-start statement targeting one of the given tables. A table named only in a `--`
# comment does not match, and the trailing class keeps `ibl_bug_reports` from matching a
# longer name such as `ibl_bug_reports_archive`. Table names come from the validated
# keep-list (bin/db-sync-preserve-tables.txt), so they are safe inside the pattern.
# Returns non-zero when a scan did not finish (Ctrl-C kills the grep), because the list is
# then short.
#
# Usage: preserved_table_migrations <migrations-dir> <table>...
preserved_table_migrations() {
    local dir="$1" alt="" t f st
    shift
    for t in "$@"; do alt="${alt:+$alt|}$t"; done
    [ -n "$alt" ] || return 0
    for f in "$dir"/[0-9][0-9][0-9]_*.sql; do
        [ -f "$f" ] || continue
        st=0
        grep -qiE "^[[:space:]]*(ALTER[[:space:]]+TABLE|UPDATE|INSERT([[:space:]]+IGNORE)?[[:space:]]+INTO|CREATE[[:space:]]+TABLE([[:space:]]+IF[[:space:]]+NOT[[:space:]]+EXISTS)?|DELETE[[:space:]]+FROM|DROP[[:space:]]+TABLE([[:space:]]+IF[[:space:]]+EXISTS)?|RENAME[[:space:]]+TABLE)[[:space:]]+\`?($alt)\`?([[:space:](;]|\$)" "$f" || st=$?
        case "$st" in
            0) printf '%s\n' "${f##*/}" ;;
            1) ;;
            *) exit "$st" ;;   # ends the pipeline's subshell only
        esac
    done | sort
    [ "${PIPESTATUS[*]}" = "0 0" ]
}

# Return 0 when a migration can safely run a second time:
#  (a) a `--` comment says re-runnable / idempotent, with no negation in a `--` comment; or
#  (b) it has no line-start ALTER/UPDATE/INSERT/DELETE/DROP/RENAME and every CREATE TABLE
#      carries IF NOT EXISTS.
# Anything else returns 1. Returns 2 when a check did not finish, so the answer is unknown.
#
# Usage: migration_is_rerunnable <file>
migration_is_rerunnable() {
    local f="$1" comments creates marked=0 negated=0 st=0
    comments="$(grep -E '^[[:space:]]*--' "$f")" || st=$?
    [ "$st" -le 1 ] || return 2
    grep -qiE 're-?runnable|idempotent' <<<"$comments" || marked=$?
    grep -qiE 'not[[:space:]]+re-?runnable|non-?idempotent|not[[:space:]]+idempotent' <<<"$comments" || negated=$?
    if [ "$marked" -gt 1 ] || [ "$negated" -gt 1 ]; then return 2; fi
    if [ "$marked" -eq 0 ] && [ "$negated" -eq 1 ]; then return 0; fi
    st=0
    grep -qiE '^[[:space:]]*(ALTER|UPDATE|INSERT|DELETE|DROP|RENAME)([[:space:]]|$)' "$f" || st=$?
    case "$st" in 0) return 1 ;; 1) ;; *) return 2 ;; esac
    st=0
    creates="$(grep -iE '^[[:space:]]*CREATE[[:space:]]+TABLE' "$f")" || st=$?
    case "$st" in 0) ;; 1) return 0 ;; *) return 2 ;; esac
    st=0
    grep -qviE 'IF[[:space:]]+NOT[[:space:]]+EXISTS' <<<"$creates" || st=$?
    case "$st" in 0) return 1 ;; 1) return 0 ;; *) return 2 ;; esac
}

# Re-apply the migrations that change a preserved table, prod has applied, and the local DB
# had not recorded before the sync. bin/db-sync-prod backfills schema_migrations from prod,
# so bin/db-migrate would otherwise skip them and the preserved local copy never gets them.
# Refuses (ERROR on stderr, nothing replayed) when a candidate is not provably re-runnable.
# Local-only: every call goes through db_cmd on <container>.
#
# Return 0: nothing pending, or every pending migration was replayed.
# Return 1: history could not be read or changed, a migration name is bad, or a check of the
#   migration files did not finish (Ctrl-C kills the grep but not the caller, which traps it).
#   schema_migrations still holds prod's list. The caller rewinds it.
# Return 2: a pending migration is not re-runnable, or bin/db-migrate failed. Migrations
#   run in order, and none runs after the first failure.
#   schema_migrations no longer names any pending migration that did not run,
#   so it matches the local tables. The caller must not rewind it.
# Sets REPLAY_HISTORY_SETTLED=1 once that edit is in, for a caller that is interrupted
# before this returns.
#
# Usage: replay_preserved_migrations <container> <db-name> <migrations-dir> \
#            <pre-sync-versions> <table>...
replay_preserved_migrations() {
    local container="$1" db="$2" dir="$3" pre="$4" v
    shift 4
    if [ -z "$pre" ]; then
        echo "WARNING: no local schema_migrations before the sync; preserved-table migration replay skipped" >&2
        return 0
    fi
    local post
    if ! post="$(db_cmd "$container" mariadb "$db" -N -B \
            -e "SELECT version FROM schema_migrations /* post-backfill */" 2> >(db_strip_warnings >&2))"; then
        echo "ERROR: could not read schema_migrations after the backfill; refusing to replay." >&2
        return 1
    fi
    local candidates="" bad=0 norerun=0 all st nl=$'\n'
    if ! all="$(preserved_table_migrations "$dir" "$@")"; then
        echo "ERROR: the scan for preserved-table migrations did not finish; refusing to replay." >&2
        return 1
    fi
    while IFS= read -r v; do
        [ -n "$v" ] || continue
        case "$v" in 000_*) continue ;; esac
        # Matched in bash, because a killed grep would read as "not in the list".
        case "$nl$pre$nl" in *"$nl$v$nl"*) continue ;; esac
        case "$nl$post$nl" in *"$nl$v$nl"*) ;; *) continue ;; esac
        if ! grep -qE '^[0-9]{3}_[a-z0-9_]+\.sql$' <<<"$v"; then
            echo "ERROR: unexpected migration name $v; refusing to build SQL from it" >&2
            bad=1
            continue
        fi
        st=0
        migration_is_rerunnable "$dir/$v" || st=$?
        if [ "$st" -gt 1 ]; then
            echo "ERROR: the re-runnable check of $v did not finish; refusing to replay." >&2
            return 1
        fi
        if [ "$st" -ne 0 ]; then
            echo "ERROR: $v changes a preserved table and prod has applied it, but it is not marked re-runnable. The local preserved copy never received it." >&2
            norerun=1
        fi
        candidates="${candidates:+$candidates
}$v"
    done <<<"$all"
    [ "$bad" -eq 0 ] || return 1
    if [ -z "$candidates" ]; then
        echo "No preserved-table migrations to replay."
        return 0
    fi
    local in_list="" n=0
    while IFS= read -r v; do
        in_list="${in_list:+$in_list,}'$v'"
        n=$((n + 1))
    done <<<"$candidates"
    if ! db_cmd "$container" mariadb "$db" \
            -e "DELETE FROM schema_migrations WHERE version IN ($in_list)" 2> >(db_strip_warnings >&2); then
        echo "ERROR: could not un-mark the preserved-table migrations." >&2
        return 1
    fi
    # shellcheck disable=SC2034  # read by the interrupt handler in bin/db-sync-prod
    REPLAY_HISTORY_SETTLED=1
    if [ "$norerun" -ne 0 ]; then
        # All candidates are un-marked above. Applying only the refused file would let the
        # rerun replay an earlier pending one on top of it, so name every one.
        echo "ERROR: $n preserved-table migration(s) are pending (re-runnable ones included), in number order:" >&2
        while IFS= read -r v; do echo "    $v" >&2; done <<<"$candidates"
        echo "Apply every one by hand against the local DB, in that order. After each, add its name to the local schema_migrations table. Then rerun the sync." >&2
        echo "In each file, run only the statements that change a table listed in bin/db-sync-preserve-tables.txt. The sync already reloaded every other table, so rerunning a statement on one of those can fail and skip the rest of the file. Record the file name even if you skipped statements." >&2
        return 2
    fi
    local tmpdir _bin_dir rc=0
    _bin_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
    tmpdir="$(mktemp -d)" || return 2
    # bin/db-migrate goes on after a failed file. Hand it one file at a time and stop at the
    # first failure, or the rerun would replay an old migration on top of a newer one.
    while IFS= read -r v <&3; do
        # A failed copy would leave db-migrate an empty directory, which it reports as success.
        cp "$dir/$v" "$tmpdir/$v" || rc=$?
        [ "$rc" -ne 0 ] || "$_bin_dir/db-migrate" "$container" "$tmpdir" "$db" || rc=$?
        rm -f "$tmpdir/$v"
        if [ "$rc" -ne 0 ]; then
            echo "ERROR: $v failed, so the migrations after it did not run." >&2
            break
        fi
    done 3<<<"$candidates"
    rm -rf "$tmpdir"
    if [ "$rc" -ne 0 ]; then
        echo "ERROR: the copy or bin/db-migrate failed (exit $rc) while replaying $n preserved-table migration(s): $(printf '%s' "$candidates" | tr '\n' ' ')" >&2
    fi
    [ "$rc" -eq 0 ] || return 2
    echo "Replayed $n preserved-table migration(s): $(printf '%s' "$candidates" | tr '\n' ' ')"
    return 0
}

# Resolve which database a checkout should talk to, from the checkout root alone.
# Prints `main` for the main checkout (or anything not recognisably a linked
# worktree), or the per-worktree container name `ibl5-db-<slug>`. Always exits 0:
# an unrecognised layout resolves to `main`, i.e. today's behaviour, so a layout
# surprise can never invent a bogus container name.
#
# Slug precedence is <root>/.wt-slug first, basename second. They are NOT always
# equal: bin/wt-up computes SLUG with wt_slug in bin/lib/wt-compose.sh, which
# flattens "/" to "-" (a branch like feature/x lands at .../feature/x, basename
# `x`, slug `feature-x`) and yields pr-<N> under --pr. The dotfile is what wt-up
# actually named the container, so it wins whenever it exists and is non-empty.
#
# The git-helpers.sh source below is deliberately lazy and guarded by declare -F:
# this library is sourced by ~a dozen scripts, and a top-of-file source would
# inject six new function names into every one of them plus a hard load-order
# dependency. Callers that already sourced git-helpers.sh pay nothing.
#
# Usage: target=$(db_resolve_target "/path/to/checkout/root")
db_resolve_target() {
    local checkout_root="$1" lib_dir slug
    lib_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
    if ! declare -F is_main_checkout >/dev/null 2>&1; then
        # shellcheck source=bin/lib/git-helpers.sh
        . "$lib_dir/git-helpers.sh"
    fi

    if is_main_checkout "$checkout_root"; then
        printf 'main\n'
        return 0
    fi

    # Linked worktree: prefer .wt-slug, fall back to directory basename.
    if [ -f "$checkout_root/.wt-slug" ]; then
        slug="$(tr -d '[:space:]' < "$checkout_root/.wt-slug")"
    fi
    [ -z "${slug:-}" ] && slug="$(basename "$checkout_root")"
    printf 'ibl5-db-%s\n' "$slug"
}

# True only when the named container exists AND is currently running. Both absent
# and stopped are false, via distinct mechanisms: absent → `docker inspect` exits
# non-zero → the `|| return 1` fires; stopped → inspect exits 0 but emits `false`
# → the state check fails. A stopped worktree DB must fail loudly, not silently
# resolve to some other database.
#
# Usage: db_container_running <container-name>
db_container_running() {
    local state
    state="$(docker inspect --format '{{.State.Running}}' "$1" 2>/dev/null)" || return 1
    [ "$state" = "true" ]
}

# Pipeline filter: strips MariaDB password warnings from a stream.
db_strip_warnings() {
    grep -v '\[Warning\].*password' || true
}

# Import SQL into a Docker MariaDB container from stdin.
# Wraps input in FK_CHECKS=0/1, strips DEFINER clauses, uses --force to
# continue past non-fatal errors. ERROR 1906 (generated-column values) is
# treated as a harmless warning; any other ERROR causes a non-zero exit, and so
# does a failed input read, perl, docker exec or error scan.
#
# Usage: cat dump.sql | db_import_sql <container> [user] [pass] [dbname]
db_import_sql() {
    local container="$1"
    local user="${2:-$DB_ROOT_USER}"
    local pass="${3:-$DB_ROOT_PASS}"
    local dbname="${4:-$DB_DEFAULT_NAME}"
    local error_log
    local -a stages
    error_log=$(mktemp) || {
        echo "ERROR: Import not started: could not create a temp file." >&2
        return 1
    }

    # The client exits 0 on a SQL error under --force, so the text scan finds those.
    # The stage statuses find the rest: a dead container, a lost client, a failed perl
    # or a failed input read prints no ERROR line. The last grep exits 1 on a clean import.
    if {
        echo "SET FOREIGN_KEY_CHECKS=0;"
        cat || exit "$?"
        echo "SET FOREIGN_KEY_CHECKS=1;"
    } \
        | perl -pe 's/ DEFINER=\S+ / /g' \
        | docker exec -i "$container" mariadb --force -u"$user" -p"$pass" "$dbname" 2>&1 \
        | db_strip_warnings \
        | grep -i 'ERROR' > "$error_log"; then
        stages=("${PIPESTATUS[@]}")
    else
        stages=("${PIPESTATUS[@]}")
    fi

    local rc=0
    if [ "${stages[0]}" -ne 0 ] || [ "${stages[1]}" -ne 0 ] \
        || [ "${stages[2]}" -ne 0 ] || [ "${stages[4]}" -gt 1 ]; then
        printf 'ERROR: Import pipeline failed (exit statuses: input %s, perl %s, docker exec %s, error scan %s).\n' \
            "${stages[0]}" "${stages[1]}" "${stages[2]}" "${stages[4]}" >&2
        rc=1
    fi
    if [ -s "$error_log" ]; then
        # Every line here already matched ERROR. One grep reads the file: with a pipe, the
        # second command stops early, the first dies of SIGPIPE, and pipefail reads a large
        # log of real errors as clean (.claude/rules/shell-pipefail-grep.md).
        if grep -qv 'ERROR 1906' "$error_log"; then
            echo "ERROR: Import had fatal errors:" >&2
            grep -v -m 20 'ERROR 1906' "$error_log" >&2
            rc=1
        fi
        local warn_count
        warn_count=$(grep -c 'ERROR 1906' "$error_log" || true)
        if [ "$warn_count" -gt 0 ]; then
            echo "  ($warn_count generated-column warnings during import, harmless)" >&2
        fi
    fi
    rm -f "$error_log"
    return $rc
}

# Open an SSH tunnel to a remote MariaDB: 127.0.0.1:<local port> on this machine
# reaches 127.0.0.1:<remote-port> on <ssh-host>. The tunnel is its own SSH
# connection (ControlMaster=no), so killing DB_TUNNEL_PID closes exactly it and
# never a shared master another session uses. Each candidate port is checked
# free first, and ExitOnForwardFailure makes ssh exit when the bind still
# races. Success means this ssh ran its LocalCommand, which it does only after
# its own bind worked. A listening port alone may belong to another sync. Only a local bind failure moves the loop to the next port. Any other
# failure (connect timeout, auth) returns at once: a new local port cannot fix
# it, and repeated connects can trip the host firewall.
#
# Usage: db_ssh_tunnel_open <ssh-host> <remote-port>
# Sets DB_TUNNEL_PORT and DB_TUNNEL_PID. Returns 1 when no tunnel came up.
# Env: DB_TUNNEL_BASE_PORT (default 33061), DB_TUNNEL_WAIT_TICKS (0.2 s ticks, default 100).
db_ssh_tunnel_open() {
    local host="$1" rport="$2" base="${DB_TUNNEL_BASE_PORT:-33061}"
    local ticks="${DB_TUNNEL_WAIT_TICKS:-100}" port pid i try=0 tmpd errf up
    DB_TUNNEL_PORT=""; DB_TUNNEL_PID=""
    tmpd="$(mktemp -d)"; errf="$tmpd/err"; up="$tmpd/up"
    for ((port = base; port < base + 30 && try < 5; port++)); do
        # A connect that succeeds means something already listens here.
        if (: <>"/dev/tcp/127.0.0.1/$port") 2>/dev/null; then continue; fi
        try=$((try + 1))
        : > "$errf"; rm -f "$up"
        ssh -N -o BatchMode=yes -o ExitOnForwardFailure=yes \
            -o ControlMaster=no -o ControlPath=none -o ConnectTimeout=15 \
            -o ServerAliveInterval=15 -o ServerAliveCountMax=3 \
            -o PermitLocalCommand=yes -o LocalCommand="touch '$up'" \
            -L "127.0.0.1:$port:127.0.0.1:$rport" "$host" </dev/null 2>"$errf" &
        pid=$!
        for ((i = 0; i < ticks; i++)); do
            kill -0 "$pid" 2>/dev/null || break
            if [ -e "$up" ]; then
                DB_TUNNEL_PORT="$port"; DB_TUNNEL_PID="$pid"
                rm -rf "$tmpd"
                return 0
            fi
            sleep 0.2
        done
        kill "$pid" 2>/dev/null || true
        wait "$pid" 2>/dev/null || true
        cat "$errf" >&2
        grep -qiE 'cannot listen|address already in use|bind' "$errf" || break
    done
    rm -rf "$tmpd"
    return 1
}

# Close the tunnel db_ssh_tunnel_open started. Safe to call when none is open.
db_ssh_tunnel_close() {
    [ -n "${DB_TUNNEL_PID:-}" ] || return 0
    kill "$DB_TUNNEL_PID" 2>/dev/null || true
    wait "$DB_TUNNEL_PID" 2>/dev/null || true
    DB_TUNNEL_PID=""
}
