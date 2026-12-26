"""What a skip-fixer diff may add to PHP and Go tests (a-jay85/IBL5-backlog#2390).

The check reads tokens with comments dropped. Every existing declaration must survive
unchanged, so code hidden in an added comment or string counts as lost. Only new tests
and imports may join it. New tests may not write shared state, which later tests would read.
"""
from __future__ import annotations

import functools
import json
import os
import re
import subprocess
import tempfile
from collections import Counter
from pathlib import Path, PurePosixPath

OPEN = {"(", "[", "{", "${", "#["}
CLOSE = {")", "]", "}"}
# bin/automouse/prompt-skip-fixer gives the session this same list.
PHP_ATTRIBUTES = {"test", "dataprovider", "group", "coversclass", "coversnothing"}

PHP_LEAK_KINDS = {
    "T_EVAL", "T_GLOBAL", "T_INCLUDE", "T_INCLUDE_ONCE", "T_REQUIRE", "T_REQUIRE_ONCE", "T_HALT_COMPILER"
}
PHP_DECLARATIONS = {"T_CLASS", "T_INTERFACE", "T_TRAIT", "T_ENUM", "T_FUNCTION"}
PHP_MODIFIERS = {"T_PUBLIC", "T_PROTECTED", "T_PRIVATE", "T_STATIC", "T_FINAL", "T_ABSTRACT"}
PHP_SUPERGLOBAL = re.compile(r"\$(GLOBALS|_[A-Z]+)")
# Each changes the PHP process, or calls something by a name the check cannot read.
PHP_PROCESS_CALLS = {
    "putenv", "ini_set", "define", "class_alias", "set_error_handler", "set_exception_handler",
    "error_reporting", "date_default_timezone_set", "setlocale", "chdir", "register_shutdown_function",
    "spl_autoload_register", "mt_srand", "srand", "stream_wrapper_register", "call_user_func",
    "call_user_func_array", "setvalue", "setstaticpropertyvalue", "ini_alter", "ini_restore", "set_include_path",
    "mb_internal_encoding", "libxml_use_internal_errors", "assert_options", "umask",
    "bcscale", "mb_substitute_character", "stream_context_set_default", "restore_error_handler",
    "restore_exception_handler", "gc_enable", "gc_disable", "set_time_limit", "stream_wrapper_unregister",
    "stream_wrapper_restore", "stream_filter_register", "spl_autoload_unregister", "spl_autoload_extensions",
    "locale_set_default", "mb_language", "mb_http_output", "mb_detect_order", "mb_regex_encoding",
    "mb_regex_set_options", "iconv_set_encoding", "libxml_set_streams_context",
    "libxml_set_external_entity_loader", "libxml_disable_entity_loader", "mysqli_report",
    "cli_set_process_title", "ignore_user_abort", "register_tick_function", "unregister_tick_function",
    "header_register_callback", "http_response_code", "pcntl_signal", "pcntl_alarm", "pcntl_async_signals",
    "posix_setuid", "posix_setgid", "posix_seteuid", "posix_setegid", "posix_setsid", "posix_setpgid",
    "posix_setrlimit", "session_abort", "session_cache_expire", "session_cache_limiter", "session_destroy",
    "session_id", "session_module_name", "session_name", "session_regenerate_id", "session_reset",
    "session_save_path", "session_set_cookie_params", "session_set_save_handler", "session_start",
    "session_unset", "session_write_close",
    # The object forms of locale_set_default() and mysqli_report().
    "setdefault", "mysqli_driver",
}

