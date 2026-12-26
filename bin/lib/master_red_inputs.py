"""Compares where the values that an assertion reads come from, and what a test file exempts.

bin/lib/master_red_fix.py imports this. Stdlib only. master_red_rows.py compares the assertion
itself. This file answers two questions. Does a constant now overwrite a value just before the
assertion reads it (`rc=0` above `h_eq "exit" 0 "$rc"`)? Does the file exempt more, through a longer
allowlist or a looser option of a screenshot or accessibility check?
"""

import ast
import bisect
import difflib
import re
from collections import Counter

import master_red_shape as shape
from master_red_rows import CLOSE, NOT_READ, OPEN, READ_SH, elements

WRITE_REASON = "sets a value that an assertion reads to a constant"
EXEMPT_REASON = "exempts more from a check or loosens one of its options"

TARGET = {
    "php": re.compile(r"(\$\w+(?:\s*->\s*\w+|\[[^\]\n]*\])*|(?:self|static)::\$\w+|(?:\blist\s*\([^)=]*\)|\[[^\]=]*\$[^\]=]*\]))\s*=(?![=>&])"),
    "js": re.compile(r"(?<![\w$.])([A-Za-z_$][\w$]*(?:\.[\w$]+|\[[^\]\n]*\])*|[\[{][^\]}=()]*[\]}])\s*(?::[^=;(){}\n]+)?=(?![=>])"),
    "go": re.compile(r"(?:\bvar\s+(\w+)[^=\n(]*|(?<![\w.])([A-Za-z_][\w.]*(?:\[[^\]\n]*\])?(?:\s*,\s*[A-Za-z_][\w.]*)*)\s*:?)=(?!=)"),
}
WORD = re.compile(r"(?<![\w$])[A-Za-z][\w$]*")
# A call of one of these only gives a constant another type.
CASTS = {"array", "Set", "Map", "Array", "String", "Number", "Boolean", "string", "bool", "byte", "rune", "error", "any", "map",
         "int", "int8", "int16", "int32", "int64", "uint", "uint8", "uint16", "uint32", "uint64", "float32", "float64"}
LIVE = re.compile(r"\b(?:function|fn|func|include|require|include_once|require_once|clone|yield|make|import)\b|=>\s*[{(]|<<<")
# `"$a"` in PHP and a template with `${a}` in JavaScript read a value from inside a string.
FILLED = {"php": re.compile(r'"(?:\\.|[^"\\])*(?<!\\)\$[A-Za-z{]'), "js": re.compile(r"`(?:\\.|[^`\\])*\$\{")}
CONST_SH = {"echo", "printf", "true", "false", ":"}
WRITE_SH = re.compile(r"(?<![^\s;&|(])([A-Za-z_]\w*)=")
DECLARES_SH = re.compile(r"\b(?:local|declare|readonly|export|typeset)\s[^;&|\n]*$")
PRINTF_SH = re.compile(r"\bprintf\s+-v\s+([A-Za-z_]\w*)[^;&|\n]*")
FAILS = re.compile(r"^(?:self::|static::|\$this->|t\.)?(?:_?fail\w*|bad|Errorf?|Fatalf?)\b")
NO_STEP = NOT_READ | {"if", "elif", "then", "assert", "const", "let", "var", "local", "return", "expect", "not", "and", "or"}

OPTION = re.compile(r"\b(maxDiffPixels|maxDiffPixelRatio|threshold|mask|extraMask|extraMaxDiffPixelRatio|stylePath"
                    r"|disableRules|disabledRules|onlyRules|include|exclude|skipContentCheck)\s*(?::(?!:)|(?<=\w)\((?=[^)]))")
EXEMPT_WORDS = (r"KNOWN|ALLOW(?:ED|LIST)?|WHITELIST|EXEMPT(?:ED|IONS?)?|EXCLU(?:DE[DS]?|SIONS?)|IGNORED?|DISABLED?|SKIP(?:S|PED)?"
                r"|WAIVE(?:D|RS?)|TOLERATED|QUARANTINED?|FLAKY|XFAIL|BASELINE")
