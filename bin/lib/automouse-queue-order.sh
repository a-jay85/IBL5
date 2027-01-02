# shellcheck shell=bash
# bin/lib/automouse-queue-order.sh — automouse queue naming and run order.
# Source this file; do not execute it directly. No top-level side effects
# beyond one stat-flavor probe, so it is safe to source under `set -euo pipefail`.
#
# The queue directory owns run order. Each entry is named NNN-<slug>.md and
# order is the plain lexical `ls -1` order of those names. Only queue code
# renames entries, so rewriting a plan file in ~/claude-plans/ cannot move it.
# mtime is never an ordering key here: normalize_queue reads it exactly once,
# to convert a legacy bare-named queue into the order it already had.
#
# bin/automouse/lib-queue-order is a symlink to this file, so a runner copy
# that sources "$SELF_DIR/lib-queue-order" (the test fixtures do) loads it.
#
# Provides:
#   entry_to_slug <entry>          030-foo.md | foo.md | foo  -> foo
#   entry_to_name <entry>          030-foo.md -> foo.md (locks, sidecars, handoff, done/, skipped/)
#   slug_to_pattern <slug>         -> [0-9][0-9][0-9]-foo.md
#   queue_entry_for_slug <dir> <slug>  entry filename, or return 1 with no output
#   queue_entries [dir]            entry filenames in run order
#   queue_entries_ordered [dir]    full entry paths in run order
#   next_prefix [dir]              prefix for a new last entry; return 1 when exhausted
#   renumber_queue <dir> [entry…]  rename to 010, 020, … in the given (or current) order
#   normalize_queue [dir]          one-shot cutover of bare <slug>.md entries
#   queue_lock <dir> [tries]       take <dir>/.normalize.lock; return 1 after <tries> 1s waits
#   queue_unlock <dir>             release it
#   _renumber_queue_locked <dir> [entry…]  renumber_queue for a caller already holding the lock
#
# Every rename inside the queue holds .normalize.lock: normalize_queue,
# renumber_queue, the CLI's reorder, and an append. renumber_queue parks entries
# in the 900-999 band between its phases, and next_prefix skips that band, so an
# append that ran mid-renumber would reuse a prefix the renumber is about to give out.
#   lstat_mtime <path>             epoch mtime of the path itself (cutover only)
#
# Cloud plans (bin/cloud-build). The claim is skipped/<slug>.md.cloud-shipped:
#   cloud_run_state <slug>.md      what post-plan does on that branch: running|paused|none|unknown
#   cloud_claim_state <skipped_dir> <slug>.md  the claim: none|ended|running|paused|stopped|unknown
#   cloud_claim_finish <skipped_dir> <slug>.md record that post-plan ended well on the PR

# bin/automouse/lib-queue-order is a symlink to this file, and test fixtures copy it, so
# the sibling claim-file.sh is found through the symlink target; a bare copy has none and
# falls back to a one-argument noclobber claim.
_qo_self="${BASH_SOURCE[0]}"
if [ -L "$_qo_self" ]; then _qo_self="$(dirname "$_qo_self")/$(readlink "$_qo_self")"; fi
if [ -f "$(dirname "$_qo_self")/claim-file.sh" ]; then
    # shellcheck source=bin/lib/claim-file.sh
    . "$(dirname "$_qo_self")/claim-file.sh"
elif ! declare -F claim_file >/dev/null 2>&1; then
    claim_file() { (set -C; : > "$1") 2>/dev/null; }
fi
_QO_LIB_DIR=$(cd "$(dirname "$_qo_self")" 2>/dev/null && pwd -P) || _QO_LIB_DIR=""
unset _qo_self

if stat -c '%Y' / >/dev/null 2>&1; then
    _LIB_STAT_FMT=gnu
else
    _LIB_STAT_FMT=bsd
fi

# lstat_mtime <path> — epoch of the path's own mtime, never dereferences.
lstat_mtime() {
    if [ "$_LIB_STAT_FMT" = gnu ]; then
        stat -c '%Y' "$1" 2>/dev/null
    else
        stat -f '%m' "$1" 2>/dev/null  # portability-ok: GNU branch above is picked by the _LIB_STAT_FMT probe
    fi
}

