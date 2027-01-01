"""Compares what surrounds each assertion of a test file before and after a change.

bin/lib/master_red_fix.py imports this. Stdlib only. `compare` answers one question: does every
assertion that could run before still sit in the same blocks, with nothing new that ends the
test above it? It fails closed. A file it cannot read, or a block it does not know, is a finding,
and the finding goes to the owner.
"""

import ast
import re
from collections import Counter

# Every list of file endings, tools and paths that two of the four libraries need stands here once.
JS_EXT = (".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".mts", ".cts")
SH_EXT = (".sh", ".bash")
CODE_EXT = (".php", ".py", ".go", *JS_EXT)
LANGUAGES = {".php": "php", ".py": "py", ".go": "go", **dict.fromkeys(JS_EXT, "js"), **dict.fromkeys(SH_EXT, "sh")}
SHEBANGS = (("sh", r"(?:ba|z|da|k)?sh"), ("py", r"python[\d.]*"), ("php", r"php[\d.]*"), ("js", r"(?:node|bun|deno)"))
# The files a runner starts by name.
RUNNERS = rf"_test\.go$|Test\.php$|\.(?:spec|test)(?:{'|'.join(map(re.escape, JS_EXT))})$|(?:^|/)test_[^/]+\.py$"
CONFTEST = r"(?:^|/)conftest\.py$"
SH_NAMED = r"(?:function\s+([^\s(]+)(?:\s*\(\s*\))?|([^\s()=]+)\s*\(\s*\))"
JS_WORDS = r"(?:skip|only|fixme|todo|fails?|skipIf|runIf)"
C_CHECK = r"\bassert\w*\s*\(|\bexpect\w*(?:\.(?:soft|poll))*\s*\(|\bt\.(?:Error|Fatal)f?\("
# What ends the whole process, so the tests of every other file end too.
PHP_ENDS = r"exit|die|pcntl_exec|posix_kill"
PY_ENDS = r"os\.(?:_exit|exec\w+|kill|abort)|pytest\.exit"
JS_ENDS = r"\bprocess\s*(?:\.|\?\.)\s*(?:exit|kill|abort|reallyExit)\b|\bprocess\s*(?:\?\.\s*)?\["
# Python 3.9, the macOS system interpreter, has no ast.match_case.
_BLOCK_NODES = tuple(getattr(ast, name) for name in ("stmt", "ExceptHandler", "match_case") if hasattr(ast, name))
EXIT_REASON = "adds an early return or exit"
BLOCK_REASON = "puts an assertion under a new condition or in another block"
SHADOW_REASON = "defines a test or helper again, so the first one never runs"
STATUS_REASON = "changes how the harness reports its status"
SWALLOW_REASON = "expects or recovers from a failure that the test did not expect before"
MARK_REASON = "changes a skip, group or requires marker"
UNREADABLE = "has a structure the check cannot read"


class ShapeError(Exception):
    pass


def py_import(stem):
    """Matches a line that imports this Python module."""
    return re.compile(rf"^\s*(?:from\s+|import\s+(?:.*,\s*)?){re.escape(stem)}\b")


def language(path, first=""):
    """php, py, go, js or sh, or None for a file that no rule can read as code. The ending of the
    name decides, then the shebang in the first line. A file in bin/ with neither is a shell library."""
    dot = re.search(r"\.[^./]+$", path)
    if dot and dot[0] in LANGUAGES:
        return LANGUAGES[dot[0]]
    if first.startswith("#!"):
        return next((name for name, tool in SHEBANGS if re.search(rf"[/\s]{tool}(?:\s|$)", first)), None)
    return "sh" if not dot and re.search(r"(?:^|/)bin/", path) else None


class Frame:
    def __init__(self, header, func=False):
        self.header = header
        self.func = func
        self.suffix = ""
        self.define = None

    def text(self):
        return self.header + self.suffix


class Shape:
    """asserts: [frames, prefix, position, end]. exits: [word, statement, frames, position, hard].
    swallows: [frames, position] of what turns a failure into a pass. funcs: (start, end, name) of
    each shell function, docs: (start, end) of each heredoc body."""

    def __init__(self):
        self.asserts = []
        self.exits = []
        self.swallows = []
        self.defs = Counter()
        self.funcs = []
        self.docs = []
        self.code = ""


def squash(text):
    return " ".join(text.split())


def path_text(frames):
    return tuple(frame.text() for frame in frames)


def scope_of(frames):
    """The frames down to the innermost function."""
    for i in range(len(frames), 0, -1):
        if frames[i - 1].func:
            return frames[:i]
    return []


# ---- PHP, JavaScript, TypeScript, Go -----------------------------------------
HEREDOC_PHP = re.compile(r"<<<[ \t]*(['\"]?)(\w+)\1\r?\n")
REGEX_JS = re.compile(r"/(?![*/])(?:\\.|\[(?:\\.|[^\]\\\n])*\]|[^/\\\n\[])+/\w*")


REGEX_WORDS = re.compile(
    r"(?<![\w$.])(?:return|typeof|case|in|of|else|do|void|delete|throw|new|instanceof|await|yield|default)$")
CONDITION_WORDS = re.compile(r"(?<![\w$.])(?:if|while|for|with|for\s+await)$")


def regex_opens(before):
    """Whether a JS `/` after this masked code opens a regex. After a value it divides."""
    before = before.rstrip()
    if not before:
        return True
    if before.endswith(("++", "--")):
        return False
    if before[-1] in "(,=:[!&|?{};>+-*%^~":
        return True
    if before[-1] != ")":
        return bool(REGEX_WORDS.search(before[-12:]))
    # `if (x) /re/` holds a regex, `(x) / 2` a division.
    depth = 0
    for i in range(len(before) - 1, -1, -1):
        depth += {")": 1, "(": -1}.get(before[i], 0)
        if not depth:
            return bool(CONDITION_WORDS.search(before[:i].rstrip()))
    return False


def template_end(text, i):
    """The end of the template string that opens at i; `${...}` may hold another one."""
    i += 1
    while i < len(text):
        if text[i] == "\\":
            i += 2
        elif text[i] == "`":
            return i + 1
        elif text.startswith("${", i):
            depth, i = 1, i + 2
            start = i
            while i < len(text) and depth:
                if text[i] in "'\"":
                    i = quote_end(text, i)
                    continue
                if text[i] == "`":
                    i = template_end(text, i)
                    continue
                if text[i] == "/" and regex_opens(text[start:i]) and (m := REGEX_JS.match(text, i)):
                    i = m.end()
                    continue
                depth += {"{": 1, "}": -1}.get(text[i], 0)
                i += 1
        else:
            i += 1
    raise ShapeError("open template string")


def quote_end(text, i):
    quote, i = text[i], i + 1
    while i < len(text):
        if text[i] == "\\":
            i += 2
        elif text[i] == quote:
            return i + 1
        else:
            i += 1
    raise ShapeError("open string")


def mask_c(text, lang):
    """(code, mask), both as long as the text. Comments are blank in both, strings in the mask."""
    code, mask, i = [], [], 0

    def put(end, kept):
        nonlocal i
        part = text[i:end]
        blank = "".join("\n" if c == "\n" else " " for c in part)
        code.append(part if kept else blank)
        mask.append("_" * len(part) if kept else blank)
        i = end

    while i < len(text):
        c = text[i]
        if text.startswith("//", i) or (lang == "php" and c == "#" and not text.startswith("#[", i)):
            end = text.find("\n", i)
            put(len(text) if end < 0 else end, False)
            continue
        if text.startswith("/*", i):
            end = text.find("*/", i + 2)
            if end < 0:
                raise ShapeError("open comment")
            put(end + 2, False)
            continue
        if lang == "php" and (doc := HEREDOC_PHP.match(text, i)):
            end = re.compile(rf"^[ \t]*{doc[2]}\b", re.M).search(text, doc.end())
            if not end:
                raise ShapeError("open heredoc")
            put(end.end(), True)
        elif c in "'\"":
            put(quote_end(text, i), True)
        elif c == "`":
            end = template_end(text, i) if lang == "js" else text.find("`", i + 1) + 1
            if not end:
                raise ShapeError("open raw string")
            put(end, True)
        elif (lang == "js" and c == "/" and regex_opens("".join(mask))
              and (rx := REGEX_JS.match(text, i))):
            put(rx.end(), True)
        elif lang == "js" and c == "\\" and text[i + 1:i + 2] != "u":
            # Valid code holds a backslash only in a name, so this is a regex that was read as a division.
            raise ShapeError("stray backslash")
        else:
            code.append(c)
            mask.append(c)
            i += 1
    return "".join(code), "".join(mask)


C_ASSERT = C_CHECK + r"|\bfail\w*\s*\("
C_HARD = {
    "php": rf"\b(?:{PHP_ENDS}|goto|declare|__halt_compiler|endif|endwhile|endfor|endforeach|endswitch)\b|\?>",
    "js": JS_ENDS,
    "go": r"\bos\.Exit\b|\bruntime\.Goexit\b|\bsyscall\.(?:Exit|Exec|Kill)\b|\bgoto\b",
}
C_SOFT = r"\b(?:return|throw|break|continue|yield|panic)\b"
# PHPUnit counts a failed assertion as an exception, and `recover()` stops a Go panic.
C_SWALLOW = {"php": re.compile(r"\bexpectException\w*\s*\("), "go": re.compile(r"(?<![.\w])recover\s*\(")}
C_FUNC = re.compile(r"\bfunction\b|\bfunc\b|=>\s*$")


def go_condition(header):
    """`if got != 3` and `if got != 4` are one condition: the expected value may change."""
    if header.startswith("if ") and re.search(r"[!=]=", header):
        header = re.sub(r"([!=]=\s*)(?:\"(?:\\.|[^\"\\])*\"|`[^`]*`|-?\d[\w.]*)", r"\1N", header)
    return header


def shape_c(text, lang, helper=None):
    shape = Shape()
    code, mask = mask_c(text, lang)
    if lang == "php":
        # Attributes have their own rule. The open tag is no part of the first header.
        for start, end in attribute_spans(mask):
            code = code[:start] + " " * (end - start) + code[end:]
            mask = mask[:start] + " " * (end - start) + mask[end:]
        code, mask = (re.sub(r"<\?php\b", "    ;", part) for part in (code, mask))
    shape.code = code
    word = re.compile(rf"(?P<swallow>{C_SWALLOW[lang].pattern if lang == 'go' else '(?!)'})|(?P<hard>{C_HARD[lang]})|(?P<soft>{C_SOFT})|(?P<check>{C_ASSERT}{'|' + helper.pattern if helper else ''})|(?P<mark>[{{}}();\[\]\n])")
    frames, saved, start, parens = [], [], 0, 0
    for m in word.finditer(mask):
        at, mark = m.start(), m["mark"]
        if m["swallow"]:
            shape.swallows.append((tuple(frames), at))
            parens += 1
        elif m["check"]:
            prefix = squash(code[start:at])
            if re.search(r"\bfunc(?:tion)?$|\bfunc \([^)]*\)$", prefix):
                parens += 1
                continue
            # `$this->`, `self::` and the name of a mock say nothing about whether the call runs.
            prefix = re.sub(r"[$\w>:.\-]+(?:->|::|\.)$", "", prefix)
            stop = mask.find("\n" if lang == "go" else ";", at)
            if re.search(r"\.\s*(?:catch|then|finally)\s*\(", mask[at:stop if stop >= 0 else None]):
                prefix += " caught"
            shape.asserts.append((tuple(frames), prefix, at, at))
            if lang == "php" and C_SWALLOW["php"].match(mask, at):
                shape.swallows.append((tuple(frames), at))
            parens += 1
        elif m["hard"] or m["soft"]:
            if at and mask[at - 1] in "$>" or re.search(r"(?:->|::|\.)\s*$|\bfunction\s+$", mask[max(0, at - 12):at]) and not m["hard"]:
                continue
            stop = re.compile(r"[;}\n]").search(mask, at)
            text_ = squash(code[start:stop.start() if stop else None])
            shape.exits.append((m[0], text_, tuple(frames), at, bool(m["hard"])))
        elif mark == "{":
            header = squash(code[start:at])
            if lang == "go":
                header = go_condition(header)
            frames.append(Frame(header, bool(C_FUNC.search(mask[start:at].strip()))))
            saved.append(parens)
            start, parens = at + 1, 0
        elif mark == "}":
            if not frames or parens:
                raise ShapeError("unbalanced block")
            frames.pop()
            parens = saved.pop()
            start = at + 1
        elif mark in ("(", "["):
            parens += 1
        elif mark in (")", "]"):
            parens -= 1
            if parens < 0:
                raise ShapeError("unbalanced bracket")
        elif parens == 0 and mark == ("\n" if lang == "go" else ";"):
            # A Go line that ends in an operator goes on in the next one.
            if lang != "go" or not re.search(r"[&|,=+(]\s*$", mask[start:at]):
                start = at + 1
    if frames or parens:
        raise ShapeError("unbalanced block")
    return shape


# ---- Python ------------------------------------------------------------------
PY_HARD = re.compile(rf"^(?:sys\.exit|exit|quit|{PY_ENDS})$")
PY_CHECK = re.compile(r"(?:^|\.)(?:_?assert\w*|fail|expect\w*|raises)$")


def is_check(func, helper):
    """Does this Python call check something?"""
    name = ast.unparse(func)
    return bool(PY_CHECK.search(name) or helper and helper.match(name + "("))


def shape_py(text, helper=None):
    shape = Shape()
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError) as error:
        raise ShapeError(str(error)) from error
    count = 0

    def place():
        nonlocal count
        count += 1
        return count

    def expressions(node, frames, direct):
        for part in ast.walk(node):
            if isinstance(part, ast.Call):
                name = ast.unparse(part.func)
                if PY_HARD.search(name):
                    shape.exits.append((name, squash(ast.unparse(part)), frames, place(), True))
                elif is_check(part.func, helper):
                    at = place()
                    shape.asserts.append((frames, "" if part is direct else "nested in " + type(node).__name__, at, at))

    def body(nodes, frames):
        for node in nodes:
            if isinstance(node, ast.Assert):
                at = place()
                shape.asserts.append((frames, "", at, at))
                continue
            if isinstance(node, (ast.Return, ast.Raise, ast.Break, ast.Continue)):
                shape.exits.append((type(node).__name__, squash(ast.unparse(node)), frames, place(), False))
            blocks = [(name, value) for name, value in ast.iter_fields(node)
                      if isinstance(value, list) and value and isinstance(value[0], _BLOCK_NODES)]
            if not blocks:
                value = getattr(node, "value", None)
                if isinstance(value, ast.Await):
                    value = value.value
                expressions(node, frames, value if isinstance(node, ast.Expr) else None)
                continue
            func = isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            head = ast.unparse(node).split("\n")
            # The header is the text above the body, without the decorators, which have a rule.
            head = next(line for line in head if not line.startswith("@"))
            for item in getattr(node, "items", []):
                expressions(item.context_expr, frames, item.context_expr)
            if hasattr(node, "test"):
                expressions(node.test, frames, None)
            for name, value in blocks:
                inner = (*frames, Frame(head + ("" if name == "body" else " " + name), func))
                if isinstance(value[0], ast.stmt):
                    body(value, inner)
                    continue
                for part in value:
                    label = ast.unparse(part).split("\n")[0]
                    body(part.body, (*inner, Frame(label)))

    body(tree.body, ())
    return shape


