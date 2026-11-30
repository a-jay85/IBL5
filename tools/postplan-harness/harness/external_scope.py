"""Changed-hunk test for the non-workflow external paths of merge-danger trigger 2.

`bin/db-sync-prod` fires only when a changed line names a prod connection or a variable that
shapes the table lists the dump reads. `bin/discord-dm` fires only when a changed line can change
who gets a message or what is sent: an assignment to a send-shaping variable, a send command or
token, a command outside a local allowlist, a call to or redefinition of an existing send
function, an output redirect to anything but `/dev/null`, a standard stream or `$log`
(the sent log), or a removed test or exit that the same hunk does not re-add. `.github/actions/notify-discord/`
and `ibl5/classes/Mail/` fire on any changed code line. Comment, blank and indentation-only
edits, and the pipefail-safe rewrite of `echo "$v" | grep ...` into `grep ... <<< "$v"`, stay
quiet. Any shape the parser cannot read returns a reason, so the trigger fires (fail closed),
the same contract as `workflow_scope.workflow_send_change`.
"""
from __future__ import annotations

import re
import shlex
from collections.abc import Iterator

from harness.workflow_scope import _HUNK_RE, _R_BAD_HUNK, _R_BAD_SECTION, _R_TRUNCATED, _SECTION_META

SYNC_PATH = "bin/db-sync-prod"
_R_MISSING = "missing-section"
_R_CONTINUATION = "truncated-continuation"
_R_SYNC = "sync-change"
_R_SEND = "send-change"
DM_PATH = "bin/discord-dm"
_R_DM_TOKEN = "send-token"
_R_DM_FLOW = "flow-change"
_R_DM_REDIRECT = "redirect-target"
_R_DM_UNREADABLE = "unreadable-shell"

