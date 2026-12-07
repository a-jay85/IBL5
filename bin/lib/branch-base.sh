#!/usr/bin/env bash
# shellcheck shell=bash
#
# bin/lib/branch-base.sh — shared base-ref resolver for stacked-PR-aware ADR gating.
#
# Also owns branch.<name>.iblBaseTip, the recorded parent boundary of a stacked branch (backlog#2025).
#
# SOURCED ONLY — no top-level side effects; no `set -e` (safe under caller's set -euo pipefail).
# Bash 3.2 / macOS compatible; every env read uses ${VAR:-} so it is safe under set -u.
#
# BRANCH_BASE_OFFLINE=1 removes the `gh` fallback layer. It can only turn a PASS into a
# BLOCK, never the reverse — a reviewer seeing a new env var on a gate should reach the
# conclusion that it is not an escape hatch before reading further.

BRANCH_BASE_GH_TIMEOUT_SECS=5
BRANCH_BASE_LSREMOTE_TIMEOUT_SECS=10
BRANCH_BASE_HEAL_NET_TIMEOUT_SECS=20

# _branch_base_valid_name <name>
# Pure-case validation with no subprocess and no Bash =~ (quoting shifted around 3.2).
# Allowlist: alnum start, then alnum/._/- in the rest, no dotdot sequences.
# The leading-character rule prevents hostile values like "--upload-pack=evil" from being
# handed to git as an option rather than a ref.
_branch_base_valid_name() {
    local n="$1"
    [ -n "$n" ] || return 1
    case "$n" in [!A-Za-z0-9]*) return 1 ;; esac
    case "$n" in *[!A-Za-z0-9._/-]*) return 1 ;; esac
    case "$n" in *'..'*) return 1 ;; esac
    return 0
}

# _branch_base_accept <repo_root> <name> <require_ancestor: 0|1>
# Shared acceptance gate: validate the name, verify origin/<name> resolves, and optionally
# check that it is an ancestor of HEAD (D6). Both resolution layers funnel through here so
# neither can accept something the other would reject. On success prints "origin/<name>" and
# returns 0. require_ancestor defaults to 1 when omitted.
_branch_base_accept() {
    local repo="$1" name="$2" require_ancestor="${3:-1}" ref
    _branch_base_valid_name "$name" || return 1
    ref="origin/$name"
    git -C "$repo" rev-parse --verify --quiet "$ref^{commit}" >/dev/null 2>&1 || return 1
    if [ "$require_ancestor" = "1" ]; then
        git -C "$repo" merge-base --is-ancestor "$ref" HEAD 2>/dev/null || return 1
    fi
    printf '%s\n' "$ref"
    return 0
}

# branch_base_recorded <repo_root> <branch>
# Strictly offline — reads branch.<name>.iblBase from git config, validates, verifies the ref
# exists. No ancestry check: used by wt-rebase, which needs the base precisely because the
# branch is behind it. Prints the resolved ref on success, returns 1 on any failure.
branch_base_recorded() {
    local name
    name="$(git -C "$1" config --get "branch.$2.iblBase" 2>/dev/null)" || return 1
    _branch_base_accept "$1" "$name" 0
}

# branch_base_from_config <repo_root> <branch>
# Strictly offline — branch_base_recorded plus the ancestry check (D6). Used by
# branch_base_resolve (hook layer 1). Prints the resolved ref on success, returns 1 on any
# failure (missing key, bad name, stale or non-ancestor base).
branch_base_from_config() {
    local name
    name="$(git -C "$1" config --get "branch.$2.iblBase" 2>/dev/null)" || return 1
    _branch_base_accept "$1" "$name" 1
}

