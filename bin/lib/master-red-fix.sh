# shellcheck shell=bash
# bin/lib/master-red-fix.sh: start one capped session that fixes a red master.
# Sourced by bin/errors-watch, which owns the ew_* helpers and the tick lock.
#
# A red period opens when bin/master-red-watch --state reports a red gating workflow, and
# closes when every workflow that went red has a success at or after its red run. Its state is
# master-red/period.json, written only under the tick lock:
#   {id, opened_at, reds: {<file>: <row from --state>}, posts, notified, gave_up,
#    tries: [{n, sid, branch, queued_at, started_at, handler_pid, ended_at, verdict, summary,
#             next, judged_sha, judged_at, rejected_sha, closing_sha}]}
# errexit is off inside mr_tick, so every call that can fail carries its own `|| return 1`.
# Decision: ibl5/docs/decisions/0370-master-red-auto-fix.md.

MR_REPO=a-jay85/IBL5
MR_MAX_TRIES=2
MR_RETRY_GAP_S=600
MR_SHIP_GRACE_S=1800
MR_STALL_S=5400
MR_DIR="$EW_STATE/master-red"
MR_FILE="$MR_DIR/period.json"
MR_PROMPT_FILE="$SELF_DIR/lib/master-red-fix-prompt.txt"
MR_PERIOD="" MR_STATE="" MR_RED="[]" MR_PR="" MR_ACT="" MR_WHY="" MR_CLOSED="" MR_MISSED="" MR_SEEN=unread
MR_WHAT="" MR_TMP=""


mr_gh() { perl -e "$EW_RUN_LIMITED" 30 gh "$@"; }
mr_p() { jq -r "$1" <<< "$MR_PERIOD"; }
# A failed filter keeps the old period, so a bug cannot erase the count of tries.
mr_set() { local new; new=$(jq -ce "$@" <<< "$MR_PERIOD") || return 1; MR_PERIOD="$new"; }
mr_save() { [[ -n "$MR_PERIOD" ]] && ew_write "$MR_FILE" "$MR_PERIOD"; }

# mr_load: no file means no period. A file that does not parse returns 1, and nothing starts.
mr_load() {
    MR_PERIOD=""
    [[ -e "$MR_FILE" ]] || return 0
    MR_PERIOD=$(jq -ce 'select((.id | type) == "string" and (.tries | type) == "array")' "$MR_FILE" 2>/dev/null) || { MR_PERIOD=""; return 1; }
}

mr_read_state() {
    MR_STATE=$(perl -e "$EW_RUN_LIMITED" 60 "$MASTER_RED_WATCH_BIN" --state --repo="$MR_REPO" 2>/dev/null) || return 1
    jq -e '(.workflows | type) == "array" and (.workflows | length) > 0' <<< "$MR_STATE" > /dev/null 2>&1
}

# mr_fold: open a period on red, add new red runs, and set MR_CLOSED when every workflow
# that went red has a success at or after its red run. A workflow that is gone blocks nothing.
# When all of them went green and master is red again, MR_MISSED is set and the period keeps
# its old runs. Its fix PR can still land when the same workflow is red. Once none can, or when
# another workflow is red, the period closes, and the next tick opens one with its own tries.
mr_fold() {
    MR_CLOSED="" MR_MISSED=""
    MR_RED=$(jq -c '[.workflows[] | select(.state == "red")]' <<< "$MR_STATE") || return 1
    if [[ -z "$MR_PERIOD" ]]; then
        [[ "$MR_RED" != "[]" ]] || return 0
        MR_PERIOD=$(jq -ce --argjson now "$EW_NOW" '{id: (.[0].run_id | tostring), opened_at: $now, reds: {}, tries: [], posts: [], notified: [], gave_up: false}' <<< "$MR_RED") || return 1
    fi
    if [[ "$MR_RED" != "[]" && "$(mr_p '.reds | length')" != 0 ]] && mr_all_passed '"green", "red", "unsettled"'; then MR_MISSED=1; return 0; fi
    mr_set --argjson red "$MR_RED" 'reduce $red[] as $r (.; .reds[$r.file] = ($r + {green_sha: (.reds[$r.file].green_sha // $r.green_sha)}))' || return 1
    if mr_all_passed '"green"'; then MR_CLOSED=1; fi
    return 0
}

# mr_all_passed <states>: every workflow the period holds has a success at or after its red
# run, and is in one of these states now.
mr_all_passed() {
    jq -e --argjson s "$MR_STATE" --argjson in "[$1]" '($s.workflows | map({key: .file, value: .}) | from_entries) as $w
        | [.reds[] | . as $r | $w[$r.file] | values
           | (.state | IN($in[])) and .green_run_id >= $r.run_id] | all' <<< "$MR_PERIOD" > /dev/null
}

# mr_other_break: a workflow this period never held is red now, so its fix PR is for another break.
mr_other_break() {
    jq -e --argjson red "$MR_RED" '(.reds | keys) as $k | any($red[].file; . as $f | $k | index($f) == null)' <<< "$MR_PERIOD" > /dev/null
}

