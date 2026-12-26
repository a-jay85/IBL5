"""Compares what the assertions of a test file check, and the rows of data that feed them.

bin/lib/master_red_fix.py imports this. Stdlib only. The blocks around an assertion are the job of
master_red_shape.py. This file answers two questions. Is every kind of assertion still there, and
does it still read as much from the code under test? Does the file hold at least as many rows of
test data? The expected value of an assertion may change, so a literal is never compared.
"""

import ast
import re
from collections import Counter

import master_red_shape as shape

KIND_REASON = "swaps an assertion for another kind or for one that reads less"
ROWS_REASON = "drops rows of test data"

OPEN, CLOSE = "([{", ")]}"
NOT_READ = {"true", "false", "null", "undefined", "await", "async", "new", "typeof", "this", "self", "static", "class"}
CHAIN_PHP = re.compile(r"\s*(?:\?->|->)\s*([A-Za-z]\w*)\s*(\()?")
# A call count is an expected value, so `once()` may become `exactly(2)`. `any()` and `never()` may not follow.
CALLS_PHP = re.compile(r"\(\s*(?:\$this\s*->\s*|self\s*::\s*|static\s*::\s*)?(\w+)\s*\(\s*(0\s*\))?")
# These accept more than one value.
LOOSE = re.compile(r"\b(?:anything|any|ANY)\b")
BROAD = {"Throwable", "Exception", "Error", "BaseException", "AssertionError", "AssertionFailedError", "ExpectationFailedException"}
BROAD_PHP = re.compile(rf"\b(?:{'|'.join(sorted(BROAD))})\s*::\s*class\b")
# `assertTrue($ok || true)` can not fail. An operator that joins, picks or compares values may widen
# what an assertion accepts, so a fix may not add one. `?->` and `?.` only read.
JOIN_C = re.compile(r"\|\|?|&&?|\?\?|\?(?!->|\.)|[!=]==?|[<>]=|(?<=\s)[<>](?=\s)")
JOIN_PHP = re.compile(r"\b(?:or|and|xor)\b", re.I)
# The name of a variable, or the first word of a command substitution.
READ_SH = re.compile(r"\$\{?[#!]?(\w+|[?@*#!$-])|(?:\$\(+|`)\s*([^\s)`]+)")
CHAIN_JS = re.compile(r"\s*\.\s*([A-Za-z]\w*)\s*(\()?")
# A bracket after a name or a closing bracket is an index, unless the name is one of these.
LIST_WORDS = {"return", "of", "in", "yield", "case", "default", "await", "from"}
FOR_SH = re.compile(r"\bfor\s+\w+\s+in\s+((?:\\\n|[^;\n])*)")
# The mask hides an array with its brackets, so the words come from the code.
ARRAY_SH = re.compile(r"(?<![\w$])[A-Za-z]\w*(?:\[[^\]]*\])?\+?=(_+)")
TABLE_SH = re.compile(r"^[ \t]*done[ \t]*<<-?[ \t]*(['\"]?)(\w+)\1[^\n]*\n(.*?)^[ \t]*\2$", re.M | re.S)


def closing(mask, at):
    """The place of the bracket that closes the one at `at`."""
    depth = 0
    for i in range(at, len(mask)):
        depth += (mask[i] in OPEN) - (mask[i] in CLOSE)
        if depth == 0:
            return i
    raise shape.ShapeError("unbalanced bracket")


def split(text):
    """The text between the commas of a list, brackets inside it left alone."""
    parts, depth, start = [], 0, 0
    for i, c in enumerate(text):
        depth += (c in OPEN) - (c in CLOSE)
        if c == "," and depth == 0:
            parts.append(text[start:i])
            start = i + 1
    return [*parts, text[start:]]


def elements(text):
    return [part.strip() for part in split(text) if part.strip()]


def twins(args):
    """How many arguments repeat another one that reads a value: `assertSame($x, $x)`."""
    args = [shape.squash(arg) for arg in args]
    return len(args) - len(set(args))


# ---- PHP, TypeScript and Go ----------------------------------------------------
def args_of(code, mask, first, end):
    """The code of the arguments between two brackets that read a value."""
    out, at = [], first + 1
    for part in split(mask[first + 1:end]):
        if re.search(r"[A-Za-z]", part):
            out.append(code[at:at + len(part)])
        at += len(part) + 1
    return out


