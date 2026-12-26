# shellcheck shell=bash
# Shared Verification Matrix row parser. Sourced by bin/check-plan, bin/cloud-build,
# bin/lib/prefire-verify, bin/lib/plan-checks-block and bin/lib/plan-scope-conformance. A matrix row is `| N | what | type | timing | location |`.
# A pipe inside a cell is written `\|`; it is swapped for a sentinel before the
# split and restored afterward, so the restored cell is the runnable command.

MSEN=$'\001'

mtrim() { _s="${1#"${1%%[![:space:]]*}"}"; printf '%s' "${_s%"${_s##*[![:space:]]}"}"; }

# mtrim_v <var> <string> — same trim as mtrim, assigned to <var> in the
# current shell (no subshell). <var> is always a literal name chosen by the
# caller, never plan data. Scratch is _mtv_s so a caller's _s survives.
mtrim_v() { _mtv_s="${2#"${2%%[![:space:]]*}"}"; printf -v "$1" '%s' "${_mtv_s%"${_mtv_s##*[![:space:]]}"}"; }

# matrix_split <row> — sets MC_NUM / MC_TYPE / MC_TIME / MC_LOC (trimmed, any
# surrounding backticks stripped, pipes restored) and MC_PIPES (count of
# STRUCTURAL pipes, i.e. after escaped pipes are hidden). Returns 1 for a
# separator row or a row with no location cell.
matrix_split() {
    case "$1" in
        *[!\ \|:-]*) : ;;
        *) return 1 ;;              # separator / all-dashes row
    esac
    _r="${1//\\|/$MSEN}"
    IFS='|' read -r _lead MC_NUM MC_WHAT MC_TYPE MC_TIME MC_LOC _rest <<< "$_r"
    _mp_t="${_r//[!|]/}"
    # shellcheck disable=SC2034  # read by bin/check-plan gates
    MC_PIPES=${#_mp_t}
    mtrim_v MC_NUM "$MC_NUM"; mtrim_v MC_TYPE "$MC_TYPE"; mtrim_v MC_TIME "$MC_TIME"
    mtrim_v MC_WHAT "$MC_WHAT"
    mtrim_v MC_LOC "${MC_LOC//$MSEN/|}"
    case "$MC_LOC" in '`'*'`') mtrim_v MC_LOC "${MC_LOC#\`}"; mtrim_v MC_LOC "${MC_LOC%\`}" ;; esac
    [ -n "$MC_LOC" ] || return 1
    return 0
}

# plan_matrix_visible <plan-file | -> prints the plan without its fenced lines.
# Closer rule is gate T's (_FENCE_STRIP_AWK in bin/check-plan), for ``` and ~~~:
# a bare run of the opener's character, at least as long as the opener.
# Opener rule is FENCE_AWK's in bin/cloud-build: an opener may follow list or
# quote marks, a backtick opener has no other backtick on its line, and a fence
# opened in a quote ends with that quote.
# Returns 3, with one reason line on stderr, when a fence hides a real row:
#   - a fence that hides a matrix row never closes, holds another opener of its
#     own kind, or runs over the heading that follows the matrix;
#   - every row under the matrix heading is fenced.
# A closed fence that holds an example row beside visible rows is dropped, unless it also
# covers a `## ` line: that text reads the same as an unclosed fence that a later block
# closes, so it is refused and the reason names the line.
_PMR_VISIBLE_AWK='
    function fence_run(s,   t) {
        run_char = ""
        if (match(s, /^[ \t]*`+/) || match(s, /^[ \t]*~+/)) {
            t = substr(s, RSTART, RLENGTH); gsub(/[ \t]/, "", t)
            run_char = substr(t, 1, 1); return length(t)
        }
        return 0
    }
    function is_heading(s) { return s ~ /^## / }
    function is_matrix_heading(s) { return s ~ /^## Verification Matrix/ }  # fence-aware: this walk tracks fences itself
    function is_matrix_header(s) { return tolower(s) ~ /\|[ \t]*what to verify[ \t]*\|/ }  # fence-aware: this walk tracks fences itself
    function is_row(s) { return s ~ /^[ \t]*\|[ \t]*[^-:|# \t]/ && !is_matrix_header(s) }
    # A row with the five cells plan_matrix_rows needs. Under the matrix heading that
    # function runs it whatever precedes it: a sub-heading, prose or another header.
    function is_full_row(s) { gsub(/\\[|]/, "", s); sub(/[|][ \t]*$/, "", s); return s ~ /^[|]/ && gsub(/[|]/, "", s) >= 5 }
    # The first thing wrong with the open fence is the one to report.
    function spoil(reason) { if (!broken) why = reason; broken = 1 }
    function judge() { if (!bad_line && hidden > 0 && broken) { bad_line = open_line; bad_rows = hidden; bad_why = why } }
    # The first row can sit below a blank or comment line, or outside the table. A | line
    # there is a row of the matrix unless a |---| line follows, which makes it the header
    # of another table.
    function settle(s) {
        if (!pend) return
        if (s ~ /^[ \t]*\|[ \t:|]*-[ \t:|-]*$/) in_tab = 0
        else sec_visible++
        pend = 0
    }
    {
        text = $0
        if (in_fence && quoted) {
            if (text ~ /^[ \t]*>/) { quoted = 2; sub(/^[ \t]*>([ \t]*>)*/, "", text) }
            else if (text ~ /^[ \t]*$/ || (quoted == 2 && text !~ /^[ \t]*(```+|~~~+)[ \t]*$/)) { judge(); in_fence = 0 }
        }
        if (!in_fence) {
            quoted = 0
            if (match(text, /^[ \t]*(([-*+]|[0-9]+[.)])[ \t]+|>[ \t]*)+/)) {
                quoted = (substr(text, 1, RLENGTH) ~ />/)
                text = substr(text, RLENGTH + 1)
            }
        }
        n = fence_run(text)
        if (!in_fence && run_char == "`" && text ~ /^[ \t]*`+[^`]+`/) n = 0  # a code span
        if (in_fence) {
            if (run_char == open_char && n >= fence_len) {
                if (text ~ /^[ \t]*(`+|~+)[ \t]*$/) { judge(); in_fence = 0; next }
                spoil("holds another fence opener at line " NR ". Close the fence before that line")
            }
            if (is_matrix_heading($0) || is_matrix_header($0)) f_tab = 1
            else if (is_heading($0)) { if (tab && hidden > 0) spoil("covers the heading at line " NR ". Close the fence before that heading, or move the example out of the matrix section"); f_tab = 0 }
            if (f_tab && is_row($0)) { hidden++; if (sec) sec_hidden++ }
            next
        }
        if (n >= 3) {
            in_fence = 1; fence_len = n; open_char = run_char; open_line = NR
            hidden = 0; broken = 0; f_tab = tab; settle(""); in_tab = 0; next
        }
        settle($0)
        if (is_matrix_heading($0)) { sec = 1; tab = 1; in_tab = 0 }
        else if (is_heading($0)) { sec = 0; tab = 0 }
        else if (is_matrix_header($0)) { tab = 1; in_tab = 1; gap = 0; note = 0 }
        else if (in_tab && (note || $0 ~ /^[ \t]*(<!--|$)/)) { gap = 1; note = ($0 !~ /-->/ && (note || $0 ~ /<!--/)) }
        else if ($0 !~ /^[ \t]*\|/) in_tab = 0
        else if (sec && in_tab && is_row($0)) { if (gap) pend = 1; else sec_visible++ }  # a legend table holds no matrix row
        else if (sec && is_row($0) && is_full_row($0)) pend = 1
        print
    }
    END {
        settle("")
        if (in_fence) { broken = 0; spoil("is never closed. Add its closing line"); judge() }
        if (bad_line) {
            printf "a code fence opened at line %d hides %d matrix row(s) and %s\n", bad_line, bad_rows, bad_why > "/dev/stderr"
            exit 3
        }
        if (sec_hidden > 0 && sec_visible == 0) {
            printf "every row under the matrix heading sits inside a code fence\n" > "/dev/stderr"
            exit 3
        }
    }
'
plan_matrix_visible() {
    if [ "$1" = - ]; then awk "$_PMR_VISIBLE_AWK"; else awk "$_PMR_VISIBLE_AWK" < "$1"; fi
}

# plan_matrix_rows <plan-file> — prints "<num><TAB><command>" for each runnable
# row of the plan's `## Verification Matrix` section. Runnable means: a real
# data row, whole-cell CLI-executable type, post-impl timing, not a one-time
# check, and not a post-merge location. Returns 2 when the plan has no
# unfenced Verification Matrix heading, or when plan_matrix_visible reports a
# hidden row (its reason is on stderr). Returns 0 otherwise (zero runnable rows
# is valid).
plan_matrix_rows() {
    local plan="$1" in_matrix=0 found=0 line type_lc body
    [ -f "$plan" ] || return 2
    body=$(plan_matrix_visible "$plan") || return 2
    while IFS= read -r line || [ -n "$line" ]; do
        case "$line" in
            '## Verification Matrix'*) in_matrix=1; found=1; continue ;;  # fence-aware: body comes from plan_matrix_visible, which drops fenced lines
            '## '*) in_matrix=0; continue ;;
        esac
        [ "$in_matrix" -eq 1 ] || continue
        case "$line" in '|'*) : ;; *) continue ;; esac
        matrix_split "$line" || continue
        case "$MC_NUM" in ''|'#') continue ;; esac
        type_lc="${MC_TYPE,,}"
        # whole-cell match, optional parenthesized annotation
        [[ "$type_lc" =~ ^cli[-\ ]executable(\ *\([^\)]*\))?$ ]] || continue
        case "$MC_TIME" in *post-impl*) : ;; *) continue ;; esac
        case "$MC_WHAT" in *'(one-time-check:'*) continue ;; esac
        case "$MC_LOC" in *'post-merge:'*) continue ;; esac
        printf '%s\t%s\n' "$MC_NUM" "$MC_LOC"
    done <<< "$body"
    [ "$found" -eq 1 ] || return 2
    return 0
}

# --- row helpers shared with prefire-verify and plan-checks-block ----------
# (moved from prefire-verify)
# strip_shell_comment <cmd> — prints cmd without a trailing shell comment: an
# unquoted, unescaped `#` at the start or after a space or tab, and the rest of
# the line. A `#` inside quotes, after a backslash, or inside a word (a URL
# `#anchor`, `$#`, `${#x}`) stays. An unclosed quote prints cmd unchanged, so a
# row the scanner cannot read keeps its full text. Trailing whitespace is
# trimmed. Only the exact-match checks call it (is_whole_suite_cmd,
# is_parse_only_cmd). PLAN_ROW_LOCAL_RE, the docker check, the remote-host
# guard and row_ci_needs read the full row, so a comment can still pin a row
# local and can never send one to CI.
strip_shell_comment() {
    local s="$1" i=0 n=${#1} q="" ch prev=" "
    while [ "$i" -lt "$n" ]; do
        ch="${s:$i:1}"
        if [ -n "$q" ]; then
            if [ "$ch" = "\\" ] && [ "$q" = '"' ]; then i=$((i + 1))
            elif [ "$ch" = "$q" ]; then q=""; fi
        else
            case "$ch" in
                "'"|'"') q="$ch" ;;
                "\\") i=$((i + 1)); ch="x" ;;
                '#') case "$prev" in ' '|$'\t') break ;; esac ;;
            esac
        fi
        prev="$ch"
        i=$((i + 1))
    done
    if [ -n "$q" ]; then printf '%s' "$s"; return 0; fi
    mtrim "${s:0:$i}"
}

CD_IBL5_RE='^cd[[:space:]]+ibl5[[:space:]]*&&[[:space:]]*(.*)$'
# A bare worktree suite wrapper: bin/e2e-wt <slug> (the full Playwright suite,
# CI job E2E Tests) or bin/db-test-up [<slug>] (PHPUnit against a seeded DB,
# CI jobs test and db-integration in tests.yml). Both workflows run on every
# PR, stacked PRs included (bin/test-plan-checks-block pins the triggers). Any
# extra argument, pipe, chain or cd prefix falls through and the row runs.
PLAN_ROW_SUITE_WRAPPER_RE='^(bin/e2e-wt[[:space:]]+[A-Za-z0-9][A-Za-z0-9._-]*|bin/db-test-up([[:space:]]+[A-Za-z0-9][A-Za-z0-9._-]*)?)$'
is_whole_suite_cmd() {
    local c
    c=$(strip_shell_comment "$1")
    c="${c#"${c%%[![:space:]]*}"}"
    c="${c%"${c##*[![:space:]]}"}"
    [[ "$c" =~ $PLAN_ROW_SUITE_WRAPPER_RE ]] && return 0
    if [[ "$c" =~ $CD_IBL5_RE ]]; then c="${BASH_REMATCH[1]}"; fi
    case "$c" in
        'vendor/bin/phpunit'|'vendor/bin/phpunit --no-progress'|'composer run analyse'|'composer run analyse:tests'|'composer run test'|'composer test') return 0 ;;
    esac
    return 1
}

