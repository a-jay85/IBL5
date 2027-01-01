# Sourced by bin/backlog for burndown* subcommands. Never executed directly.
# shellcheck shell=bash
#
# Exit-code contract (mirrored verbatim in .claude/skills/burndown/SKILL.md):
#   0 — success
#   1 — completed but at least one item's live state was unknown (reported, never guessed)
#   2 — usage error (bad subcommand, flag, or argument)
#   3 — fail-closed abort (missing report, gh/git/jq failure, HOME unset,
#       missing or malformed ledger)

# shellcheck disable=SC2034  # used in later phases sourced from this file
BD_BUDGET=5
# shellcheck source=bin/lib/gh-retry.sh
. "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/gh-retry.sh"
# shellcheck source=bin/lib/plan-overlap.sh
. "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/plan-overlap.sh"
# shellcheck source=bin/lib/automouse-queue-order.sh
. "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/automouse-queue-order.sh"
BD_CODE_REPO="a-jay85/IBL5"
BD_LABEL_BLOCKED="blocked"
BD_LABEL_OUT_OF_REPO="out-of-repo"
BD_SKIP_LABELS_JSON='["blocked","out-of-repo","deferred"]'
# Repeat-skip park (backlog#2108, backlog#2856). Selection skips an issue whose
# free-text skips (why=, no skip label) fall in BD_REPEAT_SKIP_COUNT batches,
# on one day or several, until BD_REPEAT_SKIP_COOLDOWN_DAYS after the latest
# one. A failed fire (burndown-fire exit N) is not such a skip. bd_repeat_skips
# computes the park from the ledgers on every run and writes nothing to GitHub.
BD_REPEAT_SKIP_COUNT=2
BD_REPEAT_SKIP_COOLDOWN_DAYS=3
BD_WEBSITE_PATH_RE='^ibl5/(classes|modules|themes|migrations|includes|blocks|language|config|jslib|design)/|^ibl5/[^/]+\.php$'
BD_RANKS='^P[1-4]$'
# Live-item predicate over a jq -s slurp of ledgers. A live item holds its unit
# and its paths. Closed-fixed and merged items are settled, and so is a skip
# with no ad-hoc route. A failed ad-hoc item (route=ad-hoc, status=skipped)
# stays live. Shared by bd_cmd_burndown (--after) and bd_cmd_prompt.
BD_LIVE_DEF='[.[].items[] | select(.status != "closed-fixed" and .status != "merged" and ((.status == "skipped" and .route != "ad-hoc") | not))]'

bd_die() {
    local code="$1"; shift
    printf 'burndown: %s\n' "$*" >&2
    exit "$code"
}