# _branch_base_run_timed <seconds> <cmd...>
# Bash 3.2 compatible timeout: backgrounds the command, polls kill -0, kills on expiry.
# Uses explicit XXXXXX template for mktemp (not -t PREFIX, which is deprecated on GNU coreutils).
# </dev/null is mandatory: a pre-push hook receives git's ref-update list on stdin; the first
# subprocess that forgets to close it would consume that list and misbehave silently.
# _branch_base_run_timed_err <secs> <errfile> <cmd...>
# Runs <cmd> under a hard timeout with stdout captured and stderr written to <errfile>.
# Returns 124 on timeout (the coreutils timeout code), else the command's rc. Prints the
# command's stdout only on rc 0.
_branch_base_run_timed_err() {
    local secs="$1" errf="$2"; shift 2
    local tmp rc ticks=0 maxTicks pid
    maxTicks=$(( secs * 5 ))
    tmp="$(mktemp "${TMPDIR:-/tmp}/branchbase.XXXXXX")" || return 1
    "$@" >"$tmp" 2>"$errf" </dev/null &
    pid=$!
    while kill -0 "$pid" 2>/dev/null; do
        if [ "$ticks" -ge "$maxTicks" ]; then
            kill -9 "$pid" 2>/dev/null
            wait "$pid" 2>/dev/null
            rm -f "$tmp"
            return 124
        fi
        sleep 0.2
        ticks=$(( ticks + 1 ))
    done
    if wait "$pid" 2>/dev/null; then rc=0; else rc=$?; fi
    if [ "$rc" -eq 0 ]; then cat "$tmp"; fi
    rm -f "$tmp"
    return "$rc"
}

# _branch_base_run_timed <secs> <cmd...>: _branch_base_run_timed_err with stderr discarded.
_branch_base_run_timed() {
    local secs="$1"; shift
    _branch_base_run_timed_err "$secs" /dev/null "$@"
}

# _branch_base_gh <repo_root> <branch>
# Network fallback: calls `gh pr view` under a hard 5s timeout.
# Skipped if BRANCH_BASE_OFFLINE=1 or gh is not installed.
_branch_base_gh() {
    [ "${BRANCH_BASE_OFFLINE:-}" = "1" ] && return 1
    command -v gh >/dev/null 2>&1 || return 1
    local name
    name="$(_branch_base_run_timed "$BRANCH_BASE_GH_TIMEOUT_SECS" \
              gh pr view "$2" --json baseRefName --jq .baseRefName)" || return 1
    _branch_base_accept "$1" "$name"
}

# branch_base_resolve <repo_root> <branch>
# Layered entry point: config (offline, cheapest) then gh (network, 5s timeout), then fail.
# On failure prints nothing to stdout — the caller owns the user-facing error message.
branch_base_resolve() {
    branch_base_from_config "$1" "$2" && return 0
    _branch_base_gh "$1" "$2" && return 0
    return 1
}

# branch_base_merge_target <repo_root> <branch>
# The ref post-plan merges into a branch (tools/postplan-harness Phase 2, rebase-only,
# the retry refresh, and bin/postplan-fix --headless). It is the PR's declared base with
# NO ancestry check: the branch is merged precisely because it is behind that base.
# Layer order matches branch_base_resolve: iblBase config first, then gh baseRefName.
# A recorded name that origin no longer has (the parent merged and was deleted) falls
# through to gh, which reports the retargeted base.
# Prints "origin/<name>" and returns 0. With no iblBase key, and gh answering that the
# branch has no PR (or gh absent or offline), it prints "origin/master" (an unstacked branch).
# Returns 1 and prints nothing when the iblBase key is set and every layer that ran
# answered that the base is absent: a stacked branch never falls back to master.
# Returns 2 and prints nothing when a layer could not ask GitHub and no layer resolved:
# ls-remote exit 128 or a timeout, or a gh timeout or a gh failure whose stderr is not
# gh's no-PR text. Callers treat 2 as GitHub unreachable, never as absence or master.
# Read-only: it never fetches. The caller fetches the printed ref before merging.
branch_base_merge_target() {
    local repo="$1" branch="$2" name recorded=0 unreach=0 rc errf
    name="$(git -C "$repo" config --get "branch.$branch.iblBase" 2>/dev/null)" || name=""
    if [ -n "$name" ]; then
        recorded=1
        if _branch_base_valid_name "$name"; then
            rc=0
            _branch_base_run_timed "$BRANCH_BASE_LSREMOTE_TIMEOUT_SECS" \
                git -C "$repo" ls-remote --exit-code --heads origin "refs/heads/$name" \
                >/dev/null || rc=$?
            if [ "$rc" -eq 0 ]; then
                printf 'origin/%s\n' "$name"
                return 0
            fi
            # Exit 2 is origin answering "no such ref". 128 (git could not query origin)
            # and 124 (timed out) mean the question was never answered.
            case "$rc" in 124|128) unreach=1 ;; esac
        fi
    fi
    if [ "${BRANCH_BASE_OFFLINE:-}" != "1" ] && command -v gh >/dev/null 2>&1; then
        errf="$(mktemp "${TMPDIR:-/tmp}/branchbase-err.XXXXXX")" || return 1
        rc=0
        name="$(cd "$repo" && _branch_base_run_timed_err "$BRANCH_BASE_GH_TIMEOUT_SECS" \
                  "$errf" gh pr view "$branch" --json baseRefName --jq .baseRefName)" || rc=$?
        if [ "$rc" -eq 0 ] && [ -n "$name" ] && _branch_base_valid_name "$name"; then
            rm -f "$errf"
            printf 'origin/%s\n' "$name"
            return 0
        fi
        # gh pr view has no structured exit for "this branch has no PR", so its stderr
        # text is the one prose probe here. Empty stderr counts as an answer (fail closed).
        if [ "$rc" -eq 124 ]; then
            unreach=1
        elif [ "$rc" -ne 0 ] && [ -s "$errf" ] && ! grep -qF 'no pull requests found' "$errf"; then
            unreach=1
        fi
        rm -f "$errf"
    fi
    [ "$unreach" = "1" ] && return 2
    [ "$recorded" = "1" ] && return 1
    printf 'origin/master\n'
    return 0
}