# Every variable bin/discord-dm reads to pick the recipient, target, route, body, chunks, retries,
# spool or fallback, plus the locals of its send functions and the env names that steer lookup.
_DM_SEND_VARS = frozenset((
    "TO", "SSH_HOST", "BOT_PORT", "ATTEMPTS", "QUIET", "FALLBACK", "CHUNK", "ROUTE", "RAW",
    "SSH_BIN", "OSASCRIPT_BIN", "CURL_BIN", "WEBHOOK_FILE", "ERRORS_WEBHOOK_FILE", "OWNER_ID",
    "ERROR", "SPOOL", "ID_FILE", "BACKOFF", "MSG", "USE_WEBHOOK", "WEBHOOK_URL", "FULL_MSG",
    "CAP", "CHUNKS", "REMOTE_CMD", "http", "LAST_ATTEMPTS", "WH_PAYLOAD", "TOTAL", "DELIVERED",
    "IDX", "rc", "NOTE", "chunk", "msg", "payload", "content", "am", "out", "text", "piece",
    "cut", "u", "PATH", "IFS", "HOME", "BASH_ENV", "ENV", "PS4",
    # The chunk prefix counters, the retry counter, and the exit codes the retry loop reads.
    "i", "total", "n", "ra", "curl_rc", "ssh_rc",
))
# The only variables a redirect may write through. `log_sent` appends to `$log`.
_DM_LOG_TARGETS = frozenset(("log",))
# An assignment bash makes while it evaluates arithmetic: `$((TO=5))`, `x[TO=5]`, `n++`.
_DM_ARITH_SET_RE = re.compile(
    r"(?:\(\(|\w\[|\$\[)[^\]]*?(?:(?<![=!<>])=(?!=)|<<=|>>=|\+\+|--)"
    r"|-(?:eq|ne|lt|le|gt|ge)\s+[^\s\]]*(?<![=!<>])=(?!=)"
)
# An assignment, compound assignment, `++` or `--` inside text bash evaluates as arithmetic.
_DM_SET_OP_RE = re.compile(r"(?<![=!<>])=(?!=)|<<=|>>=|\+\+|--")
# The name part of `${name:`, `${1:`, `${@:`, `${?:`, `${!name:`; a `[..]` subscript may follow.
_DM_SUBSTR_OPEN_RE = re.compile(r"\$\{!?(?:[A-Za-z_]\w*|\d+|[@*#?$!-])")
_DM_ARITH_CMP = frozenset(("-eq", "-ne", "-lt", "-le", "-gt", "-ge"))
_DM_ARITH_CMP_RE = re.compile(r"(?<!\S)-(?:eq|ne|lt|le|gt|ge)(?!\S)")
# Expansions the `[[ ]]` word split can read: a `${...}` that stays one word, and a flat `$((...))`.
_DM_PLAIN_EXPANSION_RE = re.compile(r"""\$\{[^\s{}()'"\\`$;&|<>]*\}|\$\(\([\w\s+*/%-]*\)\)""")
# Any other `$'`, `$(` or `${`: its escapes stay undecoded, or the split can cut it apart.
_DM_OPAQUE_EXPANSION_RE = re.compile(r"""\$['({]""")
_DM_PRINTF_RE = re.compile(r"\bprintf\b")
_DM_LOCAL_RE = re.compile(r"\blocal\b")
# Bash accepts a redirect anywhere among a command's words, so one can sit ahead of an option.
_DM_REDIR_OP = r"(?:&>>|&>|\d*(?:<<<|<<-|<<|>>|>\||>&|<&|<>|>|<))"
_DM_REDIR_OP_RE = re.compile(r"\s*" + _DM_REDIR_OP)
# One whole redirect whose target is plain text, a quoted string or a variable.
_DM_REDIR_WHOLE_RE = re.compile(
    r"\s*" + _DM_REDIR_OP + r"""\s*(?:'[^']*'|"(?:[^"\\`$]|\$(?!\())*"|\$\{\w+\}|\$(?!\()"""
    r"""|[^\s'"\\`$;&|<>()])+(?=[\s;&|<>()]|$)"""
)
# Bash also evaluates the value of a variable named in arithmetic, so `y='TO=5'; $((y))` assigns
# TO. Only these counters may be named there; each is in `_DM_SEND_VARS`, so assigning one fires.
_DM_INT_VARS = frozenset(("CAP", "IDX", "TOTAL", "i", "n", "total"))
_DM_ARITH_OPEN_RE = re.compile(r"\(\(|\$\[")
# Ends just before the `[` of `name[sub]`, or of a `[sub]=` element in a compound assignment.
_DM_SUBSCRIPT_RE = re.compile(r"(?<!\w)[A-Za-z_]\w*(?=\[)|[(\s](?=\[[^\]\s]+\]\+?=)")
_DM_LENGTH_RE = re.compile(r"\$\{#(?:[A-Za-z_]\w*(?:\[[@*]\])?|[@*])?\}")  # `${#v}` is a number
_DM_ARITH_NAME_RE = re.compile(r"(?<![\w#])[A-Za-z_]\w*")
# `$1`, `$@` and any `${!x}` indirection (`${!#}`, `${!i}`): text the script does not control.
_DM_ARITH_PARAM_RE = re.compile(r"\$\{?!?[0-9@*-]|\$\{!")
# `sed` runs only as `sed [-n|-E|-r] '<script>' [file...]`. The script is one `p`/`d` with an
# optional line address, or one `s` command whose flags cannot write a file or run a command.
_DM_SED_RE = re.compile(
    r"""\bsed((?:\s+-[nEr]+)*)\s+'([^']*)'(?:\s+(?:"\$\{?\w+\}?"|\$\{?\w+\}?))*\s*"""
)
_DM_SED_SCRIPT_RE = re.compile(
    r"(?:(?:\d+|\$)(?:,(?:\d+|\$))?[pd])"
    r"|s(?P<d>[/|#,])(?:\\.|(?!(?P=d)).)*(?P=d)(?:\\.|(?!(?P=d)).)*(?P=d)[gpI0-9]*"
)
_DM_EXISTING_FUNCS = frozenset(("webhook_url_from", "say", "chunk_message", "send_one", "send_webhook_one"))
# Commands that run locally and cannot deliver a message. `say` prints to stderr only.
_DM_SAFE_COMMANDS = frozenset((
    "[", "[[", "test", "printf", "echo", "tr", "cut", "head", "tail", "sed", "wc",
    "date", "ps", "dirname", "basename", "mkdir", "cat", "grep", "true", "false", ":",
    "local", "say",
))
# Commands the script runs that a same-named function would silently replace.
_DM_SHADOWABLE = frozenset((
    "sleep", "rm", "mv", "cp", "ln", "ls", "touch", "chmod", "kill", "wait", "read", "trap",
    "mktemp", "sort", "uniq", "stat", "id", "hostname", "uname", "timeout", "tee", "ssh", "curl",
    "unset", "export", "declare", "typeset", "readonly", "set", "unalias", "alias", "cd", "pwd",
))
# External commands a same-named new function would shadow. The list is fixed so one diff gets
# one verdict on every host, and the match is case-sensitive. It must hold every external
# command word `bin/discord-dm` runs; test_dm_every_invoked_command_word_is_listed checks that.
_DM_EXTERNAL_COMMANDS = frozenset((
    "jq", "log", "LOG", "gh", "caffeinate", "reset", "perl", "launchctl",
    "claude", "expect", "go", "gtest", "route", "sha256",
    "awk", "wget", "nc", "ncat", "socat", "scp", "sftp", "rsync", "osascript", "telnet",
    "xargs", "env", "command", "builtin", "nohup", "sudo", "bash", "sh", "zsh", "python",
    "python3", "ruby", "node", "php", "eval", "exec", "source", "git", "find", "diff",
    "base64", "openssl", "shasum", "sha256sum", "md5", "md5sum", "gzip", "tar", "xxd", "od",
    "open", "security", "pbcopy", "pbpaste", "logger", "which", "type", "hash", "printenv",
    "sqlite3", "mysql", "docker", "make", "tput", "stty", "expr", "seq", "flock", "realpath",
    "readlink", "du", "df", "whoami", "nslookup", "dig", "host", "ping",
))
_DM_CONTROL =frozenset(("exit","return", "break", "continue", "shift"))
_DM_SAFE_TARGETS = ("/dev/null", "1", "2", "-")
# Scanned over the whole joined command, quoted text included, before any parsing.
_DM_DENY_RE = re.compile(
    r"\b(?:curl|wget|nc|ncat|socat|ssh|scp|sftp|rsync|osascript|telnet|jq|eval|exec|source|xargs"
    r"|env|command|builtin|nohup|sudo|bash|sh|zsh|python3?|perl|ruby|node|php|awk)\b"
    r"|/dev/(?:tcp|udp)\b|https?://|`|[<>]\(|\bprintf\s+-v|\$\{\w+:?="
)
# Same-length mask characters for quoted text, `${...}`, and `$(...)` / `$((...))`.
_DM_Q, _DM_V, _DM_S = "\x01", "\x02", "\x03"
_DM_TESTS = frozenset(("[", "[[", "test"))
_DM_NAMED_COMMANDS = _DM_SAFE_COMMANDS | _DM_CONTROL | _DM_TESTS | _DM_SHADOWABLE | _DM_EXTERNAL_COMMANDS
_DM_RESERVED = frozenset((
    "if", "then", "elif", "else", "fi", "for", "in", "do", "done", "while", "until", "case",
    "esac", "{", "}", "(", ")", "!",
))
_DM_OPENERS = {"if": "if", "for": "loop", "while": "loop", "until": "loop", "case": "case",
               "{": "{", "(": "("}
_DM_CLOSERS = {"fi": ("if",), "done": ("loop",), "esac": ("case",), "}": ("{", "func"), ")": ("(",)}
_DM_MIDDLES = frozenset(("then", "elif", "else", "do"))
_DM_ARM = r"[^\s()|;&<>]+(?:\|[^\s()|;&<>]+)*"
# A line-start case arm takes no leading `(`, so a `(cmd)` subshell is never read as an arm.
_DM_ARM_LEAD_RE = re.compile(r"^\s*" + _DM_ARM + r"\)")
_DM_ARM_CASE_RE = re.compile(r"\bcase\s+\S+\s+in\s+\(?" + _DM_ARM + r"\)")
_DM_ARM_NEXT_RE = re.compile(r";;\s*\(?" + _DM_ARM + r"\)")
_DM_FUNC_RE = re.compile(r"^\s*([A-Za-z_]\w*)\s*\(\)\s*")
_DM_ASSIGN_RE = re.compile(r"^([A-Za-z_]\w*)(?:\[[^\]]*\])?\+?=")
_DM_REDIR_RE = re.compile(r"(?:\d+|&)?(?:>>|>\||>&|>)|\d*<<<|\d*<&|\d*<")
_DM_VAR_TARGET_RE = re.compile(r'\$(\w+)|\$\{(\w+)\}|"\$(\w+)"|"\$\{(\w+)\}"')

