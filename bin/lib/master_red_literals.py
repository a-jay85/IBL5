"""Decides whether the change of an existing test file is one that can not weaken it.

bin/lib/master_red_fix.py imports this. Stdlib only. bin/lib/master_red_shape.py names bad edits. This
one names the harmless ones, and every other edit goes to the owner. Two edits are harmless:
comments and blank space, and a new literal as the expected value of an exact comparison:

  PHP         assertSame(LIT, x), assertCount(LIT, x)
  JS and TS   expect(x).toBe(LIT), toEqual, toStrictEqual, toHaveLength, toHaveCount
  Go          if x != LIT { t.Errorf(...), also between `||`
  Python      assert x == LIT, self.assertEqual(LIT, x)
  shell       h_eq LABEL LIT "$x", when the file does not define h_eq

`normal` swaps each such literal for its kind and drops comments and blank space. The edit is
harmless when both sides then read the same. A literal keeps its kind and is never empty.
"""

import ast
import io
import re
import tokenize

import master_red_shape as shape

REASON = "changes more of a test than comments and expected literals"

OPEN, CLOSE = "([{", ")]}"
NUMBER = r"-?\d[\d_]*(?:\.\d+)?"
LITERAL_C = re.compile(rf"(?P<number>{NUMBER})|(?P<text>'(?:\\.|[^'\\\n])+'|\"(?:\\.|[^\"\\\n])+\")")
LITERAL_SH = re.compile(rf"(?P<number>{NUMBER})|(?P<text>'[^']+'|\"[^\"$`\\]+\"|[\w./:@%+,-]+)")
# A tool may read these in a comment: `@dataProvider`, `//go:embed`, `# shellcheck source=`, `# pragma: no cover`.
# A `?>` ends PHP even in a line comment, and `# coding:` changes how Python reads the file.
DIRECTIVE = re.compile(r"@\w|\?>|\bcoding\b|\b[a-z][\w-]*[:=]\S|\+build|\bpragma\b|\bshellcheck\b|\b(?:es|style)lint\b|\bprettier\b|\bistanbul\b|\bc8\b|\bv8\b|///")
# Go runs an `Example` function only when its last comment opens with this. The lines after it are the
# expected output, and a later comment or a blank line between them can switch the function off.
OUTPUT_GO = re.compile(r"(?im)(?:^|//|/\*)\s*(?:unordered )?output:")
ASSERT_PHP = re.compile(r"(?:->|::)\s*(assertSame|assertCount)\s*\(")
EXPECT_JS = re.compile(r"(?<![\w$.])expect\s*\(")
EXACT_JS = re.compile(r"\s*\.\s*(toBe|toEqual|toStrictEqual|toHaveLength|toHaveCount)\s*\(")
CHECK_GO = re.compile(r"\bif\s([^{}\n]*)\{\s*t\.(?:Error|Fatal)f?\(")
CLAUSE_GO = re.compile(r"[^=!<>&|]+!=\s*(\S.*?)\s*")


class KeepDocs(shape.ShellMask):
    """A heredoc body is data, so it stays in the code and only the mask hides it."""

    in_doc = False

    def bodies(self, i):
        self.in_doc = True
        end = super().bodies(i)
        self.in_doc = False
        return end

    def blank(self, a, b):
        if self.in_doc:
            self.hide(a, min(b + 1, len(self.t)))
        else:
            super().blank(a, b)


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


def kind_of(text, rx):
    """The kind of a literal, or None when the text is no literal or an empty one."""
    m = rx.fullmatch(text)
    if not m:
        return None
    if m["number"]:
        return "FLOAT" if "." in text else "INT"
    return "TEXT" if text.strip("'\" \t") else None


def trimmed(code, a, b):
    """The span without the blank space at its ends."""
    part = code[a:b]
    return a + len(part) - len(part.lstrip()), b - (len(part) - len(part.rstrip()))


def spans_php(code, mask):
    for m in ASSERT_PHP.finditer(mask):
        end = closing(mask, m.end() - 1)
        args = split(mask[m.end():end])
        if len(args) < 2:
            continue
        a, b = trimmed(code, m.end(), m.end() + len(args[0]))
        # Double quotes may hold a variable, whose value is no literal.
        if not (code[a:a + 1] == '"' and "$" in code[a:b]):
            yield a, b