# ---- shell -------------------------------------------------------------------
HEREDOC_SH = re.compile(r"<<(-?)[ \t]*(?:'([^'\n]+)'|\"([^\"\n]+)\"|\\?([\w.@%+-]+))")
SH_TOKEN = re.compile(r"\n|;;&|;;|;&|;|&&|\|\||\|&|\||&|[()]|[^\s;&|()]+")
SH_OPS = ("&&", "||", "|", "|&", "&")
SH_HARD = {"exit", "exec", "trap", "set", "shopt", "alias", "unalias", "unset", "eval", "source", ".", "kill", "enable", "builtin", "logout"}
SH_SOFT = {"return", "break", "continue"}
SH_AFTER_BLOCK = {"}", "fi", "done", "esac", "then", "do", "else", "elif"}
SH_CLOSING = ("h_done", "h_cleanup")


class ShellMask:
    """code: the text without comments and heredoc bodies. mask: strings and substitutions blank too."""

    def __init__(self, text):
        self.t = text
        self.code, self.mask = list(text), list(text)
        self.docs = []
        self.doc_spans = []
        self.hashes = set()  # where a `#` goes on with a word, so it opens no comment
        self.run(0, "")

    def blank(self, a, b):
        for i in range(a, b):
            if self.t[i] != "\n":
                self.code[i] = self.mask[i] = " "

    def hide(self, a, b):
        self.mask[a:b] = "_" * (b - a)

    def need(self, char, i):
        end = self.t.find(char, i)
        if end < 0:
            raise ShapeError("open " + char)
        return end + 1

    def double(self, i):
        t = self.t
        while i < len(t):
            if t[i] == "\\":
                i += 2
            elif t[i] == '"':
                return i + 1
            elif t[i] in "$`":
                i = self.dollar(i, True)
            else:
                i += 1
        raise ShapeError("open string")

    def dollar(self, i, quoted=False):
        t = self.t
        if t[i] == "`":
            i += 1
            while i < len(t) and t[i] != "`":
                i += 2 if t[i] == "\\" else 1
            return self.need("`", i)
        if t.startswith("$((", i):
            depth, j = 0, i + 1
            while j < len(t):
                depth += {"(": 1, ")": -1}.get(t[j], 0)
                j += 1
                if not depth:
                    if t[j - 2] == ")":
                        return j
                    break
        if t.startswith("$(", i):
            return self.run(i + 2, ")")
        if t.startswith("${", i):
            # In double quotes, a single quote still quotes in a pattern: `"${x%'}'}"`.
            quotes = not quoted or re.match(r"\$\{!?(?:\w+|[@*])(?:\[[^\]]*\])?[%#/^,]", t[i:i + 200])
            i += 2
            while i < len(t) and t[i] != "}":
                if t[i] == "\\":
                    i += 2
                elif t[i] == '"':
                    i = self.double(i + 1)
                elif quotes and t.startswith("$'", i):
                    i = quote_end(t, i + 1)
                elif quotes and t[i] == "'":
                    i = self.need("'", i + 1)
                elif t[i] in "$`":
                    i = self.dollar(i, quoted)
                else:
                    i += 1
            return self.need("}", i)
        return min(i + 2, len(t)) if re.match(r"\$[#$?!@*\-\w]", t[i:i + 2]) else i + 1

    def bodies(self, i):
        """Skip the heredoc bodies that start at i."""
        start = i
        for dash, word in self.docs:
            while True:
                end = self.t.find("\n", i)
                line = self.t[i:end if end >= 0 else None]
                self.blank(i, i + len(line))
                i += len(line) + 1
                if (line.lstrip("\t") if dash else line) == word:
                    break
                if end < 0:
                    raise ShapeError("open heredoc")
        self.docs = []
        self.doc_spans.append((start, min(i, len(self.t))))
        return min(i, len(self.t))

    def run(self, i, closer):
        t, depth, brackets, cases, word_end = self.t, 0, False, 0, -1
        # nest: the open `(` inside one word, as in `@(a|b)`. regex: 1 after `=~`, 2 inside its operand.
        nest = regex = 0
        while i < len(t):
            c = t[i]
            before = t[i - 1] if i else "\n"
            if regex == 1 and c not in " \t" and not t.startswith("\\\n", i):
                regex = 2
            elif regex == 2 and c in " \t\n" and not nest:
                regex = 0
            if c == "\\":
                if t.startswith("\\\n", i):
                    self.code[i:i + 2] = self.mask[i:i + 2] = "  "
                else:
                    self.hide(i, min(i + 2, len(t)))
                    word_end = i + 2
                i += 2
            elif c == "#" and i == word_end:
                self.hashes.add(i)
                i += 1
            elif c == "#" and (nest or regex == 2):
                self.hashes.add(i)
                i += 1
            elif c == "#" and before in " \t\n;&|()":
                end = t.find("\n", i)
                end = len(t) if end < 0 else end
                self.blank(i, end)
                i = end
            elif c == "'" or t.startswith("$'", i):
                end = quote_end(t, i + 1) if c == "$" else self.need("'", i + 1)
                self.hide(i, end)
                i = end
            elif c == '"':
                end = self.double(i + 1)
                self.hide(i, end)
                i = end
            elif c in "$`":
                end = self.dollar(i)
                self.hide(i, end)
                i = word_end = end
            elif t.startswith("((", i) and re.search(r"(?:^|[\n;&|!]|\b(?:for|if|while|until|then|do|else))\s*$", t[max(0, i - 40):i]) and (
                    m := re.compile(r"\(\((?:[^()]|\((?:[^()]|\([^()]*\))*\))*\)\)").match(t, i)):
                self.hide(i, m.end())
                i = m.end()
            elif (c == "(" and before == "=") or t.startswith(("<(", ">("), i):
                end = self.run(i + (1 if c == "(" else 2), ")")
                self.hide(i, end)
                i = word_end = end
            elif t.startswith("<<<", i):
                self.hide(i, i + 3)
                i += 3
            elif not brackets and (m := HEREDOC_SH.match(t, i)):
                self.docs.append((m[1], m[2] or m[3] or m[4]))
                self.hide(i, m.end())
                i = m.end()
            elif c == "\n" and self.docs:
                i = self.bodies(i + 1)
            elif re.match(r"[<>]&|&>|>\|", t[i:i + 2]):
                self.hide(i, i + 2)
                i += 2
            elif not brackets and re.match(r"\[\[\s", t[i:i + 3]) and before in " \t\n;&|(!":
                brackets, i = True, i + 2
            elif brackets and t.startswith("=~", i) and before in " \t\n" and t[i + 2:i + 3] in tuple(" \t\\"):
                regex, i = 1, i + 2
            elif (nest or regex == 2 or before in "?*+@" or brackets and before not in " \t\n;&|(!") and c == "(":
                nest += 1
                self.hide(i, i + 1)
                i += 1
            elif nest and c in ")|&;<>":
                nest -= c == ")"
                self.hide(i, i + 1)
                i += 1
            elif brackets and not nest and t.startswith("]]", i) and before in " \t\n":
                brackets, i = False, i + 2
            elif brackets and c in "()&|;<>\n":
                self.hide(i, i + 1)
                i += 1
            else:
                if closer:
                    word = re.compile(r"(?:case|esac)\b").match(t, i) if before in " \t\n;(" else None
                    if word:
                        cases += 1 if word[0] == "case" else -1
                        i = word.end()
                        continue
                    if c == "(":
                        depth += 1
                    elif c == ")":
                        if not depth and cases <= 0:
                            return i + 1
                        # A `)` with no `(` inside a case ends a pattern.
                        depth = max(0, depth - 1)
                i += 1
        if closer or brackets or nest or self.docs:
            raise ShapeError("open substitution")
        return i