# mr_pr_of <branch>: MR_PR = our PR for that branch, open one first. A fork can use the same
# branch name, so cross-repository PRs do not count. Returns 1 when GitHub cannot say.
mr_pr_of() {
    local out
    out=$(mr_gh pr list --repo "$MR_REPO" --state all --base master --head "$1" --limit 10 \
        --json number,state,headRefOid,isCrossRepository,labels,url,mergedAt 2>/dev/null) || return 1
    MR_PR=$(jq -c '[.[] | select(.isCrossRepository == false)] | (map(select(.state == "OPEN")) + .) | .[0] // empty' <<< "$out") || return 1
}

# mr_ship_paused <branch>: rc 0 while the usage gate holds the post-plan run of that branch.
# A paused run has no PR and no launchd job until the usage window resets. The subshell keeps
# the gate's functions out of the tick.
mr_ship_paused() (
    # shellcheck source=bin/lib/usage-gate.sh
    . "$SELF_DIR/lib/usage-gate.sh" > /dev/null 2>&1 || return 1
    usage_worktree_paused "$(wtlock_wt_for_branch "$1" "$(ew_main_dir)")"
)

# mr_next: set MR_ACT and MR_WHY. It only reads, so the dry run can call it too.
mr_next() {
    local n branch ended verdict out head at merged
    MR_ACT=none MR_WHY="master is not red" MR_PR=""
    [[ -n "$MR_PERIOD" ]] || return 0
    MR_ACT="wait"
    n=$(mr_p '.tries | length')
    if [[ -n "$MR_MISSED" && -z "$(mr_live_sid)" ]] && mr_other_break; then
        MR_ACT=finish; MR_WHY="another workflow is red now, so the old period closes first"
        return 0
    fi
    if [[ "$(mr_p .gave_up)" != false ]]; then
        if [[ -z "$MR_MISSED" ]]; then MR_WHY="gave up on this red period"; return 0; fi
    elif (( n > 0 )); then
        IFS=$'\t' read -r branch ended verdict <<< "$(mr_p '.tries[-1] | [.branch, (.ended_at // 0), .verdict] | @tsv')"
        if (( ended == 0 )); then MR_ACT=live; MR_WHY="try $n is running"; return 0; fi
        mr_pr_of "$branch" || { MR_WHY="cannot read the fix PR"; return 1; }
        case "$(jq -r '.state // ""' <<< "$MR_PR")" in
            OPEN)
                MR_WHY="fix PR $(jq -r .url <<< "$MR_PR") is open"; MR_ACT="pr"
                [[ "$(jq -r .headRefOid <<< "$MR_PR")" == "$(mr_p '.tries[-1].judged_sha')" ]] || MR_ACT=judge
                return 0 ;;
            MERGED)
                # A workflow with a path filter may not run on the merge, so its old red run
                # says nothing about the fix. Only a red run made after the merge starts a try.
                merged=$(jq -r '.mergedAt | fromdateiso8601' <<< "$MR_PR" 2>/dev/null) || { MR_WHY="cannot read when the fix PR merged"; return 1; }
                if [[ "$MR_RED" != "[]" ]] && ! jq -e --argjson m "$merged" 'any(.[]; (.created_at // empty | fromdateiso8601) >= $m)' <<< "$MR_RED" > /dev/null; then
                    MR_ACT=merged
                    MR_WHY="fix PR $(jq -r .url <<< "$MR_PR") merged, but $(jq -r '[.[].name] | join(", ")' <<< "$MR_RED") has no newer master run"
                    return 0
                fi ;;
            # Someone closed it without a merge. A second session would write the same fix again.
            CLOSED) if [[ -z "$MR_MISSED" ]]; then MR_ACT=giveup; MR_WHY="$(jq -r .url <<< "$MR_PR") was closed without a merge"; return 0; fi ;;
            "")
                if ljob_postplan_now_live "$(ljob_safe_slug "$branch")" "$(ljob_snapshot)" > /dev/null; then MR_WHY="post-plan is shipping $branch"; return 0; fi
                if mr_ship_paused "$branch"; then MR_WHY="the usage gate paused post-plan on $branch"; return 0; fi
                if [[ "$verdict" == FIXED ]] && (( EW_NOW - ended < MR_SHIP_GRACE_S )); then MR_WHY="waiting for the PR of $branch"; return 0; fi
                if [[ "$verdict" == NEEDS_OWNER && -z "$MR_MISSED" ]]; then MR_ACT=giveup; MR_WHY="the session needs the owner"; return 0; fi ;;
        esac
    fi
    if [[ -n "$MR_MISSED" ]]; then MR_ACT=finish; MR_WHY="master went green and is red again, so the old period closes first"; return 0; fi
    if [[ "$MR_RED" == "[]" ]]; then MR_WHY="the newest master run has not settled"; return 0; fi
    out=$(mr_gh pr list --repo "$MR_REPO" --state open --base master --label hotfix --limit 20 --json isDraft,url 2>/dev/null) || { MR_WHY="cannot read the open PRs"; return 1; }
    out=$(jq -r '[.[] | select(.isDraft == false)][0].url // empty' <<< "$out") || { MR_WHY="cannot read the open PRs"; return 1; }
    if [[ -n "$out" ]]; then MR_ACT=held; MR_WHY="$out already carries the hotfix label"; return 0; fi
    if (( n >= MR_MAX_TRIES )); then MR_ACT=giveup; MR_WHY="$n tries did not fix it"; return 0; fi
    if (( n > 0 && EW_NOW - ended < MR_RETRY_GAP_S )); then MR_WHY="pause between tries"; return 0; fi
    # A merge that just landed may not have its run yet.
    out=$(mr_gh api "repos/$MR_REPO/commits/master" 2>/dev/null | jq -r '[.sha, (.commit.committer.date | fromdateiso8601)] | @tsv') || { MR_WHY="cannot read the master head"; return 1; }
    IFS=$'\t' read -r head at <<< "$out"
    [[ "$head" =~ ^[0-9a-f]{40}$ && "$at" =~ ^[0-9]+$ ]] || { MR_WHY="cannot read the master head"; return 1; }
    if ! jq -e --arg h "$head" 'any(.[]; .sha == $h)' <<< "$MR_RED" > /dev/null && (( EW_NOW - at < 600 )); then MR_WHY="a new master commit has no result yet"; return 0; fi
    if out=$(ew_claude_blocked); then MR_ACT=blocked; MR_WHY="$out"; return 0; fi
    MR_ACT=start; MR_WHY="starting try $((n + 1)) of $MR_MAX_TRIES"
}