# Reading PRESERVE_TABLES (e.g. passing it to a local replay) is quiet; assigning it fires.
_SYNC_TOKEN_RE = re.compile(
    r"REMOTE_|\bremote_(?:query|dump)\b|mariadb-dump|mysqldump|\b(?:ssh|scp|rsync|curl|wget)\b"
    r"|--ignore-table|--host\b|(?:^|\s)-h\s|db-sync-preserve-tables"
    r"|\b(?:GEN_RE|PRESERVE_RE|ALL_TABLES|REGULAR_TABLES|GENERATED_TABLES|IGNORE_ARGS"
    r"|PRESERVE_EXISTING|_kept_gen|_preserve_name_ok)\b|\bPRESERVE_TABLES\+?="
)
_ECHO_GREP_RE = re.compile(r'echo ("\$\{?\w+\}?") \| (grep(?: -[A-Za-z]+)*) ("[^"]*")')
_HERESTRING_RE = re.compile(r"<<<\s*")
_DQUOTE_RE = re.compile(r'(?<!\\)"')
_SHELL_COMMENT_RE = re.compile(r"#(?!!)")
_PHP_COMMENT_RE = re.compile(r"(?://|#(?!\[)|/\*|\*/|\*(?:\s|$))")
_YAML_COMMENT_RE = re.compile(r"#")


def _comment_re(path: str) -> re.Pattern[str] | None:
    """The comment opener for the file type; None means every non-blank line is code."""
    name = path.rsplit("/", 1)[-1]
    if name.endswith(".php"):
        return _PHP_COMMENT_RE
    if name.endswith((".yml", ".yaml")):
        return _YAML_COMMENT_RE
    if name.endswith(".sh") or "." not in name:
        return _SHELL_COMMENT_RE
    return None


def _norm(line: str, keep_indent: bool = False) -> str:
    """Indentation-free form. The here-string rewrite of `echo "$v" | grep` maps to one form.
    YAML keeps its leading whitespace, because indentation is structure there."""
    line = line.rstrip() if keep_indent else line.strip()
    line = _HERESTRING_RE.sub("<<< ", line)
    line = _ECHO_GREP_RE.sub(r"\2 \3 <<< \1", line)
    return line


def _hunks(section: str) -> list[tuple[int, int, list[str]]] | str:
    """(old_start, new_start, tagged body lines) per hunk, or a fail-closed reason."""
    lines = section.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    start = next((k for k, ln in enumerate(lines) if ln.startswith("@@")), None)
    if start is None or not all(ln.startswith(_SECTION_META) for ln in lines[:start]):
        return _R_BAD_SECTION
    hunks: list[tuple[int, int, list[str]]] = []
    i = start
    while i < len(lines):
        m = _HUNK_RE.match(lines[i])
        if m is None:
            return _R_BAD_HUNK
        old_left, new_left = int(m.group(2) or "1"), int(m.group(4) or "1")
        body: list[str] = []
        i += 1
        while old_left > 0 or new_left > 0:
            if i == len(lines):
                return _R_TRUNCATED
            tag = lines[i][:1]
            if tag != "\\":
                if tag not in (" ", "-", "+"):
                    return _R_BAD_HUNK
                old_left -= 0 if tag == "+" else 1
                new_left -= 0 if tag == "-" else 1
                if old_left < 0 or new_left < 0:
                    return _R_BAD_HUNK
                body.append(lines[i])
            i += 1
        while i < len(lines) and lines[i].startswith("\\"):
            i += 1
        hunks.append((int(m.group(1)), int(m.group(3)), body))
    return hunks


def _live_changes(body: list[str], keep_indent: bool = False) -> list[int]:
    """Changed-line indexes left after aligned cancellation. In a run of removed lines followed by
    a run of added lines of the same length, the i-th pair cancels when both normalize equal.
    A reorder or a length change cancels nothing."""
    live: list[int] = []
    i = 0
    while i < len(body):
        if body[i][:1] == " ":
            i += 1
            continue
        minus: list[int] = []
        while i < len(body) and body[i][:1] == "-":
            minus.append(i)
            i += 1
        plus: list[int] = []
        while i < len(body) and body[i][:1] == "+":
            plus.append(i)
            i += 1
        if len(minus) == len(plus):
            for a, b in zip(minus, plus):
                if _norm(body[a][1:], keep_indent) != _norm(body[b][1:], keep_indent):
                    live += [a, b]
        else:
            live += minus + plus
    return live


def _sync_reason(body: list[str], idx: int, start: int) -> str | None:
    """Join the backslash-continued command holding body[idx] over its own side of the hunk."""
    tag = body[idx][:1]
    side = [k for k, ln in enumerate(body) if ln[:1] in (" ", tag)]
    pos = side.index(idx)
    lo = pos
    while lo > 0 and body[side[lo - 1]].rstrip().endswith("\\"):
        lo -= 1
    if lo == 0 and start > 1:
        return _R_CONTINUATION
    hi = pos
    while body[side[hi]].rstrip().endswith("\\"):
        hi += 1
        if hi == len(side):
            return _R_CONTINUATION
    joined = " ".join(body[side[k]][1:] for k in range(lo, hi + 1))
    if _SYNC_TOKEN_RE.search(joined):
        return _R_SYNC
    return _string_reason(body, idx)


def _string_reason(body: list[str], idx: int) -> str | None:
    """A multi-line double-quoted string, such as a `remote_query "...")` table-list query, hides
    its command head from the backslash join. Walk the changed line's side of the hunk, toggling
    on each line with an odd count of unescaped quotes. When the first such line is a closer (it
    opens with `"` and does not end with one), the hunk starts inside a string whose head is
    unseen, so a changed line there fires. A changed line inside a string whose opening line is in
    view is joined from that line and searched for a sync token."""
    tag = body[idx][:1]
    side = [k for k, ln in enumerate(body) if ln[:1] in (" ", tag)]
    odd = [pos for pos, k in enumerate(side) if len(_DQUOTE_RE.findall(body[k][1:])) % 2]
    first = body[side[odd[0]]][1:].strip() if odd else ""
    opener: int | None = None
    inside = first.startswith('"') and not first.endswith('"')
    for pos, k in enumerate(side):
        if k == idx:
            break
        if pos in odd:
            inside = not inside
            opener = pos if inside else None
    if not inside:
        return None
    if opener is None:
        return _R_CONTINUATION
    through = " ".join(body[side[j]][1:] for j in range(opener, side.index(idx) + 1))
    return _R_SYNC if _SYNC_TOKEN_RE.search(through) else None


_DmStmt = tuple[str, str, str]  # (raw, masked, connector after it)
_DmWords = tuple[list[str], "str | None", list[str], "str | None", list[str], str]


