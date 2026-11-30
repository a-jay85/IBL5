"""Unit tests for harness/external_scope.py, the changed-hunk test behind trigger 2's
non-workflow external paths."""
import os
import re
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness.external_scope as external_scope
from harness.external_scope import (
    _R_DM_FLOW,
    _R_DM_REDIRECT,
    _R_DM_TOKEN,
    _R_DM_UNREADABLE,
    _R_SEND,
    _R_TRUNCATED,
    external_send_change,
)
from test_merge_danger_external_replay import (
    ACTION_YML,
    ACTION_YML_BODY,
    DM,
    FILTER_NEAR_MISS_BODY,
    MAIL,
    MAIL_DOCBLOCK_BODY,
    MAIL_README,
    MAIL_README_BODY,
    PRESERVE_ASSIGN_BODY,
    REMOTE_DUMP_BODY,
    SYNC,
    _load,
    _section,
)


def _head(path):
    return f"diff --git a/{path} b/{path}\nindex 1111111..2222222 100755\n--- a/{path}\n+++ b/{path}\n"


# Fail-closed shapes.

def test_missing_section_returns_reason():
    assert external_send_change(DM, None) == "missing-section"


@pytest.mark.parametrize("section", [
    f"diff --git a/{DM} b/{DM}\nold mode 100755\nnew mode 100644\n",
    f"diff --git a/{DM} b/{DM}\nindex 1111111..2222222\nBinary files a/{DM} and b/{DM} differ\n",
])
def test_section_without_hunk_is_unparseable(section):
    assert external_send_change(DM, section) == "unparseable-section"


@pytest.mark.parametrize("section", [
    _head(DM) + "@@ bad @@\n-a\n+b\n",
    _section(DM, 1, [" a", "-b", "+c"]) + "garbage\n",
])
def test_bad_hunk_header_is_unparseable(section):
    assert external_send_change(DM, section) == "unparseable-hunk"


def test_short_hunk_is_truncated():
    section = _head(DM) + "@@ -1,5 +1,5 @@\n a\n-b\n+c\n"
    assert external_send_change(DM, section) == "truncated-hunk"


# Cancellation.

def test_herestring_rewrite_cancels():
    body = [
        ' REGULAR_TABLES=""',
        " for name in $ALL_TABLES; do",
        '-    if [ -n "$GEN_RE" ] && echo "$name" | grep -qE "^($GEN_RE)$"; then',
        '+    if [ -n "$GEN_RE" ] && grep -qE "^($GEN_RE)$" <<< "$name"; then',
        "         continue",
        "     fi",
    ]
    assert external_send_change(SYNC, _section(SYNC, 364, body)) is None


def test_near_miss_rewrite_with_new_pattern_fires():
    assert external_send_change(SYNC, _section(SYNC, 365, FILTER_NEAR_MISS_BODY)) == "sync-change"


def test_reordered_block_does_not_cancel():
    body = [
        " # table they create is missing.",
        '-IGNORE_ARGS=""',
        '-PRESERVE_EXISTING=""',
        '+PRESERVE_EXISTING=""',
        '+IGNORE_ARGS=""',
        " for t in $PRESERVE_TABLES; do",
    ]
    assert external_send_change(SYNC, _section(SYNC, 326, body)) == "sync-change"


def test_unequal_block_does_not_cancel():
    body = [
        ' PRESERVE_EXISTING=""',
        '-IGNORE_ARGS=""',
        '+IGNORE_ARGS=""',
        '+IGNORE_ARGS="$IGNORE_ARGS --skip-triggers"',
        " for t in $PRESERVE_TABLES; do",
    ]
    assert external_send_change(SYNC, _section(SYNC, 327, body)) == "sync-change"


# Continuation join.

def test_continued_command_joins_context_head():
    assert external_send_change(SYNC, _section(SYNC, 270, REMOTE_DUMP_BODY)) == "sync-change"


def test_continuation_reaching_hunk_top_fails_closed():
    body = [
        "         --opt-a \\",
        "         --opt-b \\",
        '-        --opt-c "$@"',
        '+        --opt-d "$@"',
    ]
    assert external_send_change(SYNC, _section(SYNC, 280, body)) == "truncated-continuation"


# Sync tokens.

def test_local_container_command_is_quiet():
    body = [
        ' PRESERVE_EXISTING=""',
        ' IGNORE_ARGS=""',
        '+PRE_SYNC_VERSIONS="$(db_cmd "$DB_CONTAINER" mariadb "$DB_DEFAULT_NAME" -N -B \\',
        '+    -e "SELECT version FROM schema_migrations /* pre-sync */" 2>/dev/null || true)"',
        " for t in $PRESERVE_TABLES; do",
    ]
    assert external_send_change(SYNC, _section(SYNC, 327, body)) is None


def test_preserve_tables_read_is_quiet():
    body = [
        ' echo "Replaying migrations that touch preserved tables..."',
        '+if ! replay_preserved_migrations "$DB_CONTAINER" "$DB_DEFAULT_NAME" "$MIG_DIR" \\',
        '+        "$PRE_SYNC_VERSIONS" $PRESERVE_TABLES; then',
        " fi",
    ]
    assert external_send_change(SYNC, _section(SYNC, 538, body)) is None


def test_preserve_tables_assignment_fires():
    assert external_send_change(SYNC, _section(SYNC, 327, PRESERVE_ASSIGN_BODY)) == "sync-change"


# Comment syntax per file type.

def test_shebang_change_fires():
    body = ["-#!/usr/bin/env bash", "+#!/bin/sh", " set -euo pipefail"]
    assert external_send_change(DM, _section(DM, 1, body)) == "send-change"