# A loop over one family of shell harnesses, in exactly one shape:
#   for <var> in bin/test-<prefix>*; do "$<var>" || exit 1; done
# <prefix> is letters, digits and dashes, and the glob ends in one `*`. A trailing
# comment is stripped first. On a match it prints the glob and exits 0. Anything
# else exits 1: a pipe, env var, `;` chain, extra body command, `$(...)` list,
# quoted glob, second glob, `cd` prefix, or a glob outside bin/test-*.
PLAN_ROW_HARNESS_LOOP_RE='^for[[:space:]]+([A-Za-z_][A-Za-z0-9_]*)[[:space:]]+in[[:space:]]+(bin/test-[A-Za-z0-9][A-Za-z0-9-]*\*)[[:space:]]*;[[:space:]]*do[[:space:]]+"\$([A-Za-z_][A-Za-z0-9_]*)"[[:space:]]*\|\|[[:space:]]*exit[[:space:]]+1[[:space:]]*;[[:space:]]*done$'
harness_loop_glob() {
    local c
    c=$(strip_shell_comment "$1")
    c="${c#"${c%%[![:space:]]*}"}"
    c="${c%"${c##*[![:space:]]}"}"
    [[ "$c" =~ $PLAN_ROW_HARNESS_LOOP_RE ]] || return 1
    [ "${BASH_REMATCH[1]}" = "${BASH_REMATCH[3]}" ] || return 1
    printf '%s\n' "${BASH_REMATCH[2]}"
}

# Exit 0 when the row, minus a trailing comment, only parses or lints files: one `bash -n`, `sh -n` or
# `shellcheck` call with no `&`, `;`, `|`, `$(`, backtick, `<(` or `>(`. Such a row
# can name bin/db-test-up without running it, so prefire-verify skips the DB
# probe for it. Anything chained still probes (fail toward probing).
is_parse_only_cmd() {
    local c
    c=$(strip_shell_comment "$1")
    c="${c#"${c%%[![:space:]]*}"}"
    case "$c" in
        *'&'*|*';'*|*'|'*|*'$('*|*'`'*|*'<('*|*'>('*) return 1 ;;
        'bash -n '*|'sh -n '*|'shellcheck '*) return 0 ;;
    esac
    return 1
}

# DB-touching rows. prefire-verify probes the DB only for a DB row that stays
# local, and row_ci_needs uses this regex to decide the CI job starts the db stack.
PLAN_ROW_DB_RE='db-query|docker|--group[= ]database|DatabaseIntegration|db-test-up|run-migrations|mariadb'