def _dm_continues(line: str) -> bool:
    """True when a line ends in an odd number of backslashes with nothing after them. `\\ ` is an
    escaped space and `\\\\` is a literal backslash, so neither continues the line."""
    return (len(line) - len(line.rstrip("\\"))) % 2 == 1


def _dm_comment_cont(line: str) -> bool:
    """True when a line ends in `\\` that sits inside an unquoted `#` comment. Bash does not
    continue such a line."""
    if not _dm_continues(line):
        return False
    masked = _dm_mask(line)
    if masked is None:
        return False
    return any(c == "#" and o == " " and (i == 0 or line[i - 1] in " \t;&|(")
               for i, (c, o) in enumerate(zip(line, masked[0])))


def _dm_ends_in_single(text: str) -> bool:
    """True when `text` ends inside a `'...'` or `$'...'` string. An apostrophe inside double
    quotes opens nothing, and a `$(...)` starts unquoted again."""
    quote = ""
    outer: list[str] = []  # the quote state around each open `(` or `$(`
    i = 0
    while i < len(text):
        c = text[i]
        if quote == "'":
            if c == "'":
                quote = ""
        elif c == "\\":
            i += 1
        elif quote == "$'":
            if c == "'":
                quote = ""
        elif text.startswith("$$", i):
            i += 1
        elif text.startswith("$(", i):
            outer.append(quote)
            quote = ""
            i += 1
        elif c == '"':
            quote = "" if quote else '"'
        elif quote:
            pass
        elif text.startswith("$'", i):
            quote = "$'"
            i += 1
        elif c == "'":
            quote = "'"
        elif c == "(":
            outer.append("")
        elif c == ")" and outer:
            quote = outer.pop()
        i += 1
    return quote in ("'", "$'")


def _dm_join(body: list[str], idx: int, start: int) -> str | tuple[str, list[int]]:
    """The backslash-continued command holding body[idx] and the body indexes it spans, joined
    over its own side of the hunk. Returns `_R_CONTINUATION` when the command runs past the hunk
    or crosses a comment that ends in `\\`, and `_R_DM_UNREADABLE` when a line continues inside a
    single-quoted string, where bash keeps the backslash and the newline."""
    tag = body[idx][:1]
    side = [k for k, ln in enumerate(body) if ln[:1] in (" ", tag)]
    pos = side.index(idx)
    lo = pos
    while lo > 0 and _dm_continues(body[side[lo - 1]]):
        if _dm_comment_cont(body[side[lo - 1]][1:]):
            return _R_CONTINUATION
        lo -= 1
    if lo == 0 and start > 1:
        return _R_CONTINUATION
    hi = pos
    while _dm_continues(body[side[hi]]):
        if _dm_comment_cont(body[side[hi]][1:]):
            return _R_CONTINUATION
        hi += 1
        if hi == len(side):
            return _R_CONTINUATION
    members = [side[k] for k in range(lo, hi + 1)]
    # Outside single quotes bash drops each backslash-newline pair outright, so `printf \` +
    # `-vTO 1` reads as `printf -vTO 1`. A kept backslash would escape the next space and glue
    # the words.
    parts = [body[k][1:-1] for k in members[:-1]] + [body[members[-1]][1:]]
    if any(_dm_ends_in_single("".join(parts[:j])) for j in range(1, len(parts))):
        return _R_DM_UNREADABLE
    return "".join(parts), members


def _dm_mask(text: str) -> tuple[str, list[str]] | None:
    """A same-length copy of `text` with quoted spans, `${...}` and `$(...)` masked, plus the
    body of each outermost `$(...)`. None when a quote or an expansion never closes, or on a
    heredoc."""
    out = list(text)
    bodies: list[str] = []
    quote = ""
    stack: list[list] = []  # [kind, start, saved quote, paren depth]
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        nxt = text[i + 1] if i + 1 < n else ""
        if quote == "'":
            out[i] = _DM_Q
            if c == "'":
                quote = ""
            i += 1
            continue
        if c == "\\":
            if not quote and (nxt == "" or nxt.isspace()):
                out[i] = " "
                i += 1
                continue
            out[i] = _DM_Q
            if nxt:
                out[i + 1] = _DM_Q
            i += 2
            continue
        if c == "$" and nxt == "(":
            kind = "((" if text.startswith("((", i + 1) else "("
            stack.append([kind, i, quote, 0])
            quote = ""
            i += 1 + len(kind)
            continue
        if c == "$" and nxt == "{":
            stack.append(["{", i, quote, 0])
            quote = ""
            i += 2
            continue
        if quote == '"':
            out[i] = _DM_Q
            if c == '"':
                quote = ""
            i += 1
            continue
        if c in "'\"":
            quote = c
            out[i] = _DM_Q
            i += 1
            continue
        if c == "#" and (i == 0 or text[i - 1] in " \t\n;&|(") and (not stack or stack[-1][0] == "("):
            j = text.find("\n", i)
            j = n if j < 0 else j
            out[i:j] = " " * (j - i)
            i = j
            continue
        if text.startswith("<<", i):
            if not text.startswith("<<<", i):
                return None
            i += 3
            continue
        if stack:
            frame = stack[-1]
            if frame[0] == "{" and c == "}":
                stack.pop()
                out[frame[1]:i + 1] = _DM_V * (i + 1 - frame[1])
                quote = frame[2]
            elif frame[0] != "{" and c == "(":
                frame[3] += 1
            elif frame[0] != "{" and c == ")":
                if frame[3]:
                    frame[3] -= 1
                elif frame[0] == "(":
                    stack.pop()
                    if not any(f[0] == "(" for f in stack):
                        bodies.append(text[frame[1] + 2:i])
                    out[frame[1]:i + 1] = _DM_S * (i + 1 - frame[1])
                    quote = frame[2]
                elif nxt == ")":
                    stack.pop()
                    out[frame[1]:i + 2] = _DM_S * (i + 2 - frame[1])
                    quote = frame[2]
                    i += 2
                    continue
                else:
                    return None
        i += 1
    if quote or stack:
        return None
    return "".join(out), bodies


def _dm_blank(match: re.Match[str], keep: str = "") -> str:
    """A same-length replacement for a stripped case-arm pattern, keeping `keep`'s first word
    at the start and its last character at the end."""
    width = len(match.group(0))
    if not keep:
        return " " * width
    head, tail = keep[:-1], keep[-1]
    return head + " " * (width - len(keep)) + tail