def sh_condition(text):
    """`[ "$x" = 1 ]` and `[ "$x" = 2 ]` are one condition: the expected value may change."""
    return re.sub(r"(\s(?:=|==|!=|-eq|-ne)\s+)(?:\"[^\"$`]*\"|'[^']*'|[\w.:/-]+)(?=\s+\]|\s+-[ao]\s)", r"\1N", text)


class Stmt:
    def __init__(self):
        self.start = None
        self.parts = []  # (setter, position): what waits for the end of the statement
        self.define = None  # (name, position) of a function whose body comes next


def shape_sh(text, helper):
    shape = Shape()
    masked = ShellMask(text)
    code, mask = "".join(masked.code), "".join(masked.mask)
    shape.code, shape.docs = code, masked.doc_spans
    frames, stmts, kinds = [], [Stmt()], []
    # kinds: [kind, where it opened, frames below it, phase]
    ready, last, shut = True, "\n", False

    def finish(end):
        stmt = stmts[-1]
        for setter, at in stmt.parts:
            rest = mask[at:end]
            op = re.search(r"&&|\|\|?|&", rest)
            setter(squash(rest[op.start():]) if op else "", end)
        if stmt.define:
            shape.funcs.append((stmt.define[1], end, stmt.define[0]))
        stmts[-1] = Stmt()

    def prefix(at):
        start = stmts[-1].start
        return squash(sh_condition(code[at if start is None else start:at]))

    def section(header, func=False):
        frames.append(Frame(header, func))
        stmts.append(Stmt())

    def end_section(at):
        finish(at)
        stmts.pop()
        frames.pop()

    def opened(kind, at, func=False):
        before = prefix(at)
        if stmts[-1].start is None:
            stmts[-1].start = at
        frames.append(Frame(f"{before} {kind}".strip(), func))
        frames[-1].define, stmts[-1].define = stmts[-1].define, None
        kinds.append([kind, at, len(frames), ""])

    def closed(kind, at, end):
        if not kinds or kinds[-1][0] not in kind:
            raise ShapeError("unbalanced block")
        while len(frames) > kinds[-1][2]:
            end_section(at)
        kinds.pop()
        frame = frames.pop()

        def setter(suffix, stop):
            frame.suffix = " " + suffix if suffix else ""
            if frame.define:
                shape.funcs.append((frame.define[1], stop, frame.define[0]))
        stmts[-1].parts.append((setter, end))

    def add_assert(at):
        row = [tuple(frames), prefix(at), at, at]
        shape.asserts.append(row)

        def setter(suffix, end):
            row[1] += " " + suffix if suffix else ""
            row[3] = end
        stmts[-1].parts.append((setter, at))

    def add_exit(word, at):
        row = [word, prefix(at), tuple(frames), at, word in SH_HARD]
        shape.exits.append(row)

        def setter(_suffix, end):
            row[1] = squash(row[1] + " " + code[at:end])
        stmts[-1].parts.append((setter, at))

    skip_to = 0
    for m in SH_TOKEN.finditer(mask):
        tok, at, end = m[0], m.start(), m.end()
        if at < skip_to:
            continue
        top = kinds[-1] if kinds else None
        # `fi }` needs no `;`, because a reserved word may follow the end of a block.
        ready = ready or (shut and tok in SH_AFTER_BLOCK)
        shut = False
        if top and top[0] == "case" and top[3] == "pattern":
            if tok == "esac":
                closed(("case",), at, end)
                ready, shut = False, True
            elif tok == ")":
                section(squash(code[top[1]:at]))
                top[3], ready = "body", True
            elif tok not in ("\n", "(") and top[1] < 0:
                top[1] = at
            continue
        if tok in ("\n", ";", "&"):
            if tok == "\n" and last in SH_OPS and last != "&":
                continue
            finish(end if tok == "&" else at)
            ready, last = True, tok
            continue
        if tok in (";;", ";&", ";;&"):
            if not top or top[0] != "case":
                raise ShapeError("stray ;;")
            end_section(at)
            top[1], top[3], ready, last = -1, "pattern", True, tok
            continue
        if tok in SH_OPS:
            ready, last = True, tok
            continue
        last = tok
        if tok == ")":
            closed(("(",), at, end)
            ready, shut = False, True
            continue
        if tok == "(":
            if not ready:
                raise ShapeError("stray (")
            opened("(", at)
            section("")
            continue
        if not ready:
            if top and top[0] == "case" and not top[3] and tok == "in":
                frames[-1].header = squash(frames[-1].header + " " + code[top[1]:end])
                top[1], top[3] = -1, "pattern"
            continue
        if tok in ("if", "while", "until", "for", "select", "case"):
            opened(tok, at)
            if tok != "case":
                section("")
            ready = tok in ("if", "while", "until")
        elif tok in ("then", "do", "else", "elif"):
            if not top or top[0] not in (("if",) if tok not in ("do",) else ("while", "until", "for", "select")):
                raise ShapeError("stray " + tok)
            end_section(at)
            header = squash(code[top[1]:at]) if tok in ("then", "do") else tok
            if tok == "then":
                header = sh_condition(header)
            if tok == "then" and top[3]:
                header = "elif " + header
            if tok == "elif":
                top[1], top[3] = at, "elif"
            section(header)
        elif tok == "fi":
            closed(("if",), at, end)
            ready, shut = False, True
        elif tok == "done":
            closed(("while", "until", "for", "select"), at, end)
            ready, shut = False, True
        elif tok == "esac":
            closed(("case",), at, end)
            ready, shut = False, True
        elif tok == "{":
            begun = at if stmts[-1].start is None else stmts[-1].start
            opened("{", at, bool(re.search(r"\(\s*\)\s*$|^function\s", code[begun:at])))
            section("")
        elif tok == "}":
            closed(("{",), at, end)
            ready, shut = False, True
        else:
            if stmts[-1].start is None:
                stmts[-1].start = at
            named = re.compile(SH_NAMED).match(mask, at)
            if named:
                shape.defs[named[1] or named[2]] += 1
                stmts[-1].define = (named[1] or named[2], at)
                skip_to = named.end()
                # Nothing but the body follows, on this line or the next.
                last = "&&"
                continue
            if re.match(r"[A-Za-z_]\w*(?:\[[^\]]*\])?\+?=", tok) or tok in ("!", "time", "command"):
                continue
            if helper.fullmatch(tok):
                add_assert(at)
            elif tok in SH_HARD or tok in SH_SOFT:
                add_exit(tok, at)
            ready = False
    finish(len(code))
    if kinds:
        raise ShapeError("unbalanced block")
    return shape