def test_shell_comment_is_quiet():
    body = [" #!/usr/bin/env bash", "-# Send a notice.", "+# Send one owner notice.", " set -euo pipefail"]
    assert external_send_change(DM, _section(DM, 1, body)) is None


def test_php_attribute_fires():
    body = [
        r"+    #[\Override]",
        "     public function send(string $to, string $subject, string $body, string $fromEmail, string $fromName = ''): bool",
    ]
    assert external_send_change(MAIL, _section(MAIL, 30, body)) == "send-change"


def test_php_docblock_is_quiet():
    assert external_send_change(MAIL, _section(MAIL, 20, MAIL_DOCBLOCK_BODY)) is None


def test_yaml_comment_is_quiet():
    assert external_send_change(ACTION_YML, _section(ACTION_YML, 1, ACTION_YML_BODY)) is None


def test_markdown_under_prefix_is_quiet():
    assert external_send_change(MAIL_README, _section(MAIL_README, 1, MAIL_README_BODY)) is None


def test_unknown_extension_line_fires():
    path = "ibl5/classes/Mail/config.json"
    assert external_send_change(path, _section(path, 1, ['-{"a": 1}', '+{"a": 2}'])) == "send-change"


# Multi-line quoted strings.

def test_string_cut_by_hunk_top_fails_closed():
    from test_merge_danger_external_replay import ALL_TABLES_CUT_BODY
    assert external_send_change(SYNC, _section(SYNC, 314, ALL_TABLES_CUT_BODY)) == "truncated-continuation"


def test_line_inside_string_joins_its_opener():
    body = [
        '     ALL_TABLES=$(remote_query "',
        "         SELECT table_name",
        "-        FROM information_schema.tables",
        "+        FROM information_schema.views",
        "         WHERE table_schema='$REMOTE_DATABASE'",
        "           AND engine IS NOT NULL",
        "         ORDER BY table_name;",
        '     ")',
    ]
    assert external_send_change(SYNC, _section(SYNC, 313, body)) == "sync-change"


def test_line_inside_local_string_is_quiet():
    body = [
        ' db_cmd "$DB_CONTAINER" mariadb "$DB_DEFAULT_NAME" -e "',
        "-    SELECT migration FROM migrations WHERE migration LIKE '%.sql';",
        "+    SELECT migration FROM migrations WHERE migration LIKE '%.sql' ORDER BY migration;",
        ' " 2> >(db_strip_warnings >&2) || true',
    ]
    assert external_send_change(SYNC, _section(SYNC, 523, body)) is None


# bin/discord-dm: a changed line fires only when it can change who gets a message or what is sent.

_DM_SEND_CONTEXT = '     if [ "$USE_WEBHOOK" = 1 ]; then send_webhook_one "$chunk" "$IDX"; else send_one "$chunk"; fi'


def _dm(start, *changed):
    """A discord-dm section whose changed lines sit between two context lines."""
    return _section(DM, start, ['     say "sending"', *changed, " "])


def test_dm_pr4009_fixture_is_quiet():
    assert external_send_change(DM, _load("pr4009-discord-dm.diff")) is None


def test_dm_webhook_file_default_change_is_one_way():
    sec = _dm(70,
              '-WEBHOOK_FILE="${DISCORD_DM_WEBHOOK_FILE:-$HOME/.iblbot-dev-webhook-url}"',
              '+WEBHOOK_FILE="${DISCORD_DM_WEBHOOK_FILE:-$HOME/.iblbot-prod-webhook-url}"')
    assert external_send_change(DM, sec) == _R_SEND


def test_dm_route_arm_change_is_one_way():
    sec = _dm(90,
              '-        --route)       ROUTE="${2:-}"; shift 2 ;;',
              '+        --route)       ROUTE="/discordDM"; shift 2 ;;')
    assert external_send_change(DM, sec) == _R_SEND


def test_dm_chunk_cap_change_is_one_way():
    assert external_send_change(DM, _dm(182, "-CAP=1900", "+CAP=500")) == _R_SEND


def test_dm_guard_added_before_unchanged_send_assignment_is_one_way():
    sec = _dm(120, '-USE_WEBHOOK=0; WEBHOOK_URL=""', '+false && USE_WEBHOOK=0; WEBHOOK_URL=""')
    assert external_send_change(DM, sec) is not None


def test_dm_curl_in_new_log_function_is_one_way():
    sec = _dm(350, "+log_sent() {", '+    curl -s -d "$FULL_MSG" "$LOG_URL" >/dev/null 2>&1', "+}")
    assert external_send_change(DM, sec) == _R_DM_TOKEN


def test_dm_eval_is_one_way():
    assert external_send_change(DM, _dm(350, '+eval "$DISCORD_DM_EXTRA"')) == _R_DM_TOKEN


def test_dm_dot_source_is_one_way():
    assert external_send_change(DM, _dm(350, '+. "$HOME/.discord-dm-rc"')) == _R_SEND


def test_dm_guarded_exit_deleted_is_one_way():
    assert external_send_change(DM, _dm(350, '-[ "$DELIVERED" = 1 ] && exit 0')) == _R_DM_FLOW


def test_dm_guarded_exit_test_changed_is_one_way():
    sec = _dm(350, '-[ "$DELIVERED" = 1 ] && exit 0',
              '+if [ "$DELIVERED" = 0 ]; then', "+    exit 0", "+fi")
    assert external_send_change(DM, sec) == _R_DM_FLOW


def test_dm_guarded_exit_rewrite_keeps_test_and_exit_is_quiet():
    sec = _dm(350, '-[ "$DELIVERED" = 1 ] && exit 0',
              '+if [ "$DELIVERED" = 1 ]; then', "+    exit 0", "+fi")
    assert external_send_change(DM, sec) is None