def _dm_split(text: str) -> list[_DmStmt] | None:
    """(raw, masked, connector after it) per statement: each `$(...)` body first, then the top
    level. None when the scanner cannot read the text."""
    masked_bodies = _dm_mask(text)
    if masked_bodies is None:
        return None
    masked, bodies = masked_bodies
    stmts: list[_DmStmt] = []
    for inner_text in bodies:
        inner = _dm_split(inner_text)
        if inner is None:
            return None
        stmts += inner
    masked = _DM_ARM_LEAD_RE.sub(_dm_blank, masked, count=1)
    masked = _DM_ARM_CASE_RE.sub(lambda m: _dm_blank(m, "case;"), masked)
    masked = _DM_ARM_NEXT_RE.sub(lambda m: _dm_blank(m, ";"), masked)
    n = len(masked)
    start = i = 0
    while i <= n:
        op = ""
        if i == n:
            op = "end"
        elif masked[i] == "\n":
            op = ";"
        elif masked.startswith(";;", i):
            op = ";;"
        elif masked[i] == ";":
            op = ";"
        elif masked.startswith("&&", i):
            op = "&&"
        elif masked.startswith("||", i):
            op = "||"
        elif masked[i] == "|" and not (i and masked[i - 1] == ">"):
            op = "|"
        elif masked[i] == "&" and not (i and masked[i - 1] in "<>") and masked[i + 1:i + 2] != ">":
            op = "&"
        if not op:
            i += 1
            continue
        if masked[start:i].strip():
            stmts.append((text[start:i], masked[start:i], "" if op == "end" else op))
        i += 1 if op == "end" else len(op)
        start = i
    return stmts


def _dm_words(raw: str, masked: str) -> _DmWords:
    """(leading reserved words, function name, assigned names, command word, output-redirect
    targets, core) for one statement. `core` is the whitespace-collapsed text after the reserved
    words. A command word that holds masked text comes back masked, so it is never allowed."""
    func = None
    pos = 0
    m = _DM_FUNC_RE.match(masked)
    if m is not None:
        func = m.group(1)
        pos = m.end()
    work = [" "] * pos + list(masked[pos:])
    targets: list[str] = []
    for r in _DM_REDIR_RE.finditer(masked, pos):
        end = r.end()
        while end < len(masked) and masked[end] in " \t":
            end += 1
        tend = end
        while tend < len(masked) and not masked[tend].isspace():
            tend += 1
        if r.group(0).endswith((">", ">|", ">&")):
            targets.append(raw[end:tend])
        work[r.start():tend] = " " * (tend - r.start())
    words = [(w.start(), w.end()) for w in re.finditer(r"\S+", "".join(work))]
    reserved: list[str] = []
    assigns: list[str] = []
    command = None
    k = 0
    if func is not None:
        if words and masked[words[0][0]:words[0][1]] == "{":
            reserved.append("func")
            k = 1
        else:
            reserved.append("func-open")
    bang: int | None = None  # start of a trailing run of `!` words: a negation changes the test
    while k < len(words) and masked[words[k][0]:words[k][1]] in _DM_RESERVED:
        word = masked[words[k][0]:words[k][1]]
        reserved.append(word)
        bang = (k if bang is None else bang) if word == "!" else None
        k += 1
        if word == "for":
            assigns += [masked[s:e] for s, e in words[k:k + 1]]
            k = len(words)
        elif word == "case":
            k = len(words)
    core_k = k if bang is None else bang
    core = " ".join(raw[words[core_k][0]:].split()) if k < len(words) else ""
    while k < len(words):
        am = _DM_ASSIGN_RE.match(masked[words[k][0]:words[k][1]])
        if am is None:
            break
        assigns.append(am.group(1))
        k += 1
    if k < len(words):
        s, e = words[k]
        command = raw[s:e] if raw[s:e] == masked[s:e] else masked[s:e]
        if command == "local":
            lwords = [masked[s2:e2] for s2, e2 in words[k + 1:]]
            assigns += [w.split("=", 1)[0] for w in lwords]
            if any(w.startswith("-") and "n" in w for w in lwords):
                # `local -n r=TO` makes `r` a nameref: a later `r=...` writes `TO`.
                assigns += [w.split("=", 1)[1] for w in lwords if "=" in w]
    return reserved, func, assigns, command, targets, core


def _dm_target_ok(target: str) -> bool:
    """True for `/dev/null`, a standard stream, or a variable that shapes no send."""
    target = target.lstrip("&")
    if target in _DM_SAFE_TARGETS:
        return True
    m = _DM_VAR_TARGET_RE.fullmatch(target)
    if m is None:
        return False
    return next(g for g in m.groups() if g is not None) in _DM_LOG_TARGETS


def _dm_sed_ok(raw: str) -> bool:
    """True when a `sed` statement only reads input and prints."""
    first = re.search(r"\bsed\b", raw)
    m = _DM_SED_RE.match(raw, first.start()) if first is not None else None
    return m is not None and m.end() == len(raw) and _DM_SED_SCRIPT_RE.fullmatch(m.group(2)) is not None


def _dm_walk(stmts: list[_DmStmt]) -> list[tuple[bool, bool]] | None:
    """Per statement, (inside a function opened in `stmts`, inside a loop opened in that
    function). None when a middle or closer has no matching opener, or an opener is left open."""
    stack: list[str] = []
    in_func: list[tuple[bool, bool]] = []
    for raw, masked, _conn in stmts:
        for word in _dm_words(raw, masked)[0]:
            if word in ("func", "func-open"):
                stack.append(word)
            elif word in _DM_OPENERS:
                stack.append(_DM_OPENERS[word])
            elif word in _DM_CLOSERS:
                if not stack or stack.pop() not in _DM_CLOSERS[word]:
                    return None
            elif word in _DM_MIDDLES and not stack:
                return None
        inside = "func" in stack
        top = len(stack) - 1 - stack[::-1].index("func") if inside else 0
        in_func.append((inside, inside and "loop" in stack[top:]))
    return None if stack else in_func


def _dm_balanced(run: list[list[_DmStmt]]) -> bool:
    """Every opener in the run closes inside it, and no joined command ends in `&&`, `||` or `|`."""
    if any(group and group[-1][2] in ("&&", "||", "|") for group in run):
        return False
    return _dm_walk([s for group in run for s in group]) is not None


def _dm_then_controls(words: list[_DmWords], j: int) -> list[str]:
    """The control cores held at the top level of the then-branch of the `if` at words[j]. The
    scan stops at that `if`'s `else`, `elif` or `fi`."""
    found: list[str] = []
    depth = 1
    for later in words[j + 1:]:
        for word in later[0]:
            if depth == 1 and word in ("else", "elif"):
                return found
            if word in _DM_OPENERS:
                depth += 1
            elif word in _DM_CLOSERS:
                depth -= 1
        if depth <= 0:
            break
        if depth == 1 and later[3] in _DM_CONTROL:
            found.append(later[5])
    return found