def spans_js(code, mask):
    for m in EXPECT_JS.finditer(mask):
        exact = EXACT_JS.match(mask, closing(mask, m.end() - 1) + 1)
        if exact:
            end = closing(mask, exact.end() - 1)
            if not re.match(r"\s*\.", mask[end + 1:]):
                yield trimmed(code, exact.end(), end)


def spans_go(code, mask):
    for m in CHECK_GO.finditer(mask):
        at = m.start(1) + m[1].rfind(";") + 1
        if "&&" in mask[at:m.end(1)]:
            continue
        for part in mask[at:m.end(1)].split("||"):
            if clause := CLAUSE_GO.fullmatch(part):
                yield at + clause.start(1), at + clause.end(1)
            at += len(part) + 2


def spans_sh(text, code, mask):
    if re.search(r"(?m)\bh_eq\s*\(\)|\bfunction\s+h_eq\b|\balias\b", code):
        return
    for _, _, at, end in shape.shape_sh(text, re.compile(r"h_eq")).asserts:
        stop = re.search(r"&&|\|\|?|&|;|\n", mask[at:end])
        words = list(re.finditer(r"\S+", mask[at:at + stop.start() if stop else end]))
        if len(words) == 4 and words[0][0] == "h_eq" and re.search(r"[$`]", code[at + words[3].start():at + words[3].end()]):
            yield at + words[2].start(), at + words[2].end()


def tidy(code, mask):
    """The code with one space for each run of blanks outside strings, or one line break."""
    out, at = [], 0
    for m in re.finditer(r"\s+", mask):
        out += [code[at:m.start()], "\n" if "\n" in m[0] else " "]
        at = m.end()
    return "".join([*out, code[at:]]).strip()


def directives(comments):
    return [line.strip() for line in comments.split("\n") if DIRECTIVE.search(line)]


class ExpectedPy(ast.NodeTransformer):
    @staticmethod
    def swap(node):
        if isinstance(node, ast.Constant) and type(node.value) in (int, float, str) and str(node.value).strip():
            return ast.Constant(value=f"<{type(node.value).__name__}>", kind="expected")
        return node

    def visit_Assert(self, node):
        test = node.test
        if isinstance(test, ast.Compare) and len(test.ops) == 1 and isinstance(test.ops[0], ast.Eq) and not isinstance(test.left, ast.Constant):
            test.comparators = [self.swap(test.comparators[0])]
        return node

    def visit_Call(self, node):
        self.generic_visit(node)
        if ast.unparse(node.func) == "self.assertEqual" and len(node.args) >= 2:
            pair = node.args[:2]
            if sum(isinstance(arg, ast.Constant) for arg in pair) == 1:
                node.args[:2] = [self.swap(arg) for arg in pair]
        return node


def normal_py(text):
    comments = [token.string for token in tokenize.generate_tokens(io.StringIO(text).readline) if token.type == tokenize.COMMENT]
    return ast.dump(ExpectedPy().visit(ast.parse(text))), directives("\n".join(comments))


def normal(path, text):
    """(code with its expected literals swapped for their kind, comments that a tool may read)."""
    if path.endswith(".py"):
        return normal_py(text)
    if path.endswith((".php", ".go", *shape.JS_EXT)):
        lang = "php" if path.endswith(".php") else "go" if path.endswith(".go") else "js"
        code, mask = shape.mask_c(text, lang)
        spans, rx = {"php": spans_php, "go": spans_go, "js": spans_js}[lang](code, mask), LITERAL_C
    else:
        masked = KeepDocs(text)
        code, mask = "".join(masked.code), "".join(masked.mask)
        spans, rx = spans_sh(text, code, mask), LITERAL_SH
    comments = "".join(t if t == "\n" or c.isspace() else " " for t, c in zip(text, code))
    for a, b in sorted(set(spans), reverse=True):
        if kind := kind_of(code[a:b], rx):
            # The marker is no valid code in any of the languages, so no file can hold it.
            code, mask = f"{code[:a]}\0{kind}\0{code[b:]}", f"{mask[:a]}\0{kind}\0{mask[b:]}"
    if path.endswith(".go") and OUTPUT_GO.search(comments):
        return tidy(code, mask), [line.strip() for line in comments.split("\n")]
    return tidy(code, mask), directives(comments)


def harmless(path, old, new):
    try:
        return normal(path, old) == normal(path, new)
    except (shape.ShapeError, SyntaxError, ValueError, RecursionError, IndexError, tokenize.TokenError):
        return False
