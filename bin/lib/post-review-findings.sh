# Shared posting helper for code-review & security-audit findings. Converts a JSON
# findings array into resolvable inline GitHub review threads (important findings on a
# diff line), replies on earlier threads (important /pr-review findings that repeat an
# answered class), and one plain issue comment for every other finding.
# Sourced by /pr-review Step 7 and /security-audit Step 7 to post findings.
# The post-plan harness (tools/postplan-harness/harness/adapters/ghad.py) sources
# it only for review threads: prf_review_threads, list_trusted_open_threads,
# resolve_review_finding and reply_review_thread. Post-plan writes its own findings
# into its sticky verdict comment from Python (harness/fidelity.py compose_sticky),
# so routing changes here do not affect them.
#
# Usage: source "$(git rev-parse --show-toplevel)/bin/lib/post-review-findings.sh"
#
# Public API:
#   post_review_findings      PR_NUMBER HEAD_SHA REVIEW_TITLE FINDINGS_FILE
#   post_review_summary       PR_NUMBER REVIEW_TITLE BODY [HEAD_SHA]
#   prf_review_threads        PR_NUMBER
#   prf_review_history        PR_NUMBER
#   list_open_review_findings PR_NUMBER
#   list_trusted_open_threads PR_NUMBER [--include-outdated]
#   reply_review_thread       PR_NUMBER COMMENT_ID BODY
#   resolve_review_finding    PR_NUMBER COMMENT_ID BODY
#
# list_open_review_findings and resolve_review_finding are the DISPOSITION half of the
# lifecycle: a finding posted as an
# inline thread stays open forever unless something replies in-thread and calls
# the resolveReviewThread mutation.  A top-level `gh pr comment` announcing the
# fix does NOT close the thread — GitHub never associates the two.
#
# Test seam: GH_CMD (default `gh`) and REPO_SLUG (default `a-jay85/IBL5`) are
# overridable env-vars so the shim test can drive both without network calls.
# PRF_DONE_FAIL_FLAG overrides the flag file a failed pr-review-done marker post
# touches (default /tmp/pr-review-now-<PR>.done-failed). The bin/pr-review-now
# runner reads that file after claude exits, because a helper's return code never
# reaches the `claude -p` exit code.
# PRF_CUT_SHORT_FLAG names a file that bin/lib/review-time-guard.py creates when the time
# limit stops a reviewer. While it exists the marker says degraded=1.
# PRF_NOT_CHECKED_FILE names a text file of what the reviewers did not get to. The
# pr-review-done comment carries it.
#
# This file is SOURCED, not executed: no `set -euo pipefail` at file scope.

GH_CMD="${GH_CMD:-gh}"
# This file's own directory. A zsh session sources the lib too: there BASH_SOURCE is
# unset and $0 names the sourced file.
_PRF_LIB_DIR="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" 2>/dev/null && pwd)"
REPO_SLUG="${REPO_SLUG:-a-jay85/IBL5}"

# Two-line footer appended by the helper envelope (callers must NOT add it).
PRF_FOOTER='Generated with [Claude Code](https://claude.ai/code)

<sub>If this was useful, react with thumbs-up. Otherwise, react with thumbs-down.</sub>'