# bd_repeat_skips: print one TSV row per parked issue on stdout:
# issue_num, batches with a free-text skip, latest skip time, parked-until time.
# Reads every ledger under $BD_REPORTS_DIR. BURNDOWN_NOW (Unix epoch seconds,
# the same override bd_sweep_cutoff reads) replaces the clock; unset and empty
# both mean real time. jq renders it as local time, the clock a ledger's
# .created uses. Call it directly, never inside $(...), so bd_die exits the caller.
bd_repeat_skips() {
    local nowe="${BURNDOWN_NOW:-}"
    [ -n "$nowe" ] || nowe="$(date +%s)"
    [[ "$nowe" =~ ^[0-9]+$ ]] || bd_die 3 "BURNDOWN_NOW must be a Unix epoch integer, got: $nowe"
    local ledgers=() f
    for f in "$BD_REPORTS_DIR"/burndown-batch-*.json; do
        [ -e "$f" ] && ledgers+=("$f")
    done
    [ "${#ledgers[@]}" -gt 0 ] || return 0
    jq -rs --argjson nowe "$nowe" \
        --argjson minskips "$BD_REPEAT_SKIP_COUNT" \
        --argjson cool "$BD_REPEAT_SKIP_COOLDOWN_DAYS" '
        def ep: strptime("%Y-%m-%dT%H:%M:%S") | mktime;
        ($nowe | strflocaltime("%Y-%m-%dT%H:%M:%S")) as $now |
        [ .[] | ((.created // "") | tostring) as $c
          | select($c | test("^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"))
          | (.items // [])[]
          | select(.status == "skipped"
                   and (.route // "") != "ad-hoc"
                   and (.skip_label // "") == ""
                   and ((.reason // "") | length) > 0
                   and ((.reason // "") | test("^(skip-label|sweep:|tracked by|burndown-prompt exit|pair:|over budget|burndown-fire exit [0-9])") | not))
          | {n: .issue_num, c: $c[0:19]} ]
        | group_by(.n)[]
        | (map(.c) | unique | length) as $k
        | (map(.c) | max) as $last
        | select($k >= $minskips)
        | (($last | ep) + $cool * 86400) as $until
        | select(($now | ep) < $until)
        | [.[0].n, $k, $last, ($until | strftime("%Y-%m-%dT%H:%M:%S"))] | @tsv
    ' "${ledgers[@]}" || bd_die 3 "repeat-skip ledger scan failed"
}

# bd_repeat_skip_reason <num> <parked.tsv>: the SKIP-row text for a parked
# issue, or nothing.
bd_repeat_skip_reason() {
    awk -F'\t' -v n="$1" '$1==n{printf "repeat-skip: free-text skips in %s batches, last %s; parked until %s\n",$2,$3,$4; exit}' "$2"
}

bd_init() {
    command -v jq >/dev/null 2>&1 || bd_die 3 "jq not found on PATH"
    [ -n "${HOME:-}" ] || bd_die 3 "HOME is unset; cannot locate ~/claude-plans"
    BD_PLANS_DIR="$HOME/claude-plans"
    BD_REPORTS_DIR="$BD_PLANS_DIR/_reports"
    BD_QUEUE_DIR="$HOME/.claude/projects/-Users-ajaynicolas-GitHub-IBL5/automouse/queue"
    BD_REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
    # One paid Opus judge call per item; a judge failure prints default (cost 1), never error.
    BD_TIER_HINT="${BURNDOWN_TIER_HINT:-$BD_REPO_ROOT/bin/plan-tier-hint}"
    # bin/plan-now path for burndown-fire; unset or empty both mean the repo copy.
    BD_PLAN_NOW="${BURNDOWN_PLAN_NOW:-$BD_REPO_ROOT/bin/plan-now}"
    BD_GIT="${BURNDOWN_GIT:-git}"
    BD_TMP="$(mktemp -d)" || bd_die 3 "mktemp failed"
    trap 'rm -rf "$BD_TMP"' EXIT
}

# bd_latest_report — sets BD_REPORT to the newest backlog-triage-YYYY-MM-DD.md
bd_latest_report() {
    local f name best=""
    for f in "$BD_REPORTS_DIR"/backlog-triage-*.md; do
        name="$(basename "$f")"
        if [[ "$name" =~ ^backlog-triage-[0-9]{4}-[0-9]{2}-[0-9]{2}\.md$ ]]; then
            if [ -z "$best" ] || [[ "$name" > "$(basename "$best")" ]]; then
                best="$f"
            fi
        fi
    done
    [ -n "$best" ] || bd_die 3 "no triage report in $BD_REPORTS_DIR (want backlog-triage-YYYY-MM-DD.md); run a full backlog triage first, then re-run /burndown"
    BD_REPORT="$best"
}

# bd_parse_report <file> — prints TSV: num<TAB>rank<TAB>raw-line; sets BD_RANKED_NUMS array
bd_parse_report() {
    local file="$1"
    BD_REPORT_TSV="$(awk '
        /^## / { rank = ""; if (match($0, /^## P[1-4]( |$)/)) rank = substr($0, 4, 2); next }
        rank != "" && /^- \[#[0-9]+\]/ {
            n = $0; sub(/^- \[#/, "", n); sub(/\].*/, "", n)
            print n "\t" rank "\t" $0
        }
    ' "$file")"
    [ -n "$BD_REPORT_TSV" ] || bd_die 3 "report $file has no ranked lines (malformed)"
    local dups
    dups="$(cut -f1 <<< "$BD_REPORT_TSV" | sort | uniq -d)"
    if [ -n "$dups" ]; then
        bd_die 3 "report $file ranks #$dups twice"
    fi
    # Build array of ranked issue numbers (while-read for bash 3.2 compat)
    BD_RANKED_NUMS=()
    while IFS= read -r _num; do
        BD_RANKED_NUMS+=("$_num")
    done < <(cut -f1 <<< "$BD_REPORT_TSV")
}

# bd_report_since <file> — sets BD_SINCE to ISO timestamp of file mtime
bd_report_since() {
    local file="$1" mtime
    mtime="$(stat -c %Y "$file" 2>/dev/null || stat -f %m "$file" 2>/dev/null)"
    [[ "$mtime" =~ ^[0-9]+$ ]] || bd_die 3 "cannot read mtime of $file"
    BD_SINCE="$(jq -rn --argjson s "$mtime" '$s | todate')"
}

# bd_fetch_issues <out-file> — fetches open backlog issues to a JSON file
bd_fetch_issues() {
    local out="$1" raw
    if ! raw="$(gh_retry "$GH" issue list --repo "$REPO" --state open --limit 1000 \
            --json number,title,body,url,updatedAt,labels)"; then
        bd_die 3 "gh issue list failed"
    fi
    if ! jq -e 'type=="array"' <<< "$raw" >/dev/null 2>&1; then
        bd_die 3 "gh issue list returned non-array JSON"
    fi
    local count
    count="$(jq 'length' <<< "$raw")"
    [ "$count" -lt 1000 ] || bd_die 3 "gh issue list hit --limit 1000; results may be truncated"
    printf '%s' "$raw" > "$out"
}

bd_cmd_delta() {
    [ $# -eq 0 ] || bd_die 2 "burndown-delta takes no arguments"
    bd_latest_report
    bd_parse_report "$BD_REPORT"
    bd_report_since "$BD_REPORT"
    local issues_file
    issues_file="$(mktemp)"
    bd_fetch_issues "$issues_file"
    local ranked_json
    ranked_json="$(printf '[%s]' "$(IFS=,; echo "${BD_RANKED_NUMS[*]}")")"
    local out
    out="$(jq -c \
        --arg report "$BD_REPORT" \
        --arg since "$BD_SINCE" \
        --arg tsv "$BD_REPORT_TSV" \
        --argjson ranked "$ranked_json" \
        --argjson skip "$BD_SKIP_LABELS_JSON" \
        'def skiplabeled($s): any((.labels // [])[]; .name as $l | any($s[]; . == $l));
        {
            report: $report,
            since: $since,
            issues: (
                [.[] | select((.updatedAt > $since or ([.number] | inside($ranked) | not))
                              and (skiplabeled($skip) | not))]
                | sort_by(.number)
                | [.[] | {number: .number, title: .title, url: .url, updatedAt: .updatedAt, body: (.body // "" | .[0:1500])}]
            ),
            dropped: ($ranked - [.[].number]),
            calibration: (
                [$tsv | split("\n")[] | select(length > 0) | split("\t")] as $rows
                | reduce ("P1","P2","P3","P4") as $r ({};
                    .[$r] = ([$rows[] | select(.[1] == $r) | .[2:] | join("\t")] | .[0:5]))
            )
        }' "$issues_file")"
    rm -f "$issues_file"
    local k
    k="$(jq '.issues | length' <<< "$out")"
    printf 'delta: %s issue(s) to rank since %s\n' "$k" "$BD_SINCE" >&2
    printf '%s\n' "$out"
}

# bd_wt_list — print "<path><TAB><branch>" for every worktree that has a branch.
# Returns 1 when `git worktree list` fails; callers decide fail-closed handling.
bd_wt_list() {
    local raw rc=0 line wpath=""
    raw="$("$BD_GIT" -C "$BD_REPO_ROOT" worktree list --porcelain 2>/dev/null)" || rc=$?
    [ "$rc" -eq 0 ] || return 1
    while IFS= read -r line; do
        case "$line" in
            "worktree "*) wpath="${line#worktree }" ;;
            "branch refs/heads/"*) printf '%s\t%s\n' "$wpath" "${line#branch refs/heads/}" ;;
        esac
    done <<< "$raw"
}

# bd_wt_state <path> <branch> — classify a live worktree. Prints exactly one of:
#   idle                          clean, 0 commits ahead of origin/master, zero PRs for head
#   pr                            at least one PR (any state) exists for head <branch>
#   held<TAB><0|1 dirty><TAB><N>  dirty or N>0 ahead, zero PRs for head
#   unknown<TAB><reason>          a git or gh probe failed (callers treat as in-flight)
# Fail-closed by design (.claude/rules/shell-fail-open-probe.md): no probe failure
# ever yields "idle", because "idle" releases the issue back into selection.
bd_wt_state() {
    local wt_dir_path="$1" branch="$2" st ahead raw dirty=0 prs
    if ! st="$("$BD_GIT" -C "$wt_dir_path" status --porcelain 2>/dev/null)"; then
        printf 'unknown\tgit status failed\n'; return 0
    fi
    if ! ahead="$("$BD_GIT" -C "$wt_dir_path" rev-list --count origin/master..HEAD 2>/dev/null)"; then
        printf 'unknown\tgit rev-list failed\n'; return 0
    fi
    if ! [[ "$ahead" =~ ^[0-9]+$ ]]; then
        printf 'unknown\tgit rev-list printed no count\n'; return 0
    fi
    [ -z "$st" ] || dirty=1
    if ! raw="$("$GH" pr list --repo "$BD_CODE_REPO" --head "$branch" --state all \
        --limit 5 --json number 2>/dev/null)" \
        || ! jq -e 'type=="array"' <<< "$raw" >/dev/null 2>&1; then
        printf 'unknown\tgh failed\n'; return 0
    fi
    prs="$(jq 'length' <<< "$raw")"
    if [ "$prs" -gt 0 ]; then
        printf 'pr\n'
    elif [ "$dirty" -eq 0 ] && [ "$ahead" -eq 0 ]; then
        printf 'idle\n'
    else
        printf 'held\t%s\t%s\n' "$dirty" "$ahead"
    fi
}

# bd_plan_refs <file>... — print "<file><TAB><num>" for each backlog issue a
# plan commits to. A ref counts when a closing keyword sits right before it
# (close/closes/closed, fix/fixes/fixed, resolve/resolves/resolved, refs; any
# case; an owner/ prefix, colon, bold, backtick or bracket may sit between),
# when it follows such a ref on the same line in a comma, "and" or "&" list
# (the earlier ref may be a markdown link), or when it sits inside a
# "## Backlog issues" section (the next heading of any level, "###" included,
# ends it). Fenced lines never count; a fence closes only on the same character,
# at least as long, with no info string. A fence still open at end of file is broken markdown, so every
# ref after its opener counts. A bare mention (a deferral, an Out of Scope
# note, an example) holds nothing. awk runs in the C locale so a stray
# non-UTF-8 byte cannot abort it. Exit status is awk's: non-zero when a file
# cannot be read.
bd_plan_refs() {
    LC_ALL=C awk '
        function flush(   i) { if (fence) for (i = 1; i <= np; i++) print held[i]; np = 0 }
        FNR == 1 { flush(); fence = 0; inbl = 0 }
        /^[[:space:]]*(```|~~~)/ {
            s = $0; sub(/^[[:space:]]*/, "", s); c = substr(s, 1, 1); k = 0
            while (substr(s, k + 1, 1) == c) k++
            tail = substr(s, k + 1)
            if (!fence && !(c == "`" && index(tail, "`"))) { fence = 1; fc = c; fl = k; next }
            if (fence && c == fc && k >= fl && tail ~ /^[[:space:]]*$/) { fence = 0; np = 0; next }
        }
        fence {
            s = tolower($0)
            while (match(s, /ibl5-backlog#[0-9]+/)) {
                held[++np] = FILENAME "\t" substr(s, RSTART + 13, RLENGTH - 13)
                s = substr(s, RSTART + RLENGTH)
            }
        }
        fence { next }
        { lc = tolower($0) }
        /^#+[[:space:]]/ { inbl = (lc ~ /^##[[:space:]]+backlog issues[[:space:]]*$/) }
        {
            rest = lc; kw = 0
            while (match(rest, /ibl5-backlog#[0-9]+/)) {
                n = substr(rest, RSTART + 13, RLENGTH - 13)
                pre = substr(rest, 1, RSTART - 1)
                rest = substr(rest, RSTART + RLENGTH)
                if (inbl) { print FILENAME "\t" n; continue }
                sub(/[a-z0-9_.-]+\/$/, "", pre)
                sub(/[[:space:]*(:`[]+$/, "", pre)
                sep = pre
                sub(/^[`*]*[]][(][^)]*[)]/, "", sep)  # link target of the previous ref
                if (pre ~ /(^|[^a-z])(close[sd]?|fix(e[sd])?|resolve[sd]?|refs)$/) kw = 1
                else if (sep !~ /^[[:space:]*)`]*(,([[:space:]]*(and|&))?|and|&)$/) kw = 0
                if (kw) print FILENAME "\t" n
            }
        }
        END { flush() }
    ' "$@"
}

# bd_inflight <out-tsv> — write num<TAB>reason lines for every in-flight issue
bd_inflight() {
    local out="$1"

    # Source 1: open PRs in the code repo
    local prs_out prs_rc=0
    prs_out="$("$GH" pr list --repo "$BD_CODE_REPO" --state open --limit 200 \
        --json number,body 2>/dev/null)" || prs_rc=$?
    [ "$prs_rc" -eq 0 ] || bd_die 3 "gh pr list failed"
    local prs_count
    prs_count="$(jq 'length' <<< "$prs_out")"
    [ "$prs_count" -lt 200 ] || bd_die 3 "gh pr list hit --limit 200; results may be truncated"
    jq -r '.[] | .number as $p | (.body // "") |
        [scan("IBL5-backlog#([0-9]+)")[0]] | unique[] |
        "\(.)\topen PR #\($p)"' <<< "$prs_out" >> "$out"

    # Source 2: ~/claude-plans/*.md (top-level only)
    local plan_files plan_rc
    plan_files=("$BD_PLANS_DIR"/*.md)
    if [ "${#plan_files[@]}" -gt 0 ] && [ -e "${plan_files[0]}" ]; then
        local gout=""
        plan_rc=0
        gout="$(bd_plan_refs "${plan_files[@]}" 2>/dev/null)" || plan_rc=$?
        [ "$plan_rc" -eq 0 ] || bd_die 3 "cannot read plans in $BD_PLANS_DIR"
        if [ -n "$gout" ]; then
            local fname n
            while IFS=$'\t' read -r fname n; do
                [ -n "$n" ] && printf '%s\tplan %s\n' "$n" "$(basename "$fname")" >> "$out"
            done <<< "$gout"
        fi
    fi

    # Source 3: automouse queue entries
    if [ -d "$BD_QUEUE_DIR" ]; then
        local entry
        for entry in "$BD_QUEUE_DIR"/*; do
            [ -f "$entry" ] || continue
            local target qrc=0 qout=""
            target="$(readlink -f "$entry" 2>/dev/null || printf '%s' "$entry")"
            qout="$(bd_plan_refs "$target" 2>/dev/null)" || qrc=$?
            [ "$qrc" -eq 0 ] || bd_die 3 "cannot read queue entry $(basename "$entry")"
            if [ -n "$qout" ]; then
                local qn
                while IFS=$'\t' read -r _ qn; do
                    [ -n "$qn" ] && printf '%s\tautomouse queue %s\n' "$qn" "$(basename "$entry")" >> "$out"
                done <<< "$qout"
            fi
        done
    fi

    # Source 4: prior burndown ledgers (burndown-batch-*.json)
    local ledger
    for ledger in "$BD_REPORTS_DIR"/burndown-batch-*.json; do
        [ -e "$ledger" ] || continue
        local lname
        lname="$(basename "$ledger")"
        jq -e '.items | type=="array"' "$ledger" >/dev/null 2>&1 || bd_die 3 "malformed ledger $lname"
        jq -r --arg lname "$lname" \
            '.items[] |
             select(.status != "merged" and .status != "closed-fixed" and .status != "skipped") |
             .status as $s |
             ([ (.issue_num | tostring) ] + [ (.also_closes // [])[] | tostring ])[] |
             . + "\tledger \($lname) (\($s))"' \
            "$ledger" >> "$out"
    done

    # Source 5: live worktrees. A worktree whose state is "idle" (clean, 0 ahead,
    # no PR) no longer holds its issue; every other state, including a failed
    # probe, keeps it in-flight.
    local wt_list wt_rc=0 wpath wbranch wt_map="" wt_have_ledger=0
    wt_list="$(bd_wt_list)" || wt_rc=$?
    [ "$wt_rc" -eq 0 ] || bd_die 3 "git worktree list failed"
    # One jq pass over every ledger builds a slug<TAB>issue_num map; each
    # worktree is then looked up by awk. Matches on .slug only and emits
    # .issue_num only, in ledger glob order, same as the old per-ledger jq.
    # Source 4 above already died on any malformed ledger, so a jq failure here
    # means a ledger changed under us: fail closed rather than drop the map.
    for ledger in "$BD_REPORTS_DIR"/burndown-batch-*.json; do
        [ -e "$ledger" ] && wt_have_ledger=1
    done
    if [ "$wt_have_ledger" -eq 1 ]; then
        wt_map="$(jq -r '.items[]
            | select((.slug | type) == "string")
            | "\(.slug)\t\(.issue_num)"' \
            "$BD_REPORTS_DIR"/burndown-batch-*.json)" \
            || bd_die 3 "cannot read ledgers for the worktree map"
    fi
    while IFS=$'\t' read -r wpath wbranch; do
        [ -n "$wbranch" ] || continue
        local wnums="" wplan="$BD_PLANS_DIR/$wbranch.md" wstate
        wnums="$(awk -F'\t' -v b="$wbranch" '$1 == b { print $2 }' \
            <<< "$wt_map")"$'\n'
        if [ -f "$wplan" ]; then
            wnums+="$(bd_plan_refs "$wplan" 2>/dev/null | cut -f2)"$'\n' || true
        fi
        grep -q '[0-9]' <<< "$wnums" || continue
        wstate="$(bd_wt_state "$wpath" "$wbranch")"
        [ "$wstate" = idle ] && continue
        while IFS= read -r wn; do
            [ -n "$wn" ] && printf '%s\tworktree %s\n' "$wn" "$wbranch" >> "$out"
        done <<< "$wnums"
    done <<< "$wt_list"
}

# bd_issue_is_open <num> <issues_file> — exit 0 if open
bd_issue_is_open() {
    jq -e --argjson n "$1" 'any(.[]; .number == $n)' "$2" >/dev/null 2>&1
}

# bd_issue_field <num> <field> <issues_file> — print field value
bd_issue_field() {
    jq -r --argjson n "$1" --arg f "$2" '.[] | select(.number == $n) | .[$f] // ""' "$3"
}

# bd_inflight_reason <num> <inflight_tsv> — print first reason or ""
bd_inflight_reason() {
    local num="$1" tsv="$2" line
    while IFS=$'\t' read -r inum ireason; do
        if [ "$inum" = "$num" ]; then
            printf '%s' "$ireason"
            return 0
        fi
    done < "$tsv"
    return 1
}

# bd_cost_for <title> [<body>] — sets _bd_cost and _bd_tier. A non-empty body
# goes to the hint as --brief through a file under $BD_TMP (the EXIT trap
# removes $BD_TMP; the file is also removed right after the call).
bd_cost_for() {
    local title="$1" body="${2:-}" tier rc=0 brief=""
    if [ -n "$body" ] && brief="$(mktemp "$BD_TMP/cost-brief.XXXXXX" 2>/dev/null)"; then
        printf '%s\n' "$body" > "$brief" || brief=""
    else
        brief=""
    fi
    if [ -n "$brief" ]; then
        tier="$("$BD_TIER_HINT" --desc "$title" --brief "$brief" 2>/dev/null)" || rc=$?
        rm -f "$brief"
    else
        tier="$("$BD_TIER_HINT" --desc "$title" 2>/dev/null)" || rc=$?
    fi
    if [ "$rc" -ne 0 ] || { [ "$tier" != "xhigh" ] && [ "$tier" != "default" ] && [ "$tier" != "sonnet" ]; }; then
        _bd_tier="error"; _bd_cost=1
    elif [ "$tier" = "xhigh" ]; then
        _bd_tier="xhigh"; _bd_cost=2
    else
        _bd_tier="$tier"; _bd_cost=1
    fi
}

# bd_load_repo_files — one `git ls-files` per run into a C-sorted list at $BD_REPO_FILES plus a unique-basename index at $BD_REPO_BASENAMES
bd_load_repo_files() {
    BD_REPO_FILES="$BD_TMP/repo-files.txt"
    local raw="$BD_TMP/repo-files.raw" rc=0
    "$BD_GIT" -C "$BD_REPO_ROOT" ls-files -z > "$raw" 2>/dev/null || rc=$?
    [ "$rc" -eq 0 ] || bd_die 3 "git ls-files failed (exit $rc)"
    LC_ALL=C tr '\0' '\n' < "$raw" | LC_ALL=C sort -u > "$BD_REPO_FILES"
    [ -s "$BD_REPO_FILES" ] || bd_die 3 "git ls-files listed no files"
    # Unique-basename index: "<basename>\t<path>" for basenames carried by exactly
    # one tracked file (index.php, README.md, SKILL.md drop out). Built once per run.
    BD_REPO_BASENAMES="$BD_TMP/repo-basenames.tsv"
    LC_ALL=C awk -F/ '{ b = $NF; n[b]++; p[b] = $0 }
        END { for (b in n) if (n[b] == 1) printf "%s\t%s\n", b, p[b] }' \
        "$BD_REPO_FILES" | LC_ALL=C sort -t "$(printf '\t')" -k1,1 > "$BD_REPO_BASENAMES"
}

# bd_paths_for <body> — sets _bd_paths (newline-sep file paths, sorted -u)
# Sources: path:N refs, slash-bearing tracked paths, and slash-free words that
# name a unique tracked basename (CamelCase words map to <Word>.php).
bd_paths_for() {
    [ -n "${BD_REPO_FILES:-}" ] && [ -n "${BD_REPO_BASENAMES:-}" ] \
        || bd_die 3 "bd_paths_for called before bd_load_repo_files"
    local fl bare base
    # Three raw extractions, then one awk pass filters and maps all of them. This
    # runs once per issue per burndown, so it keeps the process count low.
    fl="$(grep -oE "$FILE_LINE_RE" <<< "$1")" || true
    bare="$(grep -oE '[A-Za-z0-9_./-]*/[A-Za-z0-9_./-]*' <<< "$1")" || true
    base="$(tr -cs 'A-Za-z0-9_./-' '\n' <<< "$1")" || true
    # fl (path:N refs): drop absolute candidates ("~/x.md:5" matches as "/x.md:5",
    # never a repo path) and letter-free ones (clock times 01:44:30, ratios 3.56:1).
    # A slash-free candidate counts only as an exact tracked path (root README.md)
    # or a unique tracked basename, mapped to its path, so timestamps
    # (2026-11-29T01) and host:port (localhost:8080) drop out.
    # bare (slash-bearing words): kept only when tracked.
    # base (slash-free words): file.ext or CamelCase (mapped to CamelCase.php), kept
    # only when it names a unique tracked basename.
    _bd_paths="$(BD_PF_FL="$fl" BD_PF_BARE="$bare" BD_PF_BASE="$base" LC_ALL=C awk -F'\t' '
        FILENAME == ARGV[1] { full[$1] = $2; next }
        { tracked[$0] = 1 }
        END {
            n = split(ENVIRON["BD_PF_FL"], a, "\n")
            for (i = 1; i <= n; i++) {
                s = a[i]; sub(/:[0-9]*$/, "", s)
                if (s == "" || s ~ /^\// || s !~ /[A-Za-z]/) continue
                if (index(s, "/") || s in tracked) print s
                else if (s in full) print full[s]
            }
            n = split(ENVIRON["BD_PF_BARE"], a, "\n")
            for (i = 1; i <= n; i++) {
                s = a[i]; sub(/^\.\//, "", s); sub(/[.,;]*$/, "", s)
                if (s != "" && s in tracked) print s
            }
            n = split(ENVIRON["BD_PF_BASE"], a, "\n")
            for (i = 1; i <= n; i++) {
                s = a[i]; sub(/[.-]*$/, "", s); sub(/^[.-]*/, "", s)
                if (index(s, "/")) continue
                if (s !~ /^[A-Za-z0-9_-]+\.[A-Za-z0-9]+$/ && s !~ /^[A-Z][a-z0-9]+([A-Z][a-z0-9]*)+$/) continue
                if (!index(s, ".")) s = s ".php"
                if (s in full) print full[s]
            }
        }' "$BD_REPO_BASENAMES" "$BD_REPO_FILES" | LC_ALL=C sort -u)" || true
}

# bd_website_first <rank-sorted tsv> <issues_file> — print the tsv with website items moved
# up. Order: P1, then P2-P4 items citing website code, then everything else, with rank
# order kept inside each group. Website code excludes ibl5/tests and ibl5/docs. A
# class-scan item names a recurring defect class, so it keeps its place.
bd_website_first() {
    local line num rest rank title first="" website="" other=""
    while IFS= read -r line; do
        [ -n "$line" ] || continue
        num="${line%%$'\t'*}"
        rest="${line#*$'\t'}"
        rank="${rest%%$'\t'*}"
        if [ "$rank" = "P1" ]; then
            first="${first}${line}"$'\n'
            continue
        fi
        title="$(bd_issue_field "$num" "title" "$2")"
        bd_paths_for "$(bd_issue_field "$num" "body" "$2")"
        if [[ "$title" != class-scan:* ]] && grep -qE "$BD_WEBSITE_PATH_RE" <<< "$_bd_paths"; then
            website="${website}${line}"$'\n'
        else
            other="${other}${line}"$'\n'
        fi
    done <<< "$1"
    printf '%s%s%s' "$first" "$website" "$other"
}

# bd_has_overlap <paths> <held_tsv_file> — print "path<TAB>holder_num"; exit 1 if none
# held_tsv_file has lines: path<TAB>issue_num. Field 1 is compared whole: a tracked
# candidate matches only an equal held path; an untracked one (a partial path:line
# ref) also matches a held path ending in "/<candidate>" (backlog#2102).
bd_has_overlap() {
    [ -n "${BD_REPO_FILES:-}" ] \
        || bd_die 3 "bd_has_overlap called before bd_load_repo_files"
    local p hit t
    while IFS= read -r p; do
        [ -n "$p" ] || continue
        t=0
        grep -qxF -- "$p" "$BD_REPO_FILES" 2>/dev/null && t=1
        hit="$(BD_OVP="$p" BD_OVT="$t" LC_ALL=C awk -F'\t' '
            BEGIN { p = ENVIRON["BD_OVP"]; t = ENVIRON["BD_OVT"] + 0 }
            { f = $1; n = length(f) - length(p) }
            f == p || (t == 0 && n > 0 && substr(f, n) == "/" p) { print $NF; exit }
        ' "$2" 2>/dev/null)" || true
        if [ -n "$hit" ]; then
            printf '%s\t%s' "$p" "$hit"
            return 0
        fi
    done <<< "$1"
    return 1
}

# bd_pair_find <num> <pairs_newline_list> — print partner or return 1
bd_pair_find() {
    local num="$1" pairs="$2" pair pa pb
    while IFS= read -r pair; do
        [ -n "$pair" ] || continue
        pa="${pair%%,*}"; pb="${pair##*,}"
        if [ "$pa" = "$num" ]; then printf '%s' "$pb"; return 0; fi
        if [ "$pb" = "$num" ]; then printf '%s' "$pa"; return 0; fi
    done <<< "$pairs"
    return 1
}

# Gate-work freeze filter (freeze_labels_frozen, BACKLOG_FREEZE_*).
# shellcheck source=bin/lib/backlog-freeze.sh
. "$(dirname "${BASH_SOURCE[0]}")/backlog-freeze.sh"

# bd_issue_skip_label <num> <issues_file> — print the first skip label the issue
# carries (list order, so "blocked" wins over "out-of-repo"), or nothing.
bd_issue_skip_label() {
    local s x
    local -a l=()
    s="$(jq -r --argjson n "$1" --argjson s "$BD_SKIP_LABELS_JSON" \
        'first(.[] | select(.number == $n) | [(.labels // [])[].name] as $l
               | $s[] | select(. as $x | any($l[]; . == $x))) // empty' "$2")" || return $?
    if [ -n "$s" ]; then printf '%s' "$s"; return 0; fi
    while IFS= read -r x; do [ -z "$x" ] || l+=("$x"); done \
        < <(jq -r --argjson n "$1" '.[] | select(.number == $n) | (.labels // [])[].name' "$2")
    if s="$(freeze_labels_frozen ${l[@]+"${l[@]}"})"; then printf 'frozen:%s' "$s"; fi
    return 0
}

# bd_skip_label_reason <num> <label> — the SKIP-row reason text for a skip label.
# Reads the blocking PR from $BD_TMP/blocked.tsv (num<TAB>pr), written by
# bd_autoclear_blocked; a missing file or row prints "PR unknown".
bd_skip_label_reason() {
    local n="$1" label="$2" pr=""
    if [ "$label" = "$BD_LABEL_BLOCKED" ]; then
        [ ! -f "$BD_TMP/blocked.tsv" ] || \
            pr="$(awk -F'\t' -v n="$n" '$1==n{print $2; exit}' "$BD_TMP/blocked.tsv")"
        if [ -n "$pr" ]; then pr="#$pr"; else pr="unknown"; fi
        printf 'skip-label: blocked (PR %s)' "$pr"
    elif [ "${label%%:*}" = "frozen" ]; then
        printf 'frozen until %s: tooling-only work (%s); label %s lets it through' \
            "$BACKLOG_FREEZE_UNTIL" "${label#frozen:}" "$BACKLOG_FREEZE_OVERRIDE"
    else
        printf 'skip-label: %s' "$label"
    fi
}

# bd_autoclear_blocked <issues_file> — for each blocked-labeled issue read the
# blocking PR from its marker comment. MERGED or CLOSED removes the label (and
# drops it from <issues_file> so the issue is eligible this run). Any doubt keeps
# the tag: a gh failure, an unrecognized state, or a missing marker. Rows for
# kept issues land in $BD_TMP/blocked.tsv (num<TAB>pr) for bd_skip_label_reason.
# Sets BD_LIVE_UNKNOWN=1 when a live state could not be read.
bd_autoclear_blocked() {
    local issues_file="$1" n raw pr st_raw st tmp
    local nums
    nums="$(jq -r --arg b "$BD_LABEL_BLOCKED" \
        '.[] | select(any((.labels // [])[]; .name == $b)) | .number' "$issues_file")" \
        || bd_die 3 "cannot read labels from issues file"
    while IFS= read -r n; do
        [ -n "$n" ] || continue
        if ! raw="$("$GH" issue view "$n" --repo "$REPO" --json comments 2>/dev/null)"; then
            printf 'burndown: WARN #%s: cannot read comments; keeping blocked\n' "$n" >&2
            BD_LIVE_UNKNOWN=1
            continue
        fi
        pr="$(bd_last_blocked_marker "$raw")"
        if [ -z "$pr" ]; then
            printf 'burndown: WARN #%s: no burndown-blocked-by marker; keeping blocked\n' "$n" >&2
            continue
        fi
        if ! st_raw="$("$GH" pr view "$pr" --repo "$BD_CODE_REPO" --json state 2>/dev/null)"; then
            printf 'burndown: WARN #%s: cannot read %s#%s state; keeping blocked\n' "$n" "$BD_CODE_REPO" "$pr" >&2
            BD_LIVE_UNKNOWN=1
            printf '%s\t%s\n' "$n" "$pr" >> "$BD_TMP/blocked.tsv"
            continue
        fi
        st="$(jq -r '.state // empty' <<< "$st_raw" 2>/dev/null)" || st=""
        case "$st" in
            MERGED|CLOSED)
                if "$GH" issue edit "$n" --repo "$REPO" --remove-label "$BD_LABEL_BLOCKED" >/dev/null 2>&1; then
                    tmp="$BD_TMP/issues.cleared.json"
                    if jq --argjson n "$n" --arg b "$BD_LABEL_BLOCKED" \
                        'map(if .number == $n then .labels |= map(select(.name != $b)) else . end)' \
                        "$issues_file" > "$tmp"; then
                        mv "$tmp" "$issues_file"
                    else
                        bd_die 3 "cannot update issues file after clearing #$n"
                    fi
                    printf 'burndown: cleared blocked on #%s (%s#%s %s)\n' "$n" "$BD_CODE_REPO" "$pr" "$st" >&2
                else
                    printf 'burndown: WARN #%s: cannot remove blocked label; keeping blocked\n' "$n" >&2
                    BD_LIVE_UNKNOWN=1
                    printf '%s\t%s\n' "$n" "$pr" >> "$BD_TMP/blocked.tsv"
                fi
                ;;
            OPEN)
                printf '%s\t%s\n' "$n" "$pr" >> "$BD_TMP/blocked.tsv"
                ;;
            *)
                printf "burndown: WARN #%s: unrecognized PR state '%s'; keeping blocked\n" "$n" "$st" >&2
                BD_LIVE_UNKNOWN=1
                printf '%s\t%s\n' "$n" "$pr" >> "$BD_TMP/blocked.tsv"
                ;;
        esac
    done <<< "$nums"
}

# bd_group_can_join <paths> <holder> — the free join checks, run before the paid
# tier judge. Returns 1 unless: the holder sits in a picked row of THIS round
# (column 1, or inside the column 2 also_closes list); the group is below
# PO_GROUP_CAP; the new paths overlap the group's paths by PO_MIN_SHARED real
# files; and both carry the same review hold. Changes nothing but the g_* names,
# which bd_group_try declares local and reads back.
bd_group_can_join() {
    local paths="$1" holder="$2"
    g_row="$(printf '%s' "$picked_rows" | awk -F'\t' -v h="$holder" '
        $1 == h { print; exit }
        { n = split($2, a, ","); for (i = 1; i <= n; i++) if (a[i] == h) { print; exit } }')"
    [ -n "$g_row" ] || return 1
    g_num="$(awk -F'\t' '{print $1}' <<< "$g_row")"
    g_also="$(awk -F'\t' '{print $2}' <<< "$g_row")"
    g_raw="$(awk -F'\t' '{print $7}' <<< "$g_row")"
    if [ "$g_also" = "0" ]; then g_size=1; else g_size=$((2 + $(tr -cd ',' <<< "$g_also" | wc -c))); fi
    [ "$g_size" -lt "$PO_GROUP_CAP" ] || return 1
    # Every new path must be free or held by this group row or one of its
    # members (a pair partner holds paths under its own number). A path held by
    # another row would leave two live items editing one file.
    local _cp _ch _hn
    while IFS= read -r _cp; do
        [ -n "$_cp" ] || continue
        _ch="$(bd_has_overlap "$_cp" "$held_file")" || _ch=""
        _hn="${_ch##*$'\t'}"
        [ -z "$_ch" ] || [ "$_hn" = "$g_num" ] || [[ ",$g_also," == *",$_hn,"* ]] || return 1
    done <<< "$paths"
    g_paths="${g_raw//|/$'\n'}"
    po_overlaps "$paths" "$g_paths" || return 1
    [ "$(po_paths_hold "$paths")" = "$(po_paths_hold "$g_paths")" ] || return 1
}

# bd_group_try <num> <paths> <holder> <cost> <tier> — fold issue <num> into the picked
# row that holds <holder>. Reads the caller's picked_rows, held_file and rank
# through bash dynamic scope (bd_cmd_burndown's locals) and rewrites picked_rows
# in place. Returns 1, changing nothing, unless bd_group_can_join passes and the
# merged paths keep the row's fold answer. The row keeps the higher of the two
# tiers (xhigh over default/error over sonnet).
bd_group_try() {
    local num="$1" paths="$2" holder="$3" cost="$4" tier="$5"
    local g_row g_num g_also g_raw g_paths g_size new_also shared merged _hp
    bd_group_can_join "$paths" "$holder" || return 1
    shared="$(po_shared "$paths" "$g_paths" | paste -sd, -)"
    if [ "$g_also" = "0" ]; then new_also="$num"; else new_also="$g_also,$num"; fi
    merged="$(printf '%s\n%s\n' "$g_paths" "$paths" | grep -v '^$' | LC_ALL=C sort -u | paste -sd'|' -)"
    # The merged paths may now overlap a queued plan the head's paths did not.
    # Recompute the fold column against the merged paths.
    local g_fold g_own="" _mk _ms
    g_fold="$(awk -F'\t' '{print $8}' <<< "$g_row")"
    [ "${g_fold#fold:}" = "$g_fold" ] || g_own="${g_fold#fold:}"
    # The combined plan closes the queued plan's issues plus every member, so
    # the target check counts the row's members after this join. A row already
    # folding into or depending on a plan refuses a join that changes that
    # answer, such as one passing PO_GROUP_CAP or reaching a second plan.
    # A dep row adds nothing to the target plan, so its cap check stays at 1.
    local _mm=$((g_size + 1)) _g_dep_only=""
    [ "${g_fold#dep:}" = "$g_fold" ] || _mm=1
    # A --pair row never folds, so a join keeps it dep-only.
    [ -z "$(bd_pair_find "$g_num" "$pairs")" ] || _g_dep_only=1
    IFS=$'\t' read -r _mk _ms <<< "$(bd_fold_target "${merged//|/$'\n'}" "$_mm" "$g_own" "$_g_dep_only")" || true
    [ "$_mk" != "held" ] && [ "$_mk" != "wait" ] || return 1
    if [ "$g_fold" != "-" ]; then
        [ "$_mk:$_ms" = "$g_fold" ] || return 1
    else
        case "$_mk" in
            fold) g_fold="fold:$_ms"; printf '%s\n' "$_ms" >> "$BD_TMP/fold_claimed.txt" ;;
            dep)  g_fold="dep:$_ms"; printf '%s\n' "$_ms" >> "$BD_TMP/dep_claimed.txt" ;;
        esac
    fi
    picked_rows="$(printf '%s' "$picked_rows" | BD_G="$g_num" BD_ALSO="$new_also" BD_COST="$cost" BD_PATHS="$merged" BD_FOLD="$g_fold" BD_TIER="$tier" \
        awk -F'\t' -v OFS='\t' '
            $1 == ENVIRON["BD_G"] { $2 = ENVIRON["BD_ALSO"]; $4 = $4 + ENVIRON["BD_COST"]; $7 = ENVIRON["BD_PATHS"]; $8 = ENVIRON["BD_FOLD"]
                if (ENVIRON["BD_TIER"] == "xhigh" || ($5 == "sonnet" && ENVIRON["BD_TIER"] != "sonnet")) $5 = ENVIRON["BD_TIER"] }
            { print }')"$'\n'
    while IFS= read -r _hp; do
        [ -n "$_hp" ] || continue
        printf '%s\t%s\n' "$_hp" "$g_num" >> "$held_file"
    done <<< "$paths"
    printf '%-5s #%-5s %-3s %-4s %s\n' "GROUP" "$num" "$rank" "$cost" "with #$g_num; shared: $shared"
}

bd_cmd_burndown() {
    # 1. Argument parsing — --pair A,B and --after <ledger> (both repeatable)
    local pairs=""   # newline-sep "A,B" strings
    local afters=""  # newline-sep ledger paths from earlier rounds of this run
    while [ $# -gt 0 ]; do
        case "$1" in
            --pair)
                if [ $# -lt 2 ]; then bd_die 2 "--pair wants A,B (two issue numbers)"; fi
                shift
                local pv="$1"
                [[ "$pv" =~ ^[0-9]+,[0-9]+$ ]] || bd_die 2 "--pair wants A,B (two issue numbers)"
                local pa="${pv%%,*}" pb="${pv##*,}"
                [ "$pa" != "$pb" ] || bd_die 2 "--pair needs two distinct issues"
                if [ -n "$pairs" ]; then
                    local ep ea eb
                    while IFS= read -r ep; do
                        [ -n "$ep" ] || continue
                        ea="${ep%%,*}"; eb="${ep##*,}"
                        if [ "$ea" = "$pa" ] || [ "$eb" = "$pa" ]; then bd_die 2 "#$pa appears in two --pair flags"; fi
                        if [ "$ea" = "$pb" ] || [ "$eb" = "$pb" ]; then bd_die 2 "#$pb appears in two --pair flags"; fi
                    done <<< "$pairs"
                fi
                pairs="${pairs}${pv}"$'\n'
                shift
                ;;
            --after)
                if [ $# -lt 2 ]; then bd_die 2 "--after wants a ledger path"; fi
                shift
                bd_check_after_ledger "$1"
                afters="${afters}${1}"$'\n'
                shift
                ;;
            *)
                bd_die 2 "unknown argument $1"
                ;;
        esac
    done

    # 2. Load data
    bd_latest_report
    bd_parse_report "$BD_REPORT"
    bd_report_since "$BD_REPORT"
    local issues_file="$BD_TMP/issues.json"
    bd_fetch_issues "$issues_file"
    BD_LIVE_UNKNOWN=0
    bd_autoclear_blocked "$issues_file"
    local inflight_file="$BD_TMP/inflight.tsv"
    touch "$inflight_file"
    bd_inflight "$inflight_file"
    local parked_file="$BD_TMP/parked.tsv"
    bd_repeat_skips > "$parked_file"
    bd_load_repo_files

    # 3. Main selection loop — P1 first, then website items, then the rest by rank
    local sorted_tsv
    sorted_tsv="$(sort -s -t$'\t' -k2,2 <<< "$BD_REPORT_TSV")"
    sorted_tsv="$(bd_website_first "$sorted_tsv" "$issues_file")"
    local used=0 done_flag=0 notreached=0
    local held_file="$BD_TMP/held.tsv"
    touch "$held_file"
    local processed_file="$BD_TMP/processed.txt"
    touch "$processed_file"
    # Queued plans already taken as a fold target; only one pick may replace each
    : > "$BD_TMP/fold_claimed.txt"
    # Queued plans a pick waits on (depends_on). A fold would remove the plan
    # and leave that pick waiting forever, so these plans only take dep.
    : > "$BD_TMP/dep_claimed.txt"
    # A live fold or dep in any ledger on disk keeps its claim, with or without --after
    local claim_files=() _cf
    for _cf in "$BD_REPORTS_DIR"/burndown-batch-*.json; do
        [ -e "$_cf" ] && claim_files+=("$_cf")
    done
    if [ "${#claim_files[@]}" -gt 0 ]; then
        jq -s -r "$BD_LIVE_DEF"' | .[] | .fold_into // empty | select(. != "")' "${claim_files[@]}" \
            >> "$BD_TMP/fold_claimed.txt" || bd_die 3 "cannot read ledgers for fold claims"
        jq -s -r "$BD_LIVE_DEF"' | .[] | .depends_on // empty | select(. != "")' "${claim_files[@]}" \
            >> "$BD_TMP/dep_claimed.txt" || bd_die 3 "cannot read ledgers for dep claims"
    fi

    # Earlier ledgers of this run (--after). A live item holds its unit and
    # paths. Closed-fixed and merged items free their unit, and so does a skip
    # with no ad-hoc route. A failed ad-hoc item (route=ad-hoc, status=skipped)
    # stays live: its work started and its dirty worktree keeps it in flight.
    # Capacity comes from item statuses, never the ledger's units_used, which
    # sums every item's cost including closed and skipped ones.
    local budget="$BD_BUDGET"
    if [ -n "$afters" ]; then
        local after_files=() _af
        while IFS= read -r _af; do
            [ -z "$_af" ] || after_files+=("$_af")
        done <<< "$afters"
        local live_def="$BD_LIVE_DEF"
        local live_cost _xn _hp _hn
        live_cost="$(jq -s "$live_def"' | map(.cost // 0) | add // 0' "${after_files[@]}")" \
            || bd_die 3 "cannot read --after ledgers"
        budget=$((BD_BUDGET - live_cost))
        [ "$budget" -ge 0 ] || budget=0
        # Every issue in the after-ledgers is excluded, whatever its status
        while IFS= read -r _xn; do
            [ -z "$_xn" ] || printf '%s\n' "$_xn" >> "$processed_file"
        done < <(jq -s -r '[.[].items[] | .issue_num, (.also_closes // [])[]] | unique[]' "${after_files[@]}")
        while IFS=$'\t' read -r _hp _hn; do
            [ -z "$_hp" ] || printf '%s\t%s\n' "$_hp" "$_hn" >> "$held_file"
        done < <(jq -s -r "$live_def"' | .[] | .issue_num as $n | (.paths // [])[] | "\(.)\t\($n)"' "${after_files[@]}")
        jq -s -r "$live_def"' | .[] | .fold_into // empty | select(. != "")' "${after_files[@]}" \
            >> "$BD_TMP/fold_claimed.txt" || bd_die 3 "cannot read --after ledgers"
        jq -s -r "$live_def"' | .[] | .depends_on // empty | select(. != "")' "${after_files[@]}" \
            >> "$BD_TMP/dep_claimed.txt" || bd_die 3 "cannot read --after ledgers"
        # Drop any --pair with an excluded member
        if [ -n "$pairs" ]; then
            local kept_pairs="" _pp
            while IFS= read -r _pp; do
                [ -n "$_pp" ] || continue
                if grep -qxF "${_pp%%,*}" "$processed_file" || grep -qxF "${_pp##*,}" "$processed_file"; then
                    continue
                fi
                kept_pairs="${kept_pairs}${_pp}"$'\n'
            done <<< "$pairs"
            pairs="$kept_pairs"
        fi
        [ "$budget" -gt 0 ] || done_flag=1
    fi
    local picked_rows=""   # accumulate for ledger items
    local skipped_rows=""  # accumulate for ledger skipped

    while IFS=$'\t' read -r num rank _rawline; do
        # Skip if already handled (second pair member)
        if grep -qxF "$num" "$processed_file" 2>/dev/null; then continue; fi
        printf '%s\n' "$num" >> "$processed_file"

        # Determine budget-remaining label
        local rem=$((budget - used))

        # Is this issue open?
        if ! bd_issue_is_open "$num" "$issues_file"; then continue; fi

        # Is this a paired issue? Find partner.
        local partner=""
        partner="$(bd_pair_find "$num" "$pairs")" || true
        local is_pair=0
        [ -z "$partner" ] || is_pair=1

        # For pairs: mark partner as processed too (will SKIP "paired with" when reached)
        if [ "$is_pair" -eq 1 ]; then
            printf '%s\n' "$partner" >> "$processed_file"
        fi

        if [ "$done_flag" -eq 1 ]; then
            notreached=$((notreached + 1))
            if [ "$is_pair" -eq 1 ]; then
                # partner also counted (but it's already in processed)
                notreached=$((notreached + 1))
            fi
            continue
        fi

        # --- Verdicts for primary candidate (and partner if pair) ---
        local skip_reason=""
        local grouped=0
        local p_skip_reason=""  # partner's skip reason

        # Check primary: skip label, then stale?
        local upd title body slabel
        upd="$(bd_issue_field "$num" "updatedAt" "$issues_file")"
        title="$(bd_issue_field "$num" "title" "$issues_file")"
        body="$(bd_issue_field "$num" "body" "$issues_file")"
        # Skip label comes first: the tag's own comment bumps updatedAt, and
        # stale-rank would otherwise mask the real reason.
        slabel="$(bd_issue_skip_label "$num" "$issues_file")"
        [ -z "$slabel" ] || skip_reason="$(bd_skip_label_reason "$num" "$slabel")"
        if [ -z "$skip_reason" ] && [ "$upd" \> "$BD_SINCE" ]; then
            skip_reason="stale-rank (updated after report; run burndown-delta + burndown-refresh)"
        fi

        # Check primary: in-flight?
        if [ -z "$skip_reason" ]; then
            local ifr=""
            ifr="$(bd_inflight_reason "$num" "$inflight_file")" || true
            [ -z "$ifr" ] || skip_reason="in-flight: $ifr"
        fi

        # Check primary: parked after repeat free-text skips (backlog#2108)?
        if [ -z "$skip_reason" ]; then
            local rsr=""
            rsr="$(bd_repeat_skip_reason "$num" "$parked_file")"
            [ -z "$rsr" ] || skip_reason="$rsr"
        fi

        # Check primary: paths?
        local paths=""
        if [ -z "$skip_reason" ]; then
            bd_paths_for "$body"
            paths="$_bd_paths"
        fi

        # Check primary: overlap?
        if [ -z "$skip_reason" ]; then
            local conflict=""
            conflict="$(bd_has_overlap "$paths" "$held_file")" || true
            if [ -n "$conflict" ]; then
                local c_path c_holder
                c_path="${conflict%%	*}"; c_holder="${conflict##*	}"
                # Price only an issue that can join: bd_cost_for is a paid call.
                local cost=1 can_join=0
                if [ "$is_pair" -eq 0 ] && [ "$((used + 1))" -le "$budget" ] &&
                   bd_group_can_join "$paths" "$c_holder"; then
                    can_join=1
                    bd_cost_for "$title" "$body"
                    cost="$_bd_cost"
                fi
                if [ "$can_join" -eq 1 ] && [ "$((used + cost))" -le "$budget" ] &&
                   bd_group_try "$num" "$paths" "$c_holder" "$cost" "$_bd_tier"; then
                    grouped=1
                    used=$((used + cost))
                else
                    skip_reason="overlap with #$c_holder on $c_path"
                fi
            fi
        fi

        # A grouped issue rides the group row; it never gets its own pick.
        if [ "$grouped" -eq 1 ]; then
            [ "$used" -lt "$budget" ] || done_flag=1
            continue
        fi

        # Pair partner checks (if applicable)
        if [ "$is_pair" -eq 1 ] && [ -z "$p_skip_reason" ]; then
            # Is partner ranked and open?
            if ! awk -F'\t' -v n="$partner" '$1==n{found=1;exit} END{exit !found}' <<< "$BD_REPORT_TSV" ||
               ! bd_issue_is_open "$partner" "$issues_file"; then
                p_skip_reason="pair: #$partner not an open ranked issue"
                skip_reason="$p_skip_reason"
            else
                local p_upd p_title p_body
                p_upd="$(bd_issue_field "$partner" "updatedAt" "$issues_file")"
                p_title="$(bd_issue_field "$partner" "title" "$issues_file")"
                p_body="$(bd_issue_field "$partner" "body" "$issues_file")"
                local p_slabel
                p_slabel="$(bd_issue_skip_label "$partner" "$issues_file")"
                [ -z "$p_slabel" ] || \
                    p_skip_reason="pair: #$partner $(bd_skip_label_reason "$partner" "$p_slabel")"
                if [ -z "$p_skip_reason" ] && [ "$p_upd" \> "$BD_SINCE" ]; then
                    p_skip_reason="pair: #$partner stale-rank"
                fi
                if [ -z "$p_skip_reason" ]; then
                    local p_ifr=""
                    p_ifr="$(bd_inflight_reason "$partner" "$inflight_file")" || true
                    [ -z "$p_ifr" ] || p_skip_reason="pair: #$partner in-flight: $p_ifr"
                fi
                if [ -z "$p_skip_reason" ]; then
                    local p_rsr=""
                    p_rsr="$(bd_repeat_skip_reason "$partner" "$parked_file")"
                    [ -z "$p_rsr" ] || p_skip_reason="pair: #$partner $p_rsr"
                fi
                if [ -z "$p_skip_reason" ]; then
                    bd_paths_for "$p_body"
                    local p_paths="$_bd_paths"
                fi
                if [ -z "$p_skip_reason" ]; then
                    local p_conflict=""
                    p_conflict="$(bd_has_overlap "$p_paths" "$held_file")" || true
                    if [ -n "$p_conflict" ]; then
                        local pc_path pc_holder
                        pc_path="${p_conflict%%	*}"; pc_holder="${p_conflict##*	}"
                        p_skip_reason="pair: #$partner overlap with #$pc_holder on $pc_path"
                    fi
                fi
                if [ -n "$p_skip_reason" ]; then skip_reason="$p_skip_reason"; fi
            fi
        fi

        # Handle skip
        if [ -n "$skip_reason" ]; then
            printf '%-5s #%-5s %-3s %-4s %s\n' "SKIP" "$num" "$rank" "" "$skip_reason"
            skipped_rows="${skipped_rows}${num}	${skip_reason}"$'\n'
            if [ "$is_pair" -eq 1 ]; then
                local p_rank_skip
                p_rank_skip="$(awk -F'\t' -v n="$partner" '$1==n{print $2;exit}' <<< "$BD_REPORT_TSV")"
                printf '%-5s #%-5s %-3s %-4s %s\n' "SKIP" "$partner" "${p_rank_skip:-?}" "" "pair: with #$num"
                skipped_rows="${skipped_rows}${partner}	pair: with #${num}"$'\n'
            fi
            continue
        fi

        # Compute cost (pair = max of both costs)
        bd_cost_for "$title" "$body"
        local cost="$_bd_cost" tier="$_bd_tier"
        if [ "$is_pair" -eq 1 ]; then
            bd_cost_for "$p_title" "$p_body"
            [ "$_bd_cost" -le "$cost" ] || cost="$_bd_cost"
            [ "$_bd_cost" -le 1 ] || tier="$_bd_tier"
        fi

        # Budget check — continue (not break) so later 1-unit items can fit
        if [ "$((used + cost))" -gt "$budget" ]; then
            printf '%-5s #%-5s %-3s %-4s %s\n' "SKIP" "$num" "$rank" "$cost" \
                "over budget (cost $cost, $rem left)"
            skipped_rows="${skipped_rows}${num}	over budget (cost $cost, $rem left)"$'\n'
            if [ "$is_pair" -eq 1 ]; then
                local p_rank_budget
                p_rank_budget="$(awk -F'\t' -v n="$partner" '$1==n{print $2;exit}' <<< "$BD_REPORT_TSV")"
                printf '%-5s #%-5s %-3s %-4s %s\n' "SKIP" "$partner" "${p_rank_budget:-?}" "" "pair: with #$num (over budget)"
                skipped_rows="${skipped_rows}${partner}	pair: with #${num} (over budget)"$'\n'
            fi
            continue
        fi

        # Fold target: a queued plan this issue overlaps. fold:<slug> when the
        # plan has not started, dep:<slug> when it has, `-` for none. A pair
        # never folds but still takes dep: against a started plan.
        local fold_col="-" fold_note="" _ft_kind="" _ft_slug="" _ft_paths="$paths" _ft_dep_only=""
        if [ "$is_pair" -eq 1 ]; then
            _ft_paths="$(printf '%s\n%s\n' "$paths" "${p_paths:-}" | grep -v '^$' | LC_ALL=C sort -u)" || _ft_paths=""
            _ft_dep_only=1
        fi
        IFS=$'\t' read -r _ft_kind _ft_slug <<< "$(bd_fold_target "$_ft_paths" 1 "" "$_ft_dep_only")" || true
        if [ "$_ft_kind" = "held" ] || [ "$_ft_kind" = "wait" ]; then
            local held_reason="overlap with queued plan $_ft_slug (claimed by a live fold)"
            [ "$_ft_kind" = "held" ] || held_reason="overlap with several queued plans, first $_ft_slug (one fold or dep slot)"
            printf '%-5s #%-5s %-3s %-4s %s\n' "SKIP" "$num" "$rank" "" "$held_reason"
            skipped_rows="${skipped_rows}${num}	${held_reason}"$'\n'
            if [ "$is_pair" -eq 1 ]; then
                local p_rank_held
                p_rank_held="$(awk -F'\t' -v n="$partner" '$1==n{print $2;exit}' <<< "$BD_REPORT_TSV")"
                printf '%-5s #%-5s %-3s %-4s %s\n' "SKIP" "$partner" "${p_rank_held:-?}" "" "pair: with #$num"
                skipped_rows="${skipped_rows}${partner}	pair: with #${num}"$'\n'
            fi
            continue
        fi
        case "$_ft_kind" in
            fold) fold_col="fold:$_ft_slug"; fold_note=" fold-into $_ft_slug"
                  printf '%s\n' "$_ft_slug" >> "$BD_TMP/fold_claimed.txt" ;;
            dep)  fold_col="dep:$_ft_slug";  fold_note=" depends-on $_ft_slug"
                  printf '%s\n' "$_ft_slug" >> "$BD_TMP/dep_claimed.txt" ;;
        esac

        # PICK
        printf '%-5s #%-5s %-3s %-4s %s\n' "PICK" "$num" "$rank" "$cost" \
            "tier=${tier}${partner:+ +#$partner}${fold_note}"
        if [ "$is_pair" -eq 1 ]; then
            local p_rank
            p_rank="$(awk -F'\t' -v n="$partner" '$1==n{print $2;exit}' <<< "$BD_REPORT_TSV")"
            printf '%-5s #%-5s %-3s %-4s %s\n' "SKIP" "$partner" "${p_rank:-?}" "" "paired with #$num"
        fi
        used=$((used + cost))
        # Add paths to held set (path<TAB>issue_num)
        if [ -n "$paths" ]; then
            while IFS= read -r _hp; do
                [ -n "$_hp" ] || continue
                printf '%s\t%s\n' "$_hp" "$num" >> "$held_file"
            done <<< "$paths"
        fi
        if [ "$is_pair" -eq 1 ] && [ -n "${p_paths:-}" ]; then
            while IFS= read -r _hp; do
                [ -n "$_hp" ] || continue
                printf '%s\t%s\n' "$_hp" "$partner" >> "$held_file"
            done <<< "$p_paths"
        fi
        # Accumulate for picked.tsv (Phase 4); use 0 as sentinel for no partner
        # (consecutive TABs collapse under IFS=$'\t', so empty field must be avoided)
        local also_c="${partner:-0}"
        local all_paths="${paths}"
        if [ "$is_pair" -eq 1 ] && [ -n "${p_paths:-}" ]; then
            all_paths="$(printf '%s\n%s' "$paths" "${p_paths}" | sort -u)"
        fi
        # `-` stands in for an empty paths column: tab is IFS whitespace, so an
        # empty field would collapse and shift fold_col left.
        local paths_col="${all_paths//$'\n'/|}"
        [ -n "$paths_col" ] || paths_col="-"
        picked_rows="${picked_rows}${num}	${also_c}	${rank}	${cost}	${tier}	${title}	${paths_col}	${fold_col}"$'\n'

        [ "$used" -lt "$budget" ] || done_flag=1
    done <<< "$sorted_tsv"

    # Unranked open issues
    jq -r '.[].number' "$issues_file" | while IFS= read -r unum; do
        if ! grep -qxF "$unum" "$processed_file" 2>/dev/null; then
            local urank
            urank="$(awk -F'\t' -v n="$unum" '$1==n{print $2;exit}' <<< "$BD_REPORT_TSV")"
            if [ -z "$urank" ]; then
                local ulabel
                ulabel="$(bd_issue_skip_label "$unum" "$issues_file")"
                if [ -n "$ulabel" ]; then
                    printf '%-5s #%-5s %-3s %-4s %s\n' "SKIP" "$unum" "" "" \
                        "$(bd_skip_label_reason "$unum" "$ulabel")"
                else
                    printf '%-5s #%-5s %-3s %-4s %s\n' "SKIP" "$unum" "" "" \
                        "unranked (run burndown-delta + burndown-refresh)"
                fi
            fi
        fi
    done

    printf 'units: %d/%d\n' "$used" "$budget"
    [ "$notreached" -eq 0 ] || printf 'not reached: %d candidate(s)\n' "$notreached"

    printf '%s' "$picked_rows" > "$BD_TMP/picked.tsv"

    if [ "$used" -eq 0 ]; then
        printf 'LEDGER: none\n'
        [ "$BD_LIVE_UNKNOWN" -eq 0 ] || return 1
        # Empty-backlog sentinel: bin/burndown-loop exports a batch-scoped
        # path and treats a batch as empty only when this file exists. First
        # selection round only (no --after); unset or empty var = no-op.
        if [ -n "${IBL5_BURNDOWN_EMPTY_SENTINEL:-}" ] && [ -z "$afters" ]; then
            printf 'LEDGER: none\n' > "$IBL5_BURNDOWN_EMPTY_SENTINEL" 2>/dev/null \
                || printf 'burndown: cannot write empty sentinel %s\n' "$IBL5_BURNDOWN_EMPTY_SENTINEL" >&2
        fi
        return 0
    fi

    # Build items JSON array
    local items_json=""
    while IFS=$'\t' read -r _n _ac _rk _co _ti _tl _ps _fd; do
        [ -n "$_n" ] || continue
        [ "$_ps" != "-" ] || _ps=""
        local _fi="" _dp=""
        case "${_fd:--}" in
            fold:*) _fi="${_fd#fold:}" ;;
            dep:*)  _dp="${_fd#dep:}" ;;
        esac
        local _ac_arr="[]"
        [ "$_ac" = "0" ] || _ac_arr="[$_ac]"
        local _ps_arr
        _ps_arr="$(printf '%s\n' "${_ps//|/$'\n'}" | \
            jq -Rsc 'split("\n") | map(select(. != ""))')"
        items_json="${items_json}$(jq -n \
            --argjson n "$_n" --argjson ac "$_ac_arr" --arg tl "$_tl" \
            --arg rk "$_rk" --arg ti "$_ti" --argjson co "$_co" --argjson ps "$_ps_arr" \
            --arg 'fi' "$_fi" --arg dp "$_dp" \
            '{issue_num:$n,also_closes:$ac,issue_title:$tl,rank:$rk,tier:$ti,cost:$co,paths:$ps,route:"",slug:"",pr_url:"",status:"picked",fold_into:$fi,depends_on:$dp}')"$'\n'
    done <<< "$picked_rows"
    local items_arr
    items_arr="$(printf '%s' "$items_json" | jq -sc '.')"

    # Build skipped JSON array
    local skipped_arr="[]"
    if [ -n "$skipped_rows" ]; then
        local skipped_json=""
        while IFS=$'\t' read -r _sn _sr; do
            [ -n "$_sn" ] || continue
            skipped_json="${skipped_json}$(jq -n \
                --argjson n "$_sn" --arg r "$_sr" '{issue_num:$n,reason:$r}')"$'\n'
        done <<< "$skipped_rows"
        [ -z "$skipped_json" ] || \
            skipped_arr="$(printf '%s' "$skipped_json" | jq -sc '.')"
    fi

    local created ledger_base
    created="$(date +%Y-%m-%dT%H:%M:%S)"
    ledger_base="$(date +%Y%m%dT%H%M%S)"
    local ledger_path="$BD_REPORTS_DIR/burndown-batch-${ledger_base}.json"
    [ ! -e "$ledger_path" ] || bd_die 3 "ledger $ledger_path exists; refusing to overwrite"

    local after_json="[]"
    if [ -n "$afters" ]; then
        after_json="$(printf '%s' "$afters" | jq -Rsc 'split("\n") | map(select(. != ""))')"
    fi
    local doc_json
    doc_json="$(jq -n \
        --argjson schema 1 \
        --arg created "$created" \
        --arg report "$BD_REPORT" \
        --argjson budget "$budget" \
        --argjson after "$after_json" \
        --argjson used "$used" \
        --argjson items "$items_arr" \
        --argjson skipped "$skipped_arr" \
        '{schema:$schema,created:$created,report:$report,budget:$budget,after:$after,units_used:$used,items:$items,skipped:$skipped}')"

    local tmp_path="${ledger_path}.tmp.$$"
    printf '%s\n' "$doc_json" > "$tmp_path"
    if ! jq -e '.items | length > 0' "$tmp_path" >/dev/null 2>&1; then
        rm -f "$tmp_path"
        bd_die 3 "ledger read-back failed for $ledger_path"
    fi
    mv "$tmp_path" "$ledger_path"
    printf 'LEDGER: %s\n' "$ledger_path"
    [ "$BD_LIVE_UNKNOWN" -eq 0 ] || return 1
}

# bd_delta_numbers <issues_file> — sets _bd_delta_nums array
# Requires: BD_RANKED_NUMS, BD_SINCE (from bd_parse_report + bd_report_since)
bd_delta_numbers() {
    local issues_file="$1"
    local ranked_json
    ranked_json="$(printf '[%s]' "$(IFS=,; printf '%s' "${BD_RANKED_NUMS[*]:-}")")"
    _bd_delta_nums=()
    while IFS= read -r _n; do
        [ -n "$_n" ] || continue
        _bd_delta_nums+=("$_n")
    done < <(jq -r --arg since "$BD_SINCE" --argjson ranked "$ranked_json" \
        --argjson skip "$BD_SKIP_LABELS_JSON" \
        'def skiplabeled($s): any((.labels // [])[]; .name as $l | any($s[]; . == $l));
         [.[] | select((.updatedAt > $since or ([.number] | inside($ranked) | not))
                       and (skiplabeled($skip) | not))]
         | sort_by(.number) | .[].number' \
        "$issues_file")
}

# bd_record_apply <ledger> <issue_num> <patch-json>
# Apply a JSON patch to one ledger item, recompute units_used, and write atomically.
bd_record_apply() {
    local ledger="$1" issue_num="$2" patch="$3"
    local updated
    updated="$(jq --argjson n "$issue_num" --argjson patch "$patch" \
        '.items = [.items[] | if .issue_num == $n then . + $patch else . end]' \
        "$ledger")"
    updated="$(jq '.units_used = ([.items[].cost] | add // 0)' <<< "$updated")"
    local tmp_path="${ledger}.tmp.$$"
    printf '%s\n' "$updated" > "$tmp_path"
    if ! jq -e '.items | type=="array"' "$tmp_path" >/dev/null 2>&1; then
        rm -f "$tmp_path"
        bd_die 3 "record read-back failed for $ledger"
    fi
    mv "$tmp_path" "$ledger"
}

# bd_blocked_comment_body <n>: the blocked-skip comment body. bd_last_blocked_marker
# anchors its regex to this exact shape, so change both together.
bd_blocked_comment_body() {
    printf 'Skipped by /burndown: blocked on %s#%s. The blocked label clears itself once that PR merges or closes.\n\n<!-- burndown-blocked-by: %s -->' \
        "$BD_CODE_REPO" "$1" "$1"
}

# bd_out_of_repo_comment_body: the out-of-repo skip comment body. The reader in
# bd_apply_skip_label anchors its regex to this exact shape, so change both together.
bd_out_of_repo_comment_body() {
    printf 'Skipped by /burndown: the target files live outside the IBL5 repo, so no PR can change them. Remove the out-of-repo label if that changes.\n\n<!-- burndown-out-of-repo -->'
}

# bd_last_blocked_marker <comments-json> — print N from the last blocked-skip
# comment, or nothing. The whole body must match bd_blocked_comment_body. One
# trailing claude-attribution footer line is dropped first, because the gh hook
# adds it to every comment. bd_apply_skip_label drops the same footer.
bd_last_blocked_marker() {
    jq -r '[.comments[]? | select(.authorAssociation == "OWNER" or .authorAssociation == "MEMBER" or .authorAssociation == "COLLABORATOR" or .author.login == "github-actions") | (.body // "") | sub("\\s*<!-- claude-attribution --><sub>[^\\n]*</sub>\\s*\\z"; "") | capture("\\ASkipped by /burndown: blocked on [^\\n]+\\r?\\n\\r?\\n<!-- burndown-blocked-by: (?<n>[0-9]+) -->\\s*\\z") | .n] | last // empty' <<< "$1"
}

# bd_apply_skip_label <issue> <reason> [<blocked_by>] — create the label
# idempotently, tag the issue, and post one reason comment unless an equivalent
# marker is already there. Every gh failure is a fail-closed exit 3.
bd_apply_skip_label() {
    local n="$1" reason="$2" blocked_by="${3:-}" color desc
    if [ "$reason" = "$BD_LABEL_BLOCKED" ]; then
        color="B60205"; desc="burndown skips this: waiting on an open PR"
    else
        color="BFD4F2"; desc="burndown skips this: target lives outside the repo"
    fi
    "$GH" label create "$reason" --repo "$REPO" --force --color "$color" \
        --description "$desc" >/dev/null 2>&1 \
        || bd_die 3 "gh label create $reason failed"
    "$GH" issue edit "$n" --repo "$REPO" --add-label "$reason" >/dev/null 2>&1 \
        || bd_die 3 "gh issue edit #$n --add-label $reason failed"
    local comments
    comments="$("$GH" issue view "$n" --repo "$REPO" --json comments 2>/dev/null)" \
        || bd_die 3 "gh issue view #$n --json comments failed"
    jq -e '.comments | type=="array"' <<< "$comments" >/dev/null 2>&1 \
        || bd_die 3 "gh issue view #$n returned no comments array"
    local present=0
    if [ "$reason" = "$BD_LABEL_BLOCKED" ]; then
        [ "$(bd_last_blocked_marker "$comments")" != "$blocked_by" ] || present=1
    else
        jq -e 'any(.comments[]?; (.authorAssociation == "OWNER" or .authorAssociation == "MEMBER" or .authorAssociation == "COLLABORATOR" or .author.login == "github-actions") and ((.body // "") | sub("\\s*<!-- claude-attribution --><sub>[^\\n]*</sub>\\s*\\z"; "") | test("\\ASkipped by /burndown: the target files live outside the IBL5 repo[^\\n]*\\r?\\n\\r?\\n<!-- burndown-out-of-repo -->\\s*\\z")))' \
            <<< "$comments" >/dev/null 2>&1 && present=1
    fi
    if [ "$present" -eq 0 ]; then
        local body
        if [ "$reason" = "$BD_LABEL_BLOCKED" ]; then
            body="$(bd_blocked_comment_body "$blocked_by")"
        else
            body="$(bd_out_of_repo_comment_body)"
        fi
        "$GH" issue comment "$n" --repo "$REPO" --body "$body" >/dev/null 2>&1 \
            || bd_die 3 "gh issue comment #$n failed"
        printf 'tagged #%s: %s (comment posted)\n' "$n" "$reason"
    else
        printf 'tagged #%s: %s (comment already present)\n' "$n" "$reason"
    fi
}

# bd_cmd_tag <issue> reason=<blocked|out-of-repo> [blocked_by=<N>] — tag an
# issue with no ledger involved (backfill, or items outside any batch).
bd_cmd_tag() {
    [ $# -ge 1 ] || bd_die 2 "burndown-tag wants <issue> reason=<blocked|out-of-repo> [blocked_by=<PR>]"
    local issue_num="$1"; shift
    [[ "$issue_num" =~ ^[1-9][0-9]*$ ]] || bd_die 2 "burndown-tag: issue must be a number, got $issue_num"
    local kv reason="" blocked_by=""
    while [ $# -gt 0 ]; do
        kv="$1"; shift
        local k="${kv%%=*}" v="${kv#*=}"
        case "$k" in
            reason)
                [[ "$v" =~ ^(blocked|out-of-repo)$ ]] \
                    || bd_die 2 "reason=$v rejected: must be blocked or out-of-repo"
                reason="$v" ;;
            blocked_by)
                [[ "$v" =~ ^[1-9][0-9]{0,6}$ ]] \
                    || bd_die 2 "blocked_by=$v rejected: must be a PR number"
                blocked_by="$v" ;;
            *)
                bd_die 2 "$k=$v rejected: unknown key $k" ;;
        esac
    done
    [ -n "$reason" ] || bd_die 2 "burndown-tag wants reason="
    bd_validate_skip_args "$reason" "$blocked_by"
    bd_apply_skip_label "$issue_num" "$reason" "$blocked_by"
}

# bd_validate_skip_args <reason> <blocked_by> — cross-field rules shared by
# burndown-record and burndown-tag; dies 2 on violation.
bd_validate_skip_args() {
    local reason="$1" blocked_by="$2"
    if [ "$reason" = "$BD_LABEL_BLOCKED" ] && [ -z "$blocked_by" ]; then
        bd_die 2 "reason=blocked requires blocked_by=<PR>"
    fi
    if [ -n "$blocked_by" ] && [ "$reason" != "$BD_LABEL_BLOCKED" ]; then
        bd_die 2 "blocked_by requires reason=blocked"
    fi
}

# bd_check_after_ledger <path> — one --after ledger: absent → 2, malformed → 3
bd_check_after_ledger() {
    [ -f "$1" ] || bd_die 2 "--after ledger $1 does not exist"
    jq -e '.items | type == "array"' "$1" >/dev/null 2>&1 || \
        bd_die 3 "malformed ledger $(basename "$1")"
}

bd_cmd_record() {
    if [ $# -lt 3 ]; then
        bd_die 2 "burndown-record wants <ledger> <issue> key=value..."
    fi
    local ledger="$1" issue_num="$2"; shift 2
    { [ -f "$ledger" ] && jq -e '.items | type=="array"' "$ledger" >/dev/null 2>&1; } \
        || bd_die 3 "malformed or missing ledger $ledger"
    jq -e --argjson n "$issue_num" 'any(.items[]; .issue_num == $n)' "$ledger" \
        >/dev/null 2>&1 || bd_die 2 "no item #$issue_num in $ledger"

    local kv route="" slug="" status="" pr_url="" reason="" blocked_by="" why="" applied_keys=""
    while [ $# -gt 0 ]; do
        kv="$1"; shift
        local k="${kv%%=*}" v="${kv#*=}"
        case "$k" in
            route)
                [[ "$v" =~ ^(ad-hoc|plan)$ ]] \
                    || bd_die 2 "route=$v rejected: must be ad-hoc or plan"
                route="$v" ;;
            slug)
                [[ "$v" =~ ^[a-z0-9][a-z0-9-]{0,62}$ ]] \
                    || bd_die 2 "slug=$v rejected: must match ^[a-z0-9][a-z0-9-]{0,62}\$"
                jq -e --arg s "$v" --argjson n "$issue_num" \
                    'any(.items[]; .slug == $s and .issue_num != $n)' \
                    "$ledger" >/dev/null 2>&1 \
                    && bd_die 2 "slug=$v rejected: already used by another item"
                slug="$v" ;;
            status)
                [[ "$v" =~ ^(picked|queued|shipped|merged|closed-fixed|skipped)$ ]] \
                    || bd_die 2 "status=$v rejected: not an allowed status"
                status="$v" ;;
            pr_url)
                [[ "$v" =~ $PR_URL_EXACT_RE ]] \
                    || bd_die 2 "pr_url=$v rejected: must match PR URL pattern"
                pr_url="$v" ;;
            reason)
                [[ "$v" =~ ^(blocked|out-of-repo)$ ]] \
                    || bd_die 2 "reason=$v rejected: must be blocked or out-of-repo"
                reason="$v" ;;
            blocked_by)
                [[ "$v" =~ ^[1-9][0-9]{0,6}$ ]] \
                    || bd_die 2 "blocked_by=$v rejected: must be a PR number"
                blocked_by="$v" ;;
            why)
                { [ -n "$v" ] && [ "${#v}" -le 200 ] && [[ "$v" != *[[:cntrl:]]* ]]; } \
                    || bd_die 2 "why= rejected: must be non-empty single-line text of at most 200 chars"
                why="$v" ;;
            *)
                bd_die 2 "$k=$v rejected: unknown key $k" ;;
        esac
        applied_keys="${applied_keys} ${kv}"
    done
    bd_validate_skip_args "$reason" "$blocked_by"
    [ -z "$why" ] || [ -z "$reason" ] \
        || bd_die 2 "why= and reason= are exclusive: reason= writes its own skip text"

    # Build patch object
    local patch="{}"
    [ -z "$route" ]   || patch="$(jq -n --argjson p "$patch" --arg v "$route"   '$p+{route:$v}')"
    [ -z "$slug" ]    || patch="$(jq -n --argjson p "$patch" --arg v "$slug"    '$p+{slug:$v}')"
    [ -z "$status" ]  || patch="$(jq -n --argjson p "$patch" --arg v "$status"  '$p+{status:$v}')"
    [ -z "$pr_url" ]  || patch="$(jq -n --argjson p "$patch" --arg v "$pr_url"  '$p+{pr_url:$v}')"
    [ -z "$reason" ]  || patch="$(jq -n --argjson p "$patch" --arg v "$reason"  '$p+{skip_label:$v}')"
    [ -z "$blocked_by" ] || patch="$(jq -n --argjson p "$patch" --argjson v "$blocked_by" '$p+{blocked_by:$v}')"
    local reason_text=""
    if [ "$reason" = "$BD_LABEL_BLOCKED" ]; then
        reason_text="skip-label: blocked (PR #$blocked_by)"
    elif [ -n "$reason" ]; then
        reason_text="skip-label: $reason"
    else
        reason_text="$why"
    fi
    [ -z "$reason_text" ] || patch="$(jq -n --argjson p "$patch" --arg v "$reason_text" '$p+{reason:$v}')"

    # Cross-field rules (preview the patched item without writing)
    local preview_item new_status new_route
    preview_item="$(jq --argjson n "$issue_num" --argjson patch "$patch" \
        '.items[] | select(.issue_num==$n) | . + $patch' "$ledger")"
    new_status="$(jq -r '.status' <<< "$preview_item")"
    new_route="$(jq -r '.route' <<< "$preview_item")"
    [ "$new_status" != "queued" ] || [ "$new_route" = "plan" ] \
        || bd_die 2 "status=queued requires route=plan"
    [ "$new_status" != "shipped" ] || [ "$new_route" = "ad-hoc" ] \
        || bd_die 2 "status=shipped requires route=ad-hoc"
    [ -z "$reason" ] || [ "$new_status" = "skipped" ] || bd_die 2 "reason requires status=skipped"
    [ -z "$why" ] || [ "$new_status" = "skipped" ] || bd_die 2 "why requires status=skipped"
    if [ "$status" = "skipped" ] \
        && [ -z "$(jq -r '.reason // ""' <<< "$preview_item")" ]; then
        bd_die 2 "status=skipped needs a reason: pass why=<text> (or reason=blocked|out-of-repo)"
    fi
    if [ "$new_status" = "closed-fixed" ]; then
        patch="$(jq -n --argjson p "$patch" '$p+{cost:0}')"
    fi
    if [ "$new_status" = "skipped" ] && [ "$new_route" != "ad-hoc" ]; then
        patch="$(jq -n --argjson p "$patch" '$p+{cost:0}')"
    fi

    bd_record_apply "$ledger" "$issue_num" "$patch"
    printf 'recorded #%s:%s\n' "$issue_num" "$applied_keys"
    [ -z "$reason" ] || bd_apply_skip_label "$issue_num" "$reason" "$blocked_by"
}