def mock_kind(mask, first, end):
    """(kind, brackets) of `expects(...)` with the calls after it that narrow the expected call."""
    count = CALLS_PHP.match(mask, first)
    name = count[1] if count else ""
    if name == "exactly" and count[2]:
        name = "never"
    kind, spans = " " + ("exactly" if name in ("once", "exactly") else name), []
    while (link := CHAIN_PHP.match(mask, end + 1)) and link[2]:
        at = link.end() - 1
        end = closing(mask, at)
        if not link[1].startswith("will"):
            kind += f" {link[1]}/{len(elements(mask[at + 1:end]))}"
            spans.append((at, end))
    return kind, spans


def asserts_c(path, text, lang, helper):
    """([(kind, values read, ways to accept more)], mask without the assertions)."""
    found = []
    code, mask = shape.mask_c(text, lang)
    bare = list(mask)
    for _, _, at, _ in shape.shape_of(path, text, helper).asserts:
        first = mask.index("(", at)
        end = closing(mask, first)
        kind = re.sub(r"\s", "", mask[at:first])
        spans = [(first, end)]
        if lang == "php" and kind == "expects":
            more, calls = mock_kind(mask, first, end)
            kind, spans = kind + more, spans + calls
        while lang == "js" and (link := CHAIN_JS.match(mask, end + 1)):
            kind += "." + link[1]
            if not link[2]:
                end = link.end() - 1
                continue
            opened = link.end() - 1
            end = closing(mask, opened)
            # `toThrow(NoVote)` checks more than `toThrow()`.
            kind += "(_)" if mask[opened + 1:end].strip() else "()"
            spans.append((opened, end))
        inner = " ".join(mask[a:b] for a, b in spans)
        reads = {word for word in re.findall(r"[A-Za-z]\w*", inner) if word.lower() not in NOT_READ}
        loose = len(LOOSE.findall(inner)) + twins(arg for a, b in spans for arg in args_of(code, mask, a, b))
        loose += len(JOIN_C.findall(inner)) + (len(JOIN_PHP.findall(inner)) if lang == "php" else 0)
        if kind.startswith("expectException"):
            loose += len(BROAD_PHP.findall(inner))
        bare[at:end + 1] = " " * (end + 1 - at)
        # A Go check is an `if` around `t.Errorf`, and master_red_shape.py compares the `if`.
        if lang != "go":
            found.append((kind, len(reads), loose))
    return found, "".join(bare)


def rows_c(mask, lang):
    count = len(re.findall(r"\byield\b", mask)) if lang == "php" else 0
    for m in re.finditer(r"\{" if lang == "go" else r"\[|\barray\s*\(" if lang == "php" else r"\[", mask):
        at = m.end() - 1
        before = mask[max(0, m.start() - 60):m.start()].rstrip()
        if lang == "go":
            # `{"a", 1},` is a row of a table. `[]string{"a", "b"}` is a list.
            count += before[-1:] in ("{", ",", ":")
            if re.search(r"\][\w.*]+$", before):
                count += len(elements(mask[at + 1:closing(mask, at)]))
            continue
        name = re.search(r"([\w$]+|[)\]])$", before)
        if m[0] == "[" and name and name[1] not in LIST_WORDS:
            continue
        end = closing(mask, at)
        if re.match(r"\s*=(?![=>])", mask[end + 1:end + 20]):
            continue
        for part in elements(mask[at + 1:end]):
            value = re.split(r"=>", part, maxsplit=1)[-1].strip() if lang == "php" else part
            # `'votes' => 1` is a field. `'no votes' => [1, 2]` is a row.
            count += value == part or bool(re.match(r"\[|array\s*\(", value))
    return count