# Severity labels on posted findings. Unknown or missing => important (fail-closed:
# only nit and pre-existing are the non-holding labels condition (11) skips).
PRF_NIT_CAP="${PRF_NIT_CAP:-5}"
# jq helpers shared by the inline and fallback renderers.
# prf_safe breaks every "<!--" in LLM-written text (body, bug_class,
# other_instances, fallback path and line) with a zero-width space, so finding
# text cannot open an HTML comment or forge a writer marker.
# shellcheck disable=SC2016  # jq program, not shell expansion
PRF_JQ_LABEL='def prf_label: (.label // "important") as $l | if ($l == "nit" or $l == "pre-existing") then $l else "important" end;
def prf_word: {"important":"Important","nit":"Nit","pre-existing":"Pre-existing"}[prf_label];
def prf_rank: {"important":0,"nit":1,"pre-existing":2}[prf_label];
def prf_score: (.score | if type == "number" then . else 0 end);
def prf_safe: gsub("<!--"; "<!\u200b--");
def prf_bc: (.bug_class | if type == "string" then prf_safe else "" end);
def prf_oi: (.other_instances | if type == "array" then map(select(type == "string") | prf_safe) else [] end);
def prf_agent_line: ((.agent // "") | tostring | if test("^[A-Za-z0-9_-]{1,32}$") then "<!-- agent: " + . + " -->\n" else "" end);
def prf_others: if (prf_oi | length) > 0 then " · other instances: " + (prf_oi | map("`" + . + "`") | join(", ")) else "" end;
def prf_headline: "**" + prf_word + "**"
  + (if (prf_bc | length) > 0 then " · bug class: `" + prf_bc + "`" else "" end)
  + prf_others + "\n\n";
def prf_header_with($agent_line): "<!-- label: " + prf_label + " -->\n<!-- score: " + (prf_score|tostring) + " -->\n" + $agent_line + prf_headline;
def prf_header: prf_header_with("");'

# A finding is already in an open thread when path, line and bug class all match.
# The class is read back from the header prf_header_with writes, so a thread some
# other tool or a person opened never matches. A finding with no class never matches,
# because the header then names no class.
# shellcheck disable=SC2016  # jq program, not shell expansion
PRF_JQ_DUP='def prf_thread_head: ((.body // "") | gsub("\r\n"; "\n")) as $b
  | "\\A<!-- label: important -->\n<!-- score: [0-9.]+ -->\n(<!-- agent: [A-Za-z0-9_-]{1,32} -->\n)?" as $re
  | if ($b | test($re)) then ($b | sub($re; "")) else "" end;
def prf_in_thread($t): prf_bc as $bc
  | ("**Important** · bug class: `" + $bc + "`") as $h
  | ($t | prf_thread_head) as $head
  | ($t.path == .path)
    and (($t.line | tostring) == (.line | tostring))
    and (($head | startswith($h + "\n")) or ($head | startswith($h + " · other instances: ")));'

# _prf_pr_diff PR_NUMBER
#   The PR diff on stdout, gh's error on stderr, gh's return code. gh refuses a
#   diff with terminal escape sequences without --allow-escape-sequences; a gh
#   that predates the flag rejects it, so that case retries the plain call.
#   Redirect stdout to a file or a pipe: the diff is raw.
_prf_pr_diff() {
    local err rc=0
    { err="$("$GH_CMD" pr diff "$1" --allow-escape-sequences 2>&1 1>&3 3>&-)" || rc=$?; } 3>&1
    case "$err" in
        *'unknown flag: --allow-escape-sequences'*) "$GH_CMD" pr diff "$1"; return ;;
    esac
    [ -z "$err" ] || printf '%s\n' "$err" >&2
    return "$rc"
}

# prf_diff_right_lines PR_NUMBER
#   Emits "path<TAB>line" for every right-side (context or added) line in the
#   PR diff.  Deleted lines (-) are skipped and do not advance the counter.
#   Handles both "@@ -a,b +c,d @@" and "@@ -a +c @@" (single-line) hunk forms.
#   With a second arg of "added", emits only the added (+) lines.
prf_diff_right_lines() {
    local pr="$1" mode="${2:-}" diff_file="${3:-}"
    if [ -n "$diff_file" ]; then
        cat "$diff_file"
    else
        _prf_pr_diff "$pr"
    fi | awk -v mode="$mode" '
        /^diff --git / { cur_file = "" }
        /^\+\+\+ b\// {
            sub(/^\+\+\+ b\//, "")
            cur_file = $0
        }
        /^@@ / {
            # Extract the +start from "+start" or "+start,count"
            match($0, /\+[0-9]+/)
            rline = substr($0, RSTART+1, RLENGTH-1) + 0
            next
        }
        cur_file != "" && /^\+/ && !/^\+\+\+/ {
            print cur_file "\t" rline
            rline++
            next
        }
        cur_file != "" && /^ / {
            if (mode != "added") print cur_file "\t" rline
            rline++
            next
        }
        cur_file != "" && /^-/ && !/^---/ {
            next
        }
    '
}

# _prf_split_open_dups PR INLINE_FILE DUP_FILE
#   Moves each finding that an open trusted thread already carries from
#   INLINE_FILE to DUP_FILE. When the threads cannot be listed (API error, the
#   100-thread cap, a jq error) INLINE_FILE stays as it is and every finding
#   posts: a second thread costs less than a lost finding. Always returns 0.
_prf_split_open_dups() {
    local pr="$1" inline="$2" dup="$3" threads
    printf '[]\n' > "$dup"
    if ! threads=$(list_trusted_open_threads "$pr") \
        || ! printf '%s\n' "$threads" > "$dup.threads" \
        || ! jq --slurpfile threads "$dup.threads" "$PRF_JQ_LABEL$PRF_JQ_DUP"'
                map(. as $f | . + {_dup: any($threads[]; . as $t | $f | prf_in_thread($t))})' \
            "$inline" > "$dup.marked"; then
        printf 'WARN: could not compare findings with the open threads on PR %s; posting every inline finding.\n' "$pr" >&2
        return 0
    fi
    jq '[.[] | select(._dup) | del(._dup)]' "$dup.marked" > "$dup"
    jq '[.[] | select(._dup | not) | del(._dup)]' "$dup.marked" > "$inline"
}

# Roll-up decision. Adds rollup_to (the newest earlier thread's comment id, or null) to each
# finding. Null means "post as usual". Every branch that is unsure answers null.
# shellcheck disable=SC2016  # jq program, not shell expansion
PRF_JQ_ROLLUP='def prf_sq: gsub("\\s+"; " ");
def prf_same_file($path): type == "string" and startswith($path + ":")
  and (.[($path | length) + 1:] | test("\\A[0-9]+(-[0-9]+)?\\z"));
($hist[0] // {}) as $h
| [.[] | . as $f
   | (if $h.complete != true then null
      elif prf_label != "important" then null
      elif ($f.rollup | type) != "object" then null
      elif $f.rollup.earlier_fix_broken != false then null
      elif ($f.bug_class | type) != "string" then null
      elif $f.other_instances != null and ($f.other_instances | type) != "array" then null
      elif ($f.rollup.answer_quote | type) != "string" then null
      elif ($f.rollup.answer_quote | prf_sq | length) < 20 then null
      elif any(($f.other_instances // [])[]; prf_same_file($f.path) | not) then null
      else ($f.rollup.answer_quote | prf_sq) as $q
        | [$h.threads[] | select(.label == "important")
           | select(.bugClass == $f.bug_class)
           | select(.path == $f.path)] as $t
        | if ([$t[].reviewId | numbers] | unique | length) < 2 then null
          elif any($t[]; .isResolved != true) then null
          elif any($t[]; (.answers | length) == 0) then null
          elif (any($t[].answers[]; .evidence | prf_sq | contains($q)) | not) then null
          else ([$t[].commentId] | max) end
      end) as $to
   | . + {rollup_to: $to}]'

# _prf_roll_up PR HEAD FINDINGS_FILE DIR
#   Replies one roll-up note per earlier thread and writes DIR/kept.json (the findings still
#   to post) and DIR/rolled.count. Returns 1 when nothing was decided: post every finding.
#   A finding whose note fails to post goes back into kept.json.
_prf_roll_up() {
    local pr="$1" head="$2" src="$3" dir="$4" cid note rolled=0
    jq -e 'any(.[]; (.rollup | type) == "object")' "$src" >/dev/null 2>&1 || return 1
    if ! prf_review_history "$pr" > "$dir/history.json"; then
        echo "post_review_findings: no review history for PR #${pr}; nothing rolled up" >&2
        return 1
    fi
    jq --slurpfile hist "$dir/history.json" "$PRF_JQ_LABEL$PRF_JQ_ROLLUP" "$src" > "$dir/marked.json" || return 1
    jq '[.[] | select(.rollup_to == null)]' "$dir/marked.json" > "$dir/kept.json" || return 1
    jq -r '[.[].rollup_to | numbers] | unique[]' "$dir/marked.json" > "$dir/cids.txt" || return 1
    while IFS= read -r cid; do
        note="$(jq -r --argjson cid "$cid" --arg head "$head" "$PRF_JQ_LABEL"'
            [.[] | select(.rollup_to == $cid)]
            | "<!-- review-rollup: v1 class=" + .[0].bug_class + " head=" + $head + " -->\n"
              + "**Roll-up** · bug class: `" + .[0].bug_class + "`\n\n"
              + "This review found \(length) more finding(s) in a class that earlier rounds raised and this PR answered. They do not hold the PR.\n\n"
              + (map("`\(.path | tostring | prf_safe):\(.line | tostring | prf_safe)` (score \(prf_score))\(prf_others)\n\n" + ((.body // "") | tostring | prf_safe)
                     + "\n\nEarlier answer: \"" + (.rollup.answer_quote | prf_safe) + "\"") | join("\n\n---\n\n"))' \
            "$dir/marked.json")" || note=""
        if [ -n "$note" ] && reply_review_thread "$pr" "$cid" "$note" </dev/null; then
            rolled=$(( rolled + $(jq --argjson cid "$cid" '[.[] | select(.rollup_to == $cid)] | length' "$dir/marked.json") ))
        else
            jq --argjson cid "$cid" --slurpfile kept "$dir/kept.json" \
                '$kept[0] + [.[] | select(.rollup_to == $cid)]' "$dir/marked.json" > "$dir/kept.new" \
                && mv "$dir/kept.new" "$dir/kept.json" || return 1
        fi
    done < "$dir/cids.txt"
    printf '%s\n' "$rolled" > "$dir/rolled.count"
    [ "$rolled" -eq 0 ] || echo "post_review_findings: rolled up ${rolled} finding(s) into earlier threads" >&2
}

# post_review_findings PR_NUMBER HEAD_SHA REVIEW_TITLE FINDINGS_FILE
#   Partitions findings by label and by whether path:line is in the PR diff.
#   Important and on-diff → one atomic batch review POST (inline threads).
#   An important finding an open trusted thread already carries → the plain comment.
#   Everything else (nit, pre-existing, file-level line 0, out-of-diff) → one
#     plain gh pr comment naming the file for every entry (only the nit cap
#     drops findings, and nothing is anchored by guess).
#   Empty findings array → no findings posted. The "Code review" title still posts its
#     done marker with important=0.
#   A "Code review" finding may carry "rollup": {"earlier_fix_broken": false,
#   "answer_quote": "<text>"}. When every PRF_JQ_ROLLUP check passes it becomes a reply
#   on its newest earlier thread and leaves every count. Otherwise it posts as usual.
post_review_findings() {
    local prf_imp=0 prf_unanch=0 prf_rolled=0 _prf_in_findings=1
    local pr="$1" head_sha="$2" title="$3" findings_file="$4"
    local tmp; tmp="$(mktemp -d)"
    # `trap ... RETURN` is bash-only.  This file is SOURCED, and /pr-review
    # sources it from a zsh shell, where RETURN is not a signal: the trap
    # command errors ("undefined signal: RETURN") and the temp dir leaks.  zsh
    # scopes an in-function EXIT trap to that function, which is the same
    # cleanup semantics bash gets from RETURN — so branch on the shell.
    # Keep this inline at each call site: factoring it into a helper would scope
    # the trap to the helper, firing it the moment the helper returns.
    # shellcheck disable=SC2064
    if [ -n "${ZSH_VERSION:-}" ]; then
        trap "rm -rf '$tmp'" EXIT
    else
        trap "rm -rf '$tmp'" RETURN
    fi

    # Security-audit findings never roll up: only the "Code review" title qualifies.
    if [ "$title" = "Code review" ] && _prf_roll_up "$pr" "$head_sha" "$findings_file" "$tmp"; then
        findings_file="$tmp/kept.json"
        prf_rolled="$(cat "$tmp/rolled.count")"
        if [ "$prf_rolled" -gt 0 ] && [ "$(jq 'length' "$findings_file")" -eq 0 ]; then
            # Nothing is left to post, so the summary path writes the pr-review-done marker.
            unset _prf_in_findings
            rm -rf "$tmp"
            post_review_summary "$pr" "$title" \
                "No issues found that are new. ${prf_rolled} finding(s) repeat a class this PR already answered, and each is a reply on its earlier thread." "$head_sha"
            return
        fi
    fi

    local count
    count=$(jq 'length' "$findings_file")
    if [ "$count" -eq 0 ]; then
        _prf_done_maybe "$pr" "$head_sha" "$title" "$prf_imp" "$prf_unanch" 0 || return 1
        return 0
    fi

    # Normalize labels, sort Important > Nit > Pre-existing (score desc within a
    # label), and cap nits. Every later count is post-cap by construction.
    # A `pre-existing` label is refused on an added (+) line and on any file this
    # PR adds, since this PR introduced that code.  It is forced back to important
    # before anything else reads it.  A context line, an off-diff line, and a
    # line 0 / missing line on an existing file keep the label (case 38 pins the
    # off-diff case); those cannot be proven added, so they post as Pre-existing.
    # The diff is fetched once.  When the fetch fails or returns nothing (a 406
    # "diff too large", an empty diff), no line can be proven context, so every
    # pre-existing label is forced to important and posting continues down the
    # existing fallback path (all findings off-diff).  Both line sets below are
    # built from this one file.
    local diff_file="$tmp/pr.diff"
    local added_file="$tmp/added.json" demoted_file="$tmp/demoted.json"
    local diff_err="$tmp/pr.diff.err"
    if ! _prf_pr_diff "$pr" > "$diff_file" 2> "$diff_err" || [ ! -s "$diff_file" ]; then
        local diff_reason=""
        IFS= read -r diff_reason < "$diff_err" || true
        printf 'WARN: could not fetch diff for PR %s (%s); labeling pre-existing findings as important.\n' \
            "$pr" "${diff_reason:-empty diff}" >&2
        : > "$diff_file"
        jq 'map(if .label == "pre-existing" then .label = "important" else . end)' \
            "$findings_file" > "$demoted_file"
    else
        prf_diff_right_lines "$pr" added "$diff_file" \
            | jq -R 'split("\t") | .[0]+":"+.[1]' \
            | jq -s '.' > "$added_file"
        # A file this PR adds has no pre-existing content, so any pre-existing label
        # on it is demoted, including a whole-file (line 0 / missing line) finding
        # that never matches an added path:line.
        local newfiles_file="$tmp/newfiles.json"
        awk '
            /^diff --git / { is_new = 0 }
            /^--- \/dev\/null/ { is_new = 1 }
            is_new && /^\+\+\+ b\// { sub(/^\+\+\+ b\//, ""); print }
        ' "$diff_file" | jq -R '.' | jq -s '.' > "$newfiles_file"
        jq --slurpfile added "$added_file" --slurpfile newfiles "$newfiles_file" '
            map(if .label == "pre-existing"
                   and ((((.path // "") + ":" + (.line | tostring)) as $k | $added[0] | index($k) != null)
                        or ((.path // "") as $p | $newfiles[0] | index($p) != null))
                then .label = "important" else . end)' "$findings_file" > "$demoted_file"
    fi
    findings_file="$demoted_file"

    local norm_file="$tmp/normalized.json"
    jq --argjson cap "$PRF_NIT_CAP" "$PRF_JQ_LABEL"'
        [ to_entries[] | .value + {_i: .key, _label: (.value|prf_label)} ]
        | sort_by([ (.|prf_rank), -(.|prf_score), ._i ])
        | ( [ .[] | select(._label != "nit") ] + ([ .[] | select(._label == "nit") ] | .[:$cap]) )
        | sort_by([ (.|prf_rank), -(.|prf_score), ._i ])
        | map(del(._i, ._label))' "$findings_file" > "$norm_file"
    findings_file="$norm_file"

    # Build path:line set from the diff
    local lines_file="$tmp/lines.json"
    prf_diff_right_lines "$pr" "" "$diff_file" \
        | jq -R 'split("\t") | .[0]+":"+.[1]' \
        | jq -s '.' > "$lines_file"

    # Partition: file-level (line 0 sentinel) vs on-diff vs out-of-diff.
    # line 0 means "about the file as a whole, no anchor line" — the reviews
    # endpoint rejects it, so it is excluded from the batch POST by construction
    # rather than by relying on it missing the lineset.
    local on_file="$tmp/on.json" off_file="$tmp/off.json" file_file="$tmp/filelevel.json"
    local filelevel='((.line|type) == "number" and .line == 0)'
    jq "[.[] | select($filelevel)]" "$findings_file" > "$file_file"
    jq --slurpfile lineset "$lines_file" \
        "[.[] | select($filelevel | not)
              | select( (.path+\":\"+(.line|tostring)) as \$k | \$lineset[0] | index(\$k) != null )]" \
        "$findings_file" > "$on_file"
    jq --slurpfile lineset "$lines_file" \
        "[.[] | select($filelevel | not)
              | select( (.path+\":\"+(.line|tostring)) as \$k | \$lineset[0] | index(\$k) == null )]" \
        "$findings_file" > "$off_file"

    # Only an important finding on a diff line opens an inline thread. Nit and
    # pre-existing findings go to the plain comment wherever they sit, so no
    # unresolved thread of theirs can block the merge.
    local inline_file="$tmp/inline.json" low_file="$tmp/low.json"
    local off_imp_file="$tmp/off-imp.json" file_imp_file="$tmp/filelevel-imp.json"
    local prf_keep_imp="$PRF_JQ_LABEL"'[.[] | select(prf_label == "important")]'
    jq "$prf_keep_imp" "$on_file" > "$inline_file"
    jq "$prf_keep_imp" "$off_file" > "$off_imp_file"
    jq "$prf_keep_imp" "$file_file" > "$file_imp_file"
    jq "$PRF_JQ_LABEL"'[.[] | select(prf_label != "important")]' "$findings_file" > "$low_file"

    # An important finding that an open trusted thread already carries opens no
    # second thread. It moves to the plain comment, so its text is never lost.
    local dup_file="$tmp/dup.json" dup_count
    _prf_split_open_dups "$pr" "$inline_file" "$dup_file"
    dup_count=$(jq 'length' "$dup_file")

    local on_count off_count file_count low_count
    on_count=$(jq 'length' "$inline_file")
    off_count=$(jq 'length' "$off_imp_file")
    file_count=$(jq 'length' "$file_imp_file")
    low_count=$(jq 'length' "$low_file")

    # Counts for the pr-review-done marker. An important finding off a diff line
    # (out-of-diff or whole-file) is unanchored: no review thread carries it.
    local prf_count_imp="$PRF_JQ_LABEL"'[.[] | select(prf_label == "important")] | length'
    local prf_on_imp prf_off_imp prf_file_imp prf_rc=0
    prf_on_imp=$(jq "$prf_count_imp" "$on_file")
    prf_off_imp=$(jq "$prf_count_imp" "$off_file")
    prf_file_imp=$(jq "$prf_count_imp" "$file_file")
    prf_unanch=$(( prf_off_imp + prf_file_imp ))
    prf_imp=$(( prf_on_imp + prf_unanch ))

    # On-diff: batch review POST
    if [ "$on_count" -gt 0 ]; then
        local envelope="### ${title}

Found ${on_count} issue(s). See inline threads below.

${PRF_FOOTER}"
        local payload_file="$tmp/payload.json"
        # The agent marker sits on header line 3 (the shape labels.py writes) and
        # is written only for an allowlisted id, so a hostile value cannot inject
        # an HTML-comment terminator into the body.
        local comments_prog="$PRF_JQ_LABEL"'[.[] | {path, line, side:"RIGHT", body: (prf_header_with(prf_agent_line) + ((.body // "") | tostring | prf_safe))}]'
        jq -n \
            --arg sha "$head_sha" \
            --arg ev "COMMENT" \
            --arg body "$envelope" \
            --argjson comments "$(jq "$comments_prog" "$inline_file")" \
            '{commit_id: $sha, event: $ev, body: $body, comments: $comments}' \
            > "$payload_file"
        if ! "$GH_CMD" api --method POST \
            "repos/${REPO_SLUG}/pulls/${pr}/reviews" \
            --input "$payload_file"; then
            # The inline review never posted, so no thread anchors these findings.
            # A duplicate keeps its open thread, so only the new ones count.
            prf_unanch=$(( prf_unanch + on_count ))
            prf_rc=1
        fi
    fi

    # One plain comment for everything that opens no inline thread: important
    # findings off a diff line, and every nit or pre-existing finding.
    if [ "$off_count" -gt 0 ] || [ "$file_count" -gt 0 ] || [ "$low_count" -gt 0 ] || [ "$dup_count" -gt 0 ]; then
        local fallback_file="$tmp/fallback.txt"
        local fallback_count=$((file_count + off_count + low_count + dup_count))
        {
            printf '### %s\n\n' "$title"
            printf 'Found %d issue(s) not posted as inline threads:\n\n' "$fallback_count"
            if [ "$file_count" -gt 0 ]; then
                printf '**Whole-file findings**\n\n'
                jq -r "$PRF_JQ_LABEL"'to_entries[] | "\(.key + 1). `\(.value.path | tostring | prf_safe)` — " + (.value|prf_header) + (.value.body // "" | tostring | prf_safe) + "\n"' "$file_imp_file"
                printf '\n'
            fi
            if [ "$off_count" -gt 0 ]; then
                printf '**Findings on lines not present in the diff**\n\n'
                jq -r "$PRF_JQ_LABEL"'to_entries[] | "\(.key + 1). `\(.value.path | tostring | prf_safe):\(.value.line // "?" | tostring | prf_safe)` — " + (.value|prf_header) + (.value.body // "" | tostring | prf_safe) + "\n"' "$off_imp_file"
                printf '\n'
            fi
            if [ "$dup_count" -gt 0 ]; then
                # No label or score marker here: the open thread is the record.
                printf '**Already in an open review thread**\n\n'
                jq -r "$PRF_JQ_LABEL"'to_entries[] | "\(.key + 1). `\(.value.path | tostring | prf_safe):\(.value.line | tostring | prf_safe)` — " + (.value|prf_headline) + (.value.body // "" | tostring | prf_safe) + "\n"' "$dup_file"
                printf '\n'
            fi
            if [ "$low_count" -gt 0 ]; then
                printf '**Nits and pre-existing findings**\n\n'
                jq -r "$PRF_JQ_LABEL"'to_entries[] | "\(.key + 1). `" + (.value.path | tostring | prf_safe) + (if ((.value.line|type) == "number" and .value.line == 0) then "" else ":" + (.value.line // "?" | tostring | prf_safe) end) + "` — " + (.value|prf_header) + (.value.body // "" | tostring | prf_safe) + "\n"' "$low_file"
                printf '\n'
            fi
            printf '%s\n' "$PRF_FOOTER"
            # The reviews POST may be skipped, so prior_review_covers_head needs
            # this last line to count the head as reviewed. A failed POST leaves
            # it out, so the next pass reviews the head again.
            if [ "$prf_rc" -eq 0 ] && [[ "$head_sha" =~ ^[0-9a-f]{40}$ ]]; then
                printf '<!-- reviewed-head: %s -->\n' "$head_sha"
            fi
        } > "$fallback_file"
        "$GH_CMD" pr comment "$pr" --body-file "$fallback_file" || prf_rc=1
    fi
    _prf_done_maybe "$pr" "$head_sha" "$title" "$prf_imp" "$prf_unanch" "$prf_rc" || prf_rc=1
    return "$prf_rc"
}

# post_review_summary PR_NUMBER REVIEW_TITLE BODY [HEAD_SHA]
#   A 40-hex lowercase HEAD_SHA appends a hidden reviewed-head marker after
#   </details>, read by bin/lib/prior-review.sh.
#   Posts a single issue comment for the no-issues path (no findings survived the
#   filter).  The heading and footer are emitted by this function; callers pass
#   only the evidence body (e.g. "No issues found. Architecture clean.").
#   The comment is a collapsed <details> to save PR scroll space. Its one-line
#   summary says "no issues found", or that the time limit cut the review short
#   when the cut-short flag exists.
post_review_summary() {
    local pr="$1" title="$2" body="$3" head="${4:-}"
    local tmp; tmp="$(mktemp -d)"
    # Shell-branched cleanup — see post_review_findings for why RETURN alone leaks.
    # shellcheck disable=SC2064
    if [ -n "${ZSH_VERSION:-}" ]; then
        trap "rm -rf '$tmp'" EXIT
    else
        trap "rm -rf '$tmp'" RETURN
    fi

    local out="$tmp/summary.txt"
    body="$(printf '%s' "$body" | jq --raw-input --slurp --join-output "$PRF_JQ_LABEL"'prf_safe')" || return 1
    local headline="✅ ${title} — no issues found"
    _prf_cut_short && headline="⚠️ ${title} — the time limit cut this review short"
    printf '<details><summary>%s</summary>\n\n### %s\n\n%s\n\n%s\n\n</details>\n' \
        "$headline" "$title" "$body" "$PRF_FOOTER" > "$out"
    if [[ "$head" =~ ^[0-9a-f]{40}$ ]]; then
        printf '<!-- reviewed-head: %s -->\n' "$head" >> "$out"
    fi
    "$GH_CMD" pr comment "$pr" --body-file "$out" || return 1
    # post_review_findings posts the run's one marker itself while it sets _prf_in_findings.
    if [ "$title" = "Code review" ] && [ -z "${_prf_in_findings:-}" ]; then
        prf_post_review_done "$pr" "$head" 0 0 0 || return 1
    fi
    return 0
}

# prf_review_done_line TREE IMPORTANT UNANCHORED DEGRADED [FP]
#   Prints the pr-review-done marker line. FP is the reviewed head's PR diff
#   fingerprint, left out when empty. The grammar is owned by
#   tools/postplan-harness/harness/review_done.py MARKER_RE. Returns 1 on bad input.
prf_review_done_line() {
    local tree="$1" imp="$2" unanch="$3" deg="$4" fp="${5:-}"
    [[ "$tree" =~ ^[0-9a-f]{40}$ ]] || return 1
    [[ "$imp" =~ ^[0-9]+$ ]] || return 1
    [[ "$unanch" =~ ^[0-9]+$ ]] || return 1
    case "$deg" in 0|1) ;; *) return 1 ;; esac
    [ -z "$fp" ] || [[ "$fp" =~ ^[0-9a-f]{40}$ ]] || return 1
    printf '<!-- pr-review-done: v1 tree=%s important=%s unanchored=%s degraded=%s%s -->\n' \
        "$tree" "$imp" "$unanch" "$deg" "${fp:+ fp=$fp}"
}

# _prf_fingerprint BASE_REF HEAD — the PR diff fingerprint; rc 1 and no output on failure.
# Runs in a subshell, so nothing from the fingerprint lib leaks into the caller.
_prf_fingerprint() (
    GH_API_CMD="$GH_CMD api"
    command -v pdf_pr_fingerprint >/dev/null 2>&1 || . "$_PRF_LIB_DIR/pr-diff-fingerprint.sh" || exit 1
    pdf_pr_fingerprint "$REPO_SLUG" "$1" "$2"
)

# _prf_cut_short — true when the time limit stopped a reviewer in this session.
_prf_cut_short() { [ -n "${PRF_CUT_SHORT_FLAG:-}" ] && [ -e "$PRF_CUT_SHORT_FLAG" ]; }

# prf_post_review_done PR HEAD IMPORTANT UNANCHORED DEGRADED
#   Posts the pr-review-done marker comment for HEAD's tree. A HEAD that is not
#   40-hex reads the PR's current head and forces DEGRADED=1. A 40-hex HEAD also adds
#   the fp= field, computed for that HEAD; no fp when it can't be computed. Never
#   exits; returns 1
#   with a WARN on stderr when the marker could not be posted, and touches the
#   PRF_DONE_FAIL_FLAG file so the bin/pr-review-now runner settles the PR as a
#   degraded review instead of a clean one (fail closed on a missing record).
prf_post_review_done() {
    local pr="$1" head="$2" imp="$3" unanch="$4" deg="$5" tree line visible
    local view base="" fp="" reviewed=1 notes=""
    _prf_cut_short && deg=1
    if [ -s "${PRF_NOT_CHECKED_FILE:-}" ]; then
        notes="$(jq --raw-input --slurp --raw-output "$PRF_JQ_LABEL"'.[0:8000] | prf_safe' \
            "$PRF_NOT_CHECKED_FILE" 2>/dev/null)" || notes=""
    fi
    view=$("$GH_CMD" pr view "$pr" --json headRefOid,baseRefName \
        --jq '"\(.headRefOid) \(.baseRefName)"' 2>/dev/null) || view=""
    case "$view" in *" "*) base="${view#* }" ;; esac
    if ! [[ "$head" =~ ^[0-9a-f]{40}$ ]]; then
        head="${view%% *}"
        deg=1
        reviewed=0
    fi
    if [[ "$head" =~ ^[0-9a-f]{40}$ ]] \
        && tree=$("$GH_CMD" api "repos/${REPO_SLUG}/commits/$head" --jq .commit.tree.sha 2>/dev/null); then
        # A head read from the PR was never reviewed, so it gets no fingerprint.
        if [ "$reviewed" = 1 ] && [ -n "$base" ]; then
            fp="$(_prf_fingerprint "$base" "$head" 2>/dev/null)" || fp=""
        fi
    fi
    if line=$(prf_review_done_line "${tree:-}" "$imp" "$unanch" "$deg" "$fp"); then
        visible="/pr-review finished on tree \`${tree:0:12}\`: ${imp} important, ${unanch} not on a diff line"
        # Set by post_review_findings (dynamic scope); a direct call has none.
        [ "${prf_rolled:-0}" -gt 0 ] && visible="${visible}, ${prf_rolled} answered on earlier threads"
        [ "$deg" = 1 ] && visible="${visible}, review degraded"
        _prf_cut_short && visible="${visible} (the time limit stopped a reviewer)"
        [ -n "$notes" ] && visible="${visible}"$'\n\n'"**Not checked**"$'\n\n'"${notes}"
        if "$GH_CMD" pr comment "$pr" --body "$(printf '%s\n\n%s' "$visible" "$line")" >/dev/null; then
            return 0
        fi
    fi
    printf 'WARN: pr-review-done marker not posted for PR %s\n' "$pr" >&2
    : > "${PRF_DONE_FAIL_FLAG:-/tmp/pr-review-now-${pr}.done-failed}" 2>/dev/null || true
    return 1
}

# _prf_done_maybe PR HEAD TITLE IMPORTANT UNANCHORED RC
#   Posts the marker only for a "Code review" post. A nonzero RC marks it degraded.
#   Returns 1 when the marker post failed.
_prf_done_maybe() {
    local pr="$1" head="$2" title="$3" imp="$4" unanch="$5" rc="$6"
    [ "$title" = "Code review" ] || return 0
    local deg=0
    [ "$rc" = 0 ] || deg=1
    prf_post_review_done "$pr" "$head" "$imp" "$unanch" "$deg"
}

# ── Disposition half: reply in-thread and resolve ─────────────────────────────

# prf_review_threads PR_NUMBER
#   Emits one JSON object per review thread:
#     {id, isResolved, isOutdated, path, line, commentId, score, agent, body,
#      authorLogin, authorType, lastBody, lastAuthorLogin, lastAuthorType}
#   `authorLogin` / `authorType` describe the FIRST comment's author (the thread
#   root): GraphQL `author.login` and `author.__typename` (`User`, `Bot`, ...).
#   Both are "" when the root comment or its author is gone. list_trusted_open_threads
#   is the only consumer that keys on them. The trust rule is written four times:
#   there, in the `score` and `agent` filters below, and in `prf_trusted`. Change all four
#   together.
#   `lastBody` / `lastAuthorLogin` / `lastAuthorType` describe the thread's LATEST
#   comment (GraphQL `comments(last:1)`), which is the root on a single-comment
#   thread. All three are "" when absent. The post-plan harness reads them to
#   detect its own gate-hold marker reply.
#   `commentId` is the REST databaseId of the thread's FIRST comment — the id the
#   replies endpoint keys on.  `score` is read from header line 2
#   (`<!-- score: N -->`) and `agent` from header line 3 (`<!-- agent: X -->`),
#   the header post_review_findings writes. Both are null for a human thread, and
#   for a root author list_trusted_open_threads does not trust (backlog#2410),
#   and a legacy footer marker reads as null.
#   CAP: the first 100 threads only — no pagination.  A PR with more than 100
#   review threads silently truncates here; every caller inherits that cap.
#   A thread whose only comment was deleted yields commentId/body null, so the
#   `// ""` guards below are load-bearing (jq errors on `null | capture`).
prf_review_threads() {
    local pr="$1"
    local owner="${REPO_SLUG%%/*}" repo="${REPO_SLUG##*/}"
    "$GH_CMD" api graphql \
        -F owner="$owner" -F repo="$repo" -F pr="$pr" \
        -f query='
        query($owner:String!, $repo:String!, $pr:Int!) {
          repository(owner:$owner, name:$repo) {
            pullRequest(number:$pr) {
              reviewThreads(first:100) {
                nodes {
                  id isResolved isOutdated path line
                  comments(first:1) { nodes { databaseId body author { login __typename } } }
                  lastComment: comments(last:1) { nodes { body author { login __typename } } }
                }
              }
            }
          }
        }' \
        --jq '.data.repository.pullRequest.reviewThreads.nodes[]
              | {id, isResolved, isOutdated, path, line,
                 commentId: .comments.nodes[0].databaseId,
                 score: ([.comments.nodes[0] | select(.author.login == "a-jay85" or .author.__typename == "Bot" or (.author.login // "" | endswith("[bot]")))
                          | (.body // "")
                          | capture("\\A<!-- label: [a-z-]+ -->\\r?\\n<!-- score: (?<s>[0-9]+) -->") | .s | tonumber] | first),
                 agent: ([.comments.nodes[0] | select(.author.login == "a-jay85" or .author.__typename == "Bot" or (.author.login // "" | endswith("[bot]")))
                          | (.body // "")
                          | capture("\\A<!-- label: [a-z-]+ -->\\r?\\n<!-- score: [0-9.]+ -->\\r?\\n<!-- agent: (?<a>[A-Za-z0-9_-]{1,32}) -->") | .a] | first),
                 body: (.comments.nodes[0].body // ""),
                 authorLogin: (.comments.nodes[0].author.login // ""),
                 authorType: (.comments.nodes[0].author.__typename // ""),
                 lastBody: (.lastComment.nodes[0].body // ""),
                 lastAuthorLogin: (.lastComment.nodes[0].author.login // ""),
                 lastAuthorType: (.lastComment.nodes[0].author.__typename // "")}'
}

# prf_review_history PR_NUMBER
#   One JSON object on stdout: {"complete":bool,"threads":[{commentId, reviewId, path,
#   line, isResolved, label, bugClass, body, answers:[{kind, ref, evidence}]}]}.
#   Only threads with a trusted root author are listed, and only trusted replies count as
#   answers. An answer opens with "Fixed in <sha>" or "Deferred to a-jay85/IBL5-backlog#N".
#   `evidence` is the text a roll-up may quote: what follows the sha or the item number.
#   complete is false when GitHub holds more threads or replies than this read returned.
#   Returns 1 and prints nothing when the read fails.
# shellcheck disable=SC2016  # jq program, not shell expansion
PRF_JQ_HISTORY='def prf_trusted: (.author.login // "") as $l
  | $l == "a-jay85" or (.author.__typename // "") == "Bot" or ($l | endswith("[bot]"));
def prf_root: [(.body // "") | capture("\\A<!-- label: (?<label>[a-z-]+) -->\\r?\\n<!-- score: [0-9.]+ -->\\r?\\n(?:<!-- agent: [A-Za-z0-9_-]{1,32} -->\\r?\\n)?(?<word>\\*\\*[^\\n]*)")] | first;
def prf_class: [capture("\\A\\*\\*Important\\*\\* · bug class: `(?<c>[a-z0-9]+(?:-[a-z0-9]+)*)`") | .c] | first;
def prf_answer: (.body // "") as $b
  | ([$b | capture("\\AFixed in `?(?<ref>[0-9a-f]{7,40})`?(?![0-9A-Za-z-])(?<rest>[\\s\\S]*)\\z")] | first) as $fx
  | ([$b | capture("\\ADeferred to \\[?a-jay85/IBL5-backlog#(?<ref>[0-9]+)(?![0-9A-Za-z])(?:\\]\\([^()\\s]*\\))?(?<rest>[\\s\\S]*)\\z")] | first) as $df
  | if $fx then {kind: "fixed", ref: $fx.ref, evidence: $fx.rest}
    elif $df then {kind: "deferred", ref: $df.ref, evidence: $df.rest}
    else empty end;
.data.repository.pullRequest.reviewThreads as $rt
| {complete: ($rt.pageInfo.hasNextPage == false
              and all($rt.nodes[]; .comments.pageInfo.hasNextPage == false)),
   threads: [$rt.nodes[] | . as $t | (.comments.nodes[0] // {}) as $c
     | select($c.databaseId != null) | select($c | prf_trusted)
     | ($c | prf_root) as $r
     | {commentId: $c.databaseId, reviewId: $c.pullRequestReview.databaseId,
        path: $t.path, line: $t.line, isResolved: $t.isResolved,
        label: $r.label, bugClass: (($r.word // "") | prf_class), body: ($c.body // ""),
        answers: [$t.comments.nodes[1:][] | select(prf_trusted) | prf_answer]}]}'
prf_review_history() {
    local pr="$1" raw
    local owner="${REPO_SLUG%%/*}" repo="${REPO_SLUG##*/}"
    raw="$("$GH_CMD" api graphql -F owner="$owner" -F repo="$repo" -F pr="$pr" -f query='
        query reviewHistory($owner:String!, $repo:String!, $pr:Int!) {
          repository(owner:$owner, name:$repo) { pullRequest(number:$pr) {
            reviewThreads(first:100) { pageInfo { hasNextPage } nodes {
              isResolved path line
              comments(first:50) { pageInfo { hasNextPage } nodes {
                databaseId body author { login __typename } pullRequestReview { databaseId }
              } } } } } } }')" || return 1
    [ -n "$raw" ] || return 1
    printf '%s\n' "$raw" | jq -c "$PRF_JQ_HISTORY"
}

# list_open_review_findings PR_NUMBER
#   Human/agent-readable TSV of every UNRESOLVED review thread on the PR:
#     COMMENT_ID <TAB> SCORE <TAB> path:line <TAB> first line of the finding
#   Column 4 is the first line that is not blank and not a `<!-- ... -->` marker,
#   cut to 100 chars.
#   Empty output = every thread is dispositioned.  Feed COMMENT_ID straight into
#   resolve_review_finding.  Threads whose sole comment was deleted have no
#   COMMENT_ID to reply to, so they are skipped rather than listed as "null".
list_open_review_findings() {
    local pr="$1"
    prf_review_threads "$pr" \
        | jq -r 'select(.isResolved == false and .commentId != null)
                 | [ (.commentId|tostring),
                     (if .score == null then "-" else (.score|tostring) end),
                     ((.path // "?") + ":" + (if .line == null then "?" else (.line|tostring) end)),
                     (.body | split("\n") | map(select(test("^\\s*(<!--.*-->)?\\s*$") | not)) | (.[0] // "") | .[0:100]) ]
                 | @tsv'
}

# list_trusted_open_threads PR_NUMBER [--include-outdated]
#   One compact JSON object per review thread a pipeline run may ACT on
#   (fix or decline). Same object shape as prf_review_threads. A thread qualifies
#   only when ALL hold:
#     isResolved == false          still open
#     isOutdated == false          the anchored diff hunk still exists. Default:
#                                  an outdated thread is never actioned (it still
#                                  holds auto-merge via pr_unresolved_findings_hold).
#                                  With --include-outdated, outdated threads ARE
#                                  listed (line is null on them); the post-plan
#                                  harness Phase 4.5 passes the flag so a re-run can
#                                  fix or decline threads left open by earlier runs.
#     commentId != null           the root comment exists, so a reply can land
#     trusted root author          authorLogin == "a-jay85"
#                                  OR authorType == "Bot"
#                                  OR authorLogin ends with "[bot]"
#   Trust is structural (owner login, or GitHub's Bot type / suffix); there is no
#   allowlist file. Only the ROOT comment's author counts; later replies never
#   promote or demote a thread.
#   CAP: inherits the 100-thread page from prf_review_threads. At exactly 100
#   nodes the list is unknowable, so this prints nothing, writes a note to
#   stderr, and returns 2. Callers treat rc 2 as "skip ingestion"; the hold
#   predicate independently reports unresolved-findings-cap.
#   Any other option prints "unknown option" to stderr, prints nothing, returns 2.
#   Empty output means "nothing to action", never "safe to merge".
list_trusted_open_threads() {
    local pr="$1"
    local include_outdated=false
    local opt
    for opt in "${@:2}"; do
        case "$opt" in
            --include-outdated) include_outdated=true ;;
            *)
                echo "list_trusted_open_threads: unknown option '$opt'" >&2
                return 2 ;;
        esac
    done
    local all count
    all=$(prf_review_threads "$pr") || return 1
    count=$(printf '%s\n' "$all" | grep -c '^{')
    if [ "$count" -ge 100 ]; then
        echo "list_trusted_open_threads: PR #$pr hit the 100-thread page cap; skipping" >&2
        return 2
    fi
    printf '%s\n' "$all" \
        | jq -c --argjson inc "$include_outdated" \
             'select(.isResolved == false
                     and ($inc or .isOutdated == false)
                     and .commentId != null)
              | select(.authorLogin == "a-jay85"
                       or .authorType == "Bot"
                       or (.authorLogin | endswith("[bot]")))'
}

# reply_review_thread PR_NUMBER COMMENT_ID BODY
#   Posts BODY as a threaded REPLY to COMMENT_ID and leaves the thread OPEN.
#   The post-plan harness uses it to mark a thread it will not fix (gate-path
#   hold) without resolving it, so the thread keeps holding arming condition (11).
#   Returns 2 on a malformed COMMENT_ID, 1 when COMMENT_ID owns no thread on the
#   PR or the POST fails. Prints nothing.
reply_review_thread() {
    local pr="$1" cid="$2" body="$3"
    case "$cid" in
        ''|*[!0-9]*) echo "reply_review_thread: COMMENT_ID must be numeric, got '$cid'" >&2; return 2 ;;
    esac
    local tid
    tid=$(prf_review_threads "$pr" | jq -r --argjson cid "$cid" \
        'select(.commentId == $cid) | .id' | head -1)
    if [ -z "$tid" ]; then
        echo "reply_review_thread: comment ${cid} owns no review thread in the first 100 on PR #${pr}" >&2
        return 1
    fi
    "$GH_CMD" api --method POST \
        "repos/${REPO_SLUG}/pulls/${pr}/comments/${cid}/replies" \
        -f body="$body" >/dev/null || return 1
}

# resolve_review_finding PR_NUMBER COMMENT_ID BODY
#   Dispositions one review finding: posts BODY as a threaded REPLY to
#   COMMENT_ID, then marks the containing thread resolved.  BODY should say what
#   happened — "Fixed in <sha> — <what changed>" or why it is being declined.
#   Prints the thread's post-mutation isResolved value.  Returns 1 if COMMENT_ID
#   matches no thread on the PR, 2 on a malformed COMMENT_ID.
#
#   Use this INSTEAD of `gh pr comment` when announcing that a finding is
#   handled: a top-level comment leaves the thread open forever.
#   After a successful resolve that leaves PR with no other unresolved thread, it
#   dispatches update-behind-prs.yml with settle=true (prf_line_dispatch). The
#   dispatch writes only to stderr and never changes stdout or the return code.
resolve_review_finding() {
    local pr="$1" cid="$2" body="$3"
    case "$cid" in
        ''|*[!0-9]*) echo "resolve_review_finding: COMMENT_ID must be numeric, got '$cid'" >&2; return 2 ;;
    esac

    local tid
    tid=$(prf_review_threads "$pr" | jq -r --argjson cid "$cid" \
        'select(.commentId == $cid) | .id' | head -1)
    if [ -z "$tid" ]; then
        echo "resolve_review_finding: comment ${cid} owns no review thread in the first 100 on PR #${pr}" >&2
        return 1
    fi

    # -f (raw-field) sends BODY as a literal string: no temp file, and no `@file`
    # expansion to escape from — a finding reply routinely starts with a backtick
    # or contains newlines.
    "$GH_CMD" api --method POST \
        "repos/${REPO_SLUG}/pulls/${pr}/comments/${cid}/replies" \
        -f body="$body" >/dev/null || return 1

    local resolved resolve_rc=0
    resolved=$("$GH_CMD" api graphql -F tid="$tid" -f query='
        mutation($tid: ID!) {
          resolveReviewThread(input:{threadId:$tid}) { thread { id isResolved } }
        }' \
        --jq '.data.resolveReviewThread.thread.isResolved') || resolve_rc=$?
    [ -n "$resolved" ] && printf '%s\n' "$resolved"
    if [ "$resolve_rc" -eq 0 ] && [ "$resolved" = true ]; then
        prf_line_dispatch "$pr" "$tid"
    fi
    return "$resolve_rc"
}

# prf_line_ready PR [RESOLVED_TID]
#   Prints one verdict word for the merge line (backlog#2147). Read-only; returns 0.
#     ready         open, auto-merge armed, base master, and no unresolved review
#                   thread other than RESOLVED_TID (excluded so a read that lags
#                   the mutation still counts the just-resolved thread as closed)
#     open-threads  another unresolved thread (outdated ones count, as GitHub's
#                   conversation-resolution rule does), or the read hit the
#                   100-thread cap of prf_review_threads
#     not-armed     closed, auto-merge off, or a base other than master
#     read-failed   a gh read failed or returned unparseable JSON
prf_line_ready() {
    local pr="$1" tid="${2:-}" meta armed threads total open
    if ! meta=$("$GH_CMD" pr view "$pr" --repo "$REPO_SLUG" \
            --json state,baseRefName,autoMergeRequest 2>/dev/null); then
        echo read-failed; return 0
    fi
    armed=$(jq -r 'if .state == "OPEN" and .baseRefName == "master" and .autoMergeRequest != null then "armed" else "not-armed" end' <<<"$meta" 2>/dev/null) || armed=""
    case "$armed" in
        armed) ;;
        not-armed) echo not-armed; return 0 ;;
        *) echo read-failed; return 0 ;;
    esac
    if ! threads=$(prf_review_threads "$pr" 2>/dev/null); then echo read-failed; return 0; fi
    total=$(jq -s 'length' <<<"$threads" 2>/dev/null) || { echo read-failed; return 0; }
    if [ "$total" -ge 100 ]; then echo open-threads; return 0; fi
    open=$(jq -s --arg tid "$tid" '[.[] | select(.isResolved == false and .id != $tid)] | length' <<<"$threads" 2>/dev/null) || { echo read-failed; return 0; }
    if [ "$open" -gt 0 ]; then echo open-threads; else echo ready; fi
    return 0
}

# prf_line_dispatch PR [RESOLVED_TID]
#   Starts a settle merge-line pass when prf_line_ready says ready. Same shape
#   as line_dispatch in bin/settle-pr-status: ref master, settle=true. A bare
#   dispatch would cancel a live push pass, and a pr=N dispatch breaks the
#   one-at-a-time line. Fail-soft: every line goes to stderr; always returns 0.
prf_line_dispatch() {
    local pr="$1" tid="${2:-}" verdict
    verdict=$(prf_line_ready "$pr" "$tid")
    if [ "$verdict" != ready ]; then
        echo "resolve_review_finding: no merge-line dispatch for PR #${pr} (${verdict})" >&2
        return 0
    fi
    if printf '%s' '{"ref":"master","inputs":{"settle":"true"}}' | "$GH_CMD" api --method POST \
            "repos/${REPO_SLUG}/actions/workflows/update-behind-prs.yml/dispatches" --input - >/dev/null 2>&1; then
        echo "resolve_review_finding: last thread on PR #${pr} resolved; dispatched update-behind-prs.yml (settle)" >&2
    else
        echo "resolve_review_finding: dispatch of update-behind-prs.yml failed for PR #${pr}; the pr-cycle-tick pass is the backstop" >&2
    fi
    return 0
}