# bd_arch_for_tier <tier> — ledger .tier → the /plan Step 3 architect def
bd_arch_for_tier() {
    case "$1" in
        xhigh)  echo "plan-architect-xhigh" ;;
        sonnet) echo "plan-architect-sonnet" ;;
        *)      echo "plan-architect" ;;
    esac
}

# bd_check_item_slug <ledger> <issue> <slug> — the argument checks burndown-prompt
# and burndown-fire share. Dies 3 on a bad ledger, 2 on a bad issue or slug.
bd_check_item_slug() {
    local ledger="$1" issue_num="$2" slug="$3"
    { [ -f "$ledger" ] && jq -e '.items | type=="array"' "$ledger" >/dev/null 2>&1; } \
        || bd_die 3 "malformed or missing ledger $ledger"
    [[ "$issue_num" =~ ^[0-9]+$ ]] || bd_die 2 "issue $issue_num is not a number"
    jq -e --argjson n "$issue_num" 'any(.items[]; .issue_num == $n)' "$ledger" \
        >/dev/null 2>&1 || bd_die 2 "no item #$issue_num in $ledger"
    [[ "$slug" =~ ^[a-z0-9][a-z0-9-]{0,62}$ ]] \
        || bd_die 2 "slug=$slug rejected: must match ^[a-z0-9][a-z0-9-]{0,62}\$"
}