EXEMPT_NAME = rf"(?:[A-Z0-9]+_)*(?:{EXEMPT_WORDS})(?:_[A-Z0-9]+)*"
EXEMPT_LIST = re.compile(rf"(?<!\w)\$?({EXEMPT_NAME})(?!\w)(?:\s*:[^=;\n]*|\s+[\w\[\]]+\s*)?\s*\+?=(?![=>])")
EXEMPT_ADD = re.compile(rf"(?<!\w)({EXEMPT_NAME})(?:\[[^\]]*\]|\.get\([^)]*\)[!?]?)?\??\.(?:add|push|append|extend|update)\(")
LITERAL = re.compile(r"'((?:\\.|[^'\\])*)'|\"((?:\\.|[^\"\\])*)\"|`((?:\\.|[^`\\])*)`|(?<![\w.])(\d[\w.]*)")

# A value that was set this far above a check has work in between.
GAP_CAP = 4000


class Write:
    def __init__(self, names, start, end, value):
        self.names, self.start, self.end, self.value = names, start, end, value


class Check:
    """One assertion: the text that reads values, the place it starts, and where its function starts."""

    def __init__(self, text, reads, start, end, region):
        self.text, self.reads, self.start, self.end, self.region = text, reads, start, end, region
        self.pins = {}


class Writes:
    """The writes of one file by name, in the order of the text."""

    def __init__(self):
        self.by_name, self.ends = {}, {}

    def add(self, write):
        for name in write.names:
            ends = self.ends.setdefault(name, [])
            at = bisect.bisect_right(ends, write.end)
            ends.insert(at, write.end)
            self.by_name.setdefault(name, []).insert(at, write)

    def before(self, name, at, region=0):
        rows = self.by_name.get(name, [])
        found = bisect.bisect_right(self.ends.get(name, []), at) - 1
        return rows[found] if found >= 0 and rows[found].start >= region else None


def value_end(mask, at, stops):
    """Where the value that starts at `at` ends: at one of `stops` outside brackets, or at a closing bracket."""
    depth = 0
    for i in range(at, len(mask)):
        c = mask[i]
        if depth == 0 and (c in stops or c in CLOSE):
            # A value may go on in the next line.
            if c == "\n" and (not mask[at:i].strip() or re.search(r"[-+*/%&|?:.,=<>]\s*$", mask[at:i]) or re.match(r"\s*[.?|&+*]", mask[i:i + 80])):
                continue
            return i
        depth += (c in OPEN) - (c in CLOSE)
    return len(mask)


def gap(writes, mask, start, end):
    """The code between these places without the writes of constants."""
    if end - start > GAP_CAP:
        return "far"
    text = mask[start:end]
    for name, rows in writes.by_name.items():
        for write in rows[bisect.bisect_left(writes.ends[name], start):]:
            if write.end > end:
                break
            if write.start >= start and write.value(write.start):
                a, b = write.start - start, write.end - start
                text = text[:a] + " " * (b - a) + text[b:]
    return text


def pin(checks, writes, mask, reads):
    """For each check, the names it reads whose last write is a constant: {name: (rank, constant writes)}.
    Rank 2 means that nothing runs between that write and the check."""
    before = 0
    for check in checks:
        since = max(before, check.region)
        for name in reads(check):
            last = writes.before(name, check.start, check.region)
            if last is None or not last.value(last.start):
                continue
            busy = any(word not in NO_STEP for word in WORD.findall(gap(writes, mask, last.end, check.start)))
            count = sum(since <= w.start and w.end <= check.start and w.value(w.start) for w in writes.by_name[name])
            check.pins[name] = (1 if busy else 2, count)
        before = check.end
    return checks


# ---- PHP, TypeScript and Go ----------------------------------------------------
def plain(text):
    return re.sub(r"\s+", "", text)