# ---- period helpers ---------------------------------------------------------
# mr_live_sid: the sid of the try that has not ended, or nothing.
mr_live_sid() { mr_p '.tries[-1] // {} | select(.ended_at == null) | .sid // empty'; }

# mr_own <key> <sid>: a post about that key goes to the owner and starts no generic session.
mr_own() { printf '%s %s\n' "$2" "$((EW_NOW + 86400))" > "$EW_STATE/owned/$1"; }

mr_run_url() { mr_p '[.reds[].run_id] | max | tostring | "https://github.com/'"$MR_REPO"'/actions/runs/" + .'; }

# mr_mark_posts: the emoji on the stored red posts follows the state of the period.
mr_mark_posts() {
    local want=waiting
    local -a ids=()
    mapfile -t ids < <(mr_p '.posts[]')
    if [[ "$(mr_p .gave_up)" != false ]]; then want=owner; elif [[ -n "$(mr_live_sid)" ]]; then want=working; fi
    ew_mark "$want" ${ids[@]+"${ids[@]}"}
}

# mr_end_try <verdict> <summary> <next>: close the last try. The caller saves.
mr_end_try() {
    mr_set --argjson now "$EW_NOW" --arg v "$1" --arg s "$2" --arg n "$3" \
        '.tries[-1] |= (.ended_at = $now | .verdict = $v | .summary = $s | .next = $n)'
}

# mr_once <tag> <text>: tell the owner once per period. Saved before the send, so a crash
# cannot repeat it.
mr_once() {
    if jq -e --arg t "$1" '.notified | index($t)' <<< "$MR_PERIOD" > /dev/null; then return 0; fi
    mr_set --arg t "$1" '.notified += [$t]' || return 1
    mr_save || return 1
    ew_send "" "errors-watch: $2"
    return 0
}

# mr_handler_live <sid> <pid>: a pid can be reused, so the process must be that handler.
mr_handler_live() {
    [[ "$2" =~ ^[1-9][0-9]*$ ]] && kill -0 "$2" 2>/dev/null || return 1
    [[ "$(ps -ww -o command= -p "$2" 2>/dev/null)" == *"errors-watch --master-red-handle $1" ]]
}

# mr_sweep: end a try whose job never started or whose handler died.
mr_sweep() {
    local sid queued started pid
    [[ -n "$(mr_live_sid)" ]] || return 0
    IFS=$'\t' read -r sid queued started pid <<< \
        "$(mr_p '.tries[-1] | [.sid, .queued_at, (.started_at // 0), (.handler_pid // 0)] | @tsv')"
    if (( started == 0 )); then
        (( EW_NOW - queued >= EW_START_GRACE_S )) || return 0
    elif mr_handler_live "$sid" "$pid"; then
        return 0
    fi
    mr_end_try NO_VERDICT "the session stopped before it reported" none || return 1
    mr_save
}

# ---- actions ----------------------------------------------------------------
# mr_red_now <sid>: the state file the running session reads. A new red commit joins it here.
mr_red_now() {
    local sid="$1"
    mkdir -p "$EW_STATE/runs/$sid" || return 1
    ew_write "$EW_STATE/runs/$sid/red-now.json" "$MR_STATE"
}

# mr_branch <n>: the branch name of try n. The shell picks it, so it can find the PR later.
mr_branch() { printf 'fix-master-red-%s-a%s' "$(mr_p .id)" "$1"; }