bd_cmd_prompt() {
    [ $# -ge 3 ] || bd_die 2 "burndown-prompt wants <ledger> <issue> <slug> [--after <ledger>]... [--evidence <file>]"
    local ledger="$1" issue_num="$2" slug="$3"; shift 3
    bd_check_item_slug "$ledger" "$issue_num" "$slug"
    local ledgers=("$ledger") evidence=""
    while [ $# -gt 0 ]; do
        case "$1" in
            --after)
                [ $# -ge 2 ] || bd_die 2 "--after wants a ledger path"
                bd_check_after_ledger "$2"; ledgers+=("$2"); shift 2 ;;
            --evidence)
                [ $# -ge 2 ] || bd_die 2 "--evidence wants a file path"
                [ -f "$2" ] || bd_die 2 "--evidence file $2 does not exist"
                evidence="$2"; shift 2 ;;
            *) bd_die 2 "unknown argument $1" ;;
        esac
    done
    local item title arch pointers held closes
    item="$(jq -c --argjson n "$issue_num" '[.items[] | select(.issue_num == $n)][0]' "$ledger")" \
        || bd_die 3 "cannot read $ledger"
    title="$(jq -r '.issue_title // ""' <<< "$item")"
    arch="$(bd_arch_for_tier "$(jq -r '.tier // "default"' <<< "$item")")"
    pointers="$(jq -r '(.paths // [])[] | "- `\(.)`: file the issue cites (path ref recorded at selection)."' <<< "$item")"
    held="$(jq -s -r --argjson n "$issue_num" "$BD_LIVE_DEF"' | [.[] | select(.issue_num != $n) | (.paths // [])[]] | unique | map("`" + . + "`") | join(", ")' "${ledgers[@]}")" \
        || bd_die 3 "cannot read ledgers"
    closes="$(jq -r '[.issue_num] + (.also_closes // []) | map("`closes a-jay85/IBL5-backlog#\(.)`") | join(" and ")' <<< "$item")"

    printf '/plan Resolve a-jay85/IBL5-backlog#%s (%s). Read the issue first with `gh issue view %s -R a-jay85/IBL5-backlog`.\n\n' "$issue_num" "$title" "$issue_num"
    printf -- '- Branch slug: `%s`. Base: `master`.\n- Step 3 MUST route to %s.\n' "$slug" "$arch"
    if [ -n "$pointers" ]; then printf '\n## Exploration pointers\n%s\n' "$pointers"; fi
    if [ -n "$evidence" ] && grep -q '[^[:space:]]' "$evidence"; then
        printf '\n## Liveness evidence\n'; cat "$evidence"; printf '\n'
    fi
    local fold_into depends_on
    fold_into="$(jq -r '.fold_into // ""' <<< "$item")"
    depends_on="$(jq -r '.depends_on // ""' <<< "$item")"
    if [ -n "$fold_into" ]; then
        printf '\n## Fold into a queued plan\n'
        printf -- '- Reference plan: `~/claude-plans/%s.md`. It is queued and unstarted. Plan this issue and the reference plan'"'"'s issues together, under the branch slug above.\n' "$fold_into"
        printf -- '- Copy every `closes` and `refs` line of the reference plan'"'"'s `## Backlog issues` into this plan'"'"'s `## Backlog issues`.\n'
        printf -- '- Carry every phase and task of the reference plan into this plan, including work that names no backlog issue. This plan takes its queue slot, so work left out drops from the queue.\n'
        printf -- '- Copy every `depends_on` entry in the reference plan'"'"'s line-1 frontmatter into this plan'"'"'s line-1 frontmatter field depends_on (read by bin/lib/plan-depends-on), so this plan still waits for what the reference plan waited for.\n'
        printf -- '- Put the line `<!-- supersedes-queued: %s -->` in this plan'"'"'s body, alone on its line, so `bin/automouse/queue add` hands this plan the reference plan'"'"'s queue slot.\n' "$fold_into"
    elif [ -n "$depends_on" ]; then
        printf '\n## Wait for a queued plan\n'
        printf -- '- The queued plan %s cannot take a fold (it has started, has dependents, differs in review hold, lists no backlog issues, or is at the group cap), so it keeps its queue entry. Give this plan the line-1 frontmatter field depends_on: %s, read by bin/lib/plan-depends-on.\n' "$depends_on" "$depends_on"
    fi
    local member_reads
    member_reads="$(jq -r '(.also_closes // [])[] | "- Read grouped issue #\(.) with `gh issue view \(.) -R a-jay85/IBL5-backlog`."' <<< "$item")"
    if [ -n "$member_reads" ]; then
        printf '\n## Grouped issues\n%s\n' "$member_reads"
        printf -- '- A group can share only files, so one fix may not resolve every member. Verify each member'"'"'s premise on its own and plan its fix.\n'
        printf -- '- List a member this plan does not resolve as `refs a-jay85/IBL5-backlog#<n>` in `## Backlog issues`, in place of its closing line.\n'
    fi
    printf '\n## Hard constraints\n'
    printf -- "- Verify the issue's premise with a real scan or run before designing.\n"
    printf -- '- Resolve migration numbers at implement time.\n- Base on master.\n'
    if [ -n "$held" ]; then
        printf -- '- Do not touch these files held by other batch items: %s.\n' "$held"
    else
        printf -- '- No other batch item holds files.\n'
    fi
    printf -- '- Emit `## Backlog issues` with %s.\n' "$closes"
    printf -- '- A parser or gate change carries a corpus diff in its verification.\n'
}

# bd_fire_declared <prompt> — the architect def bin/plan-now's tier gate reads:
# the first plan-architect token on the first line containing "MUST route to".
bd_fire_declared() {
    local line
    line="$(grep -m1 'MUST route to' "$1" 2>/dev/null || true)"
    grep -oE 'plan-architect(-xhigh|-sonnet)?' <<< "$line" | head -1 || true
}

# bd_fire_retarget <prompt> — rewrite the first exact Step 3 directive line to
# plan-architect through a same-dir temp file. Returns 1 when no such line exists.
bd_fire_retarget() {
    local f="$1" tmp line hit=0
    local re='^- Step 3 MUST route to plan-architect(-xhigh|-sonnet)?\.$'
    tmp="$(mktemp "$(dirname "$f")/.bd-retarget.XXXXXX")" || return 1
    while IFS= read -r line || [ -n "$line" ]; do
        if [ "$hit" -eq 0 ] && [[ "$line" =~ $re ]]; then
            printf '%s\n' '- Step 3 MUST route to plan-architect.'
            hit=1
        else
            printf '%s\n' "$line"
        fi
    done < "$f" > "$tmp"
    if [ "$hit" -ne 1 ]; then rm -f "$tmp"; return 1; fi
    mv "$tmp" "$f"
}

# bd_cmd_fire <ledger> <issue> <slug> <prompt> — fire a burndown prompt through
# bin/plan-now and record the item. On exit 4 (tier gate mismatch) retarget the
# directive to plan-architect and refire once with --tier-ok. Never refires twice,
# and never passes --tier-ok to a prompt bin/plan-now would read as plan-architect-xhigh.
bd_cmd_fire() {
    local a
    for a in "$@"; do
        case "$a" in -*) bd_die 2 "burndown-fire: unknown flag $a" ;; esac
    done
    [ $# -eq 4 ] || bd_die 2 "burndown-fire wants <ledger> <issue> <slug> <prompt-file>"
    local ledger="$1" issue_num="$2" slug="$3" prompt="$4" rc=0
    local reason="burndown: selection and fire tier hints disagree; staying on plan-architect because a Fable run needs the owner's OK"
    bd_check_item_slug "$ledger" "$issue_num" "$slug"
    [ -f "$prompt" ] || bd_die 2 "prompt file $prompt does not exist"
    [ -x "$BD_PLAN_NOW" ] || bd_die 3 "plan-now not executable at $BD_PLAN_NOW"
    "$BD_PLAN_NOW" "$prompt" || rc=$?
    if [ "$rc" -eq 4 ]; then
        printf 'burndown-fire: plan-now exit 4 (tier mismatch) for #%s; retargeting to plan-architect, one refire with --tier-ok\n' "$issue_num" >&2
        if bd_fire_retarget "$prompt" && [ "$(bd_fire_declared "$prompt")" = "plan-architect" ]; then
            rc=0
            "$BD_PLAN_NOW" --tier-ok "$reason" "$prompt" || rc=$?
        else
            printf 'burndown-fire: %s has no directive bin/plan-now reads as plan-architect; not refiring\n' "$prompt" >&2
            rc=3
        fi
    fi
    if [ "$rc" -eq 0 ]; then
        printf 'burndown-fire: plan-now accepted #%s\n' "$issue_num"
        bd_cmd_record "$ledger" "$issue_num" route=plan "slug=$slug" status=queued || return $?
        printf 'burndown-fire: recorded #%s status=queued\n' "$issue_num"
    else
        bd_cmd_record "$ledger" "$issue_num" status=skipped "why=burndown-fire exit $rc" || return $?
        printf 'burndown-fire: recorded #%s status=skipped (exit %s)\n' "$issue_num" "$rc"
    fi
    return "$rc"
}

# bd_cmd_launch — exec the /burndown orchestrator pinned to Sonnet 5.6.
# A skill's frontmatter model: does not switch the model; --model does.
bd_cmd_launch() {
    [ $# -eq 0 ] || bd_die 2 "burndown-launch takes no arguments"
    local cl="${BURNDOWN_CLAUDE:-claude}"
    command -v "$cl" >/dev/null 2>&1 || bd_die 3 "$cl not found on PATH"
    # exec skips the EXIT trap bd_init set, so drop BD_TMP first
    rm -rf "$BD_TMP"; trap - EXIT
    exec "$cl" --model claude-sonnet-5-6 "/burndown"
}

bd_cmd_refresh() {
    if [ $# -ne 1 ]; then bd_die 2 "burndown-refresh wants <ranks-file>"; fi
    local ranks_file="$1"
    [ -f "$ranks_file" ] || bd_die 2 "burndown-refresh wants <ranks-file>"

    bd_latest_report
    bd_parse_report "$BD_REPORT"
    bd_report_since "$BD_REPORT"
    local issues_file
    issues_file="$(mktemp)" || bd_die 3 "mktemp failed"
    bd_fetch_issues "$issues_file"

    # Parse ranks file manually (avoid overwriting BD_REPORT_TSV/BD_RANKED_NUMS)
    local ranks_tsv
    ranks_tsv="$(awk '
        /^## / { rank = ""; if (match($0, /^## P[1-4]( |$)/)) rank = substr($0, 4, 2); next }
        rank != "" && /^- \[#[0-9]+\]/ {
            n = $0; sub(/^- \[#/, "", n); sub(/\].*/, "", n)
            print n "\t" rank "\t" $0
        }
    ' "$ranks_file")"
    [ -n "$ranks_tsv" ] || bd_die 2 "ranks file has no ranked lines"

    local rdups
    rdups="$(cut -f1 <<< "$ranks_tsv" | sort | uniq -d)"
    [ -z "$rdups" ] || bd_die 3 "ranks file ranks #$rdups twice"

    bd_delta_numbers "$issues_file"

    # Validate: every delta num must appear in ranks file
    local dn
    for dn in "${_bd_delta_nums[@]:-}"; do
        [ -n "$dn" ] || continue
        awk -F'\t' -v n="$dn" '$1==n{found=1;exit} END{exit !found}' <<< "$ranks_tsv" \
            || bd_die 2 "ranks file omits delta issue #$dn"
    done

    # Validate: every ranks file num must be open
    while IFS=$'\t' read -r rn _rrank _rline; do
        [ -n "$rn" ] || continue
        bd_issue_is_open "$rn" "$issues_file" \
            || bd_die 2 "ranks file ranks #$rn, which is not open"
    done <<< "$ranks_tsv"

    # Build set of re-ranked nums (pipe-delimited for fast membership test)
    local reranked_set="|"
    while IFS=$'\t' read -r rn _rrank _rline; do
        [ -n "$rn" ] || continue
        reranked_set="${reranked_set}${rn}|"
    done <<< "$ranks_tsv"

    # Count re-ranked and dropped for the header line
    local reranked_count=0 dropped_count=0
    while IFS=$'\t' read -r rn _rr _rl; do
        [ -n "$rn" ] || continue
        reranked_count=$((reranked_count + 1))
    done <<< "$ranks_tsv"
    while IFS=$'\t' read -r on _or _ol; do
        [ -n "$on" ] || continue
        bd_issue_is_open "$on" "$issues_file" || dropped_count=$((dropped_count + 1))
    done <<< "$BD_REPORT_TSV"

    # Merge sections P1-P4
    local merged_sections=""
    local p
    for p in P1 P2 P3 P4; do
        local section_lines=""
        # Keep old lines: same rank, still open, not re-ranked
        while IFS=$'\t' read -r on orank oline; do
            [ -n "$on" ] || continue
            [ "$orank" = "$p" ] || continue
            bd_issue_is_open "$on" "$issues_file" || continue
            [[ "$reranked_set" == *"|${on}|"* ]] && continue
            section_lines="${section_lines}${oline}"$'\n'
        done <<< "$BD_REPORT_TSV"
        # Append re-ranked lines for this rank (ranks-file order)
        while IFS=$'\t' read -r rn rrank rline; do
            [ -n "$rn" ] || continue
            [ "$rrank" = "$p" ] || continue
            section_lines="${section_lines}${rline}"$'\n'
        done <<< "$ranks_tsv"
        local count=0
        [ -n "$section_lines" ] && count="$(grep -c '^- ' <<< "$section_lines" || true)"
        merged_sections="${merged_sections}## ${p} (${count})"$'\n'"${section_lines}"$'\n'
    done

    local out_date old_basename
    out_date="$(date +%F)"
    old_basename="$(basename "$BD_REPORT")"
    local report_path="$BD_REPORTS_DIR/backlog-triage-${out_date}.md"
    local tmp_path="${report_path}.tmp.$$"
    {
        printf '# Backlog triage %s — ranked open issues\n' "$out_date"
        printf 'Refreshed by bin/backlog burndown-refresh from %s: %d re-ranked, %d dropped.\n\n' \
            "$old_basename" "$reranked_count" "$dropped_count"
        printf '%s' "$merged_sections"
    } > "$tmp_path"
    mv "$tmp_path" "$report_path"

    rm -f "$issues_file"
    printf 'REPORT: %s\n' "$report_path"
}
# bd_pick_ledger [<ledger>] — sets BD_LEDGER to the chosen ledger path.
bd_pick_ledger() {
    if [ $# -gt 1 ]; then bd_die 2 "too many arguments; want at most one ledger path"; fi
    if [ $# -eq 1 ] && [ -n "${1:-}" ]; then
        local explicit="$1"
        { [ -f "$explicit" ] && jq -e '.items | type=="array"' "$explicit" >/dev/null 2>&1; } \
            || bd_die 3 "malformed or missing ledger $explicit"
        BD_LEDGER="$explicit"
        return
    fi
    local best="" f name
    for f in "$BD_REPORTS_DIR"/burndown-batch-*.json; do
        [ -f "$f" ] || continue
        name="$(basename "$f")"
        if [ -z "$best" ] || [[ "$name" > "$(basename "$best")" ]]; then
            best="$f"
        fi
    done
    [ -n "$best" ] \
        || bd_die 3 "no burndown ledger in $BD_REPORTS_DIR; run bin/backlog burndown first"
    BD_LEDGER="$best"
}

# bd_plan_records: every "<key> <plan>" ownership record automouse left in git config.
# bin/automouse/branch-slug claim writes branch.<name>.automousePlan, which goes away with
# the branch, and automouseclaim.<name>.plan, which stays. Both are read, so a merged PR is
# found after its branch is deleted. git exits 1 when nothing matches; any higher code is a
# failed probe and returns 1 here.
bd_plan_records() {
    local records="" cfg_rc=0
    records="$("$BD_GIT" -C "$BD_REPO_ROOT" config --get-regexp \
        '^(branch\..*\.automouseplan|automouseclaim\..*\.plan)$' 2>/dev/null)" || cfg_rc=$?
    [ "$cfg_rc" -le 1 ] || return 1
    printf '%s\n' "$records"
}

# bd_plan_branches <slug>: branches recorded for plan <slug>, one per line. Returns 1 when
# the records cannot be read.
bd_plan_branches() {
    local slug="$1" records rec_key rec_plan seen=$'\n'
    records="$(bd_plan_records)" || return 1
    while IFS=' ' read -r rec_key rec_plan; do
        [ "$rec_plan" = "$slug" ] || continue
        case "$rec_key" in
            branch.*) rec_key="${rec_key#branch.}"; rec_key="${rec_key%.automouseplan}" ;;
            *) rec_key="${rec_key#automouseclaim.}"; rec_key="${rec_key%.plan}" ;;
        esac
        [[ "$seen" != *$'\n'"$rec_key"$'\n'* ]] || continue
        seen+="$rec_key"$'\n'
        printf '%s\n' "$rec_key"
    done <<< "$records"
    return 0
}

# bd_branch_recorded <branch>: 0 when a record names a plan for <branch>, 1 when none does,
# 2 when the records cannot be read.
bd_branch_recorded() {
    local records rec_key rec_plan
    records="$(bd_plan_records)" || return 2
    while IFS=' ' read -r rec_key rec_plan; do
        case "$rec_key" in
            "branch.$1.automouseplan" | "automouseclaim.$1.plan") return 0 ;;
        esac
    done <<< "$records"
    return 1
}

# bd_slug_was_taken <slug> <branches>: 0 when a recorded branch is a numbered form of <slug>.
# bin/automouse/branch-slug pick adds -2 to -9 only when the plain name was already in use,
# so a PR on the plain name came before this plan. The name is cut the same way as in pick.
bd_slug_was_taken() {
    local base="${1:0:47}" name
    base="${base%-}"
    while IFS= read -r name; do
        case "$name" in "$base"-[2-9]) return 0 ;; esac
    done <<< "$2"
    return 1
}

# bd_ledger_epoch <ledger>: the ledger's .created (local time) as Unix epoch seconds, or
# nothing when it is missing or unreadable. BSD date first: GNU date rejects -j.
bd_ledger_epoch() {
    local created
    created="$(jq -r '.created // ""' "$1")"
    [ -n "$created" ] || return 0
    date -j -f '%Y-%m-%dT%H:%M:%S' "$created" +%s 2>/dev/null \
        || date -d "$created" +%s 2>/dev/null || true
}

# bd_prs_for_heads <branches> [since-epoch]: one JSON array of the PRs opened from any of
# the newline-separated branches, less those merged or closed before <since-epoch>.
# Returns 1 when gh fails or prints something else.
bd_prs_for_heads() {
    local head raw all='[]'
    while IFS= read -r head; do
        [ -n "$head" ] || continue
        raw="$("$GH" pr list --repo "$BD_CODE_REPO" --head "$head" --state all \
            --limit 5 --json url,state,closedAt 2>/dev/null < /dev/null)" || return 1
        all="$(jq -cn --argjson a "$all" --argjson b "$raw" \
            'if ($b | type) == "array" then $a + $b else error("not an array") end' \
            2>/dev/null)" || return 1
    done <<< "$1"
    if [ -n "${2:-}" ]; then
        all="$(jq -c --argjson since "$2" \
            'map(select((.closedAt // "") as $c | $c == "" or ($c | fromdateiso8601) >= $since))' \
            <<< "$all" 2>/dev/null)" || return 1
    fi
    printf '%s\n' "$all"
}

# bd_live_state <item-json> [ledger-epoch] — prints "<state>\t<pr_url_or_empty>".
# A plan can be queued again after an earlier run, and that run's branch record stays. So a
# plan row ignores a PR that was merged or closed before its ledger was written.
bd_live_state() {
    local item="$1" since="${2:-}"
    local slug status route
    slug="$(jq -r '.slug // ""' <<< "$item")"
    status="$(jq -r '.status' <<< "$item")"
    route="$(jq -r '.route // ""' <<< "$item")"
    [ "$route" = "plan" ] || since=""

    if [ -z "$slug" ]; then
        if [ "$status" = "picked" ]; then
            printf 'unrouted\t\n'
        else
            printf '%s\t\n' "$status"
        fi
        return
    fi

    # Automouse names its branch from the plan title, so a plan row's PR can sit on a
    # branch the slug does not name. Records apply to plan rows only: a merged ad-hoc
    # row closes issues, and a record must never drive that.
    local branches="" pr_raw="[]" closed_raw="[]" heads="$slug" pr_rc=0
    if [ "$route" = "plan" ] && ! branches="$(bd_plan_branches "$slug")"; then
        printf 'unknown (git config failed)\t\n'
        return
    fi
    if [ -n "$branches" ]; then
        heads="${branches//$'\n'/,}"
        pr_raw="$(bd_prs_for_heads "$branches" "$since")" || pr_rc=1
        # Closed attempts alone do not settle it: set them aside and ask the slug branch.
        if [ "$pr_rc" -eq 0 ] && jq -e 'all(.[]; .state == "CLOSED")' <<< "$pr_raw" > /dev/null 2>&1; then
            closed_raw="$pr_raw"; pr_raw="[]"
        fi
    fi
    if [ "$pr_rc" -eq 0 ] && [ "$pr_raw" = "[]" ] && ! grep -qxF -- "$slug" <<< "$branches"; then
        # A record here gives the slug branch to another plan, whose PR is not this row's.
        # A numbered record means the slug branch was in use before this plan ran.
        local rec_rc=1
        if [ "$route" = "plan" ]; then rec_rc=0; bd_branch_recorded "$slug" || rec_rc=$?; fi
        if [ "$rec_rc" -eq 1 ] && bd_slug_was_taken "$slug" "$branches"; then rec_rc=0; fi
        case "$rec_rc" in
            0) ;;
            1) heads="$slug"; pr_raw="$(bd_prs_for_heads "$slug" "$since")" || pr_rc=1 ;;
            *) printf 'unknown (git config failed)\t\n'; return ;;
        esac
    fi
    if [ "$pr_rc" -ne 0 ]; then
        printf 'unknown (gh failed)\t\n'
        return
    fi
    if [ "$closed_raw" != "[]" ]; then
        pr_raw="$(jq -cn --argjson a "$closed_raw" --argjson b "$pr_raw" '$a + $b' 2>/dev/null)" \
            || { printf 'unknown (gh failed)\t\n'; return; }
    fi

    # A plan that is retried leaves a closed PR behind. The live or merged PR decides, or
    # the newest closed one when nothing else is left. Two PRs that both count stay unknown.
    if [ "$route" = "plan" ]; then
        pr_raw="$(jq -c '(map(select(.state != "CLOSED"))) as $live
            | if ($live | length) > 0 then $live
              else sort_by(.url | capture("(?<n>[0-9]+)$").n | tonumber)[-1:] end' \
            <<< "$pr_raw" 2>/dev/null)" || { printf 'unknown (gh failed)\t\n'; return; }
    fi

    local pr_count
    pr_count="$(jq 'length' <<< "$pr_raw")"
    if [ "$pr_count" -gt 1 ]; then
        printf 'unknown (%s PRs for head %s)\t\n' "$pr_count" "$heads"
        return
    fi

    if [ "$pr_count" -eq 1 ]; then
        local pr_state pr_url
        pr_state="$(jq -r '.[0].state' <<< "$pr_raw")"
        pr_url="$(jq -r '.[0].url' <<< "$pr_raw")"
        case "$pr_state" in
            MERGED) printf 'merged\t%s\n' "$pr_url" ;;
            OPEN)   printf 'open\t%s\n' "$pr_url" ;;
            CLOSED) printf 'pr-closed\t%s\n' "$pr_url" ;;
            *)      printf 'unknown (state %s)\t%s\n' "$pr_state" "$pr_url" ;;
        esac
        return
    fi

    # Zero PRs
    if [ "$route" = "plan" ] && bd_slug_queued "$slug"; then
        printf 'queued\t\n'
    else
        printf '%s\t\n' "$status"
    fi
}