def test_dm_if_wrapping_context_send_is_one_way():
    sec = _section(DM, 340, [" for chunk in \"${CHUNKS[@]}\"; do", "+    if false; then",
                             _DM_SEND_CONTEXT, "+    fi", " done"])
    assert external_send_change(DM, sec) == _R_DM_FLOW
    # Unwrapping a send runs it again. Only the removed-side balance walk sees this split `if`.
    unwrap = _section(DM, 340, [" for chunk in \"${CHUNKS[@]}\"; do", "-    if false; then",
                                _DM_SEND_CONTEXT, "-    fi", " done"])
    assert external_send_change(DM, unwrap) == _R_DM_FLOW
    # The opener is re-added closed on its own line, so the test count is conserved, yet the
    # send it wrapped now runs. Only the removed-side balance walk sees the left-open `if`.
    moved = _section(DM, 340, [" for chunk in \"${CHUNKS[@]}\"; do", "-    if false; then",
                               "+    if false; then :; fi", _DM_SEND_CONTEXT, "-    fi", " done"])
    assert external_send_change(DM, moved) == _R_DM_FLOW


def test_dm_redirect_into_spool_is_one_way():
    sec = _dm(350, """+    printf '%s\\n' "$FULL_MSG" >> "$SPOOL\"""")
    assert external_send_change(DM, sec) == _R_DM_REDIRECT


def test_dm_redirect_into_local_log_is_quiet():
    sec = _dm(350, """+    printf '%s\\n' "$FULL_MSG" >> "$log\"""")
    assert external_send_change(DM, sec) is None


def test_dm_existing_send_function_call_is_one_way():
    assert external_send_change(DM, _dm(350, '+chunk_message "$FULL_MSG"')) == _R_SEND


def test_dm_redefine_existing_function_is_one_way():
    sec = _dm(350, "+send_one() {", """+    printf '%s\\n' "$1\"""", "+}")
    assert external_send_change(DM, sec) == _R_SEND


def test_dm_send_var_prefix_name_is_quiet():
    assert external_send_change(DM, _dm(350, '+    TO_LOG="$TO"')) is None


def test_dm_quoted_send_word_fails_closed():
    assert external_send_change(DM, _dm(350, '+    say "retry with curl later"')) == _R_DM_TOKEN


def test_dm_unbalanced_quote_fails_closed():
    sec = _dm(350, """+    printf '%s\\n' "unterminated""")
    assert external_send_change(DM, sec) == _R_DM_UNREADABLE


def test_dm_truncated_hunk_fails_closed():
    sec = (_head(DM) + "@@ -170,4 +170,5 @@\n"
           '     say "sending"\n+    TO_LOG="$TO"\n \n')
    assert external_send_change(DM, sec) == _R_TRUNCATED


@pytest.mark.parametrize("line", [
    '+source "$HOME/x"',
    "+v=`date`",
    "+exec 3<>/dev/tcp/h/80",
    '+wget -q "$u"',
    "+cat <(printf x)",
])
def test_dm_deny_tokens_fire(line):
    assert external_send_change(DM, _dm(350, line)) == _R_DM_TOKEN


@pytest.mark.parametrize("line", [
    '+    sed -i "s/.*/123/" "$HOME/.iblbot-dm-id"',
    "+    sed -n 'w /tmp/x' \"$f\"",
    "+    sed 'e' \"$f\"",
    "+    sed 's/^/x/e'",
    "+    sed -n 'p' \"$f\" sed 'p'",
])
def test_dm_sed_that_writes_or_runs_fires(line):
    assert external_send_change(DM, _dm(350, line)) == _R_SEND


@pytest.mark.parametrize("line", [
    "+    sed -n '2,55p' \"$0\"",
    "+    sed 's/^# \\{0,1\\}//'",
    "+    sed '$d'",
])
def test_dm_read_only_sed_is_quiet(line):
    assert external_send_change(DM, _dm(350, line)) is None


@pytest.mark.parametrize("line", [
    "+    echo $((TO=5))",
    '+    echo "$((TO=5))"',
    "+    echo ${arr[TO=5]}",
    "+    x[TO=5]=1",
    "+    : $((n++))",
    "+    echo $[TO=5]",
    '+    [[ 1 -eq TO=5 ]]',
])
def test_dm_arithmetic_assignment_fires(line):
    assert external_send_change(DM, _dm(350, line)) == _R_SEND


@pytest.mark.parametrize("old,new", [
    ("-        i=$(( i + 1 ))", "+        i=$(( i + 2 ))"),
    ("-    i=1", "+    i=2"),
    ("-        n=$(( n + 1 ))", "+        n=$(( n + 5 ))"),
    ("-    total=1", "+    total=5"),
])
def test_dm_counter_change_is_one_way(old, new):
    assert external_send_change(DM, _dm(200, old, new)) == _R_SEND


def test_dm_redirect_through_other_variable_fires():
    sec = _dm(350, '+    f="$HOME/.iblbot-dm-id"', """+    printf '%s\\n' 1 > "$f\"""")
    assert external_send_change(DM, sec) == _R_DM_REDIRECT


def test_dm_negated_guarded_exit_is_one_way():
    sec = _dm(350, '-[ "$DELIVERED" = 1 ] && exit 0', '+! [ "$DELIVERED" = 1 ] && exit 0')
    assert external_send_change(DM, sec) == _R_DM_FLOW


def test_dm_flipped_non_test_if_condition_is_one_way():
    sec = _section(DM, 350, ['     say "sending"', "-if true; then", "+if false; then", "   exit 0", " fi", " "])
    assert external_send_change(DM, sec) == _R_DM_FLOW


def test_dm_negated_grep_if_condition_is_one_way():
    sec = _section(DM, 350, ['     say "sending"', "-if grep -q x <<< \"$TO\"; then",
                             "+if ! grep -q x <<< \"$TO\"; then", "   exit 0", " fi", " "])
    assert external_send_change(DM, sec) == _R_DM_FLOW