# entry_to_slug <entry> — strip one leading NNN- (exactly three digits) and .md.
# A slug that merely starts with digits (2026-roster-audit.md) keeps them all.
entry_to_slug() {
    local n=${1##*/}
    n=${n%.md}
    case "$n" in
        [0-9][0-9][0-9]-*) n=${n#????} ;;
    esac
    printf '%s\n' "$n"
}

entry_to_name() {
    printf '%s.md\n' "$(entry_to_slug "$1")"
}

slug_to_pattern() {
    printf '[0-9][0-9][0-9]-%s.md\n' "$(entry_to_slug "$1")"
}

# _entry_prefix <entry> — numeric prefix of an entry; a bare entry counts as 0.
_entry_prefix() {
    case "$1" in
        [0-9][0-9][0-9]-*.md) printf '%d\n' "$((10#${1:0:3}))" ;;
        *) printf '0\n' ;;
    esac
}

# queue_entry_for_slug <dir> <slug> — the entry filename for <slug>, or return 1.
# Two entries for one slug should be unreachable; if it happens, the lexically
# first wins rather than aborting a nightly run. A bare <slug>.md that landed
# after normalize_queue ran (queue_entries lists it, so it can be claimed) is the
# fallback, so every membership check agrees with the claim path.
queue_entry_for_slug() {
    local dir=$1 slug f
    slug=$(entry_to_slug "$2")
    for f in "$dir"/[0-9][0-9][0-9]-"$slug".md "$dir/$slug.md"; do
        if [ -L "$f" ] || [ -e "$f" ]; then
            printf '%s\n' "${f##*/}"
            return 0
        fi
    done
    return 1
}

# True while bin/cloud-build is still parking or sending this plan. Its marker holds
# the pid only for that time, and the name check rules out a reused pid.
cloud_send_running() {  # <skipped_dir> <slug>.md
    local pid
    pid=$(sed -n 's/^pid=//p' "$1/$2.cloud" 2>/dev/null) || return 1
    cloud_build_pid "$pid"
}

cloud_build_pid() {  # <pid>: rc 0 when a live bin/cloud-build has it
    # The script itself, run by bash. A mere mention, such as a path in a worktree
    # named cloud-build-script, does not count.
    local cmd re='^([^ ]*/)?bash ([^ ]*/)?cloud-build( |$)'
    [[ "$1" =~ ^[1-9][0-9]*$ ]] || return 1
    cmd=$(ps -p "$1" -o command= 2>/dev/null) || return 1
    [[ "$cmd" =~ $re ]]
}

# True while a cloud session has, or may have, this skipped plan. A cut-off park never
# sent it, and state=no-pr means the wait ended with no PR, so neither counts.
cloud_has_plan() {  # <skipped_dir> <slug>.md
    [ -e "$1/$2.cloud" ] || return 1
    ! grep -qE '^state=(parked|no-pr)$' "$1/$2.cloud" 2>/dev/null || cloud_send_running "$1" "$2"
}

# cloud_run_state <slug>.md: prints what bin/post-plan-now is doing on the branch <slug>.
#   running  a launchd job or a worktree lock is live
#   paused   the usage gate holds the run, and bin/usage-gate-coordinator resumes it
#   none     neither
#   unknown  one of the checks could not be read, so a caller must not start a run
# A paused run resumes in a job that the cloud claim never hears about, so the claim alone
# cannot answer this. The pause is read before and after the live check: a run writes its
# pause marker before it lets go of its lock. A resume clears the marker a moment before its
# job shows up. bin/post-plan-now refuses a second run (exit 6) in that moment.
# Subshell body: the libs it loads leave nothing behind in the caller.
cloud_run_state() (
    set +eu
    slug=$(entry_to_slug "$1")
    for lib in launchd-job.sh usage-gate.sh worktree-lock.sh; do
        # shellcheck source=/dev/null
        if [ -z "$_QO_LIB_DIR" ] || ! . "$_QO_LIB_DIR/$lib" 2>/dev/null; then echo unknown; exit 0; fi
    done
    rc=0
    # CLOUD_CLAIM_REPO is a test seam. By default the worktrees are those of this repo.
    wt=$(wtlock_wt_for_branch "$slug" ${CLOUD_CLAIM_REPO:+"$CLOUD_CLAIM_REPO"}) || rc=$?
    if [ "$rc" -gt 1 ]; then echo unknown; exit 0; fi
    _cloud_pause_state "$wt"
    if command -v launchctl >/dev/null 2>&1; then
        jobs=$(launchctl list 2>/dev/null) || { echo unknown; exit 0; }
        if ljob_postplan_now_live "$(ljob_safe_slug "$slug")" "$jobs" >/dev/null; then echo running; exit 0; fi
    fi
    if [ -n "$wt" ]; then
        rc=0
        wtlock_wt_live "$wt" >/dev/null || rc=$?
        case "$rc" in 0) echo running; exit 0 ;; 1) ;; *) echo unknown; exit 0 ;; esac
    fi
    _cloud_pause_state "$wt"
    echo none
)