def _dm_if_holds(plus: list[_DmWords], test: str, ctl: str) -> bool:
    """True when an added `if <test>; then` holds `<ctl>` at its own level in its then-branch."""
    return any(w[0] and w[0][-1] == "if" and w[5] == test and ctl in _dm_then_controls(plus, j)
               for j, w in enumerate(plus))


def _dm_guards(stmts: list[_DmStmt], words: list[_DmWords]) -> list[tuple[str, str, str]]:
    """(test core, connector, control core) for each statement joined by `&&` or `||` to the first
    control statement it guards. That control is the next statement, or the first one inside a
    `{ ...; }` group that statement opens."""
    out: list[tuple[str, str, str]] = []
    for k in range(len(words) - 1):
        conn = stmts[k][2]
        if conn not in ("&&", "||"):
            continue
        depth = 0
        for m in range(k + 1, len(words)):
            for word in words[m][0]:
                depth += 1 if word in _DM_OPENERS else -1 if word in _DM_CLOSERS else 0
            if words[m][3] in _DM_CONTROL:
                out.append((words[k][5], conn, words[m][5]))
                break
            if depth <= 0:
                break
    return out


def _dm_conserved(minus_stmts: list[_DmStmt], plus_stmts: list[_DmStmt]) -> bool:
    """Every removed test, exit or guarded exit is re-added by the same block. An added control
    outside a new function body replaces a removed one. Inside a new function body only `return`,
    `shift`, and `break`/`continue` under the function's own loop are allowed."""
    minus = [_dm_words(r, m) for r, m, _c in minus_stmts]
    plus = [_dm_words(r, m) for r, m, _c in plus_stmts]
    plus_cores: dict[str, int] = {}
    for w in plus:
        plus_cores[w[5]] = plus_cores.get(w[5], 0) + 1
    removed_control: dict[str, int] = {}
    for w in minus:
        # A removed `if`/`elif`/`while`/`until` condition is a test whatever its command is:
        # `if grep ...` or `if true` picks a branch just as `if [ ... ]` does.
        is_cond = bool(w[0]) and w[0][0] in ("if", "elif", "while", "until")
        if w[3] in _DM_CONTROL or w[3] in _DM_TESTS or is_cond:
            if plus_cores.get(w[5], 0) <= 0:
                return False
            plus_cores[w[5]] -= 1
        if w[3] in _DM_CONTROL:
            removed_control[w[5]] = removed_control.get(w[5], 0) + 1
    plus_guards = _dm_guards(plus_stmts, plus)
    for guard in _dm_guards(minus_stmts, minus):
        if guard in plus_guards:
            plus_guards.remove(guard)
        elif not (guard[1] == "&&" and _dm_if_holds(plus, guard[0], guard[2])):
            return False
    for j, w in enumerate(minus):
        if not w[0] or w[0][-1] != "if":
            continue
        for ctl in _dm_then_controls(minus, j):
            if (w[5], "&&", ctl) not in plus_guards and not _dm_if_holds(plus, w[5], ctl):
                return False
    in_func = _dm_walk(plus_stmts)
    if in_func is None:
        return False
    for w, (inside, in_loop) in zip(plus, in_func):
        # In a new function only `return`/`shift`, and `break`/`continue` under a loop that the
        # function opens, stay local. `exit`, or a `break` that reaches the caller's loop, can
        # skip a send wherever the function is called. Such a control never takes credit from a
        # removed one, because a call to the function can sit anywhere, ahead of the send loop too.
        local = inside and (w[3] in ("return", "shift") or (in_loop and w[3] in ("break", "continue")))
        if w[3] in _DM_CONTROL and inside and not local:
            return False
        if w[3] in _DM_CONTROL and not local:
            if removed_control.get(w[5], 0) <= 0:
                return False
            removed_control[w[5]] -= 1
    return True


def _dm_partner(body: list[str], idx: int, start: int) -> set[tuple[str, str]]:
    """The whitespace-collapsed statements of a paired block's partner line, each with the
    connector that precedes it, so a new `&&`/`||`/pipe guard in front of one never matches."""
    joined = _dm_join(body, idx, start)
    if isinstance(joined, str):
        return set()
    stmts = _dm_split(joined[0])
    return {(" ".join(raw.split()), stmts[k - 1][2] if k else "") for k, (raw, _m, _c) in enumerate(stmts or [])}


_DM_LOG_VALUE_RE = re.compile(r'"\$\{DISCORD_DM_SENT_LOG:-\$HOME/\.claude/discord-dm-sent\.log\}"')


def _dm_log_assign_ok(raw: str, word: str | None) -> bool:
    """True for `local log` or an assignment of `log` from the DISCORD_DM_SENT_LOG default, so
    `$log` stays the sent-log path and never aliases the spool or another send file."""
    m = re.search(r"(?<![\w$])log=(\S*)", raw)
    if m is None:
        return word == "local"
    return _DM_LOG_VALUE_RE.fullmatch(m.group(1)) is not None


def _dm_unread_case_arm(masked: str) -> bool:
    """True when a statement still holds a case arm `_dm_split` did not strip, as in
    `case v in x ) cmd` or `;; true ) cmd`. `_dm_words` skips the rest of a `case` statement and
    takes a leftover pattern for the command, so the arm's command would go unchecked."""
    func = _DM_FUNC_RE.match(masked)
    words = masked[func.end() if func else 0:].split()
    for k, word in enumerate(words):
        if word == "case":
            return words[k + 2:] not in ([], ["in"])
        if word not in _DM_RESERVED:
            return words[k + 1:k + 2] != [] and words[k + 1].startswith(")")
    return False


def _dm_stmt_reason(stmts: list[_DmStmt], allowed: frozenset[str], partner: set[tuple[str, str]]) -> str | None:
    """Rules R4 to R7 over one joined command's statements."""
    for k, (raw, masked, _conn) in enumerate(stmts):
        if _dm_unread_case_arm(masked):
            return _R_DM_UNREADABLE
        _reserved, name, assigns, word, targets, _core = _dm_words(raw, masked)
        if name is not None:
            if name in _DM_EXISTING_FUNCS:
                return _R_SEND
        for name in assigns:
            if any(c in name for c in (_DM_Q, _DM_V, _DM_S)):
                return _R_SEND  # a quoted or escaped `local` name hides the variable
            if name in _DM_LOG_TARGETS and not _dm_log_assign_ok(raw, word):
                return _R_SEND
            if name in _DM_SEND_VARS or name.startswith("DISCORD_DM_"):
                if (" ".join(raw.split()), stmts[k - 1][2] if k else "") not in partner:
                    return _R_SEND
        if word is not None:
            if word not in allowed:
                return _R_SEND
            if word == "sed" and not _dm_sed_ok(raw.rstrip()):
                return _R_SEND
        for target in targets:
            if not _dm_target_ok(target):
                return _R_DM_REDIRECT
    return None