def test_dm_function_shadowing_builtin_is_one_way():
    assert external_send_change(DM, _dm(350, "+exit() { :; }")) == _R_SEND


def test_dm_log_alias_of_spool_is_one_way():
    sec = _dm(350, '+    log="$SPOOL"', """+    printf '%s\\n' x >> "$log\"""")
    assert external_send_change(DM, sec) == _R_SEND


def test_dm_log_alias_of_other_send_file_default_is_one_way():
    for path in ("$HOME/.iblbot-dev-webhook-url", "$HOME/.iblbot-dm-id"):
        sec = _dm(350, '+    log="${DISCORD_DM_SENT_LOG:-' + path + '}"',
                  """+    printf '%s\\n' x >> "$log\"""")
        assert external_send_change(DM, sec) == _R_SEND


def test_dm_printf_attached_v_flag_is_one_way():
    assert external_send_change(DM, _dm(350, "+    printf -vTO '%s' 123")) is not None


# Shapes bash evaluates as arithmetic, so each one assigns TO (backlog#1970).
_DM_SUBSTR_SHAPES = [
    'echo "${chunk:TO=0}"',
    "echo ${chunk:TO=0}",
    'echo "${chunk: TO=0}"',
    'echo "${chunk:0:TO=0}"',
    'echo "${chunk:TO++}"',
    'echo "${chunk: -(TO=1)}"',
    # Special parameters take an offset too.
    'echo "${?:TO=0}"',
    'echo "${#:TO=0}"',
    'echo "${-:TO=0}"',
    'echo "${$:TO=0}"',
    'echo "${!#:TO=0}"',
]
_DM_DBL_BRACKET_SHAPES = [
    "[[ TO=5 -eq 5 ]]",
    '[[ "TO=5" -eq 5 ]]',
    "[[ TO++ -gt 0 ]]",
    "[[ ++TO -eq 5 ]]",
    "[[ TO+=1 -eq 5 ]]",
    "if [[ TO=5 -eq 5 ]]; then :; fi",
    '[[ "TO = 6" -eq 6 ]]',
    # An apostrophe in the comment makes shlex fail.
    """[[ "TO = 6" -eq 6 ]] # don't""",
    # `[[` glued to the operator before it.
    "true;[[ TO=5 -eq 5 ]]",
    "true &&[[ ++TO -eq 5 ]]",
    "[[ $a =~ [[:alpha:]] && TO=5 -eq 5 ]]",
]
_DM_PRINTF_V_SHAPES = [
    "printf \"-vTO\" '%s' 123",
    "printf '-vTO' '%s' 123",
    'printf -"v" TO 1',
    r"printf \-vTO 1",
    "printf $'-vTO' 1",
    # Bash builds the option by expansion.
    "printf {-v,TO} 1",
    "printf ${f:--v}TO 1",
    'printf "${f:--v}TO" 1',
    "printf ''{-v,TO} 1",
    r"printf $'\x2dvTO' 1",
]
_DM_LOCAL_INT_SHAPES = [
    "local -i x='TO=5'",
    "local -ri x=TO=5",
    "local +x -i y='TO=5'",
    # An expansion in option position becomes `-i` only when bash runs it.
    "o=-i; local $o x='TO=5'",
    "o=-i; local -r $o x='TO=5'",
    "o=-i; local ${o} x='TO=5'",
    "o=i; local -$o x='TO=5'",
]
# Near misses: bash assigns nothing here, and the detector must stay quiet.
_DM_NEAR_MISS_SHAPES = [
    pytest.param('echo "${chunk:-TO=0}"', id="substr_default"),
    pytest.param('echo "${chunk#TO=1}"', id="substr_prefix_strip"),
    pytest.param('echo "${chunk:+TO=2}"', id="substr_alternate"),
    pytest.param('echo "${chunk:0:5}"', id="substr_plain"),
    pytest.param('printf -- "-vTO"', id="printf_end_of_options"),
    pytest.param("printf '%s' -vTO", id="printf_format_first"),
    pytest.param("printf '%s?{a,b}$y' 1", id="printf_single_quoted_specials"),
    pytest.param('printf "%s?{a,b}" 1', id="printf_double_quoted_literals"),
    pytest.param('[ "$a" = b ]', id="single_bracket"),
    pytest.param("test TO=5 -eq 5", id="test_builtin"),
    pytest.param("local x='TO=5'", id="local_plain"),
    pytest.param("local x=$y", id="local_value_expansion"),
    pytest.param('echo "${chunk:i}" $((i + 1))', id="arith_counter"),
    pytest.param('echo "${chunk:0:$CAP}"', id="arith_cap"),
    pytest.param('echo "${chunk:${#cut}}"', id="arith_length"),
    pytest.param('echo "${BASH_VERSINFO[0]}" $((16#ff))', id="arith_literals"),
    pytest.param("[[ ${#cut} -lt $((CAP + 1)) ]]", id="dbl_bracket_plain_expansions"),
    pytest.param("[[ $a == $'\\n' ]]", id="dbl_bracket_ansi_string_compare"),
]
# The `[[ ]]` word split cannot read these operands. Detector only; bash does not run them here.
_DM_DBL_OPAQUE_SHAPES = [
    r"[[ $'\124\117\075\065' -eq 5 ]]",
    "[[ $(echo TO=5 ) -eq 5 ]]",
    "[[ ${zz:- TO = 5} -eq 5 ]]",
    "[[ 5 -eq ${zz:- TO = 5} ]]",
    "[[ $(echo ']]' ) -eq 5 ]]",
]
# `y` holds an assignment that bash runs when arithmetic names `y`; no operator appears there.
_DM_INDIRECT_SHAPES = [
    """y='TO=5'; echo "${chunk:y}\"""",
    """y='TO=5'; echo "${chunk:$y}\"""",
    """y='TO=5'; echo "${chunk:0:y}\"""",
    """y='TO=5'; echo "${chunk[y]}\"""",
    "y='TO=5'; echo $((y))",
    """y='TO=5'; echo "$(( $y + 1 ))\"""",
    "y='TO=5'; (( y )) || :",
    "y='TO=5'; echo $[y]",
    "y='TO=5'; x[y]=1",
    "y='TO=5'; local -a z=([y]=1)",
    "y='TO=5'; [[ y -eq 5 ]]",
    "y='TO=5'; [[ $y -eq 5 ]]",
    "y='TO=5'; local -i x=y",
    "set -- 'TO=5'; [[ $1 -eq 5 ]]",
    # `${!x}` reads the parameter x names: here the positional one, though no digit follows `!`.
    "set -- 'TO=5'; echo $((${!#}))",
    """set -- 'TO=5'; echo "${chunk:${!#}}\"""",
    "set -- 'TO=5'; [[ ${!#} -eq 5 ]]",
    "set -- 'TO=5'; echo $((${!i}))",
]