# ROW_ENV_AWK reads a row the way a shell would and prints the first thing in it that comes from
# the environment: a variable name, `*` for a dump of the whole environment, or `?` for text it
# cannot follow. It prints nothing only when it can show that every read sees a value the row set.
# So an unusual shape costs a re-run and never a stale pass.
# An assignment counts when it is a command of its own, is sure to have run, and is still in scope:
#   ;  newline      counts from there on
#   a && D=x        counts until that list ends or meets ||
#   a || D=x        never counts, and neither does D=x in a pipeline or before &
#   ( ) $( ) ` ` loop, branch, function and case bodies   count inside that body only
# { } and `if true` run in place, so they pass their assignments on. A single-quoted $D and
# printenv D reach another process, so they need an exported D. A word after `sh -c`, eval or trap
# is read as a script of its own. Arithmetic also reads a bare name: in (( )), $(( )), [[ a -gt b ]],
# ${v:a:b}, an array index and `declare -i`.
ROW_ENV_AWK=$(cat <<'AWK'
function die(what) { if (!found) { found = 1; print what } }
function ident(w) { return w ~ /^[A-Za-z_][A-Za-z0-9_]*$/ }
function visible(v, exported,    i) {
    for (i = n; i > 0; i--) if (nm[i] == v && (!exported || ex[i])) return 1
    return 0
}
function add(v, x, lst) { n++; nm[n] = v; ex[n] = x; ls[n] = lst; fr[n] = F }
# An assignment word is not in force until its command ends, so `D=x cmd $D` waits in late[].
function rd(v) {
    if (v ~ /^(TMPDIR|PWD|PIPESTATUS)$/ || redir[F] == 1) return
    if (v == "PATH" && W[F] ~ /^PATH=/) return
    if (visible(v, 0)) return
    if (index(plain[F], " " v " ")) late[F] = late[F] v " "
    else die(v)
}
# Arithmetic runs the text it is given: a bare name is a variable, and so is a name found in the value
# of a variable. rda(v) is a read of v there. It stops when the row gives v a value with a name in it,
# in whichever order the two come (lit[] and arn[] hold for the whole row).
function rda(v) { rd(v); arn[v] = 1; if (lit[v]) die("?") }
function setval(v, w, x, e,    k, i, c) {
    c = split(e, k, " "); for (i = 1; i <= c; i++) if (lit[k[i]]) lit[v] = 1
    if (names_in(w, x) != "") lit[v] = 1
    if (lit[v] && arn[v]) die("?")
}
# The names in w. x is how many V in w stand for an expansion with a value of its own; -1 is raw text.
# A V beyond x is a positional parameter or a real letter, and comes back as `?`.
function names_in(w, x,    o, t) {
    o = ""
    while (match(w, /[A-Za-z0-9_]+/)) {
        t = substr(w, RSTART, RLENGTH); w = substr(w, RSTART + RLENGTH)
        if (t ~ /^[0-9]/) { sub(/^#[A-Za-z0-9@_]+/, "", w); continue }
        if (x >= 0 && t ~ /^V+$/) { if (length(t) <= x) { x -= length(t); continue } t = "?" }
        o = o t " "
    }
    return o
}
function arith(w, x, e,    k, i, c) {
    if (x < 0 && w ~ /\$\{?[!#]?[0-9@*]/) die("?")
    c = split(names_in(w, x) e, k, " ")
    for (i = 1; i <= c; i++) if (k[i] == "?") die("?"); else rda(k[i])
}
# The text of t up to the o/c pair that closes it. spanok is 0 when nothing closes it.
function span(t, o, c,    i, d, h) {
    d = 0
    for (i = 1; i <= length(t); i++) {
        h = substr(t, i, 1)
        if (h == o) d++
        else if (h == c && d-- == 0) { spanok = 1; return substr(t, 1, i - 1) }
    }
    spanok = 0; return t
}
function subscript(w, x, e,    t) { # the index in name[index] is arithmetic
    if (!match(w, /^[A-Za-z_][A-Za-z0-9_]*\[/)) return
    t = span(substr(w, RLENGTH + 1), "[", "]"); if (!spanok) die("?")
    arith(t, x, t ~ /V/ ? e : "")
}
function rdx(v) {
    if (v ~ /^(TMPDIR|PWD)$/ || redir[F] == 1) return
    if (!visible(v, 1) && !index(cmdenv[F], " " v " ")) die(v)
}
function rdtext(t,    v) { # each $NAME in text that another process will read
    while (match(t, /\$(\{[#!]?)?[A-Za-z_][A-Za-z0-9_]*/)) {
        v = substr(t, RSTART, RLENGTH); t = substr(t, RSTART + RLENGTH)
        sub(/^\$\{?[#!]?/, "", v); rdx(v)
    }
}
# vx counts the expansions in the word (each is a V in W), and ev names their variables.
function clr() { W[F] = ""; has[F] = 0; qat[F] = 0; vx[F] = 0; ev[F] = "" }
function mark() { W[F] = W[F] "V"; has[F] = 1; vx[F]++ }
function newcmd() {
    clr(); PX[F] = 0; PE[F] = ""; bare[F] = 0; CW[F] = ""; PV[F] = ""; nargs[F] = 0; redir[F] = 0
    plain[F] = " "; decl[F] = ""; late[F] = ""; cmdenv[F] = " "; sh[F] = 0; tst[F] = 0
    envw[F] = 0; penv[F] = 0; brack[F] = 0; optarg[F] = 0; dx[F] = 0; names[F] = 0
    sc[F] = 0; scarg[F] = 0
}
function push(t, tr) {
    F++; ft[F] = t; trans[F] = tr; base[F] = n; op[F] = ";"; lstart[F] = n; cstart[F] = n
    dq[F] = 0; pd[F] = 0; pm[F] = 0; md[F] = 0; fnp[F] = 0; ncmd[F] = 0; istrue[F] = 0; loopv[F] = ""
    newcmd()
}
function endlist(    i) { for (i = base[F] + 1; i <= n; i++) if (ls[i] && fr[i] == F) nm[i] = "" }
function pop(    i) {
    endlist()
    if (!trans[F]) n = base[F]
    F--
    for (i = base[F] + 1; i <= n; i++) if (fr[i] > F) { fr[i] = F; ls[i] = 0 }
}
function closed(t) { # a closing word: the top frame must be t
    if (F < 1 || ft[F] != t) { die("?"); return 0 }
    pop(); return 1
}
# sc: 1 = this shell has had -c, so its first word that is no option is code; 2 = `--` ended the options.
function iscode() { return sc[F] || CW[F] == "eval" || CW[F] == "trap" }
function codeopt(w) { return sc[F] == 1 && (scarg[F] || w ~ /^[-+]/) } # between -c and the code
function shellopt(w) { # one word after a shell name: tracks -c, and the word that -o takes
    if (scarg[F]) { scarg[F] = 0; return }
    if (sc[F] == 1 && w ~ /^--?$/) { sc[F] = 2; return }
    if (sc[F] && (sc[F] == 2 || w !~ /^[-+]/)) { sc[F] = 0; return }
    if (w ~ /^-[A-Za-z]*c$/ || (bare[F] && w ~ /^-[A-Za-z]*c[A-Za-z]*$/)) sc[F] = 1
    if (sc[F] && w ~ /^[-+][A-Za-z]*[oO]/) scarg[F] = 1
}
function queue(w, all,    i, s, x) {
    s = " "; x = " "
    for (i = 1; i <= n; i++) if (nm[i] != "") { if (ex[i]) x = x nm[i] " "; else if (all) s = s nm[i] " " }
    qn++; qtext[qn] = w; qset[qn] = s; qexp[qn] = x substr(cmdenv[F], 2)
}
function setter(w, x, e) { # one word after read, mapfile or readarray
    if (optarg[F]) { optarg[F] = 0; return }
    if (w ~ /^-/) { if (CW[F] == "read" ? w ~ /^-[A-Za-z]*[dinNptu]$/ : w ~ /^-[A-Za-z]*[dnOsuCc]$/) optarg[F] = 1; return }
    if (ident(w)) decl[F] = decl[F] w " "; else subscript(w, x, e)
}
function envword(w) { # one word after env: options, NAME=value, then the command
    if (optarg[F]) optarg[F] = 0
    else if (w ~ /^(-u|-C|-P|-a|--unset|--chdir)$/) optarg[F] = 1
    else if (w ~ /^-/) { if (w ~ /^(-[A-Za-z]*S|--split)/) die("?") }
    else if (w ~ /^[A-Za-z_][A-Za-z0-9_]*=/) { sub(/=.*/, "", w); cmdenv[F] = cmdenv[F] w " " }
    else envw[F] = 0
}
function keyword(w,    t) { # handles a reserved word in command position; 0 = not one
    if (w == "time" || w == "-p") return 1 # -p is the one option of time
    if (w == "!") { ncmd[F] = 9; return 1 }
    if (w == "if") { push("i", op[F] == ";" && !fnp[F]); return 1 }
    if (w == "while" || w == "until") { push("w", op[F] == ";" && !fnp[F]); return 1 }
    if (w == "for" || w == "select") { push("w", 0); CW[F] = "for"; return 1 }
    if (w == "case") { push("c", 0); CW[F] = "case"; return 1 }
    if (w == "{") { push("{", op[F] == ";" && !fnp[F]); return 1 }
    if (w == "then") {
        if (ft[F] != "i") die("?")
        t = (trans[F] && ncmd[F] == 1 && istrue[F]); push("b", t); return 1
    }
    if (w == "else" || w == "elif") {
        if (!closed("b") || ft[F] != "i") { die("?"); return 1 }
        newcmd(); trans[F] = 0
        if (w == "else") push("b", 0)
        else { op[F] = ";"; ncmd[F] = 9 }
        return 1
    }
    if (w == "do") {
        if (ft[F] != "w") die("?")
        t = loopv[F]; push("d", 0); if (t != "") { add(t, 0, 0); cstart[F] = lstart[F] = n }
        return 1
    }
    if (w == "fi" || w == "done" || w == "esac" || w == "}") {
        if (w == "fi") { if (closed("b")) closed("i") }
        else if (w == "done") { if (closed("d")) closed("w") }
        else if (w == "}") closed("{")
        else { if (ft[F] == "p") pop(); closed("c") }
        newcmd(); CW[F] = "}"; fnp[F] = 0; return 1
    }
    if (w == "function" || w == "coproc") { die("?"); return 1 }
    return 0
}
function setcw(w) { CW[F] = w; if (w == "let" || w == "compgen") die(w == "let" ? "?" : "*") }
function arithop(w) { return w ~ /^-(eq|ne|lt|le|gt|ge)$/ }
function endword(    w, q, v, x, e) {
    if (!has[F]) return
    w = W[F]; q = qat[F]; x = vx[F]; e = ev[F]
    if (redir[F]) { redir[F] = 0; clr(); return }
    if (ft[F] == "a") {
        if (w ~ /^\[/ && (w ~ /\]\+?=/ || w !~ /\]/)) subscript("a" w, x, e)
        setval(an[F], w, x, e); clr(); return
    }
    if (brack[F] && w == "]]" && !q) brack[F] = 0
    match(w, /^[A-Za-z_][A-Za-z0-9_]*=/)
    v = (RSTART && (!q || q > RLENGTH)) ? substr(w, 1, RLENGTH - 1) : ""
    if (CW[F] == "") {
        clr()
        if (!q && keyword(w)) return
        if (v != "") { plain[F] = plain[F] v " "; setval(v, substr(w, length(v) + 2), x, e); return }
        if (match(w, /^[A-Za-z_][A-Za-z0-9_]*(\+=|\[)/)) {
            subscript(w, x, e); v = w; sub(/(\+=|\[).*/, "", v)
            q = w; sub(/^[^=]*=/, "", q); setval(v, q, x, e); return
        }
        # The names before a command go to that command. The shell itself does not see them.
        if (late[F] != "") { sub(/ .*/, "", late[F]); die(late[F]) }
        cmdenv[F] = plain[F]; plain[F] = " "; setcw(w)
        if (w == "[[" && !q) brack[F] = 1
    } else if (CW[F] ~ /^(command|builtin)$/ && !nargs[F] && w ~ /^(-p|--)$/) {
        # an option of the prefix: the command is still to come
    } else if (CW[F] ~ /^(command|builtin)$/ && !nargs[F] && w ~ /^(command|builtin|cd|pushd|export|declare|typeset|local|readonly|set|eval|trap|read|mapfile|readarray|let|compgen|printf|unset)$/) {
        setcw(w)
    } else {
        nargs[F]++
        if (v != "") setval(v, substr(w, length(v) + 2), x, e)
        if (brack[F] && arithop(PV[F])) arith(w, x, e)
        if (brack[F] && arithop(w)) arith(PV[F], PX[F], PE[F])
        # Code that is all expansion cannot be read here, and zsh and ksh are not bash.
        if (codeopt(w)) { }
        else if (iscode() && (w ~ /^V+$/ || sh[F] == 2)) die("?")
        if (iscode() && !codeopt(w)) queue(w, CW[F] == "eval" || CW[F] == "trap")
        else if (CW[F] ~ /^(export|declare|typeset|local|readonly)$/) {
            if (w ~ /^[-+]/) {
                if (w ~ /^-.*p/) die("*")
                if (w ~ /^-.*[in]/) die("?") # -i makes every later value arithmetic
                if (w ~ /^-.*x/) dx[F] = 1
            } else {
                names[F]++; subscript(w, x, e)
                if (CW[F] == "export") dx[F] = 1
                if (v != "") decl[F] = decl[F] v " "
                else if (CW[F] == "export" && ident(w) && visible(w, 0)) decl[F] = decl[F] w " "
            }
        }
        # The directory cd goes to. `cd -` goes to the one the caller was in last.
        else if (CW[F] == "cd" || CW[F] == "pushd") { if (w == "-") die("OLDPWD"); else if (w !~ /^-/) names[F]++ }
        else if (CW[F] == "read" || CW[F] == "mapfile" || CW[F] == "readarray") setter(w, x, e)
        else if (CW[F] == "unset" || (CW[F] == "printf" && PV[F] == "-v")) subscript(w, x, e)
        else if (CW[F] == "for" && nargs[F] == 1) { if (ident(w)) loopv[F] = w; else die("?") }
        else if (CW[F] == "for" && nargs[F] > 2) setval(loopv[F], w, x, e)
        else if (CW[F] == "case" && ft[F] == "c" && w == "in" && !q && nargs[F] == 2) pm[F] = 1
        if (tst[F] && PV[F] == "-v") { subscript(w, x, e); v = w; sub(/\[.*/, "", v); if (ident(v)) rd(v); else die("?") }
        if (envw[F]) envword(w)
        if (penv[F] && w !~ /^-/) { penv[F] = 2; if (ident(w)) rdx(w) }
    }
    if (sh[F]) shellopt(w)
    # bare: a shell with no script and no -c takes its code from stdin, which is not read here.
    if (bare[F] && (w ~ /^-[A-Za-z]*c$/ || (w !~ /^[-+]/ && PV[F] !~ /^[-+][A-Za-z]*[oO]$/))) bare[F] = 0
    if (!q) {
        if (w ~ /(^|\/)(ba|z|da|k)?sh$/) {
            sh[F] = (w ~ /[zk]sh$/) ? 2 : 1; sc[F] = 0; scarg[F] = 0
            if (!nargs[F] || (CW[F] ~ /(^|\/)(env|command|exec|sudo|nice|nohup|timeout|xargs)$/ && PV[F] !~ /^-[vV]$/)) bare[F] = 2
        }
        if (w ~ /^(test|\[|\[\[)$/ && (!nargs[F] || CW[F] ~ /(^|\/)(env|command|builtin|exec)$/)) tst[F] = 1
        if (w ~ /(^|\/)env$/ && !envw[F]) { envw[F] = 1; optarg[F] = 0 }
        if (w ~ /(^|\/)printenv$/) penv[F] = 1
    }
    PV[F] = w; PX[F] = x; PE[F] = e; clr()
}
function commit(names, x,    k, i, c, onlist) {
    if (op[F] != ";" && op[F] != "&&") return
    onlist = (op[F] == "&&"); c = split(names, k, " ")
    for (i = 1; i <= c; i++) add(k[i], x || visible(k[i], 1), onlist)
}
function endcmd(sep,    any) {
    endword()
    any = (CW[F] != "" || plain[F] != " ")
    if (!any && sep == "\n" && op[F] != ";") return
    if (envw[F] || penv[F] == 1) die("*")
    if (bare[F]) die("?")
    if (CW[F] == "set" && nargs[F] == 0) die("*")
    # With options and no name these list every variable, and a bare cd goes to $HOME.
    if (CW[F] ~ /^(export|declare|typeset|local|readonly)$/ && !names[F]) die("*")
    if ((CW[F] == "cd" || CW[F] == "pushd") && !names[F]) die("HOME")
    if (any) { ncmd[F]++; istrue[F] = (ncmd[F] == 1 && nargs[F] == 0 && (CW[F] == "true" || CW[F] == ":")) }
    if (sep != "|" && sep != "&") {
        if (CW[F] == "") commit(plain[F], 0)
        else commit(decl[F], dx[F])
    }
    if (sep == "|") n = cstart[F]
    if (sep == "&") n = lstart[F]
    if (sep == "||" || sep == ";" || sep == "\n" || sep == "&") endlist()
    op[F] = (sep == "\n" || sep == "&") ? ";" : sep
    if (op[F] == ";") lstart[F] = n
    cstart[F] = n
    if (sep != ";" && istrue[F]) istrue[F] = (sep == "\n")
    newcmd()
}
# Reads what follows a `$` at position i of s; returns the last position it used.
function dollar(s, i,    c, t, v) {
    t = substr(s, i + 1); c = substr(t, 1, 1)
    if (substr(t, 1, 2) == "((") { mark(); push("m", 0); return i + 2 }
    if (c == "(") { mark(); push("$", 0); return i + 1 }
    if (c == "[") { die("?"); return i }
    if (match(t, /^[A-Za-z_][A-Za-z0-9_]*/)) {
        v = substr(t, 1, RLENGTH); i += RLENGTH; if (ft[F] == "m") rda(v); else rd(v); mark(); ev[F] = ev[F] v " "; return i
    }
    if (c == "{") {
        pd[F]++; mark(); i++
        if (t ~ /^\{![0-9#@*]/) die("?") # the variable a positional parameter names
        if (match(t, /^\{[#!]?[A-Za-z_][A-Za-z0-9_]*/)) {
            v = substr(t, 2, RLENGTH - 1); i += RLENGTH - 1; t = substr(t, RLENGTH + 1)
            # ${!D} reads whatever variable D names.
            if (v ~ /^!/ && t !~ /^\[[@*]\]/) die("?")
            # ${#D} is a number, whatever D holds.
            if (sub(/^[#!]/, "", v)) rd(v)
            else { if (ft[F] == "m") rda(v); else rd(v); ev[F] = ev[F] v " " }
        } else if (match(t, /^\{#?([0-9]+|[@*#?$!-])/)) {
            v = substr(t, 2, RLENGTH - 1); t = substr(t, RLENGTH + 1)
            if (v ~ /^[0-9@*]/) { vx[F]--; if (ft[F] == "m") die("?") }
        } else return i
        if (t ~ /^\[/) {
            v = span(substr(t, 2), "[", "]"); if (!spanok) die("?")
            arith(v, -1, ""); t = substr(t, length(v) + 3)
        }
        if (t ~ /^:[^-=+?]/) arith(span(substr(t, 2), "{", "}"), -1, "")
        return i
    }
    mark()
    # A positional parameter can hold a name, so its V is not counted.
    if (c ~ /[0-9@*]/) { vx[F]--; if (ft[F] == "m") die("?") }
    if (c ~ /[0-9@*#?$!-]/) return i + 1
    return i
}
function scan(s,    i, c, d, L, j, t, code) {
    L = length(s); i = 0
    while (++i <= L && !found) {
        c = substr(s, i, 1); d = substr(s, i + 1, 1)
        if (ft[F] == "m") { # arithmetic: a bare name reads a variable
            if (c == "(") md[F]++
            else if (c == ")") {
                if (md[F] > 0) md[F]--
                else if (d == ")") { t = pm[F]; pop(); i++; if (t && CW[F] == "") CW[F] = "}" }
                else die("?")
            }
            else if (c == "$") i = dollar(s, i)
            else if (c == "}" && pd[F]) pd[F]--
            else if (c == "`") die("?")
            else if (match(substr(s, i), /^[A-Za-z_][A-Za-z0-9_]*/)) { t = substr(s, i, RLENGTH); i += RLENGTH - 1; rda(t) }
            else if (match(substr(s, i), /^[0-9][0-9A-Za-z_#]*/)) i += RLENGTH - 1
            continue
        }
        if (c == "\\" && !(dq[F] && d !~ /[$`"\\\n]/)) {
            i++
            if (d == "\n") continue
            if (d == "$" && !iscode()) {
                t = substr(s, i); if (match(t, /^\$(\{[#!]?)?[A-Za-z_][A-Za-z0-9_]*/)) rdtext(substr(t, 1, RLENGTH))
            }
            if (!qat[F]) qat[F] = length(W[F]) + 1
            W[F] = W[F] d; has[F] = 1; continue
        }
        if (c == "`") {
            if (ft[F] == "`" && !dq[F]) { endcmd(";"); pop() }
            else { mark(); push("`", 0) }
            continue
        }
        if (c == "\"") { if (!qat[F]) qat[F] = length(W[F]) + 1; has[F] = 1; dq[F] = !dq[F]; continue }
        if (dq[F]) {
            if (c == "$") i = dollar(s, i)
            else { if (c == "}" && pd[F]) pd[F]--; W[F] = W[F] c }
            continue
        }
        if (c == "'" || (c == "$" && d == "'")) {
            code = iscode(); j = i; if (c == "$") { i++; if (code) die("?") }
            if (!qat[F]) qat[F] = length(W[F]) + 1
            has[F] = 1; t = ""
            while (++i <= L && (d = substr(s, i, 1)) != "'") {
                if (c == "$" && d == "\\") { i++; d = d substr(s, i, 1) }
                t = t d
            }
            if (i > L) die("?")
            W[F] = W[F] t
            if (!code) rdtext(t)
            continue
        }
        if (c == "$") { if (d == "\"") continue; i = dollar(s, i); continue }
        if (pd[F]) { if (c == "}") pd[F]--; W[F] = W[F] c; continue }
        if (c == " " || c == "\t") { endword(); continue }
        if (brack[F] && c ~ /[();&|<>\n]/) { endword(); continue }
        if (c == "#" && !has[F]) { while (i < L && substr(s, i + 1, 1) != "\n") i++; continue }
        if (pm[F]) { # a case pattern runs up to its `)`
            if (c == ")") { W[F] = ""; has[F] = 0; pm[F] = 0; newcmd(); CW[F] = "}"; push("p", 0) }
            else if (c == "\n") { has[F] = 0; W[F] = "" }
            else if (c != "(" && c != "|") { W[F] = W[F] c; has[F] = 1 }
            if (W[F] == "esac" && substr(s, i + 1, 1) !~ /[A-Za-z0-9_|)]/) { pop(); newcmd(); CW[F] = "}"; fnp[F] = 0 }
            continue
        }
        if (c == "<" || c == ">" || (c == "&" && d == ">")) {
            if (W[F] ~ /^[0-9]+$/ && !qat[F]) { W[F] = ""; has[F] = 0 }
            endword()
            if (d == "(" && c != "&") { mark(); push("$", 0); i++; continue }
            if (c == "<" && d == "<" && substr(s, i + 2, 1) != "<") { die("?"); continue }
            redir[F] = (c == "<") ? 2 : 1
            while (substr(s, i + 1, 1) ~ /[<>|&]/) i++
            continue
        }
        if (c == ";" && (d == ";" || d == "&")) {
            endcmd(";"); if (!closed("p")) continue
            newcmd(); pm[F] = 1; i++; if (substr(s, i + 1, 1) == "&") i++
            continue
        }
        if (c == ";" || c == "\n") { endcmd(c); continue }
        if (c == "&" || c == "|") {
            if (d == c) { i++; endcmd(c c) }
            else { if (c == "|" && d == "&") i++; endcmd(c) }
            continue
        }
        if (c == "(") {
            if (has[F]) {
                if (W[F] ~ /^[A-Za-z_][A-Za-z0-9_]*\+?=$/ && !qat[F]) { t = W[F]; sub(/\+?=$/, "", t); push("a", 0); an[F] = t; continue }
                if (d == ")" && CW[F] == "") { newcmd(); fnp[F] = 1; i++; continue } # name()
                die("?"); continue
            }
            if (d == "(" && (CW[F] == "" || (CW[F] == "for" && !nargs[F]))) {
                t = substr(s, i + 2)
                if (CW[F] == "for" && match(t, /^[ \t]*[A-Za-z_][A-Za-z0-9_]*[ \t]*=/)) {
                    t = substr(t, 1, RLENGTH - 1); gsub(/[ \t]/, "", t); add(t, 0, 0)
                }
                push("m", 0); pm[F] = 1; i++; continue
            }
            if (CW[F] != "") { die("?"); continue }
            push("(", 0); continue
        }
        if (c == ")") {
            endword()
            if (ft[F] == "a") { pop(); continue }
            if (ft[F] != "(" && ft[F] != "$") { die("?"); continue }
            endcmd(";"); t = ft[F]; pop()
            if (t == "(") { newcmd(); CW[F] = "}"; fnp[F] = 0 }
            continue
        }
        W[F] = W[F] c; has[F] = 1
    }
    if (found) return
    if (dq[F] || pd[F]) die("?")
    endcmd("\n")
    if (F != 0) die("?")
}
{ text = text (NR > 1 ? "\n" : "") $0 }
END {
    qn = 1; qtext[1] = text; qset[1] = " "; qexp[1] = " "
    for (q = 1; q <= qn && !found; q++) {
        n = 0; F = -1; push("top", 0)
        k = split(qset[q], a, " "); for (i = 1; i <= k; i++) add(a[i], 0, 0)
        k = split(qexp[q], a, " "); for (i = 1; i <= k; i++) add(a[i], 1, 0)
        lstart[0] = n; cstart[0] = n; base[0] = 0
        scan(qtext[q])
    }
}
AWK
)
# A program that reads the environment, or asks for the home directory, with no `$` in the row.
ROW_OUT_ENVLIB_RE='(^|[^A-Za-z0-9_])(ENVIRON|getenvb?|putenv|environb?|process\.env|_ENV)([^A-Za-z0-9_]|$)|(^|[^A-Za-z0-9_.])(ENV[[{.]|env\.[A-Za-z_])|%ENV|homedir|expanduser|expandvars|expand_path|getpw(uid|nam|ent)|userInfo|\.home([^A-Za-z0-9_]|$)'

# row_reads_outside <cmd> [<worktree root>] exits 0 and prints the reason when the command text
# names a path the prefire pass key does not cover, else exits 1. The key hashes this worktree and
# ./jsb-native only, so prefire-verify writes and reads no pass record for such a row
# (backlog#2517). It reads text and leans toward 0: a wrong 0 costs one re-run, and a wrong 1 can
# print a cached pass for a check that would now fail. A quoted pattern such as '/foo/' counts.
# It cannot see:
#   - a path inside a script the row runs, or the default path a tool picks for itself
#   - a path a command prints, such as W=$(some-tool) && cd "$W" (the two git forms below are seen)
#   - a variable name that a command prints or `read` takes in, when arithmetic then reads it
#   - a fixed file under $TMPDIR, or a symlink inside the worktree that points out of it
#   - state that is no file here: a database, a container, a URL, a moved git ref
ROW_OUT_ABS_RE='(^|[[:space:]"'"'"'=({;,&|<>`@])/+[A-Za-z0-9_.$~*{]|:[-=+?]?/[A-Za-z0-9_.$]|file:/|[[:space:]]-[A-Za-z]+/[A-Za-z]'
# The root directory on its own, as in `find /` or `cd /`.
ROW_OUT_ROOT_RE='(^|[[:space:]"'"'"'=({;,&|<>`@])/+($|[[:space:]"'"'"'`;,&|<>)}])'
ROW_OUT_REL_RE='(^|[^[:alnum:]_.])\.\.(/|[[:space:]"'"'"'`);&|]|$)|(^|[[:space:]])-[A-Za-z]+\.\.(/|[[:space:]"'"'"'`);&|]|$)'
ROW_OUT_TILDE_RE='(^|[[:space:]"'"'"'=:(<])~([/A-Za-z+-]|$)|(^|[[:space:]])~([[:space:]);&|]|$)'
# The shared git dir and this worktree's own git dir both sit in the main checkout.
ROW_OUT_GIT_RE='--git-common-dir|--(absolute-)?git-dir|--git-path|worktree[[:space:]]+list'
# A row that holds the worktree's absolute path can also name its parent or a sibling: cut the last
# part off, or add letters to the end. There are too many ways to list, so any row that has both
# the path (ROW_OUT_SELF_RE) and a tool that can cut or extend text (ROW_OUT_TRIM_RE) is flagged.
# `cd "$PWD/x"` and the same with $(pwd) or --show-toplevel only goes there, so that part is
# dropped first (ROW_OUT_SELF_CD).
ROW_OUT_SELF_RE='\$\{?PWD([^A-Za-z0-9_]|$)|(^|[^A-Za-z0-9_./-])pwd([^A-Za-z0-9_-]|$)|--show-toplevel|--path-format|(^|[^A-Za-z0-9_-])(realpath|readlink|getcwd|abspath)([^A-Za-z0-9_-]|$)|\.cwd\(|process\.cwd|__DIR__|__file__|__FILE__|\.resolve\(|\.absolute\('
ROW_OUT_SELF_CD='(^|[[:space:];&|({])cd[[:space:]]+(-[LP]+[[:space:]]+)?"?(\$PWD|\$\{PWD\}|\$\((git rev-parse --show-toplevel|pwd( -[LP])?)\))"?((/[A-Za-z0-9_][A-Za-z0-9_.-]*)*/?"?[[:space:]]*([;&|)]|$))'
# `basename` of that path is a bare name, as in the worktree's host name.
ROW_OUT_SELF_NAME='\$\(basename "?(\$PWD|\$\((git( -C [A-Za-z0-9_./-]+)? rev-parse --show-toplevel|pwd( -[LP])?)\))"?\)'
# In order: the name itself, ${v%x} ${v/x} ${v:0:9}, a here-string, text joined to the end of a
# variable, a $(...) or a printf %s, and inline code in another language.
ROW_OUT_TRIM_RE='dirname|\+=|%s[-.A-Za-z0-9_]|pardir|\.parent|\$\{[A-Za-z0-9_]+(\[[^]]*\])?(%|/|:[^-=+?])|<<<|\$[A-Za-z_][A-Za-z0-9_]*(["'"'"']+[-.A-Za-z0-9_$*?{[`]|[-.$*?{[`])|\$\{[A-Za-z_][A-Za-z0-9_]*\}["'"'"']*[-.A-Za-z0-9_$*?{[`]|[)`]["'"'"']*[-.A-Za-z0-9_$*?{[]|(^|[^A-Za-z0-9_-])(g?awk|(python[0-9.]*|perl|ruby|node|php)[[:space:]]+-[A-Za-z]*[cer])[[:space:]]'
# A pipe can hand the path to sed, cut or xargs: `pwd | ...`, `echo "$d" | ...`.
ROW_OUT_SELF_PIPE_RE='(pwd|--show-toplevel|realpath|readlink|echo|printf)([^;&|]*[^;&|[:alnum:]_-][^;&|]*)?\|([^|]|$)'
# _row_names_parent <cmd> <worktree root> exits 0 when the row could build its parent's path.
_row_names_parent() {
    local t="$1" m
    [ -z "$2" ] || t="${t//"$2"/\$PWD}"
    # The match runs to the end of the row, so the edit lands where the regex matched. The same text can
    # also sit earlier as the start of `cd $PWD-other`.
    while [[ "$t" =~ $ROW_OUT_SELF_CD(.*)$ ]]; do
        m="${BASH_REMATCH[0]}"; t="${t:0:${#t}-${#m}}${BASH_REMATCH[1]}cd .${BASH_REMATCH[8]}${BASH_REMATCH[9]}"
    done
    while [[ "$t" =~ $ROW_OUT_SELF_NAME ]]; do t="${t//"${BASH_REMATCH[0]}"/tree}"; done
    [[ "$t" =~ $ROW_OUT_SELF_RE ]] || return 1
    [[ "$t" =~ $ROW_OUT_TRIM_RE ]] || [[ "$t" =~ $ROW_OUT_SELF_PIPE_RE ]]
}
row_reads_outside() {
    local c="$1" root="${2:-}" v re end rep
    # The row's own worktree, spelled as an absolute path, is inside the key.
    if [ -n "$root" ]; then
        c="${c//"$root/"/./}"
        # A quoted replacement in an unquoted expansion: a bare & there means "the match" to bash 5.2.
        for end in ' ' '"' "'" ';' ')' '|' '&' '>' '<'; do rep=".$end"; c=${c//"$root$end"/"$rep"}; done
        case "$c" in *"$root") c="${c%"$root"}." ;; esac
    fi
    if _row_names_parent "$1" "$root"; then
        printf 'a path it builds from the full path of this worktree\n'
        return 0
    fi
    v=$(awk "$ROW_ENV_AWK" <<< "$c") || v='?'
    case "$v" in
        '') : ;;
        '?') printf 'shell text this check cannot follow\n'; return 0 ;;
        '*') printf 'the whole environment\n'; return 0 ;;
        *) printf 'the environment variable $%s\n' "$v"; return 0 ;;
    esac
    if [[ "$c" =~ $ROW_OUT_ENVLIB_RE ]]; then
        printf 'the environment (matched [%s])\n' "${BASH_REMATCH[0]}"
        return 0
    fi
    # Drop what is only written or is no real file: a mktemp template, a `>` target, /dev/null.
    # The `>` of `=>` or `->` in PHP or JavaScript code is no redirect.
    # A PATH= setting that lists system dirs is dropped too: nobody edits those between runs.
    c=$(sed -E \
        -e 's#\$\{TMPDIR:?[-=]/tmp/?\}#$TMPDIR#g' \
        -e 's#PATH=["'"'"']?/(usr/local/s?bin|usr/s?bin|s?bin|opt/homebrew/s?bin)(:/(usr/local/s?bin|usr/s?bin|s?bin|opt/homebrew/s?bin))*([:"'"'"'[:space:];&|)]|$)#PATH=\4#g' \
        -e 's#(mktemp([[:space:]]+-[A-Za-z]+)*[[:space:]]+["'"'"']?)[^[:space:];&|()"'"'"']*XXX#\1T#g' \
        -e 's#(^|[[:space:];&|()])[0-9]*>&([0-9]+|-)([[:space:];&|()<>]|$)#\1 \3#g' \
        -e 's#(^|[[:space:];&|()])[0-9]+>#\1>#g' \
        -e 's#>&#>#g' \
        -e 's#(^|[^<=-])(&>>?|>>?\|?)[[:space:]]*["'"'"']?[^[:space:];&|()<>"'"'"']+["'"'"']?#\1 #g' \
        -e 's#/dev/(null|stdin|stdout|stderr|tty)([^[:alnum:]_./-]|$)# \2#g' <<< "$c") \
        || { printf 'text this check cannot read\n'; return 0; }
    # "$d"/x and "$(cmd)"/x continue a word, so their slash starts no path.
    c=$(sed -E -e 's#"\$\{?[A-Za-z_][A-Za-z0-9_]*\}?"/#V/#g' -e 's#\)"/#)/#g' <<< "$c")
    for re in "$ROW_OUT_ABS_RE" "$ROW_OUT_REL_RE" "$ROW_OUT_ROOT_RE" "$ROW_OUT_TILDE_RE" "$ROW_OUT_GIT_RE"; do
        [[ "$c" =~ $re ]] || continue
        printf 'a path outside this worktree (matched [%s])\n' "${BASH_REMATCH[0]}"
        return 0
    done
    return 1
}

# A row runs in CI only when it matches no Mac-only marker, uses docker only
# in the PLAN_ROW_COMPOSE_PHP form, AND its first word is on the allowlist.
# Anything else stays local (fail toward local). DB, web and compose rows run
# in CI: the Plan checks job starts the stacks row_ci_needs names for them.
# A /tmp path the row only writes is not a marker (see _tmp_write_scrub).
# PLAN_ROW_IBLBOT_VITEST_RE is the one npx exemption (an IBLbot vitest run).
# `bin/test-<name> launchd` names a test's real-launchd case, which only a Mac can run.
PLAN_ROW_LOCAL_RE='(^|[^[:alnum:]_/-])gh[[:space:]]|playwright|npx|npm|wget|bin/wt-|bin/automouse|bin/post-plan|bin/plan-now|bin/check-plan|bin/db-query|bin/db-test-up|launchctl|bin/test-[[:alnum:]_-]+[[:space:]]+launchd([^[:alnum:]_-]|$)|osascript|ssh|scp|rsync|~/|\$HOME|/Users/|/tmp/|claude-plans|PLAN|\.\./'
# A path into jsb-native/, the private repo nested in IBL5 and gitignored here.
# The CI checkout never has it, so a row that names it stays local
# (backlog#2453). Letters, digits, _ . and - on either side make another name,
# such as 0278-jsb-native-hosted-trace-captures.md, which does not match.
PLAN_ROW_PRIVATE_REPO_RE='(^|[^[:alnum:]_.-])jsb-native([^[:alnum:]_.-]|$)'
# The one npx form that may reach CI: `cd ibl5/IBLbot && npx vitest run <file>`,
# optionally inside ( ... ). The Plan checks job sets up Node and runs npm ci in
# ibl5/IBLbot for it. Group 1 is the cd prefix, group 3 the vitest words; the
# first vitest argument must not be a flag, so a bare whole-suite run stays
# local. Every other npx or npm row still matches PLAN_ROW_LOCAL_RE.
PLAN_ROW_IBLBOT_VITEST_RE='^([[:space:]]*\(?[[:space:]]*cd[[:space:]]+(\./)?ibl5/IBLbot[[:space:]]*&&[[:space:]]*)npx([[:space:]]+vitest[[:space:]]+run[[:space:]]+[^-[:space:]].*)$'
# A chained, backgrounded, piped or substituted command, a URL, or a control
# character (newline, CR, tab) keeps such a row local.
PLAN_ROW_IBLBOT_VITEST_BAD_RE='&|\||;|`|\$\(|<\(|>\(|://|[[:cntrl:]]'
# The one docker form that may reach CI. The ci step sets COMPOSE_FILE to the
# absolute path ${{ github.workspace }}/docker-compose.ci.yml, and
# plan-checks-block ci pins any relative value to the repo root, so a
# `cd ibl5 && docker compose exec -T php ...` row still reaches the CI php container.
PLAN_ROW_COMPOSE_PHP='docker compose exec -T php '
# Web rows: CI starts the web stack and ci_host_rewrite maps the host.
PLAN_ROW_WEB_RE='localhost|127\.0\.0\.1|curl'

# A /tmp path a row writes: the operand of curl -o, -<letters>o, --output PATH
# or --output=PATH (first word curl only), or the target of a > or N> redirect
# (never >> or &>). Only a plain literal path counts, so a quoted, $-built or
# globbed path stays local.
PLAN_ROW_TMP_PATH_RE='/tmp/[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)*'
PLAN_ROW_TMP_CURL_OUT_RE='(^|[[:space:]])(-[A-Za-z]*o[[:space:]]*|--output([[:space:]]+|=))('"$PLAN_ROW_TMP_PATH_RE"')'
PLAN_ROW_TMP_REDIR_RE='(^|[^>&0-9])[0-9]?>[[:space:]]*('"$PLAN_ROW_TMP_PATH_RE"')'

# _tmp_write_scrub <cmd> — sets _TW_REST to cmd minus each /tmp path the row
# only writes and exits 0, when every such path appears in at most one line of
# PLAN_ROW_ALL_CMDS (the caller's whole row set, so no other row reads it).
# Exits 1 with _TW_REST=cmd when PLAN_ROW_ALL_CMDS is unset or empty, or a
# written path shows up in a second row. A /tmp path left in _TW_REST is a
# read, so PLAN_ROW_LOCAL_RE keeps the row local.
_tmp_write_scrub() {
    local s="$1" m p n
    _TW_REST="$1"
    [ -n "${PLAN_ROW_ALL_CMDS:-}" ] || return 1
    _row_first_word "$1"
    while :; do
        if [ "$_RFW_FIRST" = curl ] && [[ "$s" =~ $PLAN_ROW_TMP_CURL_OUT_RE ]]; then
            p="${BASH_REMATCH[4]}"
        elif [[ "$s" =~ $PLAN_ROW_TMP_REDIR_RE ]]; then
            p="${BASH_REMATCH[2]}"
        else
            break
        fi
        m="${BASH_REMATCH[0]}"
        n=$(grep -cF -- "$p" <<< "$PLAN_ROW_ALL_CMDS" || true)
        [ "${n:-0}" -le 1 ] || return 1
        s="${s/"$m"/ }"
    done
    _TW_REST="$s"
    return 0
}

# Prefix forms _row_first_word strips after the plain `cd <dir> &&` hops.
# Each fails toward local: a form that does not match exactly leaves its own
# first word in place, and no such word is on the row_runs_in_ci allowlist.
#   NAME=value   value empty, or a literal that does not start with / ~ $ or a quote
PLAN_ROW_ENV_ASSIGN_RE='^([A-Za-z_][A-Za-z0-9_]*)=([A-Za-z0-9_.,:@+-][A-Za-z0-9_.,:/@+=-]*)?[[:space:]]+(.*)$'
#   env [-u NAME]... [NAME=value]...   any other env flag stops the strip
PLAN_ROW_ENV_CMD_RE='^env[[:space:]]+(.*)$'
PLAN_ROW_ENV_UNSET_RE='^-u[[:space:]]+[A-Za-z_][A-Za-z0-9_]*[[:space:]]+(.*)$'
#   cd "$(git rev-parse --show-toplevel)[/sub]" &&   no sub segment starts with a dot
PLAN_ROW_TOPCD_RE='^cd[[:space:]]+"\$\(git rev-parse --show-toplevel\)((/[A-Za-z0-9_-][A-Za-z0-9_.-]*)*)"[[:space:]]*&&[[:space:]]*(.*)$'
#   ( ... )   one whole-command subshell that holds no other parenthesis
PLAN_ROW_SUBSHELL_RE='^\(([^()]*)\)[[:space:]]*$'
PLAN_ROW_CD_HOP_RE='^cd[[:space:]]+([A-Za-z0-9_./-]+)[[:space:]]*&&[[:space:]]*(.*)$'
# The Homebrew python3 path some plans hard-code. As the command word it
# routes like python3, and ci_row_rewrite swaps it for the runner's python3.
PLAN_ROW_BREW_PY=/opt/homebrew/bin/python3
# Mac-only absolute paths. A row that reaches the allowlist through a prefix
# form or the Homebrew python3 word stays local when one of these remains.
PLAN_ROW_MAC_ABS_RE='/opt/|/usr/local/|/Applications/|/Library/|/private/|/var/folders/|/Volumes/'
# A go test fuzz run never ends without -fuzztime, so it stays local.
PLAN_ROW_GO_FUZZ_RE='(^|[[:space:]])-{1,2}(test\.)?fuzz([=[:space:]]|$)'

# _row_first_word <cmd> — sets _RFW_FIRST and _RFW_SECOND: the first two words
# after any leading `cd <dir> &&` hops, a leading `!`, and the prefix forms
# above. Also sets _RFW_REST (the command from the first word on), _RFW_NEW
# (1 when a prefix form or the Homebrew python3 word was seen, else 0) and
# _RFW_BREW (1 when the first word is PLAN_ROW_BREW_PY, reported as python3).
# Shared by row_runs_in_ci, row_ci_needs, ci_row_rewrite and _tmp_write_scrub,
# so they never disagree on the first word.
_row_first_word() {
    local c="$1" in_env=0
    _RFW_NEW=0; _RFW_BREW=0
    c="${c#"${c%%[![:space:]]*}"}"
    while [[ "$c" =~ ^cd[[:space:]]+([A-Za-z0-9_./-]+)[[:space:]]*\&\&[[:space:]]*(.*)$ ]]; do
        c="${BASH_REMATCH[2]}"
    done
    c="${c#!}"; c="${c#"${c%%[![:space:]]*}"}"
    while :; do
        if [ "$in_env" = 1 ] && [[ "$c" =~ $PLAN_ROW_ENV_UNSET_RE ]]; then
            c="${BASH_REMATCH[1]}"
        elif [[ "$c" =~ $PLAN_ROW_ENV_ASSIGN_RE ]]; then
            case "${BASH_REMATCH[1]}" in PATH|HOME|DYLD_*|LD_*) break ;; esac
            c="${BASH_REMATCH[3]}"
            [ "$in_env" = 1 ] && in_env=2
        elif [ "$in_env" = 0 ] && [[ "$c" =~ $PLAN_ROW_ENV_CMD_RE ]]; then
            in_env=1; c="${BASH_REMATCH[1]}"
        elif [[ "$c" =~ $PLAN_ROW_TOPCD_RE ]]; then
            in_env=0; c="${BASH_REMATCH[3]}"
        elif [[ "$c" =~ $PLAN_ROW_SUBSHELL_RE ]]; then
            in_env=0; c="${BASH_REMATCH[1]}"
        elif [ "$_RFW_NEW" = 1 ] && [[ "$c" =~ $PLAN_ROW_CD_HOP_RE ]]; then
            c="${BASH_REMATCH[2]}"
        else
            break
        fi
        c="${c#"${c%%[![:space:]]*}"}"
        _RFW_NEW=1
    done
    if [ "${c%%[[:space:]]*}" = "$PLAN_ROW_BREW_PY" ]; then
        _RFW_BREW=1; _RFW_NEW=1
        c="python3${c#"$PLAN_ROW_BREW_PY"}"
    fi
    _RFW_REST="$c"
    _RFW_FIRST="${c%%[[:space:]]*}"
    _RFW_SECOND="${c#"$_RFW_FIRST"}"; _RFW_SECOND="${_RFW_SECOND#"${_RFW_SECOND%%[![:space:]]*}"}"; _RFW_SECOND="${_RFW_SECOND%%[[:space:]]*}"
}

# PLAN_ROW_XARGS_PY prints the commands that xargs runs in a row (see its
# docstring). The path comes from this file's own location, so every caller
# that sources this lib finds the helper beside it.
PLAN_ROW_XARGS_PY="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/plan-row-xargs.py"

# _row_xargs_words <row> prints one command word per line. It returns nonzero
# when the helper file or python3 is missing, or the row does not parse.
_row_xargs_words() {
    [ -f "$PLAN_ROW_XARGS_PY" ] || return 1
    python3 -I "$PLAN_ROW_XARGS_PY" <<< "$1" 2>/dev/null
}

# PLAN_ROW_SCHEME_RE is a scheme:// URL anywhere in a row, quoted text included.
PLAN_ROW_SCHEME_RE='[A-Za-z][A-Za-z0-9+.-]*://'
# PLAN_ROW_CURL_WORD_RE is curl as a whole word anywhere in a row, quoted text
# included. curl) and "curl" match. mycurl, curl-config and a path ending in
# /curl do not.
PLAN_ROW_CURL_WORD_RE='(^|[^[:alnum:]_./-])curl([^[:alnum:]_./-]|$)'

# PLAN_ROW_CURL_CMD_RE is a quoted curl, \curl or an absolute path to curl where
# a command starts, as in "curl" x. Wrapper words, their options and durations,
# and assignments may come first, as in timeout 30 /usr/bin/curl x or
# LC_ALL=C \curl x. An option that takes the next word is listed per wrapper, as
# in sudo -u www-data /usr/bin/curl x. The bare word is found by the scan in
# row_runs_in_ci instead.
# _wrap_opts <word> <letters> <long names> prints a wrapper with its options. A
# listed option takes the next word too.
_wrap_opts() { printf '%s' "$1([[:space:]]+((-[A-Za-z]*[$2]|--($3))[[:space:]]+[^[:space:]]+|-[^[:space:]]+))*"; }
_CURL_WRAP_RE="command|time|nohup|setsid|eval|$(_wrap_opts '(sudo|doas)' CDRTUghprtu \
    'user|group|prompt|chdir|host|role|type|chroot|other-user|close-from|command-timeout')"
_CURL_WRAP_RE+="|$(_wrap_opts env CPSau 'unset|chdir|argv0|split-string')|$(_wrap_opts exec a argv0)"
_CURL_WRAP_RE+="|$(_wrap_opts timeout ks 'signal|kill-after')|$(_wrap_opts nice n adjustment)"
_CURL_WRAP_RE+="|$(_wrap_opts stdbuf eio 'input|output|error')"
_CURL_WRAP_RE+="|$(_wrap_opts xargs EIJLPRSadns 'arg-file|delimiter|max-args|max-procs|max-lines|max-chars|replace')"
PLAN_ROW_CURL_CMD_RE='(^|[|;&(`!{"'"'"'])[[:space:]]*(('"$_CURL_WRAP_RE"'|then|do|else|if|while|until|-s[[:space:]]+[A-Z0-9]+|-[^[:space:]]+|[0-9][0-9.]*[smhd]?|[A-Za-z_][A-Za-z0-9_]*=[^[:space:]]*)[[:space:]]+)*("(/[^[:space:]"]*/)?curl"|'"'(/[^[:space:]']*/)?curl'"'|\\curl|/([^[:space:]"'"'"'|;&()<>`]*/)?curl)[[:space:]]'

# Shapes _curl_only_named accepts. Each one is anchored to the end of the row,
# so the word curl there has no arguments and nothing after it can run it.
PLAN_ROW_CURL_NAMED_RE='^(.*[^[:space:]])[[:space:]]*(\|[[:space:]]*grep([[:space:]]+-[A-Za-z]+)*|(&&|;)[[:space:]]*which)[[:space:]]+curl[[:space:]]*$'
PLAN_ROW_CURL_AGENT_RE='^(.*[^[:space:]])[[:space:]]+(-A|--user-agent)[[:space:]]+("curl [0-9.]+"|'"'curl [0-9.]+'"')[[:space:]]*$'
# One plain curl call: letter-only flags, then one localhost URL, then the end.
_LOCAL_URL='https?://([A-Za-z0-9-]+\.)*(localhost|127\.0\.0\.1)(:[0-9]+)?([/?#][A-Za-z0-9_./?=%#:,~+-]*)?'
_LOCAL_URL_Q='https?://([A-Za-z0-9-]+\.)*(localhost|127\.0\.0\.1)(:[0-9]+)?([/?#][A-Za-z0-9_./?=%#:,~+&-]*)?'
PLAN_ROW_CURL_PLAIN_RE="^[[:space:]]*curl([[:space:]]+-[A-Za-z]+)*[[:space:]]+($_LOCAL_URL|\"$_LOCAL_URL_Q\"|'$_LOCAL_URL_Q')\$"

# _curl_only_named <row> succeeds when the last curl word of the row is only
# named, as in `| grep -c curl`, `&& which curl` or `-A "curl 8"`, and the text
# before it either holds no curl at all or is one plain localhost curl call.
# It lists the safe shapes and not the unsafe ones, so a spelling it does not
# know keeps the row local. $(which curl) x is refused, because it runs curl.
_curl_only_named() {
    local rest
    if [[ "$1" =~ $PLAN_ROW_CURL_NAMED_RE ]]; then
        rest="${BASH_REMATCH[1]}"
        [[ "$rest" == *curl* ]] || return 0
    elif [[ "$1" =~ $PLAN_ROW_CURL_AGENT_RE ]]; then
        rest="${BASH_REMATCH[1]}"
    else
        return 1
    fi
    [[ "$rest" =~ $PLAN_ROW_CURL_PLAIN_RE ]]
}

row_runs_in_ci() {
    local c="$1" first second
    local lc="$c"
    _tmp_write_scrub "$c" && lc="$_TW_REST"
    # Capture BASH_REMATCH before the second =~ overwrites it.
    local iblbot=0 ibl_pre ibl_rest
    if [[ "$lc" =~ $PLAN_ROW_IBLBOT_VITEST_RE ]]; then
        ibl_pre="${BASH_REMATCH[1]}"; ibl_rest="${BASH_REMATCH[3]}"
        if ! [[ "$ibl_rest" =~ $PLAN_ROW_IBLBOT_VITEST_BAD_RE ]]; then
            iblbot=1
            lc="$ibl_pre$ibl_rest"
        fi
    fi
    grep -Eq -- "$PLAN_ROW_LOCAL_RE" <<< "$lc" && return 1
    [[ "$c" =~ $PLAN_ROW_PRIVATE_REPO_RE ]] && return 1
    # A row that names xargs anywhere, quoted text included, stays local when
    # it also holds a scheme:// URL or a curl word anywhere. xargs can hand its
    # tool a URL from stdin or from sh -c text, and no check can see that host.
    # Both tests read the whole row, because a miss here sends a row to CI.
    # A row the xargs parser cannot read stays local too.
    if [[ "$c" == *xargs* ]]; then
        grep -Eq -- "$PLAN_ROW_SCHEME_RE" <<< "$c" && return 1
        grep -Eq -- "$PLAN_ROW_CURL_WORD_RE" <<< "$c" && return 1
        _row_xargs_words "$c" >/dev/null || return 1
    fi
    # A curl row aimed at a remote host stays local: ci_host_rewrite leaves
    # such a URL alone, so CI would test production instead of the PR.
    # The same guard covers php, bun and bunx rows. It reads the whole row of
    # any row that names one of these words, expected values and grep patterns
    # included. The word may follow env, timeout 30 or an assignment, or sit in
    # sh -c text, where _fetch_split does not see it. How a command is parsed
    # decides only what ci_row_rewrite changes, so a parse miss cannot hide a
    # URL from this guard.
    local url host scan
    if [[ "$c" =~ $PLAN_ROW_FETCH_WORD_RE ]]; then
        while IFS= read -r url; do
            host="${url#*://}"; host="${host##*@}"; host="${host%%:*}"
            case "$host" in
                localhost|127.0.0.1|*.localhost) ;;
                *) return 1 ;;
            esac
        done < <(grep -Eo -- 'https?://[A-Za-z0-9._%:@-]+' <<< "$c")
    fi
    # A quoted curl, \curl or a path to curl stays local with any URL. _fetch_split
    # does not see these spellings, so ci_row_rewrite would leave a localhost URL on
    # port 80, where no CI web stack listens.
    [[ "$c" =~ $PLAN_ROW_CURL_CMD_RE ]] && return 1
    _fetch_split "$c"
    if [ "$_FS_N" -gt 0 ] && ! _curl_only_named "$c"; then
        scan="${c:${#_FS_PRE[0]}}"
        # A curl call with no scheme:// URL stays local too. Its host may be
        # remote (curl iblhoops.net/...), and ci_host_rewrite needs a scheme,
        # so even curl localhost/x would miss the CI web stack. Every curl word
        # needs its own URL before the next | ; & ) < > or backtick, also one
        # nested in php arguments, as in php x $(curl host/y). The one exception
        # is a row that ends by only naming curl (see _curl_only_named).
        [ "${_FS_CURL[0]}" = 1 ] && scan=" curl $scan"
        while [[ "$scan" =~ (^|[^[:alnum:]_./-])curl([[:space:]]|$) ]]; do
            scan="${scan#*"${BASH_REMATCH[0]}"}"
            [[ "${scan%%[|;&)<>\`]*}" =~ https?://[A-Za-z0-9] ]] || return 1
        done
    fi
    local nd="${c//"$PLAN_ROW_COMPOSE_PHP"/}"
    grep -Eq -- '(^|[^[:alnum:]_-])docker([^[:alnum:]_-]|$)' <<< "$nd" && return 1
    is_whole_suite_cmd "$c" && return 1
    _row_first_word "$c"
    first="$_RFW_FIRST"; second="$_RFW_SECOND"
    # A prefix form or the Homebrew python3 word must not hide a whole-suite
    # run or a Mac-only path. The PLAN_ROW_BREW_PY command word is the one
    # /opt/ path allowed, and ci_row_rewrite replaces it in CI.
    if [ "$_RFW_NEW" = 1 ]; then
        is_whole_suite_cmd "$_RFW_REST" && return 1
        grep -Eq -- "$PLAN_ROW_MAC_ABS_RE" <<< "${c/"$PLAN_ROW_BREW_PY"/}" && return 1
    fi
    # An IBLbot vitest row passed every guard above; its first word is npx.
    [ "$iblbot" = 1 ] && return 0
    case "$first" in
        bin/test-*|bin/check-*|bin/lib/*|vendor/bin/phpunit|python3|shellcheck|grep|rg|jq) return 0 ;;
        php|actionlint|test|\[|printf|seq|diff|curl|bun|bunx|bin/run-shell-harnesses|bin/generate-codebase-map) return 0 ;;
        docker) [ "$second" = compose ] && return 0 ;;
        command) [ "$second" = grep ] && return 0 ;;
        git) case "$second" in grep|ls-files|check-ignore) return 0 ;; esac ;;
        bash) case "$second" in -n|bin/test-*|bin/check-*|bin/lib/*|bin/run-shell-harnesses|bin/generate-codebase-map) return 0 ;; esac ;;
        go) [ "$second" = test ] && ! [[ "$c" =~ $PLAN_ROW_GO_FUZZ_RE ]] && return 0 ;;
    esac
    return 1
}

# row_ci_needs <cmd> — prints the space-separated subset of `db web bun
# actionlint go node` that the Plan checks job must start before this row runs.
# Pass it only commands row_runs_in_ci accepted.
#   db          the command matches PLAN_ROW_DB_RE
#   web db      it matches PLAN_ROW_WEB_RE or holds PLAN_ROW_COMPOSE_PHP (the
#               php container depends on mariadb, and the DB step seeds first)
#   bun         bun or bunx is a command word anywhere in the row, or a
#               command that xargs runs (plan-row-xargs.py)
#   actionlint  actionlint is a command word anywhere in the row, or a
#               command that xargs runs
#   go          go is a command word anywhere in the row, or a command that
#               xargs runs
#   node        the row matches PLAN_ROW_IBLBOT_VITEST_RE (setup-node + npm ci)
row_ci_needs() {
    local c="$1" db=0 web=0 bun=0 al=0 gon=0 node_n=0 out=""
    grep -Eq -- "$PLAN_ROW_DB_RE" <<< "$c" && db=1
    if grep -Eq -- "$PLAN_ROW_WEB_RE" <<< "$c" || [[ "$c" == *"$PLAN_ROW_COMPOSE_PHP"* ]]; then
        web=1; db=1
    fi
    _row_first_word "$c"
    case "$_RFW_FIRST" in
        bun|bunx) bun=1 ;;
        actionlint) al=1 ;;
        go) gon=1 ;;
    esac
    [[ "$c" =~ $PLAN_ROW_IBLBOT_VITEST_RE ]] && node_n=1
    # bun, bunx or actionlint as a command word later in the row, such as
    # test "$(bun ...)" = 1, needs the same stack as when it comes first.
    local i=0 pre
    _fetch_split "$c"
    while [ "$i" -lt "$_FS_N" ]; do
        pre="${_FS_PRE[$i]}"; pre="${pre%"${pre##*[![:space:]]}"}"
        case "$pre" in *bun|*bunx) bun=1 ;; esac
        i=$((i + 1))
    done
    grep -Eq -- '(^|\$\(|<\(|>\(|[|;&`!])[[:space:]]*actionlint([[:space:]]|$)' <<< "$c" && al=1
    grep -Eq -- '(^|\$\(|<\(|>\(|[|;&`!])[[:space:]]*go[[:space:]]' <<< "$c" && gon=1
    # A command that xargs runs, or the first word of each command in an
    # xargs sh -c script, needs the same stack as a bare command word.
    local xw w
    case "$c" in
        *xargs*)
            if xw=$(_row_xargs_words "$c"); then
                while IFS= read -r w; do
                    case "$w" in actionlint) al=1 ;; bun|bunx) bun=1 ;; go) gon=1 ;; esac
                done <<< "$xw"
            fi ;;
    esac
    [ "$db" -eq 1 ] && out="db"
    [ "$web" -eq 1 ] && out="${out:+$out }web"
    [ "$bun" -eq 1 ] && out="${out:+$out }bun"
    [ "$al" -eq 1 ] && out="${out:+$out }actionlint"
    [ "$gon" -eq 1 ] && out="${out:+$out }go"
    [ "$node_n" -eq 1 ] && out="${out:+$out }node"
    printf '%s\n' "$out"
}

# ci_host_rewrite <cmd> — the only place the CI host is rewritten. A worktree
# slug host (http://<slug>.localhost) or a bare localhost / 127.0.0.1 URL maps
# to the CI web stack on localhost:8080. The host ends at any character that
# cannot be part of a host name: /, ?, #, a quote, a space, ) and so on. A
# host with its own :port, or followed by @ (user info), is left as written.
# Anything else is left as written too, so a miss fails red in CI.
ci_host_rewrite() {
    # Bare hosts go first. The slug expression then cannot turn a port-less
    # result back into localhost:8080, so each expression is tested alone.
    sed -E -e 's#(https?)://(localhost|127\.0\.0\.1)([^A-Za-z0-9._:@-]|$)#\1://localhost:8080\3#g' \
           -e 's#(https?)://([A-Za-z0-9-]+\.)+localhost([^A-Za-z0-9._:@-]|$)#\1://localhost:8080\3#g' <<< "$1"
}

# Where the arguments of a fetching command start: curl as any word, or php,
# bun or bunx as a command word (row start, or after $(, <(, >(, a backtick,
# |, ;, & or !). A file name such as ibl5/index.php is not a command word.
# The ! matches _row_first_word, which strips a leading ! before it routes.
# This pattern does not know which quotes are open, so it reads no assignments.
# _assign_fetch finds the command word after them, as in LC_ALL=C php y.php.
# PLAN_ROW_FETCH_WORD_RE below finds a fetching word anywhere, quoted text included.
PLAN_ROW_FETCH_WORD_RE='(^|[^[:alnum:]_.-])(curl|php|bun|bunx)([^[:alnum:]_./=-]|$)'
PLAN_ROW_FETCH_SEG_RE='(^|[[:space:]|;&`!('"'"'"])curl[[:space:]]|(^|\$\(|<\(|>\(|[|;&`!])[[:space:]]*(php|bun|bunx)([[:space:]]|$)|docker compose exec -T php[[:space:]]+(php|bun|bunx)([[:space:]]|$)'

# _fetch_split <cmd> — splits cmd at each fetching command. For segment i,
# _FS_PRE[i] is the text before its arguments (ending with the command word)
# and _FS_SEG[i] holds the arguments. A curl segment ends at the next | ; & )
# < > or backtick. PHP code and bun scripts hold ; and ), so a php, bun or
# bunx segment ends at an unquoted && || ; | or &, at the unquoted ) that
# closes an enclosing substitution or group, at the backtick that closes an
# enclosing backtick substitution, or at the quote that ends the sh -c string
# it is in (see _unquoted_end, _shell_quote_end and _bt_open).
# _FS_CURL[i] is 1 for curl.
# _FS_TAIL is the text after the last segment; _FS_N counts the segments.
# _unquoted_end <text> [paren] [bt] [before] — sets _UE_LEN to the length of the leading part
# of text that stops at the first && || ; | or & outside single and double quotes.
# An & that belongs to a redirection, as in 2>&1 or &>f, does not stop it.
# With a second argument `paren`, it also stops at an unquoted ) that has no
# matching ( in text. In well-formed shell that ) closes a $(, <(, >( or ( that
# opened before text began, either at the command word ($(php) or before a cd
# hop or pipe ($(cd x && php, $(echo x | php). An expected value after it, as
# in test "$(cd x && php -r 1)" = "<url>", stays byte-exact.
# An & inside a nested $( ), $(( )), backtick or quote does not stop it either.
# _bt_open finds the nesting, from the fourth argument: the row text before text.
# With a third argument `bt` (the text starts inside a backtick substitution,
# per _bt_open), it also stops at the first backtick not preceded by a
# backslash, inside quotes or not, so test "`cd x && php -r 1`" = "<url>"
# keeps its expected value too.
_unquoted_end() {
    local _BT_OPEN _BT_OWNER _BT_CHAIN _BT_CMD _BT_ST _BT_DEEP
    local s="$1" i=0 n=${#1} q="" ch nx pv depth=0 brace=0 paren="${2:-}" bt="${3:-}" before="${4:-}" base=""
    while [ "$i" -lt "$n" ]; do
        ch="${s:$i:1}"; nx="${s:$((i + 1)):1}"
        # Inside a backtick substitution bash ends the substitution at the
        # first backtick not preceded by a backslash, even inside quotes.
        if [ "$bt" = bt ]; then
            if [ "$ch" = "\\" ] && [ "$nx" = '`' ]; then i=$((i + 2)); continue
            elif [ "$ch" = '`' ]; then break; fi
        fi
        if [ -n "$q" ]; then
            if [ "$ch" = "\\" ] && [ "$q" != "'" ]; then i=$((i + 1))
            elif [ "$q" = A ]; then
                # A marks a $'...' string, which only a single quote closes.
                [ "$ch" = "'" ] && q=""
            elif [ "$ch" = "$q" ]; then q=""; fi
        else
            case "$ch$nx" in
                "\$'") q=A; i=$((i + 2)); continue ;;
                '$$') i=$((i + 2)); continue ;;
                '${') brace=$((brace + 1)); i=$((i + 2)); continue ;;
            esac
            # Inside ${ } an &, ;, | or ) is part of the value.
            if [ "$brace" -gt 0 ]; then
                case "$ch" in
                    '}') brace=$((brace - 1)); ch="" ;;
                    '&'|';'|'|'|'('|')') ch="" ;;
                esac
            fi
            case "$ch" in
                "'"|'"') q="$ch" ;;
                "\\") i=$((i + 1)) ;;
                ';'|'|') break ;;
                '&')
                    # >& <& and &> are redirections. Any other & ends the
                    # command, unless it sits deeper than the command itself.
                    pv=""; if [ "$i" -gt 0 ]; then pv="${s:$((i - 1)):1}"; fi
                    case "$pv$ch$nx" in
                        '>&'*|'<&'*|*'&>') ;;
                        *'&&') break ;;
                        *)
                            if [ -z "$base" ]; then _bt_open "$before"; base="$_BT_DEEP"; fi
                            _bt_open "$before${s:0:$i}"
                            [ "${#_BT_DEEP}" -le "${#base}" ] && break ;;
                    esac ;;
                '(') depth=$((depth + 1)) ;;
                ')')
                    if [ "$depth" -gt 0 ]; then depth=$((depth - 1))
                    elif [ "$paren" = paren ]; then break; fi ;;
            esac
        fi
        i=$((i + 1))
    done
    _UE_LEN=$i
}

# _bt_open <text> — sets _BT_OPEN to 1 when text ends inside a backtick
# command substitution, else 0. It keeps a stack of open scopes: N (top
# level), S (single quote), D (double quote), A ($'...', where a backslash
# escapes the next character), B (backtick) and P ($( or ( ).
# A backtick inside single quotes at top level is literal. A backtick inside
# double quotes opens a substitution, as in test "`php -r 1`" = "<url>".
# Inside B only a backslash (it escapes the next character) and the closing
# backtick count, because bash ends the substitution at the first backtick
# not preceded by a backslash, even inside quotes.
# It also sets _BT_OWNER. When text ends inside an open quote, _BT_OWNER is
# the text of the command that quote belongs to, from the start of that
# command up to the quote. It is empty outside quotes. cs[d] holds where the
# current command of scope d starts, or where a quote's own text starts. Text
# after an open backtick is scanned again on its own, because scope B does
# not track quotes. The text of a sh -c or bash -c string is scanned again
# too, so a quote inside it names its own command. _BT_CHAIN lists the kinds
# of the open quotes and backticks that hold the end of text, outermost first.
# It is DS for bash -c "grep -q 'x. A ; | or & inside [[ ]] starts no command,
# and neither does the & or | of a redirect such as 2>&1, &>f or >|f.
# With a second argument, it stops at the first space at top level, sets _BT_POS
# to that offset (or to the length of text) and sets nothing else.
# _BT_ST is the stack at the end of text. _BT_CMD is the text of the command
# that holds the end of text, and is empty inside a quote that no shell runs.
# _BT_DEEP is _BT_ST plus the stack of each quoted script or backtick text that
# was scanned again, so a longer _BT_DEEP means deeper nesting.
# PLAN_ROW_C_OPTS_RE matches the options of a shell call that runs a string,
# such as -c, -ce, -xc, -c -- or -eo pipefail -c. An option cluster that holds
# o takes the next word.
_SHELL_OPT_RE='[[:space:]]+([-+][A-Za-z]*[oO][A-Za-z]*[[:space:]]+[A-Za-z0-9_]+|[-+][^[:space:]"'"'"']+)'
PLAN_ROW_C_OPTS_RE="($_SHELL_OPT_RE)*"'[[:space:]]+-([A-Za-z]*c[A-Za-z]*|[A-Za-z]*(c[A-Za-z]*o|o[A-Za-z]*c)[A-Za-z]*[[:space:]]+[A-Za-z0-9_]+)'"($_SHELL_OPT_RE)*[[:space:]]+"
PLAN_ROW_SHELL_C_RE="((^|[[:space:]/])(ba|da|z|k)?sh$PLAN_ROW_C_OPTS_RE|(^|[[:space:]])eval[[:space:]]+(--[[:space:]]+)?)\$"
# Words that may stand before a command and are not part of it, including a
# case header and a case pattern such as x).
PLAN_ROW_LEAD_RE='^[[:space:]]*(((!|\{|if|elif|while|until|then|else|do|time)|case[[:space:]]+[^[:space:]]+[[:space:]]+in)[[:space:]]+|\(?[^][()$`"'"'"'[:space:]]+\)[[:space:]]*)*'
PLAN_ROW_OPEN_TEST_RE="$PLAN_ROW_LEAD_RE"'\[\[[[:space:]]'
_bt_open() {
    local s="$1" i=0 n=${#1} st=N top ch nx d cs=(0) q esc=$'\001' bs="\\" sq="'"
    while [ "$i" -lt "$n" ]; do
        d=$(( ${#st} - 1 ))
        ch="${s:$i:1}"; nx="${s:$((i + 1)):1}"; top="${st:$d}"
        [ -n "${2:-}" ] && [ "$st" = N ] && [[ "$ch" = [[:space:]] ]] && break
        case "$top" in
            S) [ "$ch" = "'" ] && st="${st%?}" ;;
            A)
                if [ "$ch" = "\\" ]; then i=$((i + 1))
                elif [ "$ch" = "'" ]; then st="${st%?}"; fi ;;
            B)
                if [ "$ch" = "\\" ]; then i=$((i + 1))
                elif [ "$ch" = '`' ]; then st="${st%?}"; fi ;;
            D)
                case "$ch" in
                    "\\") i=$((i + 1)) ;;
                    '"') st="${st%?}" ;;
                    '`') st="${st}B" ;;
                    '$') if [ "$nx" = '(' ]; then st="${st}P"; i=$((i + 1)); fi ;;
                esac ;;
            *)
                case "$ch" in
                    "\\") i=$((i + 1)) ;;
                    '$')
                        if [ "$nx" = "'" ]; then st="${st}A"; i=$((i + 1))
                        elif [ "$nx" = '$' ]; then i=$((i + 1)); fi ;;
                    "'") st="${st}S" ;;
                    '"') st="${st}D" ;;
                    '`') st="${st}B" ;;
                    '(') st="${st}P" ;;
                    ')') if [ "$top" = P ]; then st="${st%?}"; fi ;;
                    ';'|'|'|'&')
                        [[ "${s:${cs[d]}:$(( i - cs[d] ))}" =~ $PLAN_ROW_OPEN_TEST_RE ]] \
                            && [[ "${s:${cs[d]}:$(( i - cs[d] ))}" != *' ]]'* ]] && ch=""
                        [[ "$ch$nx" = '&>' || "${s:0:$i}" =~ (^|[^\\])'>'$ ]] && ch=""
                        [[ "$ch" = '&' && "${s:0:$i}" =~ (^|[^\\])'<'$ ]] && ch=""
                        ;;
                esac
                case "$ch" in
                    ';'|'|'|'&') cs[d]=$((i + 1)) ;;
                esac ;;
        esac
        i=$((i + 1))
        if [ "${#st}" -gt $((d + 1)) ]; then cs[d + 1]=$i; fi
    done
    if [ -n "${2:-}" ]; then _BT_POS=$i; return 0; fi
    d=$(( ${#st} - 1 )); _BT_OWNER=""; _BT_CHAIN=""; _BT_CMD=""
    # A sh -c '...' string may hold '\'' for a single quote. The quotes then
    # close and reopen, but the string goes on. It is still open when no other
    # single quote follows the one that opened it.
    local head tail idiom="'\\''"
    if [ "${st:$d}" = S ]; then
        q="${s:${cs[d - 1]}}"; head="${q%%"$sq"*}"; tail="${q#*"$sq"}"
        if [[ "$head" =~ $PLAN_ROW_SHELL_C_RE && "$tail" == *"$idiom"* \
            && "${tail//"$idiom"/}" != *"$sq"* ]]; then
            _bt_open "${tail//"$idiom"/$sq}"; _BT_CHAIN="S$_BT_CHAIN"
            _BT_OPEN=0; _BT_ST="$st"; _BT_DEEP="$st$_BT_DEEP"
            return
        fi
    fi
    # deep is the _BT_DEEP of a text scanned again.
    local deep=""
    case "$st" in
        *B) _bt_open "${s:${cs[d]}}"; deep="$_BT_DEEP"; _BT_CHAIN="B$_BT_CHAIN"; _BT_OPEN=1 ;;
        *[SDA])
            _BT_OWNER="${s:${cs[d - 1]}:$(( cs[d] - 1 - cs[d - 1] ))}"
            _BT_OWNER="${_BT_OWNER%"\$"}"  # the $ of $'...' or $"..."
            top="${st:$d}"; _BT_CHAIN="$top"
            if [[ "$_BT_OWNER" =~ $PLAN_ROW_SHELL_C_RE ]]; then
                q="${s:${cs[d]}}"
                # Undo the escapes that the outer quotes need.
                if [ "$top" != S ]; then
                    q="${q//"\\\\"/$esc}"; q="${q//"\\\""/\"}"
                    if [ "$top" = D ]; then
                        q="${q//"\\\$"/\$}"; q="${q//"\\\`"/\`}"
                    else
                        q="${q//"\\'"/$sq}"; q="${q//"\\n"/;}"
                    fi
                    q="${q//"$esc"/"$bs"}"
                fi
                _bt_open "$q"; deep="$_BT_DEEP"; _BT_CHAIN="$top$_BT_CHAIN"
            fi
            _BT_OPEN=0 ;;
        *) _BT_CMD="${s:${cs[d]}}"; _BT_OPEN=0 ;;
    esac
    _BT_ST="$st"; _BT_DEEP="$st$deep"
}

# _strip_assigns <command> — sets _SA_REST to command without its leading
# PLAN_ROW_LEAD_RE words and assignments, as in A="$(date "+%Y")" grep. Fails
# when it has no assignment. A value ends at the first unescaped space outside
# quotes and substitutions.
_strip_assigns() {
    local _BT_POS s="$1" v found=1
    [[ "$s" =~ $PLAN_ROW_LEAD_RE ]] && s="${s:${#BASH_REMATCH[0]}}"
    _SA_REST="$s"
    while [[ "$s" =~ ^[A-Za-z_][A-Za-z0-9_]*= ]]; do
        v="${s:${#BASH_REMATCH[0]}}"
        _bt_open "$v" space
        [ "$_BT_POS" -lt "${#v}" ] || break
        s="${v:$_BT_POS}"; s="${s#"${s%%[![:space:]]*}"}"
        _SA_REST="$s"; found=0
    done
    return "$found"
}

# _assign_fetch <cmd> <start> <limit> — finds the first php, bun or bunx in
# cmd after offset start that follows only assignments and PLAN_ROW_LEAD_RE
# words in its own command.
# Sets _AF_END to the length of the text from start through that word. Fails
# when there is none that ends before limit.
_assign_fetch() {
    local cmd="$1" start="$2" limit="$3" u m p pos=0 end
    u="${cmd:$start}"
    while [[ "$u" =~ [[:space:]](php|bun|bunx)([[:space:]]|$) ]]; do
        m="${BASH_REMATCH[0]}"; p="${u%%"$m"*}"
        # A match with no space after the word ends u. Its text can also start
        # an earlier word, as " php" does in " phpunit".
        [ -n "${BASH_REMATCH[2]}" ] || p="${u%"$m"}"
        end=$((pos + ${#p} + ${#m}))
        [ "$end" -lt "$limit" ] || return 1
        _bt_open "${cmd:0:$((start + pos + ${#p} + 1))}"
        # A command that is only lead words, as in { php y.php, counts too.
        _strip_assigns "$_BT_CMD" || true
        if [ -n "$_BT_CMD" ] && [ -z "$_SA_REST" ]; then
            _AF_END=$end
            return 0
        fi
        # Keep the space after the word. It may start the next match.
        pos=$((pos + ${#p} + 1)); u="${cmd:$((start + pos))}"
    done
    return 1
}

# _text_owner — succeeds when the last _bt_open call ended inside a quote that
# holds plain text, because grep, sed, jq or test owns it. None of them runs it.
_text_owner() {
    local o="$_BT_OWNER"
    [[ "$o" =~ $PLAN_ROW_FIND_EXEC_RE ]] && o="${BASH_REMATCH[2]}"
    _strip_assigns "$o" && o="$_SA_REST"
    [[ "$o" =~ $PLAN_ROW_GREP_OWNER_RE || "$o" =~ $PLAN_ROW_SED_OWNER_RE \
        || "$o" =~ $PLAN_ROW_TEST_OWNER_RE ]]
}

# _text_end <text> — sets _TE_LEN to the length of the leading part of text that
# belongs to the innermost open quote _bt_open found. It walks _BT_CHAIN from the
# outermost quote in. Each level ends the text at its own closing character, and
# double quotes also end it at a backtick and at a $( that may start a real
# command. The next level then reads the text with this level's escapes undone,
# as the inner shell does. Backtick text is read as written, as in _bt_open.
# at[j] is where character j of txt sits in text.
_text_end() {
    local txt="$1" lit k q x i j n next chain="$_BT_CHAIN" at=() from
    n=${#txt}; _TE_LEN=$n
    for ((k = 0; k < ${#chain}; k++)); do
        q="${chain:$k:1}"; lit="$txt"
        # Mask escaped pairs with two plain characters, so the length holds.
        case "$q" in
            S) lit="${lit%%"'"*}" ;;
            A) lit="${lit//"\\"?/__}"; lit="${lit%%"'"*}" ;;
            *)
                for x in "\\\\" "\\\"" "\\\$" "\\\`"; do lit="${lit//"$x"/__}"; done
                if [ "$q" = D ]; then
                    lit="${lit%%"\$("*}"
                    lit="${lit%%\"*}"
                fi
                lit="${lit%%"\`"*}" ;;
        esac
        n=${#lit}; _TE_LEN=$n
        if [ "$k" -gt 0 ]; then _TE_LEN=${at[n]}; fi
        # Undo the escapes for the next level.
        next=""; from=(); i=0; j=0
        while [ "$i" -lt "$n" ]; do
            if [ "$k" -gt 0 ]; then from[j]=${at[i]}; else from[j]=$i; fi
            x="${txt:$i:1}"
            if [ "$x" = "\\" ] && [ "$q" != S ] && [ $((i + 1)) -lt "$n" ]; then
                case "$q${txt:$((i + 1)):1}" in
                    An) x=";"; i=$((i + 1)) ;;
                    A?|D["\\\"\$\`"]) i=$((i + 1)); x="${txt:$i:1}" ;;
                esac
            fi
            next="$next$x"; i=$((i + 1)); j=$((j + 1))
        done
        from[j]=$_TE_LEN; at=("${from[@]}"); txt="$next"
    done
}

# _quote_close <kind> <text> — sets _QC_LEN to where the open quote of this kind
# (S, A, D or B, as in _bt_open) closes in text, or to the length of text. It
# reads text once and skips quotes nested in a $( ), as in "$(echo "a")".
_quote_close() {
    local s="$2" st="$1" i=0 n=${#2} ch nx top
    while [ "$i" -lt "$n" ]; do
        ch="${s:$i:1}"; nx="${s:$((i + 1)):1}"; top="${st:$(( ${#st} - 1 ))}"
        case "$top$ch" in
            # At the outermost quote '\'' closes and reopens the string.
            "S'")
                if [ "$st" = S ] && [ "${s:$i:4}" = "'\\''" ]; then i=$((i + 4)); continue; fi
                st="${st%?}" ;;
            S*) ;;
            ?"\\") i=$((i + 1)) ;;
            "A'"|'B`'|'D"'|'P)') st="${st%?}" ;;
            [AB]*) ;;
            'D$') if [ "$nx" = '(' ]; then st="${st}P"; i=$((i + 1)); fi ;;
            ?'`') st="${st}B" ;;
            "P'") st="${st}S" ;;
            'P"') st="${st}D" ;;
            'P(') st="${st}P" ;;
            'P$')
                if [ "$nx" = "'" ]; then st="${st}A"; i=$((i + 1))
                elif [ "$nx" = '$' ]; then i=$((i + 1)); fi ;;
        esac
        [ -n "$st" ] || break
        i=$((i + 1))
    done
    [ "$i" -le "$n" ] || i=$n
    _QC_LEN=$i
}

# _shell_quote_end <rest> — sets _SQ_LEN to the length of the leading part of rest
# that stays inside the sh -c string open before it, per the last _bt_open call.
# It is all of rest when no quote is open there. Like _text_end it walks
# _BT_CHAIN from the outermost quote in, so each level reads its text once.
# at[j] is where character j of txt sits in rest.
_shell_quote_end() {
    local txt="$1" chain="$_BT_CHAIN" k q x i j n next at=() from
    _SQ_LEN=${#1}
    [ -n "$chain" ] && [ "$_BT_OPEN" = 0 ] || return 0
    for ((k = 0; k < ${#chain}; k++)); do
        q="${chain:$k:1}"
        _quote_close "$q" "$txt"; n=$_QC_LEN
        if [ "$k" -gt 0 ]; then _SQ_LEN=${at[n]}; else _SQ_LEN=$n; fi
        [ $((k + 1)) -lt "${#chain}" ] || break
        # Undo the escapes for the next level, as _bt_open does.
        next=""; from=(); i=0; j=0
        while [ "$i" -lt "$n" ]; do
            if [ "$k" -gt 0 ]; then from[j]=${at[i]}; else from[j]=$i; fi
            x="${txt:$i:1}"
            case "$q${txt:$i:2}" in
                "S'\\") i=$((i + 3)) ;;
                'A\n') x=";"; i=$((i + 1)) ;;
                'A\\'|'A\"'|"A\\'"|D\\["\\\"\$\`"]) i=$((i + 1)); x="${txt:$i:1}" ;;
            esac
            next="$next$x"; i=$((i + 1)); j=$((j + 1))
        done
        from[j]=$_SQ_LEN; at=("${from[@]}"); txt="$next"
    done
}

# _FS_TEXT[i] is 1 for a fetch word inside quoted text that no command runs,
# such as a grep pattern. Its segment is the rest of that text.
_fetch_split() {
    local s="$1" m pre rest seg term='[|;&)<>`]*' bt end more
    _FS_PRE=(); _FS_SEG=(); _FS_CURL=(); _FS_TEXT=(); _FS_TAIL=""; _FS_N=0
    while :; do
        # Take whichever command word comes first.
        m=""; end=$(( ${#s} + 1 ))
        if [[ "$s" =~ $PLAN_ROW_FETCH_SEG_RE ]]; then
            m="${BASH_REMATCH[0]}"; pre="${s%%"$m"*}"
            # As in _assign_fetch, a match with no space after it ends s.
            [[ "$m" = *[[:space:]] ]] || pre="${s%"$m"}"
            end=$(( ${#pre} + ${#m} ))
        fi
        if _assign_fetch "$1" $(( ${#1} - ${#s} )) "$end"; then
            pre=""; m="${s:0:$_AF_END}"
        elif [ -z "$m" ]; then
            break
        fi
        rest="${s:$(( ${#pre} + ${#m} ))}"
        # The consumed text is everything of $1 before rest. Ask whether it
        # ends inside a backtick substitution (backlog issue 1944) or inside
        # quoted text (backlog issue 1909).
        _bt_open "${1:0:$(( ${#1} - ${#rest} ))}"
        case "$m" in *curl[[:space:]]) _FS_CURL[_FS_N]=1 ;; *) _FS_CURL[_FS_N]=0 ;; esac
        _FS_TEXT[_FS_N]=0
        if _text_owner; then
            _text_end "$rest"
            seg="${rest:0:$_TE_LEN}"; _FS_TEXT[_FS_N]=1
        elif [ "${_FS_CURL[_FS_N]}" = 1 ]; then
            seg="${rest%%$term}"
        else
            bt=""; if [ "$_BT_OPEN" = 1 ]; then bt=bt; fi
            # A command inside a sh -c string also ends where the string does.
            _shell_quote_end "$rest"
            _unquoted_end "${rest:0:$_SQ_LEN}" paren "$bt" "${1:0:$(( ${#1} - ${#rest} ))}"
            seg="${rest:0:$_UE_LEN}"
            # The words after the closing quote are arguments of the same
            # command, as in bash -c 'php y.php "$1"' _ <url>. Take them up to
            # the end of the outer command, one enclosing string at a time.
            while [ "$_UE_LEN" -eq "$_SQ_LEN" ] && [ "${#seg}" -lt "${#rest}" ]; do
                seg="${rest:0:$(( ${#seg} + 1 ))}"
                more="${rest:${#seg}}"
                _bt_open "${1:0:$(( ${#1} - ${#more} ))}"
                bt=""; if [ "$_BT_OPEN" = 1 ]; then bt=bt; fi
                _shell_quote_end "$more"
                _unquoted_end "${more:0:$_SQ_LEN}" paren "$bt" "${1:0:$(( ${#1} - ${#more} ))}"
                seg="$seg${more:0:$_UE_LEN}"
            done
        fi
        _FS_PRE[_FS_N]="$pre$m"; _FS_SEG[_FS_N]="$seg"
        _FS_N=$((_FS_N + 1))
        s="${rest:${#seg}}"
    done
    _FS_TAIL="$s"
}

# PLAN_ROW_GREP_OWNER_RE matches a _BT_OWNER whose command is a grep. The grep
# word must stand outside quotes. grep may follow other words, as in git grep,
# ! grep, LC_ALL=C grep or docker compose exec -T php grep. A quoted word may
# come first too, as in git -C "$PWD" grep. PLAN_ROW_WORDS_RE reads each quoted
# string whole, so a grep inside one is not the command.
PLAN_ROW_WORDS_RE='([^"\'"'"']|\\.|"([^"\]|\\.)*"|'"'[^']*')"
PLAN_ROW_GREP_OWNER_RE='^('"$PLAN_ROW_WORDS_RE"'*[[:space:]])?(grep|egrep|fgrep|rg)[[:space:]]'
# The same for sed and jq, and for a grep called by its path, as in /usr/bin/grep.
PLAN_ROW_SED_OWNER_RE='^('"$PLAN_ROW_WORDS_RE"'*[[:space:]])?(([^[:space:]"'"'"']*/)?(sed|jq)|[^[:space:]"'"'"']*/([ef]?grep|rg))[[:space:]]'
# test, [ and [[ compare text. A quoted operand may come first, so only the
# command word counts. A brace or a keyword such as if may stand before it.
PLAN_ROW_TEST_OWNER_RE="$PLAN_ROW_LEAD_RE"'(test|\[\[?)[[:space:]]'
# Each find -exec, -execdir, -ok or -okdir runs its own command. When one
# precedes the quote, only the text after the last one names the owner.
PLAN_ROW_FIND_EXEC_RE='^.*[[:space:]]-(exec|execdir|ok|okdir)[[:space:]]+(.*)$'

# ci_row_rewrite <cmd> — what plan-checks-block ci runs on each row command and
# mutation check field. It runs ci_host_rewrite only on the arguments of curl,
# php, bun and bunx (see _fetch_split). All other text, such as a grep pattern
# or an expected value in test "$(curl …)" = "<url>", stays byte-exact.
# A fetch word inside quoted text (see _FS_TEXT) stays byte-exact too.
ci_row_rewrite() {
    local out="" i=0 in_php_re='docker compose exec -T php[[:space:]]+(php|bun|bunx|curl)[[:space:]]*$'
    local in_sh_sq_re="docker compose exec -T php[[:space:]]+(sh|bash)$PLAN_ROW_C_OPTS_RE'([^']|'\\\\'')*\$"
    local in_sh_dq_re='docker compose exec -T php[[:space:]]+(sh|bash)'"$PLAN_ROW_C_OPTS_RE"'"([^"\]|\\.)*$'
    _fetch_split "$1"
    while [ "$i" -lt "$_FS_N" ]; do
        # A command run inside the php container reaches Apache on its own
        # port 80. The 8080 mapping exists only on the CI host, so its URLs
        # stay as written.
        # A shell wrapper, as in exec -T php sh -c 'curl ...', also runs in the
        # container while its quote is still open. Test all text so far.
        if [ "${_FS_TEXT[$i]}" = 1 ] \
            || [[ "${_FS_PRE[$i]}" =~ $in_php_re ]] \
            || [[ "$out${_FS_PRE[$i]}" =~ $in_sh_sq_re ]] \
            || [[ "$out${_FS_PRE[$i]}" =~ $in_sh_dq_re ]]; then
            out="$out${_FS_PRE[$i]}${_FS_SEG[$i]}"
        else
            out="$out${_FS_PRE[$i]}$(ci_host_rewrite "${_FS_SEG[$i]}")"
        fi
        i=$((i + 1))
    done
    out="$out$_FS_TAIL"
    # A row whose command word is the Homebrew python3 path runs the runner's
    # python3 in CI. Only that first occurrence changes; the same path as a
    # later argument (a grep pattern, say) stays as written. The local
    # mutation stage never calls this, so the Mac keeps the real path.
    _row_first_word "$out"
    [ "$_RFW_BREW" = 1 ] && out="${out/"$PLAN_ROW_BREW_PY"/python3}"
    printf '%s\n' "$out"
}

# A matrix row whose command names actionlint or shellcheck as a word runs with
# SHELLCHECK_OPTS set to the shared policy (bin/lib/shell-lint-opts.sh), both in
# bin/lib/prefire-verify and in the Plan checks CI job. A boundary excludes letters, digits,
# `_`, `.` and `-`, so bin/lint-workflows, myactionlint and actionlint.sh do not match.
SC_ROW_RE='(^|[^[:alnum:]_.-])(actionlint|shellcheck)($|[^[:alnum:]_.-])'
row_runs_shellcheck() { [[ $1 =~ $SC_ROW_RE ]]; }
