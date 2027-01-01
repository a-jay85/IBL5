#!/usr/bin/env bash
# bin/lib/burndown-memory.sh: sourced. The PR comment marker that lets /pr-burndown remember
# an owner's pick or complaint across runs. bm_body and bm_post write it; bm_card_lines reads
# it for bin/pr-triage --card. The comment's first line is exactly
#   <!-- pr-burndown-memory:v1 BASE64 -->
# where BASE64 encodes {"kind":K,"sha":S,"text":T}: K is pick or complaint, S the 40-hex PR
# head the owner answered on, T one line of 1 to 300 characters. A pick may also carry
# "merges":true|false, copied from the option the owner chose. The base64 alphabet has no
# "-" or ">", so owner text can never close the comment early or start a second marker.
[ -n "${_BURNDOWN_MEMORY_SH_LOADED:-}" ] && return 0
_BURNDOWN_MEMORY_SH_LOADED=1
BM_PREFIX='<!-- pr-burndown-memory:v1 '
# bm_marker: the valid payload in one comment's first line, or nothing.
# bm_pick_merges: does a pick payload merge the PR? The recorded flag decides. Picks from before
# the flag existed fall back to exact labels; an unlisted label reads as "does not merge".
BM_JQ_DEFS='
def bm_marker($p):
  (.body // "" | split("\n")[0] // "" | rtrimstr("\r")) as $l
  | select(($l | startswith($p)) and ($l | endswith(" -->")))
  | ($l | ltrimstr($p) | rtrimstr(" -->")) as $b
  | select($b | test("^[A-Za-z0-9+/]+={0,2}$"))
  | (try ($b | @base64d | fromjson) catch null) as $m
  | select(($m | type) == "object")
  | select(($m.kind == "pick" or $m.kind == "complaint")
      and ($m.sha | type == "string" and test("^[0-9a-f]{40}$"))
      and ($m.text | type == "string" and length > 0 and length <= 300 and (test("[\r\n]") | not)))
  | $m;
def bm_pick_merges:
  if has("merges") then .merges == true
  else (.text | split(":")[0]) as $label
    | any(("Merge it", "Merge it anyway", "Merge", "Force the merge", "Sign off and merge", "Looks right, merge it"); . == $label)
  end;
'

# bm_body <kind> <sha> <text> [merges]: print the comment body. rc 2 with no stdout on bad input.
bm_body() {
    local kind="$1" sha="$2" text="$3" merges="${4:-}"
    case "$kind" in pick|complaint) ;; *) echo "bm_body: kind must be pick or complaint, got '$kind'" >&2; return 2 ;; esac
    [[ "$sha" =~ ^[0-9a-f]{40}$ ]] || { echo "bm_body: sha must be 40 lowercase hex" >&2; return 2; }
    case "$kind:$merges" in *:|pick:true|pick:false) ;; *) echo "bm_body: merges must be true or false, on a pick only, got '$merges'" >&2; return 2 ;; esac
    text=$(printf '%s' "$text" | tr '\r\n\t' '   ' | sed -E 's/ +/ /g; s/^ //; s/ $//')
    [ -n "$text" ] || { echo "bm_body: text is empty" >&2; return 2; }
    text="${text:0:300}"
    jq -rn --arg k "$kind" --arg s "$sha" --arg t "$text" --arg m "$merges" --arg p "$BM_PREFIX" \
        '($p + ({kind: $k, sha: $s, text: $t} + (if $m == "" then {} else {merges: ($m == "true")} end) | tojson | @base64) + " -->"), "",
         "pr-burndown remembers this \($k) on \($s[0:7]): \($t)"'
}

# bm_post <pr> <kind> <sha> <text> [merges]: post the marked comment on PR <pr> with gh on PATH.
bm_post() {
    local body
    [[ "${1:-}" =~ ^[0-9]+$ ]] || { echo "bm_post: PR must be a number" >&2; return 2; }
    body=$(bm_body "${2:-}" "${3:-}" "${4:-}" "${5:-}") || return 2
    gh pr comment "$1" -R a-jay85/IBL5 --body "$body"
}

# bm_card_lines: stdin is a JSON array of comments, from `gh api` or from `gh pr view --json`.
# Only an OWNER/MEMBER/COLLABORATOR comment counts; a stranger's marker is ignored (backlog#2410).
# Prints "  <kind> <sha> <text>" per valid marker, oldest first. Only the whole first line
# of a body counts. A comment that fails any check is skipped and never blanks the rest.
# An empty or null body reads as an empty first line and is skipped.
bm_card_lines() {
    jq -r --arg p "$BM_PREFIX" "$BM_JQ_DEFS"'.[] | select((.author_association // .authorAssociation) | . == "OWNER" or . == "MEMBER" or . == "COLLABORATOR")
        | bm_marker($p) | "  \(.kind) \(.sha) \(.text)"'
}

# bm_merge_pick <sha> <merged-at>: stdin is a JSON array of comments. Prints true when the
# newest OWNER pick on that exact head, made at or before the merge, is a merging one. Else false.
bm_merge_pick() {
    jq -r --arg p "$BM_PREFIX" --arg sha "$1" --arg at "$2" "$BM_JQ_DEFS"'
        [ .[] | select((.author_association // .authorAssociation) == "OWNER")
          | (.created_at // .createdAt // "") as $c
          | select($c != "" and $c <= $at)
          | bm_marker($p) | select(.kind == "pick" and .sha == $sha)
          | {at: $c, merges: bm_pick_merges} ]
        | sort_by(.at) | last | . != null and .merges'
}
