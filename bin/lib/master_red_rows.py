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


def elements(text):
    """The parts of a list between its own commas."""
    parts, depth, start = [], 0, 0
    for i, c in enumerate(text):
        depth += (c in OPEN) - (c in CLOSE)
        if c == "," and depth == 0:
            parts.append(text[start:i])
            start = i + 1
    return [part.strip() for part in [*parts, text[start:]] if part.strip()]


# ---- PHP, TypeScript and Go ----------------------------------------------------
def asserts_c(path, text, lang, helper):
    """([(kind, values read)], mask without the assertions)."""
    found = []
    _, mask = shape.mask_c(text, lang)
    bare = list(mask)
    for _, _, at, _ in shape.shape_of(path, text, helper).asserts:
        first = mask.index("(", at)
        end = closing(mask, first)
        kind = re.sub(r"\s", "", mask[at:first])
        reads = {word for word in re.findall(r"[A-Za-z]\w*", mask[first:end]) if word.lower() not in NOT_READ}
        while lang == "js" and (link := CHAIN_JS.match(mask, end + 1)):
            kind += "." + link[1]
            end = closing(mask, link.end() - 1) if link[2] else link.end() - 1
        bare[at:end + 1] = " " * (end + 1 - at)
        # A Go check is an `if` around `t.Errorf`, and master_red_shape.py compares the `if`.
        if lang != "go":
            found.append((kind, int(bool(reads))))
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
    """([(kind, values read)], rows)."""
    found, rows, inside = [], 0, set()
    tree = ast.parse(text)
    for node in ast.walk(tree):
        if isinstance(node, ast.Assert):
            kind = "assert " + " ".join(sorted(type(op).__name__ for part in ast.walk(node.test)
                                               if isinstance(part, ast.Compare) for op in part.ops))
            value = [node.test]
        elif isinstance(node, ast.Call) and shape.is_check(node.func, helper):
            kind, value = ast.unparse(node.func), node.args
        else:
            continue
        parts = [part for item in value for part in ast.walk(item)]
        inside |= {id(part) for part in parts}
        found.append((kind, int(any(isinstance(part, ast.Name) for part in parts))))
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
    """([(helper, arguments that read a value)], rows)."""
    masked = shape.ShellMask(text)
    code, mask = "".join(masked.code), "".join(masked.mask)
    found = []
    for _, _, at, end in shape.shape_sh(text, helper).asserts:
        stop = re.search(r"&&|\|\|?|&|;", mask[at:end])
        words = list(re.finditer(r"\S+", mask[at:at + stop.start() if stop else end]))
        if words:
            args = [re.sub(r"'[^']*'", "", code[at + w.start():at + w.end()]) for w in words[1:]]
            found.append((words[0][0], sum("$" in arg or "`" in arg for arg in args)))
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
    """An old assertion with no new one of its kind that reads as many values."""
    if Counter(kind for kind, _ in old) - Counter(kind for kind, _ in new):
        return True
    for kind in {kind for kind, _ in old}:
        was, now = (sorted((n for k, n in side if k == kind), reverse=True) for side in (old, new))
        if any(a > b for a, b in zip(was, now)):
            return True
    return False


def compare(path, old, new, helper=None):
    """Reasons to refuse the change of one test file that master_red_shape.py can read."""
    try:
        (was, rows_was), (now, rows_now) = measure(path, old, helper), measure(path, new, helper)
    except (shape.ShapeError, SyntaxError, ValueError, RecursionError, IndexError):
        return [shape.UNREADABLE]
    return [KIND_REASON] * weaker(was, now) + [ROWS_REASON] * (rows_now < rows_was)
