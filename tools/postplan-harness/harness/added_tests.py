"""What a skip-fixer diff may add to PHP and Go tests (a-jay85/IBL5-backlog#2390).

The check reads tokens with comments dropped. Every existing declaration must survive
unchanged, so code hidden in an added comment or string counts as lost. Only new tests
and imports may join it.
"""
from __future__ import annotations

import json
import re
import subprocess

OPEN = {"(", "[", "{", "${", "#["}
CLOSE = {")", "]", "}"}
# bin/automouse/prompt-skip-fixer gives the session this same list.
PHP_ATTRIBUTES = {"test", "dataprovider", "group", "coversclass", "coversnothing"}

PHP_TOKENIZE = r"""
$out = [];
foreach (PhpToken::tokenize(stream_get_contents(STDIN)) as $t) {
    if ($t->is([T_WHITESPACE, T_COMMENT, T_DOC_COMMENT])) { continue; }
    $mark = $t->id < 256 || $t->is([T_CURLY_OPEN, T_DOLLAR_OPEN_CURLY_BRACES, T_ATTRIBUTE]);
    $out[] = [$mark ? 'mark' : $t->getTokenName(), $t->is(T_OPEN_TAG) ? trim($t->text) : $t->text];
}
echo json_encode($out, JSON_INVALID_UTF8_SUBSTITUTE | JSON_THROW_ON_ERROR);
"""
GO_TOKEN = re.compile(
    r"""(?P<comment>//[^\n]*|/\*.*?\*/)|(?P<newline>\n)|(?P<space>\s+)"""
    r"""|(?P<word>`[^`]*`|"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])+'|\w+)|(?P<mark>.)""",
    re.DOTALL,
)

# (kind, text). Only a "mark" can open, close or end anything.
Token = tuple[str, str]
Statement = tuple[Token, ...]


def _php_tokens(source: bytes) -> list[Token]:
    out = subprocess.run(
        ["php", "-r", PHP_TOKENIZE], input=source, check=True, capture_output=True, timeout=60
    ).stdout
    return [(kind, text) for kind, text in json.loads(out)]


def _go_tokens(source: bytes) -> list[Token]:
    tokens: list[Token] = []
    for match in GO_TOKEN.finditer(source.decode("utf-8", "surrogateescape")):
        kind, text = str(match.lastgroup), match.group()
        if kind == "newline" or (kind == "comment" and "\n" in text):
            # Go ends a statement at a newline that follows a value or a closing mark.
            if tokens and (tokens[-1][0] == "word" or tokens[-1][1] in CLOSE):
                tokens.append(("mark", ";"))
        elif kind in ("word", "mark"):
            tokens.append((kind, text))
    return tokens


def _statements(tokens: list[Token], brace_ends: bool) -> list[Statement]:
    """Split at each top-level `;`, and after a top-level `{...}` when brace_ends is set."""
    out: list[Statement] = []
    current: list[Token] = []
    depth = 0
    for kind, text in tokens:
        current.append((kind, text))
        if kind != "mark":
            continue
        depth += (text in OPEN) - (text in CLOSE)
        if depth == 0 and (text == ";" or (brace_ends and text == "}")):
            if len(current) > 1 or text != ";":
                out.append(tuple(current))
            current = []
    if current:
        out.append(tuple(current))
    return out


def _added(base: list[Statement], fix: list[Statement]) -> list[Statement] | None:
    """The statements fix adds to base, or None when a base statement is gone or changed."""
    rest = iter(base)
    want = next(rest, None)
    added: list[Statement] = []
    for statement in fix:
        if statement == want:
            want = next(rest, None)
        else:
            added.append(statement)
    return None if want is not None else added


def _show(statement: Statement) -> str:
    return " ".join(text for _, text in statement[:8])


def _verdict(label: str, refused: list[Statement]) -> list[str]:
    return [f"{label}: adds code that can change an existing test: {_show(s)}" for s in refused]


def _lost(label: str) -> list[str]:
    return [f"{label}: existing test code is changed, or an added comment, string or block hides it"]


def _go_imports(statement: Statement) -> list[Statement]:
    body = list(statement[1:])
    if body and body[0] == ("mark", "("):
        body = body[1 : len(body) - 1 - body[::-1].index(("mark", ")"))]
    return [tuple(t for t in spec if t != ("mark", ";")) for spec in _statements(body, False)]