# Only for cloud_run_state: ends its subshell when a pause is found or cannot be ruled out.
# usage_worktree_paused passes over a marker it cannot parse, so look for one first.
_cloud_pause_state() {  # <worktree, may be empty>
    local f dir
    [ -n "$1" ] || return 0
    dir=$(usage_markers_dir)
    if [ -d "$dir" ] && ! { [ -r "$dir" ] && [ -x "$dir" ]; }; then echo unknown; exit 0; fi
    for f in "$dir"/*.json; do
        [ -e "$f" ] || continue
        if ! jq -e 'type == "object"' "$f" >/dev/null 2>&1 && [ -e "$f" ]; then echo unknown; exit 0; fi
    done
    if usage_worktree_paused "$1"; then echo paused; exit 0; fi
}

# cloud_claim_state <skipped_dir> <slug>.md: prints the state of the claim on a cloud PR.
#   none     no claim
#   ended    post-plan finished
#   running, paused, unknown  as cloud_run_state, or the bin/cloud-build job itself is live
#   stopped  the run ended before it finished, so bin/cloud-build --wait may start a new one
cloud_claim_state() {
    local claim="$1/$2.cloud-shipped" text state
    [ -e "$claim" ] || { echo none; return 0; }
    text=$(cat "$claim" 2>/dev/null) || { echo unknown; return 0; }
    if grep -q '^started=1$' <<< "$text"; then echo ended; return 0; fi
    if cloud_build_pid "$(sed -n 's/^pid=//p' <<< "$text")"; then echo running; return 0; fi
    state=$(cloud_run_state "$2")
    if [ "$state" = none ]; then
        # The run may have ended between the first read and the check.
        if grep -qs '^started=1$' "$claim"; then state=ended; else state=stopped; fi
    fi
    printf '%s\n' "${state:-unknown}"
}

# cloud_claim_finish <skipped_dir> <slug>.md: post-plan ended well on the PR of this branch, so
# say so in the claim. bin/post-plan-now calls it, because a resumed run or one the owner
# started has no bin/cloud-build job to do it. A plan that never went to the cloud, or that was
# queued again, has no marker and gets no claim.
cloud_claim_finish() {
    local claim="$1/$2.cloud-shipped" locked=0 rc=0
    [ -e "$1/$2.cloud" ] || [ -e "$claim" ] || return 0
    # The same lock a re-queue holds while it deletes the markers. Without it, write anyway:
    # a lost end would make --wait run post-plan again.
    if [ -d "${1%/*}/queue" ] && queue_lock "${1%/*}/queue"; then locked=1; fi
    if [ -e "$claim" ]; then
        grep -q '^started=1$' "$claim" 2>/dev/null || printf 'started=1\n' >> "$claim" || rc=1
    elif grep -qE '^state=(no-pr|failed)$' "$1/$2.cloud" 2>/dev/null; then
        printf 'started=1\n' > "$claim" || rc=1
    fi
    if [ "$locked" = 1 ]; then queue_unlock "${1%/*}/queue"; fi
    return "$rc"
}

# queue_entry_started <queue_dir> <name> — exit 0 when the entry has started:
# a run left .attempts or .failure, a runner holds <name>.lock, or impl left a
# handoff in the sibling handoff/ dir. A refunded post-plan can leave only the
# handoff, and a refunded cap-timeout can leave only .cap-refunds. A refunded
# environment stop can leave only the worktree <WORKTREES_ROOT>/<slug>, so that
# counts too. An iced or removed plan has no queue entry, so callers check
# membership first.
queue_entry_started() {
    [ -e "$1/$2.lock" ] || queue_entry_tried "$1" "$2"
}

# queue_entry_tried <queue_dir> <name> — queue_entry_started without the lock, for a
# caller that holds the lock itself.
queue_entry_tried() {
    local dir=$1 name=$2 handoff
    handoff="${dir%/*}/handoff/$name.json"
    [ -e "$dir/$name.attempts" ] || [ -e "$dir/$name.failure" ] \
        || [ -e "$dir/$name.cap-refunds" ] || [ -e "$handoff" ] \
        || _queue_worktree_exists "${name%.md}"
}

# _queue_worktree_exists <slug> — exit 0 when the slug has a worktree. The default
# root is bin/automouse/run's: IBL5-worktrees beside the main checkout. A copy of
# this lib outside a git tree has no default root and finds nothing.
_queue_worktree_exists() {
    local root=${WORKTREES_ROOT:-} common
    if [ -z "$root" ]; then
        common=$(git -C "$(dirname "${BASH_SOURCE[0]}")" rev-parse --path-format=absolute --git-common-dir 2>/dev/null) || return 1
        root="$(dirname "$(dirname "$common")")/IBL5-worktrees"
    fi
    [ -d "$root/$1" ]
}

# queue_entries [dir] — entry filenames in run order. The one place order is read.
queue_entries() {
    local dir="${1:-$QUEUE_DIR}" f
    for f in "$dir"/*.md; do
        if [ -L "$f" ] || [ -e "$f" ]; then
            printf '%s\n' "${f##*/}"
        fi
    done | LC_ALL=C sort
}