def checks_c(path, text, lang, helper):
    code, mask = shape.mask_c(text, lang)
    stops = {"php": ";,", "js": ";,\n", "go": ";\n"}[lang]
    writes = Writes()

    def constant(start, end):
        """A function that says whether the value between these places is a constant."""
        value, raw = mask[start:end], code[start:end]

        def check(at):
            if LIVE.search(value) or lang in FILLED and FILLED[lang].search(raw):
                return False
            for m in re.finditer(r"(?<![\w$])(\$?[A-Za-z][\w$]*)", value):
                name, rest = m[1], value[m.end():].lstrip()
                before = value[:m.start()].rstrip()
                if re.match(r"=(?![=>])", rest):
                    continue
                if name in CASTS or name.lower() in NOT_READ - {"this", "self", "static"} or rest[:1] == ":" and rest[:2] != "::":
                    continue
                if rest[:1] == "(" or name == "$this":
                    return False
                if before.endswith((".", "->")):
                    continue
                if name[0].isupper() or before.endswith("::") or lang == "go" and (rest[:1] == "{" or before.endswith("]")) or lang == "php" and name[0] != "$":
                    continue
                last = writes.before(name, at)
                if last is None or not last.value(last.start):
                    return False
            return True
        return check

    for m in TARGET[lang].finditer(mask):
        target = next(part for part in m.groups() if part)
        # The key of `$r['a']` is hidden in the mask.
        target = code[m.start(m.lastindex):m.start(m.lastindex) + len(target)]
        end = value_end(mask, m.end(), stops)
        names = [plain(target)]
        if target[0] in "[{" or target.startswith("list"):
            names = re.findall(r"\$?[A-Za-z][\w$]*", target)
        elif lang == "go" and "," in target:
            names = [plain(part) for part in target.split(",")]
        writes.add(Write(set(names), m.start(), end, constant(m.end(), end)))

    def reads(check):
        """The names in the check. `$r->votes` reads `$r` too."""
        for name in writes.by_name:
            text_ = check.text[0 if re.search(r"['\"`]", name) else 1]
            if name in text_ and re.search(rf"(?<![\w$.>]){re.escape(name)}(?![\w$])", text_):
                yield name

    checks = []
    for frames, _, at, _ in shape.shape_of(path, text, helper).asserts:
        end = value_end(mask, at, ";\n" if lang != "php" else ";")
        first, spans = at, [(at, end)]
        head = frames[-1] if frames and not frames[-1].func else None
        if head and (lang == "go" or FAILS.match(mask[at:])):
            # A Go check is the `if` around `t.Errorf`.
            first = mask.rfind(";", head.start, head.brace) + 1 or head.start
            spans.append((first, head.brace))
        both = tuple(" ".join(re.sub(r"\s*(->|\.)\s*|\s+(?=\[)", r"\1", side[a:b]) for a, b in spans) for side in (code, mask))
        words = {word for word in re.findall(r"\$?[A-Za-z][\w$]*", both[1]) if word.lower() not in NOT_READ}
        region = next((frame.start for frame in frames if frame.func), 0)
        checks.append(Check(both, len(words), first, end, region))
    return pin(checks, writes, mask, reads)