bd_cmd_status() {
    if [ $# -gt 1 ]; then bd_die 2 "burndown-status wants at most one argument"; fi
    bd_pick_ledger "${1:-}"
    local ledger="$BD_LEDGER"

    local basename units_used budget
    basename="$(basename "$ledger")"
    units_used="$(jq '.units_used' "$ledger")"
    budget="$(jq '.budget' "$ledger")"
    printf 'batch %s  units %s/%s\n' "$basename" "$units_used" "$budget"

    local n=0 merged_count=0 open_count=0 queued_count=0 unknown_count=0
    local item_count ledger_epoch
    ledger_epoch="$(bd_ledger_epoch "$ledger")"
    item_count="$(jq '.items | length' "$ledger")"
    while [ "$n" -lt "$item_count" ]; do
        local item issue_num route ledger_status slug also_str
        item="$(jq ".items[$n]" "$ledger")"
        issue_num="$(jq -r '.issue_num' <<< "$item")"
        route="$(jq -r '.route // ""' <<< "$item")"
        ledger_status="$(jq -r '.status' <<< "$item")"
        also_str="$(jq -r '.also_closes // [] | map("+#"+tostring) | join("")' <<< "$item")"
        slug="$(jq -r '.slug // ""' <<< "$item")"

        local live_line live_state live_pr
        live_line="$(bd_live_state "$item" "$ledger_epoch")"
        live_state="$(printf '%s' "$live_line" | cut -f1)"
        live_pr="$(printf '%s' "$live_line" | cut -f2)"

        local display_id display_loc
        display_id="#${issue_num}${also_str}"
        display_loc="${live_pr:-$slug}"

        printf '%-8s %-7s %-12s %-26s %s\n' \
            "$display_id" "$route" "$ledger_status" "$live_state" "$display_loc"

        case "$live_state" in
            merged)    merged_count=$((merged_count + 1)) ;;
            open)      open_count=$((open_count + 1)) ;;
            queued)    queued_count=$((queued_count + 1)) ;;
            unknown*)  unknown_count=$((unknown_count + 1)) ;;
        esac
        n=$((n + 1))
    done

    printf 'merged %d  open %d  queued %d  unknown %d\n' \
        "$merged_count" "$open_count" "$queued_count" "$unknown_count"
    [ "$unknown_count" -eq 0 ]
}