# ---- markers -----------------------------------------------------------------
def attribute_spans(mask):
    out, i = [], 0
    while (i := mask.find("#[", i)) >= 0:
        depth, j = 0, i + 1
        while j < len(mask):
            depth += {"[": 1, "]": -1}.get(mask[j], 0)
            j += 1
            if not depth:
                break
        if depth:
            raise ShapeError("open attribute")
        out.append((i, j))
        i = j
    return out


# These say how a test runs or what it covers. None of them can stop it.
PHP_NEUTRAL = {"AllowMockObjectsWithoutExpectations", "RunInSeparateProcess", "RunTestsInSeparateProcesses", "RunClassInSeparateProcess",
               "PreserveGlobalState", "BackupGlobals", "BackupStaticProperties", "CoversClass", "CoversMethod", "UsesClass", "TestDox", "Override"}
PHP_ADDS = {"Test", "DataProvider", "DataProviderExternal", "TestWith"}


def php_marks(text):
    """Counter of (where, attribute name, attribute text)."""
    code, mask = mask_c(text, "php")
    out = Counter()
    for start, end in attribute_spans(mask):
        owner = re.compile(r"\b(?:function|class|trait|enum|interface)\s+(\w+)").search(mask, end)
        depth, cut, inner = 0, start + 2, range(start + 2, end)
        for i in inner:
            depth += {"(": 1, "[": 1, ")": -1, "]": -1}.get(mask[i], 0)
            if (mask[i] == "," and not depth) or i == end - 1:
                name = re.match(r"\s*([\w\\]+)", mask[cut:i])
                if name:
                    out[(owner[1] if owner else "", name[1].split("\\")[-1], squash(code[cut:i]))] += 1
                cut = i + 1
    for line in text.split("\n"):
        if re.search(r"^\s*(?:/\*\*|\*)\s*@(?:group|requires|depends|large|medium|small|ticket|coversNothing|doesNotPerformAssertions)\b", line):
            out[("", "annotation", line.strip())] += 1
        # `use ...\Group as Test` would give a marker a harmless name.
        if re.search(r"^\s*use\s+.*\\Attributes\b.*\sas\s", line):
            out[("", "alias", line.strip())] += 1
    return out


PY_NEUTRAL = re.compile(r"^(?:pytest\.fixture|staticmethod|classmethod|property|(?:mock\.|unittest\.mock\.)?patch(?:\.\w+)*|(?:contextlib\.)?contextmanager)\b")
PY_COLLECT = re.compile(r"\b(?:pytestmark|__test__|collect_ignore\w*|load_tests|pytest_(?:collection\w*|ignore_collect|runtest\w*|pycollect\w*))\b")


def py_marks(text):
    out = Counter()
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError) as error:
        raise ShapeError(str(error)) from error
    for node in ast.walk(tree):
        for item in getattr(node, "decorator_list", []):
            mark = squash(ast.unparse(item))
            out[(node.name, "neutral" if PY_NEUTRAL.search(mark) else "mark", mark)] += 1
    for line in text.split("\n"):
        if PY_COLLECT.search(line.split("#")[0]):
            out[("", "mark", line.strip())] += 1
    return out


JS_MARK = re.compile(
    rf"\.\s*{JS_WORDS}\b|\bx(?:it|test|describe)\b|\bf(?:it|describe)\b|\b{JS_WORDS}\s*:|\{{[^{{}}]*\b{JS_WORDS}\b[^{{}}]*\}}\s*="
    # A retried test may fail and still pass.
    r"|\bretr(?:y|ies)\s*:")
JS_INDEX = re.compile(rf"\[\s*['\"`]{JS_WORDS}['\"`]\s*\]")
GO_MARK = re.compile(r"\.\s*Skip(?:Now|f)?\b|\btesting\.Short\b")
GO_BUILD = re.compile(r"^\s*//\s*(?:go:build|\+build)\b")


def line_marks(path, text):
    out = Counter()
    lang = "go" if path.endswith(".go") else "js"
    code, mask = mask_c(text, lang)
    for line, masked in zip(code.split("\n"), mask.split("\n")):
        if (GO_MARK if lang == "go" else JS_MARK).search(masked) or (lang == "js" and JS_INDEX.search(line)):
            out[("", "mark", squash(line))] += 1
    return out


def build_lines(lines):
    return Counter(squash(line) for line in lines if GO_BUILD.search(line))


# What lets one test file end or empty the run of the others: Go starts a package at TestMain,
# pytest reads conftest.py, and an exit ends the whole PHPUnit process.
STOPS = {
    ".go": re.compile(r"\bfunc\s+(?:TestMain|init)\s*\(|" + C_HARD["go"]),
    ".php": re.compile(rf"(?<![$>:\w])(?:{PHP_ENDS})\b(?!\s*:)"),
    ".py": re.compile(PY_COLLECT.pattern + rf"|\b(?:{PY_ENDS})\b"),
}