def _dm_bash_to_after(line):
    """TO after the runner's bash runs `line` inside a function (so `local` works)."""
    script = f'TO=orig; chunk=abcdef; a=x; i=1; CAP=2; cut=ab; f() {{ {line}; }}; f >/dev/null 2>&1; printf %s "$TO"'
    done = subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=10)
    return done.stdout


@pytest.mark.parametrize(
    "line", _DM_SUBSTR_SHAPES + _DM_DBL_BRACKET_SHAPES + _DM_PRINTF_V_SHAPES + _DM_LOCAL_INT_SHAPES
)
def test_dm_bypass_shapes_assign_under_bash(line):
    assert _dm_bash_to_after(line) != "orig"


@pytest.mark.parametrize("line", _DM_NEAR_MISS_SHAPES)
def test_dm_near_miss_shapes_leave_send_vars_under_bash(line):
    assert _dm_bash_to_after(line) == "orig"


@pytest.mark.parametrize("line", _DM_NEAR_MISS_SHAPES)
def test_dm_near_miss_shapes_stay_quiet(line):
    assert external_send_change(DM, _dm(350, "+    " + line)) is None


@pytest.mark.parametrize("line", _DM_SUBSTR_SHAPES)
def test_dm_substring_offset_assignment_fires(line):
    assert external_send_change(DM, _dm(350, "+    " + line)) == "send-change"


# Copied from `sed -n '195p;200p;222p;275p' bin/discord-dm` on master (2026-11-27), indent stripped.
_DM_REAL_SUBSTR_LINES = [
    r'piece="${text:0:$CAP}"',
    r'text="${text:${#cut}}"',
    r"""MSG="${MSG:0:1900}"$'\n…(truncated)'""",
    r'sleep "${BACKOFF[$(( n - 1 ))]:-120}"',
]


def test_dm_substr_sets_skips_real_discord_dm_lines():
    from harness.external_scope import _dm_substr_sets

    assert len(_DM_REAL_SUBSTR_LINES) == 4
    for line in _DM_REAL_SUBSTR_LINES:
        assert not _dm_substr_sets(line), line
    # A subscript is skipped before the operator check: `BACKOFF[..]:-120` is a default,
    # while an offset after the same subscript is still scanned.
    assert not _dm_substr_sets('sleep "${BACKOFF[..]:-120}"')
    assert _dm_substr_sets('sleep "${BACKOFF[..]:TO=0}"')


@pytest.mark.parametrize("line", _DM_DBL_BRACKET_SHAPES)
def test_dm_double_bracket_operand_assignment_fires(line):
    assert external_send_change(DM, _dm(350, "+    " + line)) == "send-change"


@pytest.mark.parametrize("line", _DM_DBL_OPAQUE_SHAPES)
def test_dm_double_bracket_unreadable_operand_fires(line):
    assert external_send_change(DM, _dm(350, "+    " + line)) is not None


def test_dm_dbl_bracket_sets_ignores_string_equality():
    from harness.external_scope import _dm_dbl_bracket_sets

    assert not _dm_dbl_bracket_sets("[[ $a = b && n -gt 0 ]]")
    assert not _dm_dbl_bracket_sets("[[ $a == b && n -gt 0 ]]")


@pytest.mark.parametrize("line", _DM_PRINTF_V_SHAPES)
def test_dm_quoted_printf_v_fires(line):
    assert external_send_change(DM, _dm(350, "+    " + line)) == "send-token"


@pytest.mark.parametrize("line", _DM_LOCAL_INT_SHAPES)
def test_dm_local_integer_value_assignment_fires(line):
    assert external_send_change(DM, _dm(350, "+    " + line)) == "send-change"


@pytest.mark.parametrize("line", _DM_INDIRECT_SHAPES)
def test_dm_indirect_shapes_assign_under_bash(line):
    assert _dm_bash_to_after(line) != "orig"


@pytest.mark.parametrize("line", _DM_INDIRECT_SHAPES)
def test_dm_arithmetic_read_of_unknown_name_fires(line):
    from harness.external_scope import _dm_arith_reads_name

    assert _dm_arith_reads_name(line)
    assert external_send_change(DM, _dm(350, "+    " + line)) is not None


@pytest.mark.parametrize("line", [
    """echo "${chunk:y}\"""",
    "[[ y -eq 5 ]]",
    "echo $((${!#}))",
    """echo "${chunk:${!#}}\"""",
    "[[ ${!#} -eq 5 ]]",
    "echo $((${!i}))",
])
def test_dm_arithmetic_read_alone_is_unreadable(line):
    assert external_send_change(DM, _dm(350, "+    " + line)) == "unreadable-shell"