mr_start() {
    local n branch sid main id
    MR_WHAT="could not start the fix session"
    n=$(( $(mr_p '.tries | length') + 1 ))
    id=$(mr_p .id)
    [[ "$id" =~ ^[0-9]+$ ]] || return 1
    branch=$(mr_branch "$n")
    sid=$(ew_new_sid) && [[ -n "$sid" ]] || return 1
    main=$(ew_main_dir) || return 1
    mr_red_now "$sid" || return 1
    mr_set --argjson n "$n" --arg sid "$sid" --arg b "$branch" --argjson now "$EW_NOW" \
        '.tries += [{n: $n, sid: $sid, branch: $b, queued_at: $now, started_at: null, handler_pid: null,
            ended_at: null, verdict: null, summary: null, next: null, judged_sha: null, judged_at: null}]' || return 1
    # The try is on disk before the job exists, so a crash here cannot start a second session.
    mr_save || return 1
    mr_own "slug-$branch" "$sid"
    if ew_submit "com.ibl5.errors-master-red-$id-a$n" \
        "cd $(shq "$main") && exec bin/errors-watch --master-red-handle $sid"; then return 0; fi
    mr_end_try NO_VERDICT "launchd refused the job" none || return 1
    mr_save || return 1
    ew_send "" "errors-watch: master is red and I could not start fix try $n of $MR_MAX_TRIES (launchd refused the job). $(mr_run_url)"
    return 0
}

# mr_give_up <why>: tell the owner at once and start nothing more in this period.
mr_give_up() {
    local last="" lead="master is still red and I stopped trying"
    if [[ -n "$MR_CLOSED" ]]; then lead="master is green again, but I stopped the fix"; fi
    mr_set '.gave_up = true' || return 1
    mr_save || return 1
    if [[ "$(mr_p '.tries | length')" != 0 ]]; then
        last=$(mr_p '.tries[-1] | "\nLast try: \(.verdict): \(.summary)\nNext: \(.next)\nResume: claude --resume \(.sid)"')
    fi
    ew_send "" "errors-watch: $lead: $1."$'\n'"Run: $(mr_run_url)$last"
    return 0
}

# mr_unlabel <pr>: take our hotfix label off. A PR without it needs no call.
mr_unlabel() {
    jq -e 'any(.labels[]?; .name == "hotfix")' <<< "$MR_PR" > /dev/null || return 0
    mr_gh pr edit "$1" --repo "$MR_REPO" --remove-label hotfix > /dev/null 2>&1
}

# mr_withdraw <pr>: take the label off and forget that its head earned one. If the same head
# needs the label again, mr_next judges it again. A close needs no second check of that head.
mr_withdraw() {
    mr_unlabel "$1" || return 1
    [[ "$(mr_p '.tries[-1].judged_sha // ""')" != "" ]] || return 0
    mr_set '.tries[-1].closing_sha = .tries[-1].judged_sha | .tries[-1].judged_sha = null' || return 1
    mr_save
}

# mr_reject <pr> <reasons>: no label, no auto-merge, and a draft, which cannot
# merge once master is green again. The owner decides from there.
mr_reject() {
    local pr="$1" draft="I turned it into a draft" why stuck=""
    MR_WHAT="could not take the hotfix label off the refused PR"
    # A label that stays must not stop the two steps that also keep the PR from merging.
    mr_unlabel "$pr" || stuck=1
    mr_gh pr merge "$pr" --repo "$MR_REPO" --disable-auto > /dev/null 2>&1 || true
    mr_gh pr ready "$pr" --repo "$MR_REPO" --undo > /dev/null 2>&1 \
        || draft="I could not turn it into a draft, so it can still merge"
    [[ -z "$stuck" ]] || return 1
    mr_set --arg h "$(jq -r .headRefOid <<< "$MR_PR")" '.tries[-1].rejected_sha = $h' || return 1
    why=$(sed -n '1,5s/^reject /- /p' <<< "$2")
    mr_give_up "my diff check refused $(jq -r .url <<< "$MR_PR"). $draft. Reasons:"$'\n'"$why"
}

# mr_tell_pr <text>: tell the owner about a PR the last try opened, with what its session said.
# Good news goes to #notices. Any other verdict needs the eye of the owner.
mr_tell_pr() {
    local note
    local -a to=(--notice)
    case "$(mr_p '.tries[-1].verdict')" in FIXED | ALREADY_HANDLED) ;; *) to=() ;; esac
    note=$(mr_p '.tries[-1] | "Session said: \(.verdict): \(.summary)\nNext: \(.next)"')
    ew_send "" ${to[@]+"${to[@]}"} "errors-watch: $1"$'\n'"$note"
}

