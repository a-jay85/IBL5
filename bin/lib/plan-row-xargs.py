"""Print the commands that xargs runs in one plan matrix row.

Usage: python3 -I plan-row-xargs.py < row

Reads one row on stdin. Prints one word per line: the command each xargs in
the row runs (the first word left after GNU xargs options), and the first
word of each command in an sh -c or bash -c script that xargs runs. It skips
env and command to reach the real command word. Exits 0 (no output when no
xargs runs a command), 3 when the row does not parse or holds a wrapper it
cannot read, such as timeout, and 2 on a usage error. plan-matrix-rows.sh routes a row local on any nonzero exit.
"""
import getopt
import re
import shlex
import sys

# GNU findutils xargs options. A letter before ":" takes an argument.
XARGS_SHORT = "0a:d:E:eI:iL:ln:oP:prs:tx"
# GNU -e, -i and -l take a value only when attached, as in -eEOF and -i{}.
XARGS_SHORT_OPTIONAL = "eil"
XARGS_LONG = [
    "arg-file=", "delimiter=", "eof", "exit", "help", "interactive",
    "max-args=", "max-chars=", "max-lines", "max-procs=", "no-run-if-empty",
    "null", "open-tty", "process-slot-var=", "replace", "show-limits",
    "verbose", "version",
]
# --eof, --replace and --max-lines take a value only after "=".
XARGS_LONG_OPTIONAL = ("eof", "replace", "max-lines")

PUNCT = "();<>|&`"
SEPARATORS = {"|", "||", "&", "&&", ";", ";;", "|&", "(", ")", "<(", ">(", "`"}
REDIRECTS = {"<", ">", ">>", "<<", "<<<", ">&", "<&", "&>", "&>>", ">|", "<>"}
OPERATORS = sorted(SEPARATORS | REDIRECTS, key=len, reverse=True)
ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")
# Words that can sit before a command in a simple-command slot.
PREFIX_WORDS = ("!", "{", "if", "then", "elif", "else", "while", "until", "do")
MAX_DEPTH = 8
UNSAFE_ENV = re.compile(r"(PATH|HOME|DYLD_[A-Za-z0-9_]*|LD_[A-Za-z0-9_]*)=")
# These run another command, and this parser does not read their options.
OPAQUE_WRAPPERS = ("exec", "nice", "nohup", "stdbuf", "sudo", "time", "timeout")


class RowError(Exception):
    """The row does not parse. The caller routes it local."""


def split_ops(run):
    """Split a punctuation run such as ")|" into shell operators."""
    ops = []
    while run:
        op = next((o for o in OPERATORS if run.startswith(o)), None)
        if op is None:
            raise RowError("unknown operator " + run)
        ops.append(op)
        run = run[len(op):]
    return ops


def tokens(text):
    """Return (is_op, value, raw) per token. raw is the text shlex consumed.

    A quoted or escaped operator, as in "|" or \\|, is a word: its raw text
    differs from its value.
    """
    lexer = shlex.shlex(text, posix=True, punctuation_chars=PUNCT)
    lexer.whitespace_split = True
    lexer.commenters = ""
    if not hasattr(lexer, "_pushback_chars"):
        raise RowError("shlex lacks _pushback_chars")
    out, prev = [], 0
    while True:
        try:
            tok = lexer.get_token()
        except ValueError as err:
            raise RowError(str(err))
        if tok is None:
            return out
        end = lexer.instream.tell() - len(lexer._pushback_chars)
        raw = text[prev:end]
        prev = end
        is_op = bool(tok) and raw.strip() == tok and tok[0] in PUNCT
        out.append((is_op, split_ops(tok) if is_op else tok, raw))


def has_live_substitution(raw):
    """True when raw holds $( or a backtick that the shell would run.

    Text inside single quotes and a backslash-escaped character do not run.
    A single quote inside double quotes is plain text and hides nothing.
    """
    quote, i = "", 0
    while i < len(raw):
        ch = raw[i]
        if quote == "'":
            if ch == "'":
                quote = ""
        elif ch == "\\":
            i += 1
        elif ch == "'" and not quote:
            quote = "'"
        elif ch == '"':
            quote = "" if quote else '"'
        elif ch == "`" or raw.startswith("$(", i):
            return True
        i += 1
    return False


def closing_paren(word, start):
    """Return the index after the ")" that closes a $( whose body starts at
    start. A paren inside quotes or after a backslash does not count."""
    depth, quote, j = 1, "", start
    while j < len(word):
        ch = word[j]
        if ch == "\\" and quote != "'":
            j += 1
        elif quote:
            if ch == quote:
                quote = ""
        elif ch in "'\"":
            quote = ch
        else:
            depth += {"(": 1, ")": -1}.get(ch, 0)
            if not depth:
                return j + 1
        j += 1
    return 0


def substitutions(word):
    """Return the text inside each $(...) and `...` in a word."""
    found, i = [], 0
    while i < len(word):
        if word.startswith("$(", i):
            j = closing_paren(word, i + 2)
            if not j:
                raise RowError("unclosed $(")
            found.append(word[i + 2:j - 1])
            i = j
        elif word[i] == "`":
            j = word.find("`", i + 1)
            if j < 0:
                raise RowError("unclosed backtick")
            found.append(word[i + 1:j])
            i = j + 1
        else:
            i += 1
    return found