# branch_base_tip_get <repo_root> <branch>
# The recorded parent boundary of a stacked branch (backlog#2025): branch.<name>.iblBaseTip,
# the parent commit this branch's own work sits on. A legacy iblBase that is itself a full
# 40-hex SHA counts as the record. Prints the full SHA; returns 1 when no valid record exists.
# Never falls back to a parent ref: a local or remote parent ref can be stale or rewritten.
branch_base_tip_get() {
    local v
    v="$(git -C "$1" config --get "branch.$2.iblBaseTip" 2>/dev/null)" || v=""
    [ -n "$v" ] || v="$(git -C "$1" config --get "branch.$2.iblBase" 2>/dev/null)" || return 1
    [ "${#v}" -eq 40 ] || return 1
    case "$v" in *[!0-9a-f]*) return 1 ;; esac
    git -C "$1" rev-parse --verify --quiet "$v^{commit}" 2>/dev/null
}

# branch_base_replay_upstream <repo_root> <branch> <target>
# The commit a `rebase --onto <target>` replay of refs/heads/<branch> starts after. Read-only,
# offline. Unstacked (iblBase unset or master): merge-base. Stacked: the newest of the recorded
# tip and origin/<parent> that the branch holds, raised to the merge-base when the target
# already holds it. Returns 3 with no recorded tip and 4 when the tip is not in the branch,
# printing nothing, so no caller replays parent commits as branch work.
branch_base_replay_upstream() {
    local repo="$1" branch="$2" target="$3" head mb parent tip up o
    head="$(git -C "$repo" rev-parse --verify --quiet "refs/heads/$branch^{commit}")" || return 1
    mb="$(git -C "$repo" merge-base "$head" "$target")" || return 1
    parent="$(git -C "$repo" config --get "branch.$branch.iblBase" 2>/dev/null)" || parent=""
    if [ -z "$parent" ] || [ "$parent" = master ]; then printf '%s\n' "$mb"; return 0; fi
    tip="$(branch_base_tip_get "$repo" "$branch")" || return 3
    git -C "$repo" merge-base --is-ancestor "$tip" "$head" || return 4
    up="$tip"
    if _branch_base_valid_name "$parent" \
        && o="$(git -C "$repo" rev-parse --verify --quiet "refs/remotes/origin/$parent^{commit}")" \
        && git -C "$repo" merge-base --is-ancestor "$o" "$head" \
        && git -C "$repo" merge-base --is-ancestor "$up" "$o"; then
        up="$o"
    fi
    if git -C "$repo" merge-base --is-ancestor "$up" "$mb"; then up="$mb"; fi
    printf '%s\n' "$up"
}

# _branch_base_heal_oid <value>
# True when <value> is a full lowercase 40-hex SHA. Every oid gh hands the heal passes
# this before it reaches git or an unquoted word list.
_branch_base_heal_oid() {
    [ "${#1}" -eq 40 ] || return 1
    case "$1" in *[!0-9a-f]*) return 1 ;; esac
}