# mr_judge <pr> <head sha> [closing]: label the PR only after the judge passes that exact
# head. With master green again ("closing"), a pass adds no label, so it is stored apart:
# if master turns red again, the head is judged once more and gets the label.
mr_judge() {
    local pr="$1" head="$2" closing="${3:-}" main base out first rc=0
    local -a ranges=()
    MR_WHAT="the check of the fix PR failed"
    [[ "$pr" =~ ^[0-9]+$ && "$head" =~ ^[0-9a-f]{40}$ ]] || return 1
    main=$(ew_main_dir)
    perl -e "$EW_RUN_LIMITED" 60 git -C "$main" fetch --quiet --no-tags origin \
        "+refs/pull/$pr/head:refs/master-red/pr-$pr" "+refs/heads/master:refs/master-red/master" || return 1
    # A push since the listing: the next tick reads the new head. A label from an older head
    # comes off now, since nobody checked the head that is there.
    if [[ "$(git -C "$main" rev-parse "refs/master-red/pr-$pr")" != "$head" ]]; then
        MR_WHAT="could not take the hotfix label off a fix PR with a new head"
        mr_withdraw "$pr"
        return
    fi
    base=$(git -C "$main" merge-base refs/master-red/master "$head") || return 1
    mapfile -t ranges < <(mr_p '.reds[] | select(.green_sha != null) | "--range=\(.green_sha)..\(.sha)"')
    out=$(python3 -I "$SELF_DIR/lib/master_red_fix.py" judge --repo "$main" --base "$base" --head "$head" ${ranges[@]+"${ranges[@]}"}) || rc=$?
    # Python also exits 1 when it crashes. Only a listed reason is a refusal.
    if [[ "$rc" == 1 && "$out" != "reject "* ]]; then rc=2; fi
    case "$rc" in
        0) ;;
        1) mr_reject "$pr" "$out"; return ;;
        *) return 1 ;;
    esac
    if [[ -n "$closing" ]]; then
        mr_set --arg h "$head" '.tries[-1].closing_sha = $h' || return 1
        mr_save
        return
    fi
    mr_gh pr edit "$pr" --repo "$MR_REPO" --add-label hotfix > /dev/null || return 1
    first=$(mr_p '.tries[-1].judged_at')
    mr_set --arg h "$head" --argjson now "$EW_NOW" '.tries[-1].judged_sha = $h | .tries[-1].judged_at = (.tries[-1].judged_at // $now)' || return 1
    mr_save || return 1
    if [[ "$first" == null ]]; then
        mr_own "pr-$pr" "$(mr_p '.tries[-1].sid')"
        mr_tell_pr "the master fix PR passed my diff check, so I gave it the hotfix label: $(jq -r .url <<< "$MR_PR")"
    fi
    return 0
}

# mr_finish: master is green again, but the fix PR can still merge. Judge a head nobody has
# read, and keep the period while its post-plan run can still push one. A PR this period
# refused is a draft in the owner's hands, so it is not judged again.
mr_finish() {
    local branch ended verdict pr head
    if [[ "$(mr_p '.tries | length')" == 0 ]]; then mr_close; return; fi
    MR_WHAT="could not read the fix PR"
    IFS=$'\t' read -r branch ended verdict <<< "$(mr_p '.tries[-1] | [.branch, (.ended_at // 0), .verdict] | @tsv')"
    mr_pr_of "$branch" || return 1
    case "$(jq -r '.state // ""' <<< "$MR_PR")" in
        OPEN)
            pr=$(jq -r .number <<< "$MR_PR")
            head=$(jq -r .headRefOid <<< "$MR_PR")
            # The label lets a PR merge into a red master. This one is not for the new break.
            if [[ -n "$MR_MISSED" ]] && ! mr_withdraw "$pr"; then
                MR_WHAT="could not take the hotfix label off the fix PR of an older break"
                return 1
            fi
            if [[ "$head" != "$(mr_p '.tries[-1].judged_sha')" && "$head" != "$(mr_p '.tries[-1].closing_sha')" && "$(mr_p '.tries[-1].rejected_sha // ""')" == "" ]]; then
                if ! mr_judge "$pr" "$head" closing; then
                    mr_withdraw "$pr" || MR_WHAT="the check of the fix PR failed and its hotfix label is still on"
                    return 1
                fi
                # A push since the listing leaves the head unread: the next tick reads it.
                [[ "$(mr_p '.tries[-1] | .rejected_sha // .closing_sha')" == "$head" ]] || return 0
            fi ;;
        "") if [[ "$verdict" == FIXED ]] && (( EW_NOW - ended < MR_SHIP_GRACE_S )); then return 0; fi ;;
    esac
    if ljob_postplan_now_live "$(ljob_safe_slug "$branch")" "$(ljob_snapshot)" > /dev/null; then return 0; fi
    if mr_ship_paused "$branch"; then return 0; fi
    mr_close
}