def stops_others(path, old, new):
    """True when the change adds a line that can end or empty the run of other test files."""
    ext = path[path.rfind("."):]
    if ext not in STOPS:
        return False
    sides = []
    for text in (old, new):
        try:
            code = text if ext == ".py" else mask_c(text, ext[1:])[1]
        except ShapeError:
            return True
        lines = (line.split("#")[0] if ext == ".py" else line for line in code.split("\n"))
        sides.append(Counter(squash(line) for line in lines if STOPS[ext].search(line)))
    return bool(sides[1] - sides[0])


# ---- what a new test file does to the others ----------------------------------
# PHPUnit, pytest, Go and Playwright run many test files in one process. So a new file may
# hold its own tests, and nothing that replaces a name or a value the other files use. Reading
# such a value is fine. A write is refused when it goes to a superglobal, a `global` name, a static
# property that the file does not declare, an imported module or a package variable.
PHP_HEAD = r"(?:\s*<\?php\b)?(?:\s*(?:declare\s*\([^)]*\)|namespace\s+[\w\\]+|use\s[^;{}]+(?:\{[^{}]*\})?)\s*;)*\s*"
PHP_REACH = re.compile(
    r"(?<![$>:\w])(?:eval|class_alias|define|putenv|ini_(?:set|alter|restore)|set_(?:error|exception)_handler|chdir|setlocale|uopz_\w+|runkit7?_\w+|set_include_path|date_default_timezone_set|spl_autoload_\w+|stream_wrapper_\w+)\s*\("
    r"|(?<![$>:\w])(?:error_reporting|mb_internal_encoding)\s*\(\s*[^\s)]"
    r"|(?<![$>:\w])(?:include|require)(?:_once)?\b"
    # Reflection writes a static property with no `::$` in sight.
    r"|\bsetStaticPropertyValue\s*\(|->\s*setValue\s*\(\s*null\s*,", re.I)
# A function or a class inside a method exists for every file once the method runs.
PHP_NESTED = re.compile(
    r"(?<!public )(?<!private )(?<!protected )(?<!static )(?<!final )\bfunction\s+&?\w+\s*\("
    r"|(?<![$>:\w])(?:class|interface|trait|enum)\s+(?!extends\b|implements\b)\w+[^;(){}]*\{")
JS_REACH = re.compile(
    rf"\b(?:globalThis|global)\b|{JS_ENDS}|\bprocess\s*(?:\.|\?\.)\s*chdir\b|\bmock\s*\.\s*module\s*\(")
JS_SHARED = {"process", "Date", "Math", "JSON", "Object", "Array", "String", "Number", "Boolean", "Function", "Promise", "RegExp", "Map", "Set",
             "Symbol", "Reflect", "Error", "Intl", "URL", "Buffer", "console", "performance", "crypto", "fetch", "setTimeout", "setInterval",
             "expect", "test", "it", "describe", "vi"}
JS_NAME = r"[A-Za-z_$][\w$]*"
JS_IMPORT = re.compile(r"\bimport\s+(?!\()([^;]*?)\bfrom\b")
JS_REQUIRE = re.compile(rf"\b(?:const|let|var)\s+({JS_NAME}|\{{[^{{}}]*\}})\s*=\s*(?:await\s+import|require)\s*\(")
JS_ALIAS = re.compile(rf"\b(?:const|let|var)\s+({JS_NAME})\s*(?::[^=;]*)?=\s*(\(*\s*{JS_NAME})(?=\s*[;.\n)\[]|\s+as\b)")
JS_UNPACK = re.compile(rf"\b(?:const|let|var)\s*\{{([^{{}}]*)\}}\s*=\s*({JS_NAME})")
JS_SETTER = re.compile(
    r"\b(?:Object\s*\.\s*(?:assign|definePropert(?:y|ies)|setPrototypeOf|freeze)|Reflect\s*\.\s*(?:set|defineProperty|deleteProperty|setPrototypeOf))\s*\(\s*\(*\s*")
GO_PURE = r"(?:append|byte|len|make|max|min|new|rune|string|u?int\d*|float\d+|errors\.New|fmt\.(?:Errorf|Sprintf)|regexp\.MustCompile|time\.(?:Date|Duration|Unix)|func)"
GO_REACH = re.compile(rf"\}}\s*\(|(?<![\w.])(?!{GO_PURE}\s*\()[\w.]+\(")
# `t.Setenv` and `t.Chdir` put the old value back. These do not.
GO_SETTER = re.compile(
    r"\bos\.(?:Setenv|Unsetenv|Clearenv|Chdir)\b|\bflag\.Set\b|\b(?:log|slog)\.Set\w+|\bhttp\.Handle(?:Func)?\b|\brand\.Seed\b|\bdebug\.Set\w+")
GO_NAMES = r"\w+(?:\s*,\s*\w+)*"
GO_WRITE = r"\s*(?:,[^=;:\n{}!<>]*)?(?:<<|>>|&\^|[-+*/%&|^])?=(?!=)|\s*(?:\+\+|--)"

ASSIGN = r"\s*(?:\*\*|\?\?|\|\||&&|<<|>>>?|[-+*/.%&|^])?=(?![=>])|\s*(?:\+\+|--)"
PAIRS = {"(": ")", "[": "]", "{": "}"}


def before_of(mask, at):
    """The text just before this place. A short piece keeps a long file quick."""
    return mask[max(0, at - 400):at]


def close_of(mask, at):
    """The place after the bracket that closes the one at this place."""
    depth = 0
    for i in range(at, len(mask)):
        depth += {"(": 1, "[": 1, "{": 1, ")": -1, "]": -1, "}": -1}.get(mask[i], 0)
        if not depth:
            return i + 1
    raise ShapeError("open bracket")


def reach_of(mask, start, end, step):
    """(start, end) of the whole expression that begins with this name: its properties, its
    indexes, its calls, and the brackets and casts around it."""
    while True:
        if found := step.match(mask, end):
            end = found.end()
            if mask[end - 1] in PAIRS:
                end = close_of(mask, end - 1)
            continue
        close = re.compile(r"\s*(?:!\s*)?(?:(?:as|satisfies)\s+[^()=;]*)?\)").match(mask, end)
        before = re.search(r"(?<![\w$\])])\s*(\()\s*(?:<[^<>()]*>\s*)?$", before_of(mask, start))
        # `foo (x)` and `if (x)` keep their bracket.
        if not close or not before or re.search(r"[\w$\])]\s*$", before.string[:before.start(1)]):
            return start, end
        start, end = start - len(before.string) + before.start(1), close.end()


def is_unpacked(mask, start, words):
    """True inside `[$a, $b] = ...`, `list($a) = ...`, `unset($a)` or `foreach (... as [$a])`."""
    depth, i = 0, start - 1
    # A default value or a sum in there is only read.
    if re.search(r"(?:=|[?+*/%<!-]|(?<!=)>)\s*$", before_of(mask, start)):
        return False
    while i >= 0:
        char = mask[i]
        if char in ")]}":
            depth += 1
        elif char in "([{":
            if depth:
                depth -= 1
            else:
                before = before_of(mask, i)
                if char == "{" and "unset" in words:
                    return False
                if char == "(" and not re.search(rf"(?<![$>:\w])(?:{words})\s*$", before, re.I):
                    return False
                if char == "(" and re.search(r"\bunset\s*$", before, re.I):
                    return True
                # `$row[$key] = 1` reads the key.
                if char == "[" and re.search(r"[\w$\])}]\s*$", before) and not re.search(r"\b(?:as|return|const|let|var|of)\s*$", before):
                    return False
                if re.match(r"\s*=(?![=>])|\s+(?:of|in)\b", mask[close_of(mask, i):]):
                    return True
                # In TypeScript `as {` starts a type.
                if "list" in words and re.search(r"\bas\s+(?:[^()]*=>\s*)?$", before):
                    return True
        elif char == ";" and not depth:
            return False
        i -= 1
    return False


PHP_SUPER = r"\$(?:GLOBALS|_SERVER|_GET|_POST|_REQUEST|_COOKIE|_SESSION|_ENV|_FILES)\b"
PHP_STEP = re.compile(r"\s*(?:\?->|->)\s*\$?\w+|\s*(?:\?->|->)\s*\{|\s*::\s*\$?\w+|\s*[\[(]")
PHP_STATIC = re.compile(r"(?:(?<![\w\\$])([\w\\]+)|(\$\w+|[)\]}_]))\s*::\s*\$(?:(\w+)|(?=[${]))")
# Built-in functions that write to an argument, and which one.
PHP_BY_REF = {
    **dict.fromkeys(("array_push", "array_pop", "array_shift", "array_unshift", "array_splice", "array_walk", "array_walk_recursive", "array_multisort",
                     "sort", "rsort", "usort", "uasort", "uksort", "asort", "arsort", "ksort", "krsort", "natsort", "natcasesort", "shuffle", "settype"), 0),
    "parse_str": 1, "preg_match": 2, "preg_match_all": 2, "exec": 1, "str_replace": 3, "preg_replace": 4, "preg_replace_callback": 4}