# ---- Python --------------------------------------------------------------------
def checks_py(text, helper):
    tree, raw = ast.parse(text), text.encode()
    starts = [0]
    for line in raw.split(b"\n"):
        starts.append(starts[-1] + len(line) + 1)
    # One character for each byte, so that the places in the tree fit.
    flat = re.sub(r"#[^\n]*", lambda m: " " * len(m[0]), raw.decode("latin-1"))
    writes, checks = Writes(), []

    def place(node):
        return starts[node.lineno - 1] + node.col_offset, starts[node.end_lineno - 1] + node.end_col_offset

    def constant(value):
        def check(at):
            for part in ast.walk(value):
                if isinstance(part, ast.Call) and ast.unparse(part.func) not in ("set", "list", "dict", "tuple", "frozenset", "str", "int", "float", "bool"):
                    return False
                if isinstance(part, (ast.Await, ast.Yield, ast.YieldFrom, ast.Lambda, ast.comprehension)):
                    return False
                if isinstance(part, ast.Name) and part.id not in ("set", "list", "dict", "tuple", "frozenset", "str", "int", "float", "bool"):
                    last = writes.before(part.id, at)
                    if last is None or not last.value(last.start):
                        return False
            return True
        return check

    def add(target, value, node):
        if isinstance(target, (ast.Tuple, ast.List)):
            values = value.elts if isinstance(value, (ast.Tuple, ast.List)) and len(value.elts) == len(target.elts) else [value] * len(target.elts)
            for one, its in zip(target.elts, values):
                add(one, its, node)
            return
        writes.add(Write({ast.unparse(target)}, *place(node), constant(value) if value else lambda _at: False))

    def visit(node, region, test):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and region is None:
            region = place(node)[0]
        if isinstance(node, ast.Assign):
            for target in node.targets:
                add(target, node.value, node)
        elif isinstance(node, (ast.AnnAssign, ast.NamedExpr)) and node.value:
            add(node.target, node.value, node)
        elif isinstance(node, (ast.For, ast.AsyncFor)):
            add(node.target, None, node.target)
        elif isinstance(node, ast.withitem) and node.optional_vars:
            add(node.optional_vars, None, node.optional_vars)
        if isinstance(node, ast.Assert) or isinstance(node, ast.Call) and shape.is_check(node.func, helper):
            read = [node]
            if isinstance(node, ast.Call) and re.search(r"(?:^|\.)fail$", ast.unparse(node.func)) and test:
                read.append(test)
            parts = {ast.unparse(part) for item in read for part in ast.walk(item) if isinstance(part, (ast.Name, ast.Attribute, ast.Subscript))}
            checks.append(Check(parts, len(parts), place(read[-1])[0], place(node)[1], region or 0))
        for name, value in ast.iter_fields(node):
            inner = node.test if isinstance(node, ast.If) and name == "body" else test
            for part in value if isinstance(value, list) else [value]:
                if isinstance(part, ast.AST):
                    visit(part, region, inner)

    visit(tree, None, None)
    checks.sort(key=lambda check: check.start)
    keep = pin(checks, writes, flat, lambda check: check.text & writes.by_name.keys())
    for check in keep:
        check.text = tuple(sorted(check.text))
    return keep


# ---- shell ---------------------------------------------------------------------
def checks_sh(text, helper):
    masked = shape.ShellMask(text)
    code, mask = "".join(masked.code), "".join(masked.mask)
    writes = Writes()

    def constant(value):
        value = re.sub(r"'[^']*'", "", value)

        def check(at):
            if re.search(r"(?:\$\(|`)[^)`]*[|<;&]", value):
                return False
            for name, command in READ_SH.findall(value):
                if command and command not in CONST_SH and not command.isdigit():
                    return False
                if name:
                    last = writes.before(name, at)
                    if last is None or not last.value(last.start):
                        return False
            return True
        return check

    for m in WRITE_SH.finditer(mask):
        end = m.end() + len(re.match(r"[^\s;&|)]*", mask[m.end():])[0])
        line = mask[mask.rfind("\n", 0, m.start()) + 1:m.start()]
        # `rc=0 run_thing` sets the value for that one command.
        if re.match(r"[ \t]+(?!\w+=)[^\s;&|)#}]", mask[end:end + 80]) and not DECLARES_SH.search(line):
            continue
        writes.add(Write({m[1]}, m.start(), end, constant(code[m.end():end])))
    for m in PRINTF_SH.finditer(mask):
        writes.add(Write({m[1]}, m.start(), m.end(), constant(code[m.end(1):m.end()])))

    def reads(check):
        names = {name for name, _ in READ_SH.findall(check.text)}
        names |= {name for part in re.findall(r"\(\(([^)]*)", check.text) for name in re.findall(r"[A-Za-z_]\w*", part)}
        return names & writes.by_name.keys()

    checks, ifs = [], [m.start() for m in re.finditer(r"(?<!\w)(?:el)?if\s", mask)]
    for frames, _, at, end in shape.shape_sh(text, helper).asserts:
        first = max(mask.rfind("\n", 0, at), mask.rfind(";", 0, at)) + 1
        read = re.sub(r"'[^']*'", "", code[first:end])
        if "$" not in read or FAILS.match(mask[at:]):
            nearest = bisect.bisect_left(ifs, at) - 1
            if nearest >= 0 and frames and not frames[-1].func and re.match(r"(?:(?:el)?if|else)\b", frames[-1].text()):
                first = ifs[nearest]
                head = re.split(r";?\s*\bthen\b", code[first:at], maxsplit=1)[0]
                read = re.sub(r"'[^']*'", "", head + " " + code[at:end])
        values = {name or command for name, command in READ_SH.findall(read)}
        region = next((frame.start for frame in frames if frame.func), 0)
        checks.append(Check(shape.squash(read), len(values), first, end, region))
    return pin(checks, writes, mask, reads)