# mr_close: master went green. A label we cannot remove keeps the period for the next tick.
mr_close() {
    local n pr id said
    local -a ids=()
    id=$(mr_p .id)
    [[ "$id" =~ ^[0-9]+$ ]] || return 1
    n=$(mr_p '.tries | length')
    if (( n > 0 )); then
        MR_WHAT="could not take the hotfix label off the fix PR"
        mr_pr_of "$(mr_p '.tries[-1].branch')" || return 1
        pr=$(jq -r '.number // empty' <<< "$MR_PR")
        # A closed PR counts too: someone can reopen it with a head that nobody judged.
        if [[ "$(jq -r '.state // ""' <<< "$MR_PR")" != MERGED ]]; then mr_unlabel "$pr" || return 1; fi
        if [[ "$pr" =~ ^[0-9]+$ ]]; then git -C "$(ew_main_dir)" update-ref -d "refs/master-red/pr-$pr" 2>/dev/null || true; fi
    fi
    mapfile -t ids < <(mr_p '.posts[]')
    ew_mark "done" ${ids[@]+"${ids[@]}"}
    mv "$MR_FILE" "$MR_DIR/closed/$id.json" || return 1
    if (( n > 0 )); then
        said="master is green again after $n fix session(s)"
        if [[ "$MR_RED" != "[]" ]]; then said="master went green after $n fix session(s) and is red again, so the next try is for a new break"; fi
        # The label message or the give-up already carried the session's report.
        if [[ "$(mr_p '.gave_up or .tries[-1].judged_at != null')" == true ]]; then
            ew_send "" --notice "errors-watch: $said."
        else
            mr_tell_pr "$said."
        fi
    fi
    MR_PERIOD="" MR_SEEN=none
    if [[ "$MR_RED" != "[]" ]]; then MR_SEEN=next; fi
    return 0
}

# mr_drop_stale_label: when the master runs cannot be read, no head is judged. So a label that
# an older head earned comes off the fix PR, and the judge adds it again after the next read.
mr_drop_stale_label() {
    local branch judged
    [[ -n "$MR_PERIOD" ]] || return 0
    IFS=$'\t' read -r branch judged <<< "$(mr_p '.tries[-1] // {} | [(.branch // ""), (.judged_sha // "")] | @tsv')"
    [[ -n "$judged" ]] || return 0
    mr_pr_of "$branch" || return 0
    jq -e --arg h "$judged" '.state == "OPEN" and .headRefOid != $h' <<< "$MR_PR" > /dev/null 2>&1 || return 0
    mr_withdraw "$(jq -r .number <<< "$MR_PR")" \
        || MR_WHAT="$MR_WHAT, and $(jq -r .url <<< "$MR_PR") still has the hotfix label on a head nobody checked"
}

# ---- the tick ---------------------------------------------------------------
# mr_step: read, decide and do at most one thing. A failed read starts nothing.
mr_step() {
    local sid
    MR_WHAT="the file $MR_FILE does not parse"
    mr_load || return 1
    MR_WHAT="could not save the red period"
    mr_sweep || return 1
    MR_WHAT="I cannot read the master runs from GitHub"
    if ! mr_read_state || ! mr_fold; then mr_drop_stale_label; return 1; fi
    if [[ -z "$MR_PERIOD" ]]; then
        # A newer run over a red one is no answer yet, so a red post waits for one.
        if [[ "$(jq -r .state <<< "$MR_STATE")" == unsettled ]]; then MR_SEEN=unsettled; else MR_SEEN=none; fi
        return 0
    fi
    MR_SEEN=period
    if [[ -n "$MR_MISSED" ]]; then MR_SEEN=next; fi
    MR_WHAT="could not save the red period"
    mr_save || return 1
    sid=$(mr_live_sid)
    if [[ -n "$MR_CLOSED" && -z "$sid" ]]; then mr_finish; return; fi
    mr_next || { MR_WHAT="$MR_WHY"; return 1; }
    MR_WHAT="could not save the red period"
    case "$MR_ACT" in
        start) mr_start || return 1 ;;
        live) mr_red_now "$sid" || return 1 ;;
        finish) mr_finish; return ;;
        judge)
            # No verdict on a new head: the label from an older head comes off until there is one.
            # The old pass is forgotten too, so a branch that moves back to that head is judged again.
            if ! mr_judge "$(jq -r .number <<< "$MR_PR")" "$(jq -r .headRefOid <<< "$MR_PR")"; then
                mr_withdraw "$(jq -r .number <<< "$MR_PR")" || MR_WHAT="the check of the fix PR failed and its hotfix label is still on"
                return 1
            fi ;;
        held) mr_once held "master is red. I start no session because $MR_WHY." || return 1 ;;
        blocked) mr_once blocked "master is red and I cannot start a fix session: $MR_WHY. $(mr_run_url)" || return 1 ;;
        giveup)
            # After this no tick looks at the PR again, so a reopened one must not find its label.
            if [[ "$(jq -r '.state // ""' <<< "$MR_PR")" == CLOSED ]] && ! mr_unlabel "$(jq -r .number <<< "$MR_PR")"; then
                MR_WHAT="could not take the hotfix label off the closed fix PR"
                return 1
            fi
            MR_WHAT="could not save the red period"
            mr_give_up "$MR_WHY" || return 1 ;;
        pr)
            if (( EW_NOW - $(mr_p '.tries[-1].judged_at // 0') >= MR_STALL_S )); then
                mr_once stalled "master is still red, and the $MR_WHY after $((MR_STALL_S / 60)) minutes." || return 1
            fi ;;
        merged)
            if (( EW_NOW - $(jq -r '.mergedAt | fromdateiso8601' <<< "$MR_PR") >= MR_STALL_S )); then
                mr_once unproven "master still counts as red. The $MR_WHY after $((MR_STALL_S / 60)) minutes. I start no second try. The next push that runs it settles this." || return 1
            fi ;;
    esac
    mr_mark_posts
}