def php_by_ref(mask, start):
    """True when the expression that starts here is the argument a built-in function writes to."""
    depth, commas = 0, 0
    for i in range(start - 1, -1, -1):
        char = mask[i]
        if char in ")]}":
            depth += 1
        elif char in "([{":
            if depth:
                depth -= 1
                continue
            name = re.search(r"(?<![$>:\w])(\w+)\s*$", mask[:i])
            return char == "(" and bool(name) and PHP_BY_REF.get(name[1].lower()) == commas
        elif not depth and char == ",":
            commas += 1
        elif not depth and char == ";":
            return False
    return False


def php_writes(mask, start, end):
    """True when the code writes to the variable at this place."""
    start, end = reach_of(mask, start, end, PHP_STEP)
    before = before_of(mask, start)
    return bool(
        re.compile(ASSIGN).match(mask, end) or re.search(r"(?:\+\+|--)\s*$", before)
        # `=& $x`, `[&$x]` and `foo(&$x)` hand out the variable itself. `$a & $x` reads it.
        or re.search(r"(?:[=(,\[{?:]|=>|\b(?:return|as))\s*&\s*$", before)
        or re.search(r"\bas\s+(?:[^();]*=>\s*)?$", before)
        or re.compile(r"\s+as\s+(?:\$\w+\s*=>\s*)?(?:&|\[[^\]]*&)").match(mask, end)
        or is_unpacked(mask, start, "list|array|unset") or php_by_ref(mask, start))


def php_classes(mask):
    """(start, end, static properties) of each class body in the file."""
    out = []
    for head in re.finditer(r"(?<![$>:\w])class\b[^;{}]*\{", mask, re.I):
        end = close_of(mask, head.end() - 1)
        depth, flat = 0, []
        for char in mask[head.end():end - 1]:
            depth -= char == "}"
            flat.append(";" if char == "}" and not depth else " " if depth or char == "{" else char)
            depth += char == "{"
        rows = [row for row in "".join(flat).split(";") if re.search(r"\bstatic\b", row, re.I) and not re.search(r"\bfunction\b", row, re.I)]
        out.append((head.start(), end, {name for row in rows for name in re.findall(r"\$(\w+)", row)}))
    return out


def php_writes_shared(mask, name):
    shared = set()
    for names in re.findall(r"(?<![$>:\w])global\s+([^;]*);", mask, re.I):
        # `global $$name` can be any variable.
        if re.search(r"\$\s*[${]", names):
            return True
        shared |= set(re.findall(r"\$(\w+)", names))
    names = "|".join([PHP_SUPER, *(rf"\${re.escape(item)}\b" for item in sorted(shared))])
    if any(php_writes(mask, found.start(), found.end()) for found in re.finditer(rf"(?<!::)(?<!\$)(?:{names})", mask)):
        return True
    classes = php_classes(mask)
    # A bound closure gives `self` another meaning.
    bound = re.search(r"\bClosure\s*::\s*bind\b|->\s*(?:bindTo|call)\s*\(", mask, re.I)
    for found in PHP_STATIC.finditer(mask):
        inside = [item for item in classes if item[0] < found.start() < item[1]]
        own = max(inside)[2] if inside else set()
        owner = (found[1] or found[2]).lower()
        if owner == name.lower() and classes:
            own = classes[0][2]
        elif owner not in ("self", "static", "$this") or bound:
            own = set()
        # `self::$$name` has no name to look up.
        if found[3] not in own and php_writes(mask, found.start(), found.end() if found[3] else reach_name(mask, found.end())):
            return True
    return False


def reach_name(mask, at):
    """The end of the `$name` or `{expression}` that names a property."""
    return close_of(mask, at) if mask[at] == "{" else re.compile(r"\$+\w*").match(mask, at).end()


def php_reaches(path, text):
    mask = mask_c(text, "php")[1]
    name = re.escape(path.rsplit("/", 1)[-1][:-len(".php")])
    head = re.match(rf"{PHP_HEAD}(?:#\[(?:[^\[\]]|\[[^\[\]]*\])*\]\s*)*(?:(?:final|abstract|readonly)\s+)*class\s+{name}\b[^{{}}]*\{{", mask)
    if not head:
        return True
    depth, at = 1, head.end()
    while at < len(mask) and depth:
        depth += {"{": 1, "}": -1}.get(mask[at], 0)
        at += 1
    body = re.sub(r"\s+", " ", mask[head.end():at])
    if depth or mask[at:].strip():
        return True
    # A method of the class itself needs no keyword before `function`.
    level, flat = 0, []
    for char in body:
        level -= char == "}"
        flat.append(char if level else " ")
        level += char == "{"
    return bool(PHP_REACH.search(body) or PHP_NESTED.search("".join(flat)) or php_writes_shared(mask, path.rsplit("/", 1)[-1][:-len(".php")]))


PY_SETTER = re.compile(r"^(?:os\.(?:chdir|putenv|unsetenv|umask)|(?:importlib\.)?reload|locale\.setlocale|socket\.setdefaulttimeout)$")
PY_MUTATES = {"append", "extend", "insert", "update", "pop", "popitem", "clear", "remove", "setdefault", "add", "discard", "sort", "reverse",
              "appendleft", "__setitem__", "__delitem__", "__setattr__"}


def py_reaches(text):
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError):
        return True
    modules, values = {"builtins", "__builtins__"}, set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            names = {(name.asname or name.name).split(".")[0] for name in node.names}
            modules |= names
            values |= names if isinstance(node, ast.ImportFrom) else set()

    def root(node):
        while isinstance(node, (ast.Attribute, ast.Subscript, ast.Call)):
            if isinstance(node, ast.Call) and node.args and ast.unparse(node.func) in ("vars", "getattr"):
                node = node.args[0]
            else:
                node = node.func if isinstance(node, ast.Call) else node.value
        return node.id if isinstance(node, ast.Name) else ""

    def writes(node):
        targets = getattr(node, "targets", None) or [getattr(node, "target", None)]
        targets = [part for item in targets if item is not None for part in ast.walk(item)]
        return [part for part in targets if isinstance(part, (ast.Attribute, ast.Subscript)) and isinstance(part.ctx, (ast.Store, ast.Del))]

    def is_shared(node):
        """True for `vote.ROWS`, and for `ROWS` after `from vote import ROWS`. What a call returns is new."""
        if isinstance(node, ast.Name):
            return node.id in values
        steps = [part for part in ast.walk(node) if isinstance(part, ast.Call) and ast.unparse(part.func) not in ("vars", "getattr")]
        return isinstance(node, (ast.Attribute, ast.Subscript, ast.Call)) and not steps and root(node) in modules

    # `rows = vote.ROWS` is a second name for the same list.
    for node in ast.walk(tree):
        if isinstance(node, (ast.Assign, ast.AnnAssign, ast.NamedExpr)) and node.value and (
                is_shared(node.value) or isinstance(node.value, ast.Name) and node.value.id in modules):
            names = {part.id for item in getattr(node, "targets", None) or [node.target] for part in ast.walk(item)
                     if isinstance(part, ast.Name) and isinstance(part.ctx, ast.Store)}
            modules |= names
            values |= names if is_shared(node.value) else set()
    # A write to an imported module outlives the test that made it.
    for node in ast.walk(tree):
        if isinstance(node, (ast.Attribute, ast.Subscript)) and isinstance(node.ctx, (ast.Store, ast.Del)) and root(node) in modules:
            return True
        if isinstance(node, ast.Call):
            called = ast.unparse(node.func)
            if called in ("exec", "eval", "globals", "__import__") or PY_SETTER.search(called):
                return True
            if (isinstance(node.func, ast.Attribute) and node.func.attr in PY_MUTATES and is_shared(node.func.value)
                    # A list's own `clear` takes nothing, so `marker.clear(path)` is a plain function.
                    and not (node.func.attr == "clear" and node.args)
                    and called not in ("sys.path.insert", "sys.path.append")):
                return True
            if called in ("setattr", "delattr") and (not node.args or root(node.args[0]) in modules):
                return True

    # These lines run while pytest imports the file.
    def runs(body):
        for node in body:
            if isinstance(node, ast.ClassDef):
                yield from runs(node.body)
            elif isinstance(node, (ast.If, ast.Try, ast.With, ast.For, ast.While)):
                if isinstance(node, ast.If) and ast.unparse(node.test) == "__name__ == '__main__'":
                    continue
                for part in ("body", "orelse", "finalbody"):
                    yield from runs(getattr(node, part, []))
                for handler in getattr(node, "handlers", []):
                    yield from runs(handler.body)
            else:
                yield node

    for node in runs(tree.body):
        if writes(node):
            return True
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call) and ast.unparse(node.value.func) not in ("sys.path.insert", "sys.path.append"):
            return True
    return False