# queue_entries_ordered [dir] — full paths, same order as queue_entries.
queue_entries_ordered() {
    local dir="${1:-$QUEUE_DIR}" e
    queue_entries "$dir" | while IFS= read -r e; do
        printf '%s/%s\n' "$dir" "$e"
    done
}

# next_prefix [dir] — the 3-digit prefix a newly appended entry gets: the highest
# prefix outside the reserved 900-999 staging band, plus 10. Returns 1 with no
# output past 890, so the caller compacts with renumber_queue and asks again.
# A non-empty second argument leaves running plans out of the highest-number
# search. Every entry counts toward the 89-plan cap either way.
next_prefix() {
    local dir="${1:-$QUEUE_DIR}" skip_running=${2:-} e p max=0 count=0
    while IFS= read -r e; do
        count=$((count + 1))
        if [ -n "$skip_running" ] && [ -e "$dir/$(entry_to_name "$e").lock" ]; then continue; fi
        p=$(_entry_prefix "$e")
        if [ "$p" -lt 900 ] && [ "$p" -gt "$max" ]; then max=$p; fi
    done < <(queue_entries "$dir")
    if [ "$count" -ge 89 ] || [ $((max + 10)) -gt 890 ]; then return 1; fi
    printf '%03d\n' $((max + 10))
}

# queue_lock <dir> [tries] — take <dir>/.normalize.lock, which sits outside the
# *.md glob. A lock older than 60s belongs to a crashed holder and is removed.
# The default 65 tries outlasts that, so a killed holder never fails the next
# caller.
#
# mkdir alone does not pick one winner: uutils mkdir (Ubuntu 26.04) can report
# success to both racing callers. The owner file is what decides. Bash opens it
# with O_EXCL under noclobber, so exactly one caller creates it.
#
# The steal renames the stale lock to a unique name first. Only the caller whose
# rename succeeded owns the stale dir. If the renamed dir turns out fresh, a
# rival stole first and re-took the lock, so put it back instead of deleting it.
_queue_lock_take() {
    mkdir "$1" 2>/dev/null || return 1
    claim_file "$1/owner"
}

_queue_lock_remove() {
    rm -f "$1/owner"
    rmdir "$1" 2>/dev/null || true
}

_queue_lock_steal() {
    local lock=$1 stale="$1.stale.$$.$RANDOM" now mt
    if ! mv "$lock" "$stale" 2>/dev/null; then return 0; fi
    now=$(date +%s)
    mt=$(lstat_mtime "$stale") || mt=0
    if [ $((now - mt)) -gt 60 ]; then
        _queue_lock_remove "$stale"
    elif [ ! -e "$lock" ] && mv "$stale" "$lock" 2>/dev/null; then
        :
    else
        _queue_lock_remove "$stale"
    fi
}

queue_lock() {
    local lock="$1/.normalize.lock" max=${2:-65} tries=0 now age
    while ! _queue_lock_take "$lock"; do
        now=$(date +%s)
        age=$(lstat_mtime "$lock") || age=$now
        if [ $((now - age)) -gt 60 ]; then
            _queue_lock_steal "$lock"
            continue
        fi
        tries=$((tries + 1))
        if [ "$tries" -gt "$max" ]; then return 1; fi
        sleep 1
    done
}

queue_unlock() {
    _queue_lock_remove "$1/.normalize.lock"
}

# renumber_queue <dir> [entry…] — rename the queue to 010, 020, … in the given
# order (default: the current order), holding the queue lock.
renumber_queue() {
    local dir=$1 rc=0
    if ! queue_lock "$dir"; then
        echo "renumber_queue: another queue rename holds $dir/.normalize.lock; nothing renamed." >&2
        return 1
    fi
    _renumber_queue_locked "$@" || rc=$?
    queue_unlock "$dir"
    return "$rc"
}