# branch_base_heal_merged_parent <repo_root> <branch> <target>
# Ends a stack whose parent PR merged before any parent tip was recorded (a hand restack
# that set only iblBase). Callers run it only after branch_base_replay_upstream returned 3.
# <target> must be the freshly fetched origin/master tip, so the proof range below is the
# range the replay moves. It heals only when gh shows this branch's PR targets master and
# exactly one non-fork PR from the parent head merged into master with none open, and local
# history shows no branch commit is parent work: none is reachable from any head the parent
# PR ever had (final head plus every force-pushed before and after head), none is in the
# PR's final commit list, and none shares author email and author time with a parent
# commit. On heal it sets iblBase=master, drops iblBaseTip, prints one line, returns 0.
# Every other outcome, a gh error or timeout included, writes and prints nothing and
# returns 1 (ADR-0330).
branch_base_heal_merged_parent() {
    local repo="$1" branch="$2" target="$3" parent head tsha om base counts
    local open merged_ok merged_all num pr_out own kind h b a heads="" n_c=0
    local pages filtered="" more="" seen=0 missing="" n_all n_own p_ids b_ids
    [ "${BRANCH_BASE_OFFLINE:-}" != "1" ] || return 1
    command -v gh >/dev/null 2>&1 || return 1
    parent="$(git -C "$repo" config --get "branch.$branch.iblBase" 2>/dev/null)" || return 1
    [ "$parent" != master ] || return 1
    _branch_base_valid_name "$parent" || return 1
    if branch_base_tip_get "$repo" "$branch" >/dev/null; then return 1; fi
    head="$(git -C "$repo" rev-parse --verify --quiet "refs/heads/$branch^{commit}")" || return 1
    tsha="$(git -C "$repo" rev-parse --verify --quiet "$target^{commit}")" || return 1
    om="$(git -C "$repo" rev-parse --verify --quiet "refs/remotes/origin/master^{commit}")" || return 1
    [ "$tsha" = "$om" ] || return 1
    base="$(cd "$repo" && _branch_base_run_timed_err "$BRANCH_BASE_GH_TIMEOUT_SECS" /dev/null \
              gh pr view "$branch" --json baseRefName --jq .baseRefName)" || base=""
    [ "$base" = master ] || return 1
    counts="$(cd "$repo" && _branch_base_run_timed_err "$BRANCH_BASE_GH_TIMEOUT_SECS" /dev/null \
              gh pr list --head "$parent" --state all --limit 100 \
              --json number,state,baseRefName,isCrossRepository \
              --jq '[([.[]|select(.state=="OPEN")]|length), ([.[]|select(.state=="MERGED" and .baseRefName=="master" and (.isCrossRepository|not))]|length), ([.[]|select(.state=="MERGED")]|length), ([.[]|select(.state=="MERGED")][0].number // 0)]|map(tostring)|join(" ")')" || counts=""
    read -r open merged_ok merged_all num <<<"$counts"
    [ "${open:-x}" = 0 ] || return 1
    [ "${merged_all:-x}" = 1 ] || return 1
    [ "${merged_ok:-x}" = 1 ] || return 1
    case "${num:-x}" in *[!0-9]*) return 1 ;; esac
    pr_out="$(cd "$repo" && _branch_base_run_timed_err "$BRANCH_BASE_GH_TIMEOUT_SECS" /dev/null \
              gh pr view "$num" --json headRefOid,commits \
              --jq '"H \(.headRefOid)", (.commits[] | "C \(.oid)")')" || return 1
    own="$(git -C "$repo" rev-list --no-merges "$head" --not "$om")" || return 1
    while read -r kind h; do
        _branch_base_heal_oid "$h" || return 1
        case "$kind" in
            H) heads="$heads $h" ;;
            C) n_c=$((n_c + 1))
               case "$own" in *"$h"*) return 1 ;; esac ;;
            *) return 1 ;;
        esac
    done <<<"$pr_out"
    [ -n "$heads" ] || return 1
    [ "$n_c" -lt 250 ] || return 1
    pages="$(cd "$repo" && _branch_base_run_timed_err "$BRANCH_BASE_HEAL_NET_TIMEOUT_SECS" /dev/null \
              gh api graphql --paginate -F owner='{owner}' -F name='{repo}' -F number="$num" \
              -f query='query($owner: String!, $name: String!, $number: Int!, $endCursor: String) { repository(owner: $owner, name: $name) { pullRequest(number: $number) { timelineItems(first: 100, after: $endCursor, itemTypes: [HEAD_REF_FORCE_PUSHED_EVENT]) { filteredCount pageInfo { hasNextPage endCursor } nodes { ... on HeadRefForcePushedEvent { beforeCommit { oid } afterCommit { oid } } } } } } }' \
              --jq '.data.repository.pullRequest.timelineItems | "P \(.filteredCount) \(.pageInfo.hasNextPage)", (.nodes[] | "N \(.beforeCommit.oid // "-") \(.afterCommit.oid // "-")")')" || return 1
    while read -r kind b a; do
        case "$kind" in
            P) filtered="$b"; more="$a" ;;
            N) { _branch_base_heal_oid "$b" && _branch_base_heal_oid "$a"; } || return 1
               heads="$heads $b $a"; seen=$((seen + 1)) ;;
            *) return 1 ;;
        esac
    done <<<"$pages"
    [ "$more" = false ] || return 1
    [ "$seen" = "$filtered" ] || return 1
    for h in $heads; do
        git -C "$repo" cat-file -e "$h^{commit}" 2>/dev/null || missing="$missing $h"
    done
    if [ -n "$missing" ]; then
        # shellcheck disable=SC2086 # validated 40-hex words
        _branch_base_run_timed "$BRANCH_BASE_HEAL_NET_TIMEOUT_SECS" git -C "$repo" fetch -q \
            --no-tags --no-write-fetch-head origin $missing >/dev/null || return 1
        for h in $missing; do git -C "$repo" cat-file -e "$h^{commit}" 2>/dev/null || return 1; done
    fi
    n_all="$(git -C "$repo" rev-list --count --no-merges "$head" --not "$om")" || return 1
    # shellcheck disable=SC2086 # validated 40-hex words
    n_own="$(git -C "$repo" rev-list --count --no-merges "$head" --not "$om" $heads)" || return 1
    [ "$n_all" = "$n_own" ] || return 1
    # shellcheck disable=SC2086 # validated 40-hex words
    p_ids="$(git -C "$repo" log --no-merges --format='%ae %at' $heads --not "$om")" || return 1
    b_ids="$(git -C "$repo" log --no-merges --format='%ae %at' "$head" --not "$om")" || return 1
    if [ -n "$p_ids" ] && [ -n "$b_ids" ] \
        && [ -n "$(comm -12 <(printf '%s\n' "$p_ids" | sort -u) <(printf '%s\n' "$b_ids" | sort -u))" ]; then
        return 1
    fi
    git -C "$repo" config "branch.$branch.iblBase" master || return 1
    git -C "$repo" config --unset "branch.$branch.iblBaseTip" 2>/dev/null || true
    printf 'branch-base: healed %s: parent PR #%s (%s) merged into master; iblBase %s -> master, replaying from the merge-base\n' \
        "$branch" "$num" "$parent" "$parent"
}