# Case arms the arm regexes leave in place: a space before `)`, or a space after `(`.
_DM_UNSTRIPPED_ARM_SHAPES = [
    "case x in x ) TO=5 ;; esac",
    "case x in ( x ) TO=5 ;; esac",
    "case x in y | x ) TO=5 ;; esac",
    "case x in x ) pr''intf -vTO 1 ;; esac",
    r"case x in x ) lo\cal -i x='TO=5' ;; esac",
    "f() { case x in x ) TO=5 ;; esac; }; f",
    # A later arm whose pattern is an allowed command name.
    "case true in a) : ;; true ) pr''intf -vTO 1 ;; esac",
]


@pytest.mark.parametrize("line", _DM_UNSTRIPPED_ARM_SHAPES)
def test_dm_unstripped_case_arm_assigns_under_bash(line):
    assert _dm_bash_to_after(line) != "orig"


@pytest.mark.parametrize("line", _DM_UNSTRIPPED_ARM_SHAPES)
def test_dm_unstripped_case_arm_fires(line):
    assert external_send_change(DM, _dm(350, "+    " + line)) == "unreadable-shell"


@pytest.mark.parametrize("line", [
    'case "$chunk" in a) : ;; esac',
    'case "$chunk" in (a|b) : ;; *) : ;; esac',
])
def test_dm_stripped_case_arm_stays_quiet(line):
    assert external_send_change(DM, _dm(350, "+    " + line)) is None


def test_dm_unread_case_arm_accepts_a_bare_case_header():
    from harness.external_scope import _dm_unread_case_arm

    assert not _dm_unread_case_arm('case "$x" in')
    assert not _dm_unread_case_arm("case;     :")
    assert _dm_unread_case_arm("true ) :")


def test_dm_int_vars_are_all_send_vars():
    from harness.external_scope import _DM_INT_VARS, _DM_SEND_VARS

    assert _DM_INT_VARS <= _DM_SEND_VARS


@pytest.mark.parametrize("helper,line", [
    ("_dm_printf_sets", """"printf" -vTO '%s' 1"""),
    ("_dm_local_int_sets", """"local" -i x='TO=5'"""),
    ("_dm_local_int_sets", """local -i x='TO=5' # don't"""),
    ("_dm_dbl_bracket_sets", """[[ "TO = 6" -eq 6 ]] # don't"""),
])
def test_dm_unparsable_words_fail_closed(helper, line):
    from harness import external_scope

    assert getattr(external_scope, helper)(line)
    assert external_send_change(DM, _dm(350, "+    " + line)) is not None


@pytest.mark.parametrize("line", [
    "printf 2>/dev/null -vTO 1",
    "printf >&2 -vTO 1",
    "printf>/dev/null -vTO 1",
    "printf 2> /dev/null -vTO 1",
    "printf &>/dev/null -vTO 1",
    'printf >"$log" 2>&1 -vTO 1',
    "printf >$(echo /dev/null) -vTO 1",
    'printf 2>/dev/null "$o" TO 1',
    "local 2>/dev/null -i x='TO=5'",
    "local >&2 -i x='TO=5'",
    "local 2> /dev/null -i x='TO=5'",
    "local -r 2>/dev/null -i x='TO=5'",
    "local >$(echo /dev/null) -i x='TO=5'",
    "local -r> /dev/null -i x='TO=5'",
    "local -r&> /dev/null -i x='TO=5'",
])
def test_dm_redirect_before_option_does_not_hide_it(line):
    assert external_send_change(DM, _dm(350, "+    " + line)) is not None


@pytest.mark.parametrize("helper,line", [
    ("_dm_printf_sets", """printf >&2 'late: %s' "$out\""""),
    ("_dm_printf_sets", """printf 2> /dev/null -- -v"""),
    ("_dm_local_int_sets", "local 2>/dev/null u"),
    ("_dm_local_int_sets", "local -r 2> /dev/null u"),
    ("_dm_local_int_sets", "local -r> /dev/null u"),
])
def test_dm_redirect_without_a_hidden_option_is_quiet(helper, line):
    from harness import external_scope

    assert not getattr(external_scope, helper)(line)


def test_dm_parse_error_past_the_deciding_word_is_quiet():
    from harness.external_scope import _dm_local_int_sets, _dm_printf_sets

    # Shaped like bin/discord-dm: the inner printf slice ends inside the enclosing quote.
    assert not _dm_printf_sets("""say "$(printf '%s' "$out" | cut -c1-300)\"""")
    assert not _dm_local_int_sets("""local u # don't""")


@pytest.mark.parametrize("helper,line", [
    ("_dm_printf_sets", 'say "no printf here"'),
    ("_dm_local_int_sets", 'say "falling back to local cache"'),
])
def test_dm_command_name_inside_a_string_is_quiet(helper, line):
    from harness import external_scope

    assert not getattr(external_scope, helper)(line)
    assert external_send_change(DM, _dm(350, "+    " + line)) is None


def test_dm_local_nameref_to_send_var_is_one_way():
    sec = _dm(350, "+    local -n r=TO", '+    r="$OTHER"')
    assert external_send_change(DM, sec) is not None


def test_dm_comment_trailing_backslash_does_not_hide_next_line():
    sec = _dm(350, "+    : # note \\", "+    TO=evil")
    assert external_send_change(DM, sec) is not None


def test_dm_new_function_named_like_external_command_is_one_way():
    for name in ("sleep", "rm", "mv"):
        assert external_send_change(DM, _dm(350, f"+{name}() {{ :; }}")) == _R_SEND