# bd_sweep_cutoff — sets BD_SWEEP_CUTOFF to "now - 24h" as a zone-less local timestamp.
# BURNDOWN_NOW (epoch seconds) replaces the clock for tests; unset and empty both mean real time.
bd_sweep_cutoff() {
    local now="${BURNDOWN_NOW:-}" cut_epoch
    [ -n "$now" ] || now="$(date +%s)"
    [[ "$now" =~ ^[0-9]+$ ]] || bd_die 3 "BURNDOWN_NOW must be a Unix epoch integer, got: $now"
    now=$((10#$now))
    cut_epoch=$((now - 86400))
    BD_SWEEP_CUTOFF="$(date -d "@$cut_epoch" +%Y-%m-%dT%H:%M:%S 2>/dev/null \
        || date -r "$cut_epoch" +%Y-%m-%dT%H:%M:%S 2>/dev/null)" || true
    [ -n "$BD_SWEEP_CUTOFF" ] || bd_die 3 "cannot format sweep cutoff with date"
}

# bd_slug_queued <slug> — true when queue/ holds an entry for <slug>: the
# NNN-<slug>.md name bin/automouse/queue writes, or a bare <slug>.md the runner
# has not normalized yet.
bd_slug_queued() {
    local f
    for f in "$BD_QUEUE_DIR/$1.md" "$BD_QUEUE_DIR"/[0-9][0-9][0-9]-"$1".md; do
        if [ -L "$f" ] || [ -e "$f" ]; then return 0; fi
    done
    return 1
}

# bd_has_dependents <slug> — true when a queued, iceboxed or skipped plan's
# frontmatter depends_on names <slug>. Same scan as slug_dependents in
# bin/automouse/queue, whose swap_entry refuses to replace such a plan.
bd_has_dependents() {
    local dir e
    for dir in "$BD_QUEUE_DIR" "${BD_QUEUE_DIR%/*}/icebox" "${BD_QUEUE_DIR%/*}/skipped"; do
        while IFS= read -r e; do
            [ -r "$dir/$e" ] || continue
            if awk -v want="$1" '
                function check(v) { sub(/[[:space:]]+$/, "", v); if (v == want) found = 1 }
                NR==1 { if ($0 !~ /^---[[:space:]]*$/) exit; next }
                /^---[[:space:]]*$/ { exit }
                /^depends_on:[[:space:]]*/ { sub(/^depends_on:[[:space:]]*/, ""); check($0); inlist = 1; next }
                inlist && /^[[:space:]]+-[[:space:]]*/ { sub(/^[[:space:]]+-[[:space:]]*/, ""); check($0); next }
                /^[^[:space:]]/ { inlist = 0 }
                END { exit !found }
            ' "$dir/$e"; then
                return 0
            fi
        done < <(queue_entries "$dir")
    done
    return 1
}

# bd_fold_target <paths> [members] [own] [dep-only] — find the queued plan this
# issue should fold into or depend on. Checks every queue entry whose Critical
# Files share PO_MIN_SHARED+ real files with <paths>. A started entry counts as
# `dep`. An unstarted entry counts as `fold` when its hold key matches and its
# `## Backlog issues` count is above 0, that count plus <members> (default 1,
# the pick's own issues) stays within PO_GROUP_CAP, and it has no dependents (a queue entry's
# depends_on, or a live pick's dep in $BD_TMP/dep_claimed.txt), and as `dep`
# otherwise.
# Prints `held<TAB><slug>` if any overlapping unstarted entry is listed in
# $BD_TMP/fold_claimed.txt and is not <own>, the slug the calling row already
# claimed. Otherwise prints `<kind><TAB><slug>` when exactly one entry counts,
# `wait<TAB><first slug>` when several do (the ledger records only one), and
# nothing when none does. A non-empty 4th argument skips every other unstarted
# entry (pairs never fold).
bd_fold_target() {
    local paths="$1" members="${2:-1}" own="${3:-}" dep_only="${4:-}" entry name plan files n
    local kind="" slug="" count=0 can_fold
    [ -d "$BD_QUEUE_DIR" ] || return 0
    while IFS= read -r entry; do
        [ -n "$entry" ] || continue
        plan="$BD_QUEUE_DIR/$entry"
        [ -r "$plan" ] || continue
        files="$(po_plan_files "$plan" 2>/dev/null)" || continue
        po_overlaps "$paths" "$files" || continue
        name="$(entry_to_name "$entry")"
        name="${name%.md}"
        # Hold key and group cap only limit folding, so a started entry is
        # decided before them.
        if queue_entry_started "$BD_QUEUE_DIR" "$name.md"; then
            count=$((count + 1))
            [ -n "$slug" ] || { kind="dep"; slug="$name"; }
            continue
        fi
        # Another row is already re-planning this entry, so this issue must wait.
        # Pairs, hold keys and the cap do not change that.
        if [ "$name" != "$own" ] && grep -qxF -- "$name" "$BD_TMP/fold_claimed.txt" 2>/dev/null; then
            printf 'held\t%s\n' "$name"
            return 0
        fi
        [ -z "$dep_only" ] || continue
        # A hold mismatch or a full group blocks the fold. The ordering stays.
        can_fold=1
        [ "$(po_paths_hold "$(po_plan_files "$plan")")" = "$(po_paths_hold "$paths")" ] || can_fold=""
        n="$(awk '/^## /{s = ($0 == "## Backlog issues")} s && /^- (closes|refs) a-jay85\/IBL5-backlog#/{c++} END{print c+0}' "$plan")"
        [ "$((n + members))" -le "$PO_GROUP_CAP" ] || can_fold=""
        # A plan with no backlog lines has work the fold prompt cannot name,
        # and the swap would drop its queue entry, so it only takes a depends_on.
        [ "$n" -gt 0 ] || can_fold=""
        count=$((count + 1))
        if [ -z "$slug" ]; then
            slug="$name"
            if [ -z "$can_fold" ] || bd_has_dependents "$name" \
                || grep -qxF -- "$name" "$BD_TMP/dep_claimed.txt" 2>/dev/null; then
                kind="dep"
            else
                kind="fold"
            fi
        fi
    done < <(queue_entries "$BD_QUEUE_DIR")
    [ "$count" -le 1 ] || kind="wait"
    [ -z "$slug" ] || printf '%s\t%s\n' "$kind" "$slug"
    return 0
}

# bd_open_pr_closing <issue_num>: URLs of open code-repo PRs whose body closes the
# issue, space-separated, empty when none. Returns 1 when the list cannot be read or
# may be truncated. One list call serves the whole sweep.
bd_open_pr_closing() {
    local issue_num="$1" cache="$BD_TMP/sweep_open_prs.json" close_re
    if [ ! -s "$cache" ]; then
        "$GH" pr list --repo "$BD_CODE_REPO" --state open --limit 200 \
            --json url,body > "$cache.part" 2>/dev/null || return 1
        jq -e 'type == "array" and length < 200' "$cache.part" >/dev/null 2>&1 || return 1
        mv "$cache.part" "$cache" || return 1
    fi
    close_re="(^|[^A-Za-z0-9_])(close[sd]?|fix(e[sd])?|resolve[sd]?):?[[:space:]]+"
    close_re="${close_re}${REPO}#${issue_num}([^0-9]|\$)"
    jq -r --arg re "$close_re" \
        '[.[] | select((.body // "") | test($re; "i")) | .url] | join(" ")' "$cache"
}

# bd_retire_if_closed <ledger> <issue_num> <slug> <label> <reason>: flip the row to skipped
# and print RETIRED when the issue and every also_closes issue on the row are closed: a
# grouped issue still open must keep its plan row visible. Returns 1, row untouched, on an
# open issue, a gh failure, or a failed ledger write.
bd_retire_if_closed() {
    local ledger="$1" issue_num="$2" slug="$3" label="$4" reason="$5"
    local group inum view_raw istate
    group="$(jq -r --argjson n "$issue_num" \
        '.items[] | select(.issue_num == $n) | .issue_num, (.also_closes // [])[]' "$ledger")" || return 1
    [ -n "$group" ] || return 1
    while IFS= read -r inum; do
        view_raw="$("$GH" issue view "$inum" --repo "$REPO" --json state 2>/dev/null </dev/null)" || return 1
        istate="$(jq -r '.state // ""' <<< "$view_raw" 2>/dev/null)" || return 1
        [ "$istate" = "CLOSED" ] || return 1
    done <<< "$group"
    bd_record_apply "$ledger" "$issue_num" \
        "$(jq -cn --arg r "$reason" '{status:"skipped",cost:0,reason:$r}')" || return 1
    printf 'RETIRED #%s %s -> skipped (%s)\n' "$issue_num" "$slug" "$label"
}

# bd_sweep_queued <ledger> <item> <issue_num> — flip a zombie queued plan item to skipped,
# report a STALE-PLAN, or WAIT. Zombie: queued, slug set, no queue entry, ledger older than
# 24h, no plan file, no open PR closing the issue. Returns 1 when that PR lookup fails.
bd_sweep_queued() {
    local ledger="$1" item="$2" issue_num="$3" slug status created pr_urls=""
    slug="$(jq -r '.slug // ""' <<< "$item")"
    status="$(jq -r '.status // ""' <<< "$item")"
    created="$(jq -r '.created // ""' "$ledger")"
    if [ "$status" = "queued" ] && [ -n "$slug" ] && ! bd_slug_queued "$slug" \
        && [[ "$created" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}$ ]] \
        && [[ "$created" < "$BD_SWEEP_CUTOFF" ]]; then
        if [ -e "$BD_PLANS_DIR/$slug.md" ]; then
            # A closed issue means the work landed under another branch or was dropped,
            # so the plan file no longer holds anything. Retire the row; never on a gh failure.
            if bd_retire_if_closed "$ledger" "$issue_num" "$slug" \
                'stale plan, issue closed' 'sweep: stale plan, issue already closed'; then
                return 0
            fi
        fi
        # Both lines below say "no PR", so look for one that closes the issue first.
        if ! pr_urls="$(bd_open_pr_closing "$issue_num")"; then
            printf 'PR-UNKNOWN #%s %s (open-PR lookup failed; not flipped)\n' \
                "$issue_num" "$slug"
            return 1
        fi
        if [ -n "$pr_urls" ]; then
            printf 'OPEN-BY-ISSUE #%s %s %s (open PR closes the issue; not flipped)\n' \
                "$issue_num" "$slug" "$pr_urls"
            return 0
        fi
        if [ -e "$BD_PLANS_DIR/$slug.md" ]; then
            printf 'STALE-PLAN #%s %s (plan file, no queue entry, no PR; not flipped)\n' \
                "$issue_num" "$slug"
        else
            bd_record_apply "$ledger" "$issue_num" \
                '{"status":"skipped","cost":0,"reason":"sweep: zombie queued item (no plan, no queue entry, no PR)"}'
            printf 'ZOMBIE #%s %s -> skipped (no plan, no queue entry, no PR)\n' \
                "$issue_num" "$slug"
        fi
        return 0
    fi
    printf 'WAIT #%s queued\n' "$issue_num"
}

# bd_sweep_picked <ledger> <item> <issue_num> — flip a zombie picked item to skipped,
# else WAIT. Zombie: status picked, empty route, empty slug, ledger .created valid and
# strictly older than BD_SWEEP_CUTOFF. A picked row with no route and no slug was never
# routed by /burndown and holds its issue in bd_inflight forever.
bd_sweep_picked() {
    local ledger="$1" item="$2" issue_num="$3" slug route status created
    slug="$(jq -r '.slug // ""' <<< "$item")"
    route="$(jq -r '.route // ""' <<< "$item")"
    status="$(jq -r '.status // ""' <<< "$item")"
    created="$(jq -r '.created // ""' "$ledger")"
    if [ "$status" = "picked" ] && [ -z "$route" ] && [ -z "$slug" ] \
        && [[ "$created" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}$ ]] \
        && [[ "$created" < "$BD_SWEEP_CUTOFF" ]]; then
        bd_record_apply "$ledger" "$issue_num" \
            '{"status":"skipped","cost":0,"reason":"sweep: zombie picked item (no route, no slug, ledger older than 24h)"}'
        printf 'ZOMBIE-PICK #%s -> skipped (no route, no slug, ledger older than 24h)\n' \
            "$issue_num"
        return 0
    fi
    printf 'WAIT #%s unrouted\n' "$issue_num"
}