# branch_base_record_onto <repo_root> <branch> <onto>
# Every replay writer calls this after it rebases or merges <branch> onto <onto>, so the
# recorded boundary moves with the branch. An <onto> on origin/master ends the stack: iblBase
# becomes master and the tip key goes. Any other <onto> becomes the new tip. No-op when the
# branch is unstacked. Returns 1 and writes nothing when <onto> is not in the branch, when a
# master switch has no recorded tip, or when it would leave parent commits that master lacks
# inside the branch.
branch_base_record_onto() {
    local repo="$1" branch="$2" head sha parent r rsha tip
    head="$(git -C "$repo" rev-parse --verify --quiet "refs/heads/$branch^{commit}")" || return 1
    sha="$(git -C "$repo" rev-parse --verify --quiet "$3^{commit}")" || return 1
    git -C "$repo" merge-base --is-ancestor "$sha" "$head" || return 1
    parent="$(git -C "$repo" config --get "branch.$branch.iblBase" 2>/dev/null)" || parent=""
    if [ -z "$parent" ] || [ "$parent" = master ]; then return 0; fi
    if git -C "$repo" merge-base --is-ancestor "$sha" refs/remotes/origin/master 2>/dev/null; then
        # The stack ends only when the recorded boundary is provably gone from the branch.
        tip="$(branch_base_tip_get "$repo" "$branch")" || return 1
        for r in "refs/remotes/origin/$parent" "refs/heads/$parent" "$tip"; do
            rsha="$(git -C "$repo" rev-parse --verify --quiet "$r^{commit}")" || continue
            if git -C "$repo" merge-base --is-ancestor "$rsha" "$head" \
                && ! git -C "$repo" merge-base --is-ancestor "$rsha" refs/remotes/origin/master; then
                return 1
            fi
        done
        git -C "$repo" config "branch.$branch.iblBase" master
        git -C "$repo" config --unset "branch.$branch.iblBaseTip" 2>/dev/null || true
        return 0
    fi
    git -C "$repo" config "branch.$branch.iblBaseTip" "$sha"
}