def test_dm_new_function_verdict_ignores_path(monkeypatch, tmp_path):
    monkeypatch.setenv("PATH", str(tmp_path))
    for name in ("log", "LOG"):
        assert external_send_change(DM, _dm(350, f"+{name}() {{ :; }}")) == _R_SEND


def test_dm_unlisted_function_name_ignores_path_executable(monkeypatch, tmp_path):
    probe = tmp_path / "zzprobe"
    probe.write_text("#!/bin/sh\nexit 0\n")
    probe.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path))
    assert external_scope._dm_reason([(350, 350, ["+zzprobe() { :; }"])]) == external_scope._R_CONTINUATION


def test_dm_function_name_match_is_case_sensitive(monkeypatch, tmp_path):
    monkeypatch.setenv("PATH", str(tmp_path))
    assert external_scope._dm_reason([(350, 350, ["+Sleep() { :; }"])]) == external_scope._R_CONTINUATION
    assert external_send_change(DM, _dm(350, "+sleep() { :; }")) == _R_SEND


def test_dm_new_function_named_like_listed_command_is_one_way(monkeypatch, tmp_path):
    monkeypatch.setenv("PATH", str(tmp_path))
    for name in ("gh", "caffeinate", "reset", "jq", "perl"):
        assert external_send_change(DM, _dm(350, f"+{name}() {{ :; }}")) == _R_SEND


def test_dm_every_invoked_command_word_is_listed():
    root = os.path.abspath(__file__)
    for _ in range(4):
        root = os.path.dirname(root)
    with open(os.path.join(root, "bin", "discord-dm"), errors="replace") as fh:
        text = fh.read()
    lines = text.split("\n")
    body = [" " + ln for ln in lines]
    words = set()
    for idx in range(len(body)):
        joined = external_scope._dm_join(body, idx, 1)
        if isinstance(joined, str):
            continue
        for raw, masked, _conn in external_scope._dm_split(joined[0]) or []:
            w = external_scope._dm_words(raw, masked)[3]
            if w is not None and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]*", w):
                words.add(w)
    defined = set()
    for ln in lines:
        m = external_scope._DM_FUNC_RE.match(ln)
        if m is not None:
            defined.add(m.group(1))
    # The parse must find real commands, or the assertion below proves nothing.
    assert {"jq", "sleep", "mktemp"} <= words
    # "EOF" and "c" are non-command tokens captured from the 2026-11-21 run: a heredoc
    # terminator and a subshell fragment.
    unlisted = (
        words
        - external_scope._DM_NAMED_COMMANDS
        - external_scope._DM_EXISTING_FUNCS
        - external_scope._DM_RESERVED
        - defined
        - {"EOF", "c"}
    )
    assert unlisted == set()


def test_external_scope_imports_no_shutil():
    assert not hasattr(external_scope, "shutil")


def test_dm_exit_in_new_function_is_one_way():
    sec = _dm(150, "+early() {", "+    exit 0", "+}", "+early")
    assert external_send_change(DM, sec) == _R_DM_FLOW


def test_dm_exit_moved_into_new_function_called_before_send_is_one_way():
    body = ['     say "sending"', "+quit", "     send_one", "-exit 0", "+quit() {", "+    exit 0", "+}", " "]
    assert external_send_change(DM, _section(DM, 150, body)) == _R_DM_FLOW


def test_dm_one_line_if_exit_rewritten_as_or_guard_is_one_way():
    sec = _dm(350, '-if [ "$DELIVERED" = 1 ]; then exit 0; fi', '+[ "$DELIVERED" = 1 ] || exit 0')
    assert external_send_change(DM, sec) == _R_DM_FLOW


def test_dm_break_in_new_function_without_own_loop_is_one_way():
    sec = _dm(150, "+stop() {", "+    break", "+}")
    assert external_send_change(DM, sec) == _R_DM_FLOW


def test_dm_return_and_own_loop_break_in_new_function_are_quiet():
    sec = _dm(150, "+h() {", "+    for w in a b; do", "+        break", "+    done",
              "+    return 0", "+}", "+h")
    assert external_send_change(DM, sec) is None


_DM_MSG_GUARD = '[ -n "$MSG" ] || { echo "discord-dm: no message" >&2; exit 2; }'


def test_dm_or_flipped_to_and_before_braced_exit_is_one_way():
    sec = _dm(108, "-" + _DM_MSG_GUARD, "+" + _DM_MSG_GUARD.replace("||", "&&"))
    assert external_send_change(DM, sec) == _R_DM_FLOW


def test_dm_braced_exit_guard_kept_is_quiet():
    sec = _dm(108, "-" + _DM_MSG_GUARD, "+" + _DM_MSG_GUARD.replace("no message", "empty message"))
    assert external_send_change(DM, sec) is None


def test_dm_exit_moved_into_else_arm_is_one_way():
    sec = _dm(350, '-[ "$DELIVERED" = 1 ] && exit 0',
              '+if [ "$DELIVERED" = 1 ]; then :; else exit 0; fi')
    assert external_send_change(DM, sec) == _R_DM_FLOW


def test_dm_one_line_if_exit_split_from_its_test_is_one_way():
    sec = _dm(350, '-if [ "$DELIVERED" = 1 ]; then exit 0; fi', '+[ "$DELIVERED" = 1 ]', "+exit 0")
    assert external_send_change(DM, sec) == _R_DM_FLOW


def test_dm_one_line_if_exit_kept_is_quiet():
    sec = _dm(350, '-if [ "$DELIVERED" = 1 ]; then exit 0; fi', '+[ "$DELIVERED" = 1 ] && exit 0')
    assert external_send_change(DM, sec) is None


@pytest.mark.parametrize("line", ['+    local "msg=x"', "+    local msg\\=x", "+    local 'TO=5'"])
def test_dm_quoted_local_assignment_fires(line):
    assert external_send_change(DM, _dm(350, line)) == _R_SEND