GO_STEP = re.compile(r"\.\s*(?:\w+|\()|\[|\(")


def go_names(text):
    """The names that this Go code declares."""
    out = set()
    for names in re.findall(rf"({GO_NAMES})\s*:=|\b(?:var|const|type|func)\s+({GO_NAMES})", text):
        out |= set(re.findall(r"\w+", " ".join(names)))
    for group in re.finditer(r"\b(?:var|const|type)\s*\(", text):
        for line in text[group.end():close_of(text, group.end() - 1)].split("\n"):
            if found := re.match(rf"\s*({GO_NAMES})", line):
                out |= set(re.findall(r"\w+", found[1]))
    for func in re.finditer(r"\bfunc\b", text):
        at = func.end()
        # The receiver, the parameters and the named results.
        while found := re.compile(r"\s*\w*\s*(?:\[[^\]]*\])?\s*\(").match(text, at):
            at = close_of(text, found.end() - 1)
            for part in text[found.end():at - 1].split(","):
                if name := re.fullmatch(r"\s*(\w+)(?:\s+.+)?\s*", part, re.S):
                    out.add(name[1])
    return out


def go_writes_shared(mask):
    """True when a function writes to a name that this file does not declare. That is a variable of
    the package or of an imported one, and every test in the package shares it."""
    blocks = []
    for head in re.finditer(r"^func\b", mask, re.M):
        i = head.end()
        while i < len(mask) and mask[i] != "\n":
            if mask[i] == "{" and not re.search(r"\b(?:interface|struct)\s*$", before_of(mask, i)):
                blocks.append((head.start(), i, close_of(mask, i)))
                break
            i = close_of(mask, i) if mask[i] in PAIRS else i + 1
    package = mask
    for start, _, end in blocks:
        package = package[:start] + "".join(c if c == "\n" else " " for c in package[start:end]) + package[end:]
    known = go_names(package)
    parts = [(mask[opens:end], go_names(mask[start:end])) for start, opens, end in blocks]
    for body, names in [*parts, (package, set())]:
        own = known | names | {"_"}
        for found in re.finditer(r"(?<![\w.])[A-Za-z_]\w*", body):
            if found[0] in own:
                continue
            first, last = reach_of(body, found.start(), found.end(), GO_STEP)
            before = before_of(body, first)
            if re.search(r"\b(?:delete|clear|copy)\s*\(\s*$", before) or (
                    re.search(r"(?:[=(,\[{:]|\breturn)\s*&\s*$", before) and not re.match(r"\s*\{", body[last:])):
                return True
            # `if`, `for` and the other words can stand where a name can.
            if re.match(GO_WRITE, body[last:]) and re.search(r"(?:[;{}\n,:]|\b(?:if|for|switch|else))[ \t*(]*$", before):
                return True
    return False


def go_reaches(text):
    mask = mask_c(text, "go")[1]
    if GO_SETTER.search(mask) or go_writes_shared(mask):
        return True
    depth, top = 0, []
    # Only the package level: what is inside a body runs with its own test.
    for line in mask.split("\n"):
        if depth or re.match(r"var\b", line):
            top.append((line, depth))
        depth += sum(line.count(char) for char in "{(") - sum(line.count(char) for char in "})")
    inside = False
    for line, level in top:
        if not level:
            inside = True
        if inside and GO_REACH.search(line):
            return True
        if not level and line.count("{") + line.count("(") <= line.count("}") + line.count(")"):
            inside = False
        elif level and re.match(r"[)}]", line):
            inside = False
    return False


JS_STEP = re.compile(rf"\s*!?\s*(?:\?\.|\.)\s*(?:{JS_NAME}|[\[(])|\s*!?\s*[\[(]")


def js_reaches(text):
    mask = mask_c(text, "js")[1]
    if JS_REACH.search(mask):
        return True
    shared = set(JS_SHARED)
    for names in JS_IMPORT.findall(mask) + JS_REQUIRE.findall(mask):
        # `a as b` binds b.
        shared |= set(re.findall(rf"({JS_NAME})\s*(?=[,}}]|$)", names.strip()))
    # `const env = process.env` is a second name for the same object. Two rounds follow a name of a name.
    for _ in range(2):
        shared |= {name for name, source in JS_ALIAS.findall(mask) if source.strip("( ") in shared - {"expect", "test", "it", "describe", "vi"}
                   and is_plain(mask, name)}
        for names, source in JS_UNPACK.findall(mask):
            if source in shared:
                shared |= set(re.findall(rf"({JS_NAME})\s*(?=[,}}]|$)", names.strip()))
    for found in re.finditer(JS_NAME, mask):
        if found[0] not in shared:
            continue
        start, end = reach_of(mask, found.start(), found.end(), JS_STEP)
        before = before_of(mask, found.start())
        # `row.Date` and `const Date` are other names, and `: Date =` is a type.
        if re.search(r"[\w$.]\s*$", before) and not re.search(
                r"(?:\.\.\.|\b(?:delete|return|await|typeof|void|of|in|else|do))\s*$|\n\s*$", before):
            continue
        if re.search(r"[:|&]\s*$", before) and not re.search(r"\b(?:case\s[^:;{}\n]*|default)\s*:\s*$", before) and not is_unpacked(mask, start, "for"):
            continue
        # A second name for a value may get another value. Only what it holds is shared.
        if end == found.end() and found[0] not in JS_SHARED:
            continue
        before = before_of(mask, start)
        if re.search(r"(?:\+\+|--|\bdelete)\s*$", before) or re.compile(ASSIGN).match(mask, end) or is_unpacked(mask, start, "for"):
            return True
        if re.search(r"\bfor\s*(?:await\s*)?\(\s*$", before) and re.compile(r"\s+(?:of|in)\b").match(mask, end):
            return True
    # `Object.assign(process.env, ...)` and its like write to their first argument.
    for found in JS_SETTER.finditer(mask):
        name = re.compile(JS_NAME).match(mask, found.end())
        if name and name[0] in shared:
            return True
    return False


def is_plain(mask, name):
    """True when the name stands for a shared object itself. What a call returned is new."""
    found = re.search(rf"\b(?:const|let|var)\s+{re.escape(name)}\s*(?::[^=;]*)?=([^;\n]*)", mask)
    return bool(found) and not re.search(r"[\w$\])]\s*\(", found[1])


def reaches_others(path, text):
    """True when a new test file can change what the tests in other files see."""
    try:
        if path.endswith(".php"):
            return php_reaches(path, text)
        if path.endswith(".py"):
            return py_reaches(text)
        if path.endswith(".go"):
            return go_reaches(text)
        return path.endswith(JS_EXT) and js_reaches(text)
    except ShapeError:
        return True


def marks_changed(path, old, new):
    if path.endswith(".php"):
        before, after = php_marks(old), php_marks(new)
        adds, neutral = PHP_ADDS | PHP_NEUTRAL, PHP_NEUTRAL
    elif path.endswith(".py"):
        before, after = py_marks(old), py_marks(new)
        adds = neutral = {"neutral"}
    elif path.endswith((".go", *JS_EXT)):
        return bool(line_marks(path, new) - line_marks(path, old))
    else:
        return False
    # A marker on a new test takes nothing away from the old ones.
    known = lambda owner: not owner or re.search(rf"\b{re.escape(owner)}\b", old)
    return (any(name not in adds and known(owner) for owner, name, _ in after - before)
            or any(name not in neutral for _, name, _ in before - after))


# ---- compare -----------------------------------------------------------------
def shape_of(path, text, helper):
    if not path.endswith(CODE_EXT) and language(path, text.split("\n", 1)[0]) != "sh":
        raise ShapeError("no rule reads this kind of file")
    if path.endswith(".php"):
        return shape_c(text, "php", helper)
    if path.endswith(".go"):
        return shape_c(text, "go", helper)
    if path.endswith(JS_EXT):
        return shape_c(text, "js", helper)
    if path.endswith(".py"):
        return shape_py(text, helper)
    return shape_sh(text, helper)