PHP_TOKENIZE = r"""
$out = [];
foreach (PhpToken::tokenize(stream_get_contents(STDIN)) as $t) {
    if ($t->is([T_WHITESPACE, T_COMMENT, T_DOC_COMMENT])) { continue; }
    $mark = $t->id < 256 || $t->is([T_CURLY_OPEN, T_DOLLAR_OPEN_CURLY_BRACES, T_ATTRIBUTE]);
    $out[] = [$mark ? 'mark' : $t->getTokenName(), $t->is(T_OPEN_TAG) ? trim($t->text) : $t->text];
}
echo json_encode($out, JSON_INVALID_UTF8_SUBSTITUTE | JSON_THROW_ON_ERROR);
"""
GO_WRITES = Path(__file__).with_name("go_writes.go")
# A line that ends in one of these keywords goes on.
GO_OPEN_WORDS = {
    "case", "chan", "const", "default", "defer", "else", "for", "func", "go", "goto", "if", "import", "interface",
    "map", "package", "range", "select", "struct", "switch", "type", "var",
}
GO_TOKEN = re.compile(
    r"""(?P<comment>//[^\n]*|/\*.*?\*/)|(?P<newline>\n)|(?P<space>[^\S\n]+)"""
    r"""|(?P<word>`[^`]*`|"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])+'"""
    r"""|0[xX](?:[pP][+-]|[\w.])*|\.?[0-9](?:[eE][+-]|[\w.])*|\w+)|(?P<mark>\+\+|--|.)""",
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
            # Go ends a statement at a newline after a value, a closing mark, `++` or `--`.
            kind, text = tokens[-1] if tokens else ("mark", "")
            if text not in GO_OPEN_WORDS if kind == "word" else text in CLOSE | {"++", "--"}:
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


@functools.cache
def _go_checker() -> tuple[tempfile.TemporaryDirectory[str], str]:
    """Build go_writes.go once per process. The directory goes away with the process."""
    home = tempfile.TemporaryDirectory(prefix="go-writes-")
    binary = str(Path(home.name) / "go_writes")
    subprocess.run(
        ["go", "build", "-o", binary, str(GO_WRITES)], check=True, capture_output=True, timeout=300,
        cwd=home.name, env={**os.environ, "GOFLAGS": "", "GOWORK": "off"},
    )
    return home, binary


def _go_writers(source: bytes, package: Path | None) -> set[str] | None:
    """Functions that may write shared state, or None when Go cannot parse the file or its package."""
    command = [_go_checker()[1], *([str(package)] if package else [])]
    run = subprocess.run(command, input=source, capture_output=True, timeout=60)
    return set(json.loads(run.stdout)) if run.returncode == 0 else None


def go_additions(label: str, base_source: bytes, fix_source: bytes, package: Path | None = None) -> list[str]:
    """base_source is empty for a new file, which still joins an existing package.

    package is the directory of the file. Without it, every name from another file counts as a variable.
    """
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
    writers = _go_writers(fix_source, package) if added else set()

    def _go_writes(statement: Statement) -> bool:
        return writers is None or statement[1][1] in writers

    for statement in added:
        words = [text for _, text in statement]
        if not base and words[0] == "package":
            continue
        is_test = words[0] == "func" and re.fullmatch(r"Test([^a-z]\w*)?", words[1])
        if not is_test or words[1] == "TestMain" or _go_writes(statement):
            refused.append(statement)
    return _verdict(label, refused)


def _php_class(file: list[Statement], name: str) -> tuple[int, int] | None:
    """Where the one class PHPUnit runs is, and where its body opens."""
    found = []
    for index, statement in enumerate(file):
        if ("mark", "{") not in statement:
            continue
        opened = statement.index(("mark", "{"))
        kinds = [(kind, text if kind == "T_STRING" else "") for kind, text in statement[:opened]]
        if (("T_CLASS", ""), ("T_STRING", name)) in zip(kinds, kinds[1:]):
            found.append((index, opened))
    return found[0] if len(found) == 1 else None


def _php_leaks(member: Statement) -> bool:
    """True when a new member can change something that outlives its test."""
    kinds = [kind for kind, _ in member]
    own = kinds.index("T_FUNCTION") if "T_FUNCTION" in kinds else -1
    for index, (kind, text) in enumerate(member):
        above = kinds[index - 1] if index else ""
        if kind in PHP_LEAK_KINDS or text.rsplit("\\", 1)[-1].strip("'\"").lower() in PHP_PROCESS_CALLS:
            return True
        # `${'GLOBALS'}`, `$$name` and `Foo::${'bar'}` reach a variable by a name the check cannot read.
        if (kind, text) == ("mark", "$"):
            return True
        # A superglobal or a static property.
        if kind == "T_VARIABLE" and (PHP_SUPERGLOBAL.fullmatch(text) or above == "T_DOUBLE_COLON"):
            return True
        if kind in PHP_DECLARATIONS and index != own:
            after = index + 2 if member[index + 1 : index + 2] and member[index + 1][1] == "&" else index + 1
            # PHP makes a class or function declared inside a method global.
            is_method = kind == "T_FUNCTION" and above in PHP_MODIFIERS
            if kinds[after : after + 1] == ["T_STRING"] and not is_method:
                return True
    return False


def _php_file(source: bytes) -> list[Statement]:
    tokens = _php_tokens(source)
    return _statements(tokens[1:] if tokens[:1] == [("T_OPEN_TAG", "<?php")] else tokens, True)


def php_declared_tests(source: bytes) -> Counter[str]:
    """Every method or function name starting with `test`, lowercased."""
    tokens = _php_tokens(source)
    return Counter(
        name.lower()
        for (kind, _), (next_kind, name) in zip(tokens, tokens[1:])
        if kind == "T_FUNCTION" and next_kind == "T_STRING" and name.lower().startswith("test")
    )


def _php_renames_call(statement: Statement) -> bool:
    """`use function putenv as tweak;`, after which `tweak()` hides what it calls."""
    return statement[0][0] == "T_USE" and any(
        text.rsplit("\\", 1)[-1].lower() in PHP_PROCESS_CALLS for _, text in statement
    )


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
    stem = PurePosixPath(label).stem
    base_at, fix_at = _php_class(base, stem), _php_class(fix, stem)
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
    # A new test could call a name the old header already gave to such a function.
    refused += [statement for statement in base if members and _php_renames_call(statement)]
    taken = {name.lower() for name in base_tests}
    for member in members:
        name = _new_php_test(member)
        # A second definition replaces a test the class inherits.
        if name is None or name.lower() in taken or _php_leaks(member):
            refused.append(member)
    return _verdict(label, refused)


def _php_header(statement: Statement) -> bool:
    """`declare(strict_types=1);`, `namespace X;` or a `use` that renames no process call."""
    if statement[0][0] == "T_USE":
        return not _php_renames_call(statement)
    if statement[0][0] == "T_NAMESPACE":
        return len(statement) == 3 and statement[2] == ("mark", ";")
    return [text.lower() for _, text in statement] == ["declare", "(", "strict_types", "=", "1", ")", ";"]


def php_new_file(label: str, source: bytes) -> list[str]:
    """PHPUnit runs every file in one process, so a new file may only hold its own test class."""
    file = _php_file(source)
    at = _php_class(file, PurePosixPath(label).stem)
    if at is None:
        return [f"{label}: no single test class named after the file"]
    index, opened = at
    case = file[index]
    refused = [s for number, s in enumerate(file) if number != index and not _php_header(s)]
    if any(kind == "T_ABSTRACT" for kind, _ in case[:opened]):
        refused.append(case)
    refused += [m for m in _statements(list(case[opened + 1 : -1]), True) if _php_leaks(m)]
    return [f"{label}: adds code that can change tests in other files: {_show(s)}" for s in refused]