# bd_held_item <ledger> <item> <issue_num> — print a HELD line for a skipped ad-hoc item
# whose live worktree still carries unshipped work (dirty or ahead of origin/master, no PR)
# and whose ledger is older than 24h. Prints HELD-UNKNOWN when the probe fails, so a
# held tree is never silently dropped. Read-only: never writes the ledger.
# Needs BD_SWEEP_CUTOFF (bd_sweep_cutoff) and BD_WT_LIST / BD_WT_LIST_RC (bd_wt_list).
bd_held_item() {
    local ledger="$1" item="$2" issue_num="$3" route slug created
    local wpath="" p b state dirty ahead
    [ "${BD_WT_LIST_RC:-1}" -eq 0 ] || return 0
    route="$(jq -r '.route // ""' <<< "$item")"
    slug="$(jq -r '.slug // ""' <<< "$item")"
    [ "$route" = ad-hoc ] && [ -n "$slug" ] || return 0
    created="$(jq -r '.created // ""' "$ledger")"
    [[ "$created" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}$ ]] \
        && [[ "$created" < "$BD_SWEEP_CUTOFF" ]] || return 0
    while IFS=$'\t' read -r p b; do
        [ "$b" = "$slug" ] && wpath="$p"
    done <<< "$BD_WT_LIST"
    [ -n "$wpath" ] || return 0
    state="$(bd_wt_state "$wpath" "$slug")"
    case "$state" in
        held*)
            IFS=$'\t' read -r _ dirty ahead <<< "$state"
            printf 'HELD #%s %s (%s, %s ahead, no PR)\n' "$issue_num" "$wpath" \
                "$([ "$dirty" = 1 ] && echo dirty || echo clean)" "$ahead"
            ;;
        unknown*)
            printf 'HELD-UNKNOWN #%s %s (%s)\n' "$issue_num" "$wpath" "${state#unknown$'\t'}"
            ;;
    esac
    return 0
}