# ---- checks behind a helper ----------------------------------------------------
# `checkPage(page)` and `$this->verifyRow($row)` check something wherever they are defined.
NAMED_CHECK = r"_?(?:check|verify)(?:_|[A-Z])\w*"
# `box.check()` and `subprocess.check_output()` belong to something else, so a receiver must be the test itself.
OWN_CALL = r"(?:(?<=\$this->)|(?<=self::)|(?<=static::)|(?<=\bthis\.)|(?<=\bself\.)|(?<=\bcls\.)|(?<!->)(?<!::)(?<![\w$.]))"
C_NAME = re.compile(r"\bfunction\s+&?(\w+)|\bfunc\s+(?:\([^)]*\)\s*)?(\w+)|\b(?:const|let|var)\s+([\w$]+)\b[^=]*=|([\w$]+)\s*:?=(?!>)")
JS_METHOD = re.compile(r"(?:(?:async|static|public|private|protected)\s+)*(?!(?:if|for|while|switch|catch|with|test|it|describe)\b)(\w+)\s*\([^'\"]*\)(?:\s*:.*)?")


def call_re(names):
    """Matches a call of one of these names, up to the bracket."""
    own = "|".join([NAMED_CHECK, *map(re.escape, sorted(names))])
    return re.compile(rf"{OWN_CALL}(?<!\bfunction )(?<!\bfunc )(?<!\bdef )(?:{own})\s*\(")


def checkers(path, text, helper):
    """The functions of this file with an assertion in their body."""
    names = set()
    if path.endswith(".py"):
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and any(
                    isinstance(part, ast.Assert) or isinstance(part, ast.Call) and is_check(part.func, helper) for part in ast.walk(node)):
                names.add(node.name)
    else:
        for frames, prefix, _, _ in shape_of(path, text, helper).asserts:
            # `const isVote = (x) => expect(x).toBe(1)` has no block.
            headers = [frame.header for frame in frames if frame.func] + [prefix] * ("=>" in prefix)
            names |= {next(filter(None, m.groups())) for header in headers if (m := C_NAME.search(header))}
            if path.endswith(JS_EXT):
                names |= {m[1] for frame in frames if (m := JS_METHOD.fullmatch(frame.header))}
    return {name for name in names if not re.match(r"[Tt]est", name)}


def helper_calls(path, *sides):
    """Matches a call that checks something through a helper. A helper of either side counts on
    both, so dropping it with its calls hides nothing. compare() reports a side it cannot read."""
    names = set()
    while True:
        helper, size = call_re(names), len(names)
        for text in sides:
            try:
                names |= checkers(path, text, helper)
            except (ShapeError, SyntaxError, ValueError, RecursionError, IndexError):
                pass
        if len(names) == size:
            return helper


def contexts(shape):
    return Counter((path_text(frames), prefix) for frames, prefix, _, _ in shape.asserts)


def exit_table(shape, only=None):
    """{(blocks, statement): [assertions above it, ...]} of the exits `only` picks."""
    out = {}
    for row in shape.exits:
        word, statement, frames, at, hard = row
        scope = [] if hard else scope_of(frames)
        inside = [a[2] for a in shape.asserts if list(a[0][:len(scope)]) == list(scope)]
        if only and not only(row, inside):
            continue
        out.setdefault((path_text(frames), word, statement), []).append(sum(a < at for a in inside))
    return out


def exits_added(old, new):
    """An exit is new when no old one with the same text has as few assertions above it."""
    known = {path_text(scope_of(frames)) for frames, _, _, _ in old.asserts}
    known |= {path_text(scope_of(row[2])) for row in old.exits}

    def matters(row, inside):
        word, statement, frames, at, hard = row
        if hard:
            # A shell harness that ends with a failure hides nothing.
            return not re.search(r"(?:^|\s)exit [1-9]\d*$", statement)
        return any(a > at for a in inside) and path_text(scope_of(frames)) in known | {()}

    before = exit_table(old)
    for key, places in exit_table(new, matters).items():
        have = sorted(before.get(key, []))
        if len(places) > len(have) or any(a < b for a, b in zip(sorted(places), have)):
            return True
    return False


def swallows_added(path, old, new):
    """An expected exception is new when its function was there without one, or with one further
    down. In a function that is no test, such as setUp(), it covers every test of the file."""
    if path.endswith(".go"):
        return len(new.swallows) > len(old.swallows)

    def first(shape):
        out = {}
        for frames, at in shape.swallows:
            scope = path_text(scope_of(frames))
            above = sum(a[2] < at for a in shape.asserts if path_text(scope_of(a[0])) == scope)
            out[scope] = min(above, out.get(scope, above))
        return out

    before = first(old)
    for scope, above in first(new).items():
        fresh = scope and re.search(r"\bfunction\s+test", scope[-1]) and scope[-1] not in squash(old.code)
        if not fresh and above < before.get(scope, above + 1):
            return True
    return False


def code_after(shape):
    """The lines below the last assertion: what turns the counts into an exit status."""
    end = max((a[3] for a in shape.asserts if not shape.code.startswith(SH_CLOSING, a[2])), default=0)
    return [squash(line) for line in shape.code[end:].split("\n") if line.strip(" \t;")]


def tail_changed(old, new):
    """A list of cases such as `cases=(a b)` may grow. Everything else below the assertions stays."""
    parts = []
    for lines in (old, new):
        lists = []

        def take(m, lists=lists):
            lists.append(Counter(m[2].split()))
            return m[1] + "=()"
        parts.append((re.sub(r"\b(\w+)=\(([\w\s-]*)\)", take, "\n".join(lines)), lists))
    (was, before), (now, after) = parts
    return was != now or any(a - b for a, b in zip(before, after))


def status_changed(old, new):
    if tail_changed(code_after(old), code_after(new)):
        return True
    hard = [Counter((path_text(r[2]), r[1]) for r in side.exits if r[4]) for side in (old, new)]
    if hard[0] - hard[1]:
        return True
    names = set()
    for side in (old, new):
        ends = [*code_after(side), *(row[1] for row in side.exits if row[0] == "exit")]
        names |= {name for line in ends for name in re.findall(r"\$\{?#?([A-Za-z_]\w*)|\(\(\s*([A-Za-z_]\w*)", line) for name in name if name}
    names = "|".join([r"\w*(?:fail|FAIL|pass|PASS)\w*", *sorted(names)])
    write = re.compile(rf"(?<![\w$\"'{{-])(?:{names})(?:\[[^\]]*\])?\s*(?:[-+*/|&]?=(?!=)|\+\+|--)|(?:\+\+|--)(?:{names})\b"
                       rf"|\b(?:read|unset|local|declare|typeset|mapfile|printf\s+-v)\s[^;|&]*(?<![\w$])(?:{names})\b")
    writes = [Counter(squash(line) for line in side.code.split("\n") if write.search(line)) for side in (old, new)]
    if writes[0] != writes[1]:
        return True
    # A second definition replaces a helper that the harness already calls. `h_*` is harness.sh.
    old_words = set(re.findall(r"[\w-]+", old.code))
    return any(name in old_words or re.match(r"_?h_", name) for name in new.defs - old.defs)


def shadowed(text):
    """Functions and classes that a later line of the same block replaces. Python runs only the last one."""
    out = Counter()
    for scope in ast.walk(ast.parse(text)):
        if not isinstance(scope, (ast.Module, ast.ClassDef)):
            continue
        seen = set()
        for node in scope.body:
            if isinstance(node, (ast.Assign, ast.Delete)):
                out.update(seen & {part.id for target in node.targets for part in ast.walk(target) if isinstance(part, ast.Name)})
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                # `@total.setter` adds to the first definition.
                adds = any(ast.unparse(item) in (f"{node.name}.setter", f"{node.name}.deleter") for item in node.decorator_list)
                out[node.name] += node.name in seen and not adds
                seen.add(node.name)
    return +out


def compare(path, old, new, helper=None, expected=lambda path, text: text):
    """Reasons to refuse the change of one test file. `helper` matches the names of shell
    checks, or the calls that helper_calls() found. `expected` swaps each expected literal for its
    kind, so `return expect(x).toBe(1)` with a new number is the same return."""
    if old == new:
        return []
    try:
        reasons = [MARK_REASON] if marks_changed(path, old, new) else []
        before, after = (shape_of(path, expected(path, side), helper) for side in (old, new))
        if exits_added(before, after):
            reasons.append(EXIT_REASON)
        if swallows_added(path, before, after):
            reasons.append(SWALLOW_REASON)
        if contexts(before) - contexts(after):
            reasons.append(BLOCK_REASON)
        if path.endswith(".py") and shadowed(new) - shadowed(old):
            reasons.append(SHADOW_REASON)
        if not path.endswith(CODE_EXT) and not reasons and status_changed(before, after):
            reasons.append(STATUS_REASON)
    except (ShapeError, RecursionError, IndexError):
        return [UNREADABLE]
    return reasons