# mr_tick: the third failed step in a row tells the owner. ew_fail clears the ERR trap, and
# this tick goes on, so set it again.
mr_tick() {
    local n
    if mr_step; then rm -f "$MR_DIR/unread"; return 0; fi
    n=$(cat "$MR_DIR/unread" 2>/dev/null) || n=0
    [[ "$n" =~ ^[0-9]+$ ]] || n=0
    n=$((n + 1))
    ew_write "$MR_DIR/unread" "$n"
    if (( n >= 3 )); then
        ew_fail "$MR_WHAT, so no master-red fix can start" master-red
        ew_trap_err
    fi
    return 1
}

# mr_post <id> <ts>: a red master post from #errors. It never starts a session.
mr_post() {
    local id="$1" ts="$2" text why="the Mac cannot read GitHub"
    text=$(jq -r '.fields.content // ""' "$EW_STATE/spool/$id.json") || text=""
    if [[ "$text" == *"IBL5 master red 4h:"* && "$MR_SEEN" != none ]]; then ew_owner_posts "master is still red after 4 h" "$id"; return 0; fi
    case "$MR_SEEN" in
        period)
            if mr_set --arg id "$id" '.posts = (.posts + [$id] | unique)' && mr_save; then
                mr_mark_posts
                ew_retire "$id"
            fi ;;
        # The post is about a new break. It stays in the spool until that break has its period.
        # While the old period stays open no session starts for it, so the owner hears of it.
        next)
            if [[ -n "$MR_PERIOD" ]] && (( EW_NOW - ts >= 1800 )); then
                ew_owner_posts "master is red again after a green, and no new fix session has started: ${MR_WHY:-$MR_WHAT}" "$id"
            else
                ew_mark waiting "$id"
            fi ;;
        none) ew_close_gone ci-master-red "master is not red now" "$id" ;;
        *)
            if (( EW_NOW - ts >= 1800 )); then
                if [[ "$MR_SEEN" == unsettled ]]; then why="no master run has settled since"
                elif [[ -n "$MR_WHAT" && "$MR_WHAT" != *"from GitHub"* ]]; then why="$MR_WHAT"; fi
                ew_owner_posts "master red post, and $why" "$id"
            fi ;;
    esac
    return 0
}

# ---- the session ------------------------------------------------------------
# mr_collect <dir> <rows json>: fetch the CI facts for the brief. A failed read leaves no file,
# and the brief then prints the command that reads it.
mr_collect() {
    local dir="$1" run attempt sha green
    while IFS=$'\t' read -r run attempt sha green <&3; do
        [[ "$run" =~ ^[0-9]+$ && "$attempt" =~ ^[0-9]+$ ]] || continue
        perl -e "$EW_RUN_LIMITED" 60 gh run view "$run" --repo "$MR_REPO" --attempt "$attempt" --json jobs \
            > "$dir/jobs-$run.json" 2>/dev/null || rm -f "$dir/jobs-$run.json"
        perl -e "$EW_RUN_LIMITED" 120 gh run view "$run" --repo "$MR_REPO" --attempt "$attempt" --log-failed \
            > "$dir/log-$run.txt" 2>/dev/null || rm -f "$dir/log-$run.txt"
        [[ "$green" =~ ^[0-9a-f]{40}$ && "$sha" =~ ^[0-9a-f]{40}$ ]] || continue
        mr_gh api "repos/$MR_REPO/compare/$green...$sha" \
            > "$dir/compare-$run.json" 2>/dev/null || rm -f "$dir/compare-$run.json"
    done 3<<< "$(jq -r '.[] | [.run_id, (.attempt // 1), .sha, (.green_sha // "-")] | @tsv' <<< "$2")"
    return 0
}

# mr_brief <dir> <rows json>: collect the files and print the brief.
mr_brief() {
    local dir="$1" nonce
    printf '%s\n' "$2" > "$dir/red.json"
    mr_collect "$dir" "$2"
    nonce=$(od -An -N12 -tx1 /dev/urandom | tr -d ' \n') || nonce=$(ew_new_sid)
    python3 -I "$SELF_DIR/lib/master_red_fix.py" brief --nonce "$nonce" --red "$dir/red.json" --dir "$dir"
}