def _dm_close(text: str, start: int, open_ch: str, close_ch: str) -> int:
    """Index just past the bracket that closes text[start], or -1 when none closes it."""
    depth = 0
    for j in range(start, len(text)):
        if text[j] == open_ch:
            depth += 1
        elif text[j] == close_ch:
            depth -= 1
            if depth == 0:
                return j + 1
    return -1


def _dm_substr_bodies(text: str) -> Iterator[str | None]:
    """The offset and length text of each `${v:offset:length}`; None for an unclosed subscript."""
    for m in _DM_SUBSTR_OPEN_RE.finditer(text):
        i = m.end()
        if i < len(text) and text[i] == "[":
            i = _dm_close(text, i, "[", "]")
            if i < 0:
                yield None
                continue
        if i >= len(text) or text[i] != ":":
            continue
        if i + 1 < len(text) and text[i + 1] in "-+=?":
            continue
        end = _dm_close(text, m.start() + 1, "{", "}")
        yield text[i + 1:end - 1] if end > 0 else text[i + 1:]


def _dm_substr_sets(text: str) -> bool:
    """True when a `${v:offset:length}` expansion assigns while bash evaluates it."""
    for body in _dm_substr_bodies(text):
        if body is None:
            return True
        if _DM_SET_OP_RE.search(body):
            return True
    return False


def _dm_shell_words(text: str, limit: int | None = None) -> tuple[list[str], bool]:
    """(words, parsed): the first `limit` words of `text` with quotes and backslashes removed.
    `parsed` is False when shlex cannot read them; `words` then holds only those read before the
    error, and every caller fails closed."""
    lexer = shlex.shlex(text.replace("$'", "'").replace('$"', '"'), posix=True)
    lexer.whitespace_split = True
    lexer.commenters = ""
    words: list[str] = []
    try:
        for word in lexer:
            words.append(word)
            if len(words) == limit:
                break
    except ValueError:
        return words, False
    return words, True


def _dm_dbl_operands(text: str) -> Iterator[str | None]:
    """Each operand of `-eq`..`-ge` inside `[[ ]]`; None when the operands cannot be read."""
    if "[[" not in text:
        return
    # Checked on the raw text: a `]]` or a space inside an expansion misleads the word walk below.
    tail = text[text.index("[["):]
    if _DM_ARITH_CMP_RE.search(tail) and _DM_OPAQUE_EXPANSION_RE.search(_DM_PLAIN_EXPANSION_RE.sub("0", tail)):
        yield None
    words, parsed = _dm_shell_words(text)
    if not parsed:
        yield None
    inside = False
    for k, w in enumerate(words):
        if w.endswith("[["):  # `[[`, or glued to an operator as in `;[[` and `&&[[`
            inside = True
        elif w.startswith("]]"):
            inside = False
        elif inside and w in _DM_ARITH_CMP:
            yield from words[k - 1:k] + words[k + 1:k + 2]


def _dm_dbl_bracket_sets(text: str) -> bool:
    """True when an operand of `-eq`..`-ge` inside `[[ ]]` assigns while bash evaluates it."""
    return any(o is None or _DM_SET_OP_RE.search(o) for o in _dm_dbl_operands(text))


def _dm_first_word_expands(text: str) -> bool:
    """True when the first word of `text`, as written, holds an expansion bash would perform:
    `$f`, `{-v,x}`, a backtick, a glob or `~`. Quoted text bash keeps literal is skipped."""
    quote = ""
    chars = iter(text.lstrip())
    for ch in chars:
        if quote == "'":
            if ch == quote:
                quote = ""
        elif ch == "\\":
            next(chars, None)
        elif ch in "$`" or (not quote and ch in "{*?[~"):
            return True
        elif quote:
            if ch == quote:
                quote = ""
        elif ch in "'\"":
            quote = ch
        elif ch.isspace() or ch in ";&|<>()":
            break
    return False


def _dm_skip_redirects(text: str) -> str | None:
    """`text` past its leading redirects; None when one of them has a target that cannot be read."""
    pos = 0
    while (m := _DM_REDIR_WHOLE_RE.match(text, pos)) is not None:
        pos = m.end()
    return None if _DM_REDIR_OP_RE.match(text, pos) else text[pos:]


def _dm_printf_sets(text: str) -> bool:
    """True when printf's first word, redirects aside, is built by expansion, is (with quoting
    removed) an option other than `--`, or cannot be read."""
    for m in _DM_PRINTF_RE.finditer(text):
        rest = _dm_skip_redirects(text[m.end():])
        # Expansion can turn the word into `-v`, so read it before quoting is removed.
        if rest is None or _dm_first_word_expands(rest):
            return True
        # A word that starts with a plain letter, digit or `_` is no option, even when the slice
        # starts inside a string (`say "no printf here"`) and shlex cannot read it.
        if re.match(r"\s*\w", rest):
            continue
        # Only the first word is read: the slice often ends inside an enclosing quoted `$(...)`.
        words, parsed = _dm_shell_words(rest, limit=1)
        if not parsed:
            return True
        if words and words[0].startswith("-") and words[0] != "--":
            return True
    return False