# _renumber_queue_locked <dir> [entry…] — the renumber itself; the caller holds
# the queue lock. Two phases through the reserved 900-999 band, so every
# intermediate state is a complete queue of *.md entries and no rename ever
# targets a name another entry holds. Numbered entries whose plan holds a run
# lock keep their names.
_renumber_queue_locked() {
    local dir=$1 e slug i n
    shift
    local -a order=()
    if [ $# -gt 0 ]; then
        order=("$@")
    else
        while IFS= read -r e; do order+=("$e"); done < <(queue_entries "$dir")
    fi
    n=${#order[@]}
    if [ "$n" -eq 0 ]; then return 0; fi
    # 010…890 holds 89 entries. More would stage past 999 and number past 890,
    # into names entry_to_slug cannot strip, so refuse before renaming anything.
    if [ "$n" -gt 89 ]; then
        echo "renumber_queue: $n entries exceed the 89-entry prefix range; nothing renamed." >&2
        return 1
    fi
    # The runner may dispose an entry (move it out of the queue) while this
    # runs, so a vanished source is skipped, never fatal: aborting between the
    # phases would strand entries in the 900-999 band.
    local -a staged=()
    local name
    i=0
    for e in "${order[@]}"; do
        if [ ! -L "$dir/$e" ] && [ ! -e "$dir/$e" ]; then continue; fi
        slug=$(entry_to_slug "$e")
        # A running or paused plan (queue/<slug>.md.lock) keeps its numbered name,
        # because its runner holds that path. It still uses up its slot, so the
        # waiting plans around it get the numbers they would have had anyway. A bare
        # entry has no number yet, so it is renamed even while it runs.
        if [ "$e" != "$slug.md" ] && [ -e "$dir/$slug.md.lock" ]; then
            staged+=("-")
            i=$((i + 1))
            continue
        fi
        name="$(printf '%03d' $((900 + i)))-$slug.md"
        if [ "$e" != "$name" ]; then
            if ! mv "$dir/$e" "$dir/$name"; then
                if [ -L "$dir/$e" ] || [ -e "$dir/$e" ]; then return 1; fi
                continue
            fi
        fi
        staged+=("$name")
        i=$((i + 1))
    done
    i=0
    for e in ${staged[@]+"${staged[@]}"}; do
        if [ "$e" = "-" ]; then i=$((i + 1)); continue; fi
        slug=$(entry_to_slug "$e")
        if ! mv "$dir/$e" "$dir/$(printf '%03d' $(((i + 1) * 10)))-$slug.md"; then
            if [ -L "$dir/$e" ] || [ -e "$dir/$e" ]; then return 1; fi
            continue
        fi
        i=$((i + 1))
    done
}

# normalize_queue [dir] — one-shot cutover. Prefixes every bare <slug>.md entry,
# keeping the order the pre-change code ran (oldest symlink lstat mtime first).
# Fast path: nothing bare means nothing to do. Serialized by the queue lock.
# Never fails the caller.
normalize_queue() {
    local dir="${1:-$QUEUE_DIR}" e
    _queue_has_bare "$dir" || return 0
    queue_lock "$dir" 10 || return 0
    if ! _queue_has_bare "$dir"; then
        queue_unlock "$dir"
        return 0
    fi
    local -a order=()
    # Prefixed entries keep their lexical order (an explicit reorder is not
    # undone by a late bare arrival); bare entries follow, oldest mtime first.
    while IFS= read -r e; do order+=("$e"); done < <(
        for e in "$dir"/*.md; do
            if [ -L "$e" ] || [ -e "$e" ]; then
                case "${e##*/}" in
                    ([0-9][0-9][0-9]-*.md) printf '0 0 %s\n' "${e##*/}" ;;
                    (*) printf '1 %s %s\n' "$(lstat_mtime "$e" || echo 0)" "${e##*/}" ;;
                esac
            fi
        done | LC_ALL=C sort -k1,1n -k2,2n -k3 | while IFS= read -r line; do
            printf '%s\n' "${line#* * }"
        done
    )
    _renumber_queue_locked "$dir" ${order[@]+"${order[@]}"} || true
    queue_unlock "$dir"
    return 0
}

_queue_has_bare() {
    local f
    for f in "$1"/*.md; do
        if [ -L "$f" ] || [ -e "$f" ]; then
            case "${f##*/}" in
                [0-9][0-9][0-9]-*.md) ;;
                *) return 0 ;;
            esac
        fi
    done
    return 1
}