def go_additions(label: str, base_source: bytes, fix_source: bytes) -> list[str]:
    """base_source is empty for a new file, which still joins an existing package."""
    sides: list[tuple[list[Statement], list[Statement]]] = []
    for source in (base_source, fix_source):
        imports: list[Statement] = []
        rest: list[Statement] = []
        for statement in _statements(_go_tokens(source), False):
            if statement[0] == ("word", "import"):
                imports += _go_imports(statement)
            else:
                rest.append(statement)
        sides.append((imports, rest))
    (base_imports, base), (fix_imports, fix) = sides
    added = _added(base, fix)
    if added is None or set(base_imports) - set(fix_imports):
        return _lost(label)
    refused = [
        spec
        for spec in fix_imports
        # A blank import exists only to run code. A dot import binds unseen names.
        if spec not in base_imports and (spec[0][1] in ("_", ".") or spec[-1][1] == '"C"')
    ]
    for statement in added:
        words = [text for _, text in statement]
        if not base and words[0] == "package":
            continue
        is_test = words[0] == "func" and re.fullmatch(r"Test([^a-z]\w*)?", words[1])
        if not is_test or words[1] == "TestMain":
            refused.append(statement)
    return _verdict(label, refused)


def _php_class(file: list[Statement]) -> tuple[int, int] | None:
    """Where the file's last class is, and where its body opens."""
    for index in range(len(file) - 1, -1, -1):
        if any(kind == "T_CLASS" for kind, _ in file[index]) and ("mark", "{") in file[index]:
            return index, file[index].index(("mark", "{"))
    return None


def _php_file(source: bytes) -> list[Statement]:
    tokens = _php_tokens(source)
    return _statements(tokens[1:] if tokens[:1] == [("T_OPEN_TAG", "<?php")] else tokens, True)


def _safe_php_import(statement: Statement, base_words: set[str]) -> bool:
    """`use A\\B;` where the existing code never says B."""
    if len(statement) != 3 or statement[0][0] != "T_USE" or statement[2] != ("mark", ";"):
        return False
    return statement[1][1].rsplit("\\", 1)[-1].lower() not in base_words


def _new_php_test(statement: Statement) -> str | None:
    """The name of a new public test method that carries only harmless attributes."""
    tokens = list(statement)
    while tokens and tokens[0] == ("mark", "#["):
        depth = 0
        expect_name = True
        for end, (kind, text) in enumerate(tokens):
            if kind == "mark":
                depth += (text in OPEN) - (text in CLOSE)
                expect_name = expect_name or (depth == 1 and text == ",")
                if depth == 0:
                    break
            elif expect_name:
                if text.rsplit("\\", 1)[-1].lower() not in PHP_ATTRIBUTES:
                    return None
                expect_name = False
        tokens = tokens[end + 1 :]
    if [kind for kind, _ in tokens[:3]] != ["T_PUBLIC", "T_FUNCTION", "T_STRING"]:
        return None
    name = tokens[2][1]
    return name if name.lower().startswith("test") else None


def php_additions(label: str, base_source: bytes, fix_source: bytes, base_tests: set[str]) -> list[str]:
    """base_tests names the tests that ran on base, so inherited ones count too."""
    base, fix = _php_file(base_source), _php_file(fix_source)
    base_at, fix_at = _php_class(base), _php_class(fix)
    if base_at is None or fix_at is None:
        return [f"{label}: no test class to compare"]
    (base_index, base_open), (fix_index, fix_open) = base_at, fix_at
    old_class, new_class = base[base_index], fix[fix_index]
    added = _added(
        [*base[:base_index], old_class[:base_open], *base[base_index + 1 :]],
        [*fix[:fix_index], new_class[:fix_open], *fix[fix_index + 1 :]],
    )
    members = _added(
        _statements(list(old_class[base_open + 1 : -1]), True),
        _statements(list(new_class[fix_open + 1 : -1]), True),
    )
    if added is None or members is None:
        return _lost(label)
    words = {text.lower() for statement in base for _, text in statement}
    words |= {word.rsplit("\\", 1)[-1] for word in words} | {word.split("\\", 1)[0] for word in words}
    refused = [statement for statement in added if not _safe_php_import(statement, words)]
    taken = {name.lower() for name in base_tests}
    for member in members:
        name = _new_php_test(member)
        # A second definition replaces a test the class inherits.
        if name is None or name.lower() in taken:
            refused.append(member)
    return _verdict(label, refused)