def commands(text, depth=0):
    """Return each simple command in text as a list of words.

    Commands inside $(...) and backticks count too. A redirection and its
    target are dropped, and so is a descriptor digit glued to it, as in 2>&1.
    """
    if depth > MAX_DEPTH:
        raise RowError("nesting deeper than %d" % MAX_DEPTH)
    cmds, cur, skip, last_raw = [], [], False, ""
    for is_op, value, raw in tokens(text):
        if is_op:
            for op in value:
                if op in REDIRECTS:
                    if cur and cur[-1].isdigit() and not last_raw[-1:].isspace():
                        cur.pop()
                    skip = True
                else:
                    if cur:
                        cmds.append(cur)
                    cur, skip = [], False
            continue
        if not skip:
            cur.append(value)
            last_raw = raw
        skip = False
        if has_live_substitution(raw):
            for inner in substitutions(value):
                cmds.extend(commands(inner, depth + 1))
    if cur:
        cmds.append(cur)
    return cmds


def strip_prefix(words):
    """Drop a leading !, reserved word and NAME=value assignments."""
    i = 0
    while i < len(words) and (words[i] in PREFIX_WORDS or ASSIGNMENT.match(words[i])):
        i += 1
    return words[i:]


def unwrap(words):
    """Return words from the command that env or command runs.

    The env forms read here are -u NAME and NAME=value. Raise RowError on any
    other env flag, on a PATH, HOME, DYLD_* or LD_* assignment, and on a
    wrapper in OPAQUE_WRAPPERS.
    """
    while words:
        if words[0] == "env":
            words = words[1:]
            while words[:1] == ["-u"]:
                words = words[2:]
            while words and ASSIGNMENT.match(words[0]):
                if UNSAFE_ENV.match(words[0]):
                    raise RowError("env sets " + words[0])
                words = words[1:]
            if words and words[0].startswith("-"):
                raise RowError("unread env flag " + words[0])
        elif words[0] == "command" and len(words) > 1:
            if words[1].startswith("-"):
                raise RowError("unread command flag " + words[1])
            words = words[1:]
        elif words[0] in OPAQUE_WRAPPERS:
            raise RowError("unread wrapper " + words[0])
        else:
            break
    return words


def normalize(arg, required):
    """Rewrite an optional-argument option so getopt reads it as a flag."""
    if arg.startswith("--"):
        name = arg[2:].split("=", 1)[0]
        names = [o.rstrip("=") for o in XARGS_LONG]
        hits = [o for o in names if o == name] or [o for o in names if o.startswith(name)]
        if "=" in arg and len(hits) == 1 and hits[0] in XARGS_LONG_OPTIONAL:
            return "--" + name
        return arg
    if arg.startswith("-"):
        for pos, letter in enumerate(arg[1:], 1):
            if letter in required:
                return arg
            if letter in XARGS_SHORT_OPTIONAL:
                return arg[:pos + 1]
    return arg


def xargs_command(args):
    """Return xargs's arguments from its command word on.

    Raises RowError on an option this parser does not know, such as the BSD
    -J, -R and -S, so the row routes local instead of reading as no command.
    """
    required = {c for c, n in zip(XARGS_SHORT, XARGS_SHORT[1:] + " ") if n == ":"}
    try:
        _, rest = getopt.getopt([normalize(a, required) for a in args],
                                XARGS_SHORT, XARGS_LONG)
    except getopt.GetoptError as err:
        raise RowError("unread xargs option: %s" % err)
    return args[len(args) - len(rest):]


def xargs_runs(text, depth=0, under_xargs=False):
    """Return the command words xargs runs in text, in row order."""
    out = []
    for words in commands(text, depth):
        words = unwrap(strip_prefix(words))
        if not words:
            continue
        if under_xargs:
            out.append(words[0])
        if words[0].rsplit("/", 1)[-1] not in ("xargs", "gxargs"):
            continue
        run = unwrap(xargs_command(words[1:]))
        if not run:
            continue
        out.append(run[0])
        if run[0] in ("sh", "bash"):
            script = shell_script(run)
            if script is not None:
                out.extend(xargs_runs(script, depth + 1, True))
    return out


def shell_script(run):
    """Return the -c script of an sh or bash command, or None without -c.

    Reads any flag mix: -c, -lc, -ec, -xc, -e -c, -o pipefail -c. Raises
    RowError when -c has no script after it.
    """
    i, has_c = 1, False
    while i < len(run):
        arg = run[i]
        if arg == "--" or not arg or arg[0] not in "-+" or arg in ("-", "+"):
            break
        if arg in ("--rcfile", "--init-file"):
            i += 2
        elif arg.startswith("--"):
            i += 1
        elif arg[1:] and arg[1:][-1] in "oO" and "c" not in arg[1:]:
            i += 2
        else:
            if arg[0] == "-" and "c" in arg[1:]:
                has_c = True
            if arg[1:].endswith(("o", "O")):
                i += 1
            i += 1
    if arg_is_end(run, i):
        if has_c:
            raise RowError("sh -c without a script")
        return None
    if not has_c:
        return None
    if run[i] == "--":
        i += 1
        if i >= len(run):
            raise RowError("sh -c without a script")
    return run[i]


def arg_is_end(run, i):
    """True when i is past the last word, or on a lone -- with nothing after."""
    return i >= len(run) or (run[i] == "--" and i + 1 >= len(run))


def main(argv):
    if len(argv) != 1:
        sys.stderr.write("usage: python3 -I plan-row-xargs.py < row\n")
        return 2
    try:
        words = xargs_runs(sys.stdin.read().rstrip("\n"))
    except RowError as err:
        sys.stderr.write("plan-row-xargs: %s\n" % err)
        return 3
    for word in words:
        print(word)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