def language(path):
    return "php" if path.endswith(".php") else "go" if path.endswith(".go") else "js" if path.endswith(shape.JS_EXT) else ""


def checks_of(path, text, helper):
    if path.endswith(".py"):
        return checks_py(text, helper)
    lang = language(path)
    return checks_c(path, text, lang, helper) if lang else checks_sh(text, helper)


def overwritten(old, new):
    """Whether an assertion that was there before now reads a constant."""
    def live(check):
        return check.reads - len(check.pins)

    pairs = difflib.SequenceMatcher(None, [check.text for check in old], [check.text for check in new], autojunk=False)
    for tag, a, b, c, d in pairs.get_opcodes():
        if tag == "equal":
            for was, now in zip(old[a:b], new[c:d]):
                for name, (rank, count) in now.pins.items():
                    rank_was, count_was = was.pins.get(name, (0, 0))
                    if rank > rank_was or count > count_was:
                        return True
        elif tag == "replace":
            was, now = (sorted(map(live, side), reverse=True) for side in (old[a:b], new[c:d]))
            if any(x > y for x, y in zip(was, now)):
                return True
    return False


# ---- exemptions ----------------------------------------------------------------
def literals(code):
    return [next(part for part in m.groups() if part is not None) for m in LITERAL.finditer(code)]


def exempted(path, text):
    """What the file exempts: the values of loose options, and the entries of allowlists."""
    out = Counter()
    if path.endswith(".py"):
        for node in ast.walk(ast.parse(text)):
            pairs = []
            if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)) and node.value:
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                pairs = [(ast.unparse(target), node.value) for target in targets]
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in ("add", "append", "extend", "update"):
                pairs = [(ast.unparse(node.func.value), ast.Tuple(node.args))]
            for name, value in pairs:
                if re.fullmatch(rf"_?{EXEMPT_NAME}", name) and any(isinstance(part, (ast.List, ast.Tuple, ast.Set, ast.Dict)) for part in ast.walk(value)):
                    out.update((name, repr(part.value)) for part in ast.walk(value) if isinstance(part, ast.Constant))
        return out
    lang = language(path)
    if lang:
        code, mask = shape.mask_c(text, lang)
    else:
        masked = shape.ShellMask(text)
        code, mask = "".join(masked.code), "".join(masked.mask)
    for m in EXEMPT_LIST.finditer(mask):
        end = value_end(mask, m.end(), ";" if lang == "php" else ";\n")
        value = code[m.end():end]
        if not lang and value.startswith("("):
            out.update((m[1], word) for word in value[1:-1].split())
        elif lang and re.search(r"[\[{(]", mask[m.end():end]):
            out.update((m[1], word) for word in literals(value))
    if lang:
        for m in EXEMPT_ADD.finditer(mask):
            out.update((m[1], word) for word in literals(code[m.end():value_end(mask, m.end(), ";")]))
    if lang == "js":
        for m in OPTION.finditer(mask):
            value = shape.squash(code[m.end():value_end(mask, m.end(), ",;")])
            if re.fullmatch(r"(?:readonly\s+)?(?:string|number|boolean|Locator)(?:\[\])?", value):
                continue
            listed = elements(value[1:-1]) if value.startswith("[") and value.endswith("]") else [value]
            out.update((m[1], item) for item in listed)
    return out


def compare(path, old, new, helper=None):
    """Reasons to refuse the change of one test file that master_red_shape.py can read."""
    try:
        reasons = [WRITE_REASON] * overwritten(checks_of(path, old, helper), checks_of(path, new, helper))
        return reasons + [EXEMPT_REASON] * bool(exempted(path, new) - exempted(path, old))
    except (shape.ShapeError, SyntaxError, ValueError, RecursionError, IndexError):
        return [shape.UNREADABLE]