# mr_handle <sid>: the submitted job. Same shape as ew_handle: state under the lock, Claude outside it.
mr_handle() {
    local sid="$1" run="$EW_STATE/runs/$1" id n branch rows brief prompt verdict start rc=0
    exec </dev/null
    ew_lock_wait || exit 1
    mr_load || { echo "errors-watch: $MR_FILE does not parse" >&2; exit 1; }
    # The sweep may have ended this try while the job waited.
    [[ "$(mr_live_sid)" == "$sid" ]] || exit 0
    [[ -n "$EW_NOW_PINNED" ]] || EW_NOW=$(date +%s)
    mkdir -p "$run"
    mr_set --argjson now "$EW_NOW" --argjson p "$$" '.tries[-1] |= (.started_at = $now | .handler_pid = $p)' || exit 1
    mr_save || exit 1
    id=$(mr_p .id)
    n=$(mr_p '.tries[-1].n')
    branch=$(mr_p '.tries[-1].branch')
    rows=$(mr_p '[.reds[]] | tojson')
    start="errors-watch: master is red: $(mr_p '[.reds[] | "\(.name) at \(.sha[0:7])"] | join(", ")'). Started fix try $n of $MR_MAX_TRIES on branch $branch."
    start+=$'\n'"Run: $(mr_run_url)"
    start+=$(mr_p 'if (.tries | length) > 1 then .tries[-2] | "\nPrevious try: \(.verdict): \(.summary)" else "" end')
    start+=$'\n'"Resume: claude --resume $sid"
    ew_send "" "$start"
    ew_unlock
    brief=$(mr_brief "$run" "$rows") || brief="The brief could not be built. Read the red runs with gh."
    prompt="$(cat "$MR_PROMPT_FILE")"$'\n\n'"BRANCH: $branch"$'\n'"RED_NOW: $run/red-now.json"$'\n\n'"$brief"
    export IBL5_ERRORS_HANDLER_RUN="$sid" EW_STATE_DIR="$EW_STATE"
    cd "$(ew_main_dir)" || exit 1
    ew_run_claude "$sid" "errors-watch: master red $id try $n" "$prompt" || rc=$?
    unset IBL5_ERRORS_HANDLER_RUN
    verdict=$(ew_verdict "$run/out.txt" "$rc")

    ew_lock_wait || exit 1
    [[ -n "$EW_NOW_PINNED" ]] || EW_NOW=$(date +%s)
    mr_load || { echo "errors-watch: $MR_FILE does not parse" >&2; exit 1; }
    [[ "$(mr_live_sid)" == "$sid" ]] || exit 0
    mr_end_try "$verdict" "$(mr_line ERRORS_SUMMARY "$run/out.txt")" "$(mr_line ERRORS_NEXT "$run/out.txt")" || exit 1
    mr_save || exit 1
    ew_record_owned ci-master-red "$sid"
    ew_unlock
}

# mr_line <name> <file>: one report field, printable ASCII, cut at 300.
mr_line() {
    local s
    s=$(ew_norm "$(ew_field "$1" "$2")") || s=""
    printf '%s' "${s:0:300}"
}

# ---- the dry run ------------------------------------------------------------
mr_dry_die() { echo "errors-watch: $1" >&2; exit 1; }

# mr_dry_rows <run id>: that finished run as one brief row, with the last green run before it.
mr_dry_rows() {
    local row file created green
    row=$(mr_gh api "repos/$MR_REPO/actions/runs/$1" 2>/dev/null) || return 1
    [[ "$(jq -r .status <<< "$row")" == completed ]] || return 1
    file=$(jq -r '.path | split("/") | last' <<< "$row") || return 1
    created=$(jq -r .created_at <<< "$row") || return 1
    green=$(mr_gh api "repos/$MR_REPO/actions/workflows/$file/runs?branch=master&event=push&status=success&per_page=1&created=%3C$created" 2>/dev/null) || return 1
    jq -c --argjson g "$green" --arg f "$file" '[{name, file: $f, run_id: .id, attempt: .run_attempt, sha: .head_sha,
        green_sha: $g.workflow_runs[0].head_sha}]' <<< "$row"
}

# mr_dry_run [run id]: print the decision, and the brief when there is one. It writes only to
# a temp folder.
mr_dry_run() {
    local rows branch=none
    if [[ -n "${1:-}" ]]; then
        rows=$(mr_dry_rows "$1") || mr_dry_die "cannot read finished run $1 from GitHub"
        echo "action: preview"
    else
        mr_load || mr_dry_die "$MR_FILE does not parse"
        mr_read_state || mr_dry_die "cannot read the master runs from GitHub"
        mr_fold || mr_dry_die "cannot build the red period"
        if [[ -n "$MR_CLOSED" && -z "$(mr_live_sid)" ]]; then
            MR_ACT=finish; MR_WHY="master is green again, so the period closes when no fix PR can still change"
        else
            mr_next || mr_dry_die "$MR_WHY"
        fi
        rows="$MR_RED"
        printf 'state: %s\naction: %s\nwhy: %s\n' "$(jq -r .state <<< "$MR_STATE")" "$MR_ACT" "$MR_WHY"
        # Only a start opens the next branch. The other named ones already exist.
        case "$MR_ACT" in
            start) branch=$(mr_branch $(( $(mr_p '.tries | length') + 1 ))) ;;
            live|pr|judge|merged) branch=$(mr_p '.tries[-1].branch') ;;
        esac
        echo "branch: $branch"
        [[ "$rows" != "[]" && "$MR_ACT" != finish ]] || return 0
    fi
    MR_TMP=$(mktemp -d) || mr_dry_die "no temp folder"
    trap 'rm -rf "$MR_TMP"' EXIT
    mr_brief "$MR_TMP" "$rows"
}