def _dm_local_int_decls(text: str) -> Iterator[None]:
    """One None for each `local` that sets the integer attribute, or whose options cannot be read.
    The attribute outlives the statement: bash evaluates every later write to the name as
    arithmetic, including writes on lines the diff never shows."""
    for m in _DM_LOCAL_RE.finditer(text):
        rest = text[m.end():]
        words, parsed = _dm_shell_words(rest)
        # An unread first word that starts with a letter or `_` is a name, so no options follow.
        # A digit can start a redirect, so it stays unreadable.
        if not parsed and not words and re.match(r"\s*[^\W\d]", rest):
            continue
        opts = []
        expands = False
        target_next = False
        for w in words:
            if target_next:
                target_next = False
                continue
            redirect = _DM_REDIR_OP_RE.match(w)
            if redirect is not None:
                if "$(" in w or "`" in w:  # a substitution target may span several words
                    expands = True
                    break
                target_next = redirect.end() == len(w)  # `2> file`
                continue
            # `$o`, `${o}`, a backtick, a brace or a glob can expand to `-i`, so `local $o x=..`
            # cannot be read, and so can `-$f`. A name such as `x=$y` cannot turn into an option.
            if w[:1] in ("$", "`", "{", "*", "?", "[", "~") or (
                w[:1] in ("-", "+") and any(c in w for c in "$`{*?[~")
            ):
                expands = True
                break
            if not w.startswith(("-", "+")):  # `+x` may sit before `-i`
                break
            # `-r> file`: bash ends the option at the redirect, and more options may follow.
            glued = _DM_REDIR_OP_RE.search(w)
            if glued is not None:
                target_next = glued.end() == len(w)
                w = w[:glued.start()]
            opts.append(w)
        if expands or (not parsed and len(opts) == len(words)):
            yield None  # the parse failed before the options ended
            continue
        if not any("i" in w for w in opts):
            continue
        yield None


def _dm_local_int_sets(text: str) -> bool:
    """True when `local` sets the integer attribute, whatever names or values follow."""
    return any(True for _ in _dm_local_int_decls(text))


def _dm_arith_bodies(text: str) -> Iterator[str | None]:
    """Every span bash evaluates as arithmetic; None for one that cannot be read."""
    for m in _DM_ARITH_OPEN_RE.finditer(text):
        start = m.end() - 1  # the second `(` of `((`, or the `[` of `$[`
        end = _dm_close(text, start, text[start], ")" if text[start] == "(" else "]")
        yield text[start + 1:end - 1] if end > 0 else text[start + 1:]
    for m in _DM_SUBSCRIPT_RE.finditer(text):
        end = _dm_close(text, m.end(), "[", "]")
        yield text[m.end() + 1:end - 1] if end > 0 else None
    yield from _dm_substr_bodies(text)
    yield from _dm_dbl_operands(text)
    yield from _dm_local_int_decls(text)


def _dm_arith_reads_name(text: str) -> bool:
    """True when arithmetic reads a variable outside `_DM_INT_VARS`, whose value can assign."""
    for body in _dm_arith_bodies(text):
        if body is None:
            return True
        body = _DM_LENGTH_RE.sub("0", body)
        if _DM_ARITH_PARAM_RE.search(body):
            return True
        if any(name not in _DM_INT_VARS for name in _DM_ARITH_NAME_RE.findall(body)):
            return True
    return False


def _dm_reason(hunks: list[tuple[int, int, list[str]]]) -> str | None:
    """A reason when a `bin/discord-dm` change can reach a recipient or change what is sent."""
    new_funcs: set[str] = set()
    for _old, _new, body in hunks:
        for ln in body:
            m = _DM_FUNC_RE.match(ln[1:]) if ln[:1] == "+" else None
            if m is not None and m.group(1) not in _DM_EXISTING_FUNCS:
                if m.group(1) in _DM_NAMED_COMMANDS:
                    # A function named like a builtin or an external command (`sleep`, `rm`, `mv`)
                    # changes what every unchanged call site runs.
                    return _R_SEND
                new_funcs.add(m.group(1))
    allowed = _DM_SAFE_COMMANDS | _DM_CONTROL | new_funcs
    for old_start, new_start, body in hunks:
        live = set(_live_changes(body))
        i = 0
        while i < len(body):
            if body[i][:1] == " ":
                i += 1
                continue
            minus: list[int] = []
            while i < len(body) and body[i][:1] == "-":
                minus.append(i)
                i += 1
            plus: list[int] = []
            while i < len(body) and body[i][:1] == "+":
                plus.append(i)
                i += 1
            if not live.intersection(minus + plus):
                continue
            groups: dict[str, list[list[_DmStmt]]] = {"-": [], "+": []}
            for tag, run, other, start, other_start in (
                ("-", minus, plus, old_start, new_start),
                ("+", plus, minus, new_start, old_start),
            ):
                covered: set[int] = set()
                for pos, idx in enumerate(run):
                    line = body[idx][1:].strip()
                    if idx in covered or not line or _SHELL_COMMENT_RE.match(line):
                        continue
                    if line.startswith("#!"):
                        return _R_SEND  # a new interpreter re-reads every line of the script
                    joined = _dm_join(body, idx, start)
                    if isinstance(joined, str):
                        return joined
                    text, members = joined
                    covered.update(members)
                    if _DM_DENY_RE.search(text):
                        return _R_DM_TOKEN
                    if _dm_printf_sets(text):
                        return _R_DM_TOKEN
                    if _DM_ARITH_SET_RE.search(text):
                        return _R_SEND
                    if _dm_substr_sets(text):
                        return _R_SEND
                    if _dm_dbl_bracket_sets(text):
                        return _R_SEND
                    if _dm_local_int_sets(text):
                        return _R_SEND
                    stmts = _dm_split(text)
                    if stmts is None:
                        return _R_DM_UNREADABLE
                    paired = len(run) == len(other)
                    partner = _dm_partner(body, other[pos], other_start) if paired else set()
                    reason = _dm_stmt_reason(stmts, allowed, partner)
                    if reason is not None:
                        return reason
                    # Last, so a line an earlier rule rejects keeps that rule's reason.
                    if _dm_arith_reads_name(text):
                        return _R_DM_UNREADABLE
                    groups[tag].append(stmts)
            for run in (groups["-"], groups["+"]):
                if not _dm_balanced(run):
                    return _R_DM_FLOW
            minus_stmts = [s for g in groups["-"] for s in g]
            plus_stmts = [s for g in groups["+"] for s in g]
            if not _dm_conserved(minus_stmts, plus_stmts):
                return _R_DM_FLOW
    return None


def external_send_change(path: str, section: str | None) -> str | None:
    """A reason when `path`'s changed lines can change what is synced or sent, else None."""
    if path.endswith(".md"):
        return None
    if section is None:
        return _R_MISSING
    hunks = _hunks(section)
    if isinstance(hunks, str):
        return hunks
    if path == DM_PATH:
        return _dm_reason(hunks)
    comment_re = _comment_re(path)
    keep_indent = comment_re is _YAML_COMMENT_RE
    for old_start, new_start, body in hunks:
        for idx in _live_changes(body, keep_indent):
            text = body[idx][1:].strip()
            if not text or (comment_re is not None and comment_re.match(text)):
                continue
            if path != SYNC_PATH:
                return _R_SEND
            reason = _sync_reason(body, idx, old_start if body[idx][:1] == "-" else new_start)
            if reason is not None:
                return reason
    return None