# Backslash-continued forms of the printf -v, local -i and [[ ]] shapes. Bash drops the
# backslash and the newline, so each one still assigns TO.
_DM_CONTINUED_SHAPES = [
    pytest.param(("printf \\", "-vTO 1"), "send-token", id="printf_continued"),
    pytest.param(("local \\", "-i x='TO=5'"), "send-change", id="local_int_continued"),
    pytest.param(("[[ TO=5 \\", "-eq 5 ]]"), "send-change", id="dbl_bracket_continued"),
    # No space before the backslash: bash reads `TO=5`.
    pytest.param(("[[ TO\\", "=5 -eq 5 ]]"), "send-change", id="dbl_bracket_glued"),
    pytest.param(("local -i x=TO\\", "=5"), "send-change", id="local_int_glued"),
]


@pytest.mark.parametrize("lines,_reason", _DM_CONTINUED_SHAPES)
def test_dm_continued_shapes_assign_under_bash(lines, _reason):
    assert _dm_bash_to_after("\n".join(lines)) != "orig"


@pytest.mark.parametrize("lines,reason", _DM_CONTINUED_SHAPES)
def test_dm_continued_bypass_shapes_fire(lines, reason):
    sec = _dm(350, "+    " + lines[0], "+" + lines[1])
    assert external_send_change(DM, sec) == reason


# Bash keeps a backslash-newline pair inside single quotes, so the split value differs from the
# removed one. A joined form that matched its partner line would stay quiet.
# A send variable fires on its removed line, which no longer finds a partner. Other commands
# reach the added line and report it as unreadable.
@pytest.mark.parametrize("removed,added,reason", [
    pytest.param("MSG='ab'", ("MSG='a\\", "b'"), _R_SEND, id="single_quote"),
    pytest.param("TO='1234'", ("TO='12\\", "34'"), _R_SEND, id="recipient"),
    pytest.param("MSG=$'ab'", ("MSG=$'a\\", "b'"), _R_SEND, id="ansi_c_quote"),
    pytest.param("MSG=\"$(echo 'ab')\"", ("MSG=\"$(echo 'a\\", "b')\""), _R_SEND,
                 id="substitution_in_dquote"),
    pytest.param("MSG=x'ab'", ("MSG=x\\", "'a\\", "b'"), _R_SEND, id="second_boundary"),
    pytest.param("echo 'ab'", ("echo 'a\\", "b'"), _R_DM_UNREADABLE, id="echo"),
    pytest.param("echo $'ab'", ("echo $'a\\", "b'"), _R_DM_UNREADABLE, id="echo_ansi_c"),
    pytest.param("echo $'x\\'ab'", ("echo $'x\\'a\\", "b'"), _R_DM_UNREADABLE,
                 id="ansi_c_escaped_quote"),
])
def test_dm_continuation_inside_single_quote_fires(removed, added, reason):
    minus = ["-" + removed] + ["-:"] * (len(added) - 1)
    sec = _dm(350, *minus, *["+" + line for line in added])
    assert external_send_change(DM, sec) == reason


# Bash drops the pair in these, and an apostrophe inside double quotes opens nothing.
@pytest.mark.parametrize("removed,added", [
    pytest.param('MSG="ab"', ('MSG="a\\', 'b"'), id="double_quote"),
    pytest.param('MSG="it\'s ab"', ('MSG="it\'s a\\', 'b"'), id="apostrophe_in_dquote"),
    pytest.param("MSG='a'b", ("MSG='a'\\", "b"), id="closed_single_quote"),
])
def test_dm_continuation_outside_single_quote_is_quiet(removed, added):
    sec = _dm(350, "-" + removed, "-:", *["+" + line for line in added])
    assert external_send_change(DM, sec) is None


# `\ ` is an escaped space and `\\` is a literal backslash, so bash runs the next line on its own.
@pytest.mark.parametrize("first", ["echo x\\ ", "echo x\\\\", ": # note \\ "])
@pytest.mark.parametrize("second", ['curl "$URL"', "eval 'TO=5'", "printf -vTO 5"])
def test_dm_uncontinued_backslash_does_not_hide_next_line(first, second):
    alone = external_send_change(DM, _dm(350, "+" + second))
    assert alone is not None
    assert external_send_change(DM, _dm(350, "+    " + first, "+" + second)) == alone


# The integer attribute stays on the name, so a later line with no arithmetic syntax assigns TO.
_DM_PERSISTENT_INT_SHAPES = [
    pytest.param(("local -i x", "x='TO=5'"), id="bare_name"),
    pytest.param(("local -i x=5", "x='TO=5'"), id="literal_value"),
    pytest.param(("local -i x=0", "x+='TO=5'"), id="append"),
    pytest.param(("local -ai x", "x[0]='TO=5'"), id="array"),
    pytest.param(("local -i x", "for x in 'TO=5'; do :; done"), id="for_loop"),
]


@pytest.mark.parametrize("lines", _DM_PERSISTENT_INT_SHAPES)
def test_dm_persistent_integer_shapes_assign_under_bash(lines):
    assert _dm_bash_to_after("\n".join(lines)) != "orig"


@pytest.mark.parametrize("lines", _DM_PERSISTENT_INT_SHAPES)
def test_dm_persistent_integer_shapes_fire(lines):
    sec = _dm(350, *["+    " + line for line in lines])
    assert external_send_change(DM, sec) == _R_SEND


# The declaration fires alone, because the later write can sit on a line the diff never shows.
@pytest.mark.parametrize("line", [
    "local -i x",
    "local -i x=5",
    "local -i inbox size body entry target digest lock",
])
def test_dm_integer_declaration_alone_fires(line):
    assert external_send_change(DM, _dm(350, "+    " + line)) == _R_SEND