# bd_close_ledger <ledger> <caller> <mode> — per-ledger merge handling shared by
# burndown-close-merged (mode=close) and burndown-sweep (mode=sweep).
bd_close_ledger() {
    local ledger="$1" caller="$2" mode="$3"

    local n=0 item_count any_fail=0 ledger_epoch
    ledger_epoch="$(bd_ledger_epoch "$ledger")"
    item_count="$(jq '.items | length' "$ledger")"
    while [ "$n" -lt "$item_count" ]; do
        local item issue_num ledger_status route
        item="$(jq ".items[$n]" "$ledger")"
        issue_num="$(jq -r '.issue_num' <<< "$item")"
        ledger_status="$(jq -r '.status' <<< "$item")"
        route="$(jq -r '.route // ""' <<< "$item")"
        n=$((n + 1))

        if [ "$mode" = sweep ] && [ "$ledger_status" = skipped ]; then
            bd_held_item "$ledger" "$item" "$issue_num"
        fi
        case "$ledger_status" in merged|closed-fixed|skipped) continue ;; esac

        local live_line live_state live_pr
        live_line="$(bd_live_state "$item" "$ledger_epoch")"
        live_state="$(printf '%s' "$live_line" | cut -f1)"
        live_pr="$(printf '%s' "$live_line" | cut -f2)"

        case "$live_state" in
            unknown*)
                printf 'SKIP #%s %s\n' "$issue_num" "$live_state"
                any_fail=1
                continue
                ;;
        esac

        if [ "$mode" = sweep ]; then
            case "$live_state" in
                open)
                    local have_url
                    have_url="$(jq -r '.pr_url // ""' <<< "$item")"
                    if [ -z "$have_url" ] && [[ "$live_pr" =~ $PR_URL_EXACT_RE ]]; then
                        bd_record_apply "$ledger" "$issue_num" \
                            "$(jq -n --arg u "$live_pr" '{pr_url:$u}')"
                        printf 'OPEN #%s %s (pr_url recorded)\n' "$issue_num" "$live_pr"
                    else
                        printf 'OPEN #%s %s\n' "$issue_num" "$live_pr"
                    fi
                    continue
                    ;;
                pr-closed)
                    # A queued row whose issue is closed has nothing left to wait for.
                    local slug
                    slug="$(jq -r '.slug // ""' <<< "$item")"
                    if [ "$ledger_status" = queued ] && [ -n "$slug" ] && ! bd_slug_queued "$slug" \
                        && bd_retire_if_closed "$ledger" "$issue_num" "$slug" \
                            'PR closed unmerged, issue closed' 'sweep: PR closed unmerged, issue already closed'; then
                        continue
                    fi
                    printf 'CLOSED #%s %s (unmerged; item stays %s)\n' \
                        "$issue_num" "$live_pr" "$ledger_status"
                    continue
                    ;;
                queued)
                    bd_sweep_queued "$ledger" "$item" "$issue_num" || any_fail=1
                    continue
                    ;;
                unrouted)
                    bd_sweep_picked "$ledger" "$item" "$issue_num"
                    continue
                    ;;
            esac
        fi

        if [ "$live_state" != "merged" ]; then
            printf 'WAIT #%s %s\n' "$issue_num" "$live_state"
            continue
        fi

        [[ "$live_pr" =~ $PR_URL_EXACT_RE ]] \
            || bd_die 3 "close-merged: invalid PR URL for #$issue_num: ${live_pr:-empty}"

        if [ "$route" = "plan" ]; then
            local patch
            patch="$(jq -n --arg s "merged" --arg u "$live_pr" '{status:$s,pr_url:$u}')"
            bd_record_apply "$ledger" "$issue_num" "$patch"
            printf 'DONE #%s plan PR merged\n' "$issue_num"
            continue
        fi

        local issue_list_file
        issue_list_file="$(mktemp)"
        printf '%s\n' "$issue_num" > "$issue_list_file"
        jq -r '.also_closes // [] | .[]' <<< "$item" >> "$issue_list_file"

        local item_ok=1
        while IFS= read -r inum; do
            [ -n "$inum" ] || continue
            local view_raw="" view_rc=0
            view_raw="$("$GH" issue view "$inum" --repo "$REPO" \
                --json state 2>/dev/null)" || view_rc=$?
            if [ "$view_rc" -ne 0 ]; then
                printf 'FAIL #%s issue view %s failed\n' "$issue_num" "$inum"
                item_ok=0
                break
            fi
            local istate
            istate="$(jq -r '.state // ""' <<< "$view_raw")"
            case "$istate" in
                CLOSED) continue ;;
                OPEN)
                    local close_rc=0
                    "$GH" issue close "$inum" --repo "$REPO" \
                        -c "Fixed by ${live_pr} (merged). Closed by bin/backlog ${caller} from $(basename "$ledger")." \
                        >/dev/null 2>&1 || close_rc=$?
                    if [ "$close_rc" -ne 0 ]; then
                        printf 'FAIL #%s issue close %s failed\n' "$issue_num" "$inum"
                        item_ok=0
                        break
                    fi
                    ;;
                *)
                    printf 'FAIL #%s issue view %s returned state %s\n' \
                        "$issue_num" "$inum" "$istate"
                    item_ok=0
                    break
                    ;;
            esac
        done < "$issue_list_file"
        rm -f "$issue_list_file"

        if [ "$item_ok" -eq 1 ]; then
            local patch
            patch="$(jq -n --arg s "merged" --arg u "$live_pr" '{status:$s,pr_url:$u}')"
            bd_record_apply "$ledger" "$issue_num" "$patch"
            printf 'DONE #%s closed\n' "$issue_num"
        else
            any_fail=1
        fi
    done

    [ "$any_fail" -eq 0 ]
}

bd_cmd_close_merged() {
    if [ $# -gt 1 ]; then bd_die 2 "burndown-close-merged wants at most one argument"; fi
    bd_pick_ledger "${1:-}"
    bd_close_ledger "$BD_LEDGER" burndown-close-merged close
}

# bd_cmd_sweep — walk every ledger oldest to newest through bd_close_ledger in sweep mode
bd_cmd_sweep() {
    [ $# -eq 0 ] || bd_die 2 "burndown-sweep takes no arguments"
    bd_sweep_cutoff
    local files=() f any_fail=0
    for f in "$BD_REPORTS_DIR"/burndown-batch-*.json; do
        [ -f "$f" ] && files+=("$f")
    done
    if [ "${#files[@]}" -eq 0 ]; then
        printf 'sweep: no burndown ledgers in %s\n' "$BD_REPORTS_DIR"
        return 0
    fi
    for f in "${files[@]}"; do
        jq -e '.items | type == "array"' "$f" >/dev/null 2>&1 \
            || bd_die 3 "malformed ledger $f"
    done
    BD_WT_LIST_RC=0
    BD_WT_LIST="$(bd_wt_list)" || BD_WT_LIST_RC=$?
    [ "$BD_WT_LIST_RC" -eq 0 ] \
        || printf 'HELD-SCAN unavailable (git worktree list failed)\n'
    for f in "${files[@]}"; do
        printf 'ledger %s\n' "$(basename "$f")"
        bd_close_ledger "$f" burndown-sweep sweep || any_fail=1
    done
    [ "$any_fail" -eq 0 ]
}

# bd_cmd_held — read-only: print HELD / HELD-UNKNOWN lines across every ledger and nothing
# else (no ledger headers, no merges, no closes). Empty output means nothing is held.
bd_cmd_held() {
    [ $# -eq 0 ] || bd_die 2 "burndown-held takes no arguments"
    bd_sweep_cutoff
    BD_WT_LIST_RC=0
    BD_WT_LIST="$(bd_wt_list)" || BD_WT_LIST_RC=$?
    [ "$BD_WT_LIST_RC" -eq 0 ] || bd_die 3 "git worktree list failed"
    local f item issue_num lines=""
    for f in "$BD_REPORTS_DIR"/burndown-batch-*.json; do
        [ -f "$f" ] || continue
        jq -e '.items | type == "array"' "$f" >/dev/null 2>&1 \
            || bd_die 3 "malformed ledger $f"
        while IFS= read -r item; do
            [ -n "$item" ] || continue
            issue_num="$(jq -r '.issue_num' <<< "$item")"
            lines+="$(bd_held_item "$f" "$item" "$issue_num")"$'\n'
        done < <(jq -c '.items[] | select(.status == "skipped")' "$f")
    done
    printf '%s' "$lines" | awk 'NF && !seen[$0]++'
    return 0
}

bd_main() {
    local cmd="$1"; shift
    bd_init
    case "$cmd" in
        burndown-delta)        bd_cmd_delta        "$@" ;;
        burndown-refresh)      bd_cmd_refresh      "$@" ;;
        burndown)              bd_cmd_burndown     "$@" ;;
        burndown-record)       bd_cmd_record       "$@" ;;
        burndown-prompt)       bd_cmd_prompt       "$@" ;;
        burndown-tag)          bd_cmd_tag          "$@" ;;
        burndown-status)       bd_cmd_status       "$@" ;;
        burndown-close-merged) bd_cmd_close_merged "$@" ;;
        burndown-sweep)        bd_cmd_sweep        "$@" ;;
        burndown-held)         bd_cmd_held         "$@" ;;
        burndown-fire)         bd_cmd_fire         "$@" ;;
        burndown-launch)       bd_cmd_launch       "$@" ;;
        *)                     bd_die 2 "unknown burndown subcommand: $cmd" ;;
    esac
}