# ---- Python --------------------------------------------------------------------
def asserts_py(text, helper):
    """([(kind, values read, ways to accept more)], rows)."""
    found, rows, inside = [], 0, set()
    tree = ast.parse(text)
    for node in ast.walk(tree):
        if isinstance(node, ast.Assert):
            kind = "assert " + " ".join(sorted(type(op).__name__ for part in ast.walk(node.test)
                                               if isinstance(part, ast.Compare) for op in part.ops))
            value, sides = [node.test], []
        elif isinstance(node, ast.Call) and shape.is_check(node.func, helper):
            # `raises(NoVote, match="late")` checks more than `raises(NoVote)`. A message checks nothing.
            named = [word for word in node.keywords if word.arg != "msg"]
            kind = " ".join([ast.unparse(node.func), *sorted(str(word.arg) for word in named)])
            value = [*node.args, *(word.value for word in named)]
            sides = [list(value)]
        else:
            continue
        parts = [part for item in value for part in ast.walk(item)]
        compares = [part for part in parts if isinstance(part, ast.Compare)]
        sides += [[part.left, *part.comparators] for part in compares]
        inside |= {id(part) for part in parts}
        names = {part.id if isinstance(part, ast.Name) else part.attr for part in parts if isinstance(part, (ast.Name, ast.Attribute))}
        loose = sum(twins(ast.unparse(side) for side in group if not isinstance(side, ast.Constant)) for group in sides)
        loose += "ANY" in names
        loose += len(compares) + sum(isinstance(part, (ast.BoolOp, ast.IfExp, ast.BitOr, ast.BitAnd)) for part in parts)
        if re.search(r"[rR]aises", kind):
            loose += len(names & BROAD)
        found.append((kind, len(names), loose))
    for node in ast.walk(tree):
        if id(node) in inside:
            continue
        if isinstance(node, (ast.List, ast.Set, ast.Tuple)) and not isinstance(getattr(node, "ctx", None), ast.Store):
            rows += len(node.elts)
        elif isinstance(node, ast.Dict):
            rows += sum(isinstance(value, (ast.List, ast.Tuple, ast.Dict)) for value in node.values)
    return found, rows


# ---- shell ---------------------------------------------------------------------
def asserts_sh(text, helper):
    """([(helper, values read, arguments that repeat one)], rows)."""
    masked = shape.ShellMask(text)
    code, mask = "".join(masked.code), "".join(masked.mask)
    found = []
    for _, _, at, end in shape.shape_sh(text, helper).asserts:
        stop = re.search(r"&&|\|\|?|&|;", mask[at:end])
        words = list(re.finditer(r"\S+", mask[at:at + stop.start() if stop else end]))
        if words:
            args = [re.sub(r"'[^']*'", "", code[at + w.start():at + w.end()]) for w in words[1:]]
            reads = {name or command for arg in args for name, command in READ_SH.findall(arg)}
            found.append((words[0][0], len(reads), twins(arg for arg in args if READ_SH.search(arg))))
    lists = [m[1] for m in FOR_SH.finditer(mask)]
    for m in ARRAY_SH.finditer(mask):
        if (value := code[m.start(1):m.end(1)]).startswith("("):
            lists.append("".join(shape.ShellMask(value[1:-1]).mask))
    rows = sum(len([word for word in part.split() if word != "\\"]) for part in lists)
    return found, rows + sum(len(m[3].splitlines()) for m in TABLE_SH.finditer(text))


def measure(path, text, helper):
    if path.endswith(".py"):
        return asserts_py(text, helper)
    lang = "php" if path.endswith(".php") else "go" if path.endswith(".go") else "js" if path.endswith(shape.JS_EXT) else ""
    if not lang:
        return asserts_sh(text, helper)
    found, bare = asserts_c(path, text, lang, helper)
    return found, rows_c(bare, lang)


def weaker(old, new):
    """An old assertion with no new one of its kind that reads as many values and accepts no more."""
    if Counter(row[0] for row in old) - Counter(row[0] for row in new):
        return True
    for kind in {row[0] for row in old}:
        was, now = (sorted((row[1] for row in side if row[0] == kind), reverse=True) for side in (old, new))
        if any(a > b for a, b in zip(was, now)):
            return True
        was, now = (sorted(row[2] for row in side if row[0] == kind) for side in (old, new))
        if any(a < b for a, b in zip(was, now)):
            return True
    return False


def compare(path, old, new, helper=None):
    """Reasons to refuse the change of one test file that master_red_shape.py can read."""
    try:
        (was, rows_was), (now, rows_now) = measure(path, old, helper), measure(path, new, helper)
    except (shape.ShapeError, SyntaxError, ValueError, RecursionError, IndexError):
        return [shape.UNREADABLE]
    return [KIND_REASON] * weaker(was, now) + [ROWS_REASON] * (rows_now < rows_was)
