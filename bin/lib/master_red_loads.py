"""Whether production loads a changed file, for the diff judge in master_red_fix.py.

A shared test library has no test path of its own, so only what loads it tells it apart from
production code. Each rule asks for proof that production uses the file or the function. Without
that proof the edit goes to the owner. `git grep` reads the base, so a PR can not add the proof.
"""

import ast
import posixpath
import re

import master_red_shape as shape

# A name that says test. A library, a command or a page can carry it outside a test folder.
NAME_RE = re.compile(
    r"(?:^|[-_.])(?:tests?|testing|e2e|stubs?|mocks?|fakes?|fixtures?)(?=[-_.]|$)"
    r"|(?:^|[a-z])(?:Test|Mock|Fake|Stub|Fixture)s?(?=[A-Z.]|$)")
DATA_RE = re.compile(r"\.(?:json|jsonl|ndjson|tsv|csv|txt|sql|gz|ya?ml|xml|dat|bin)$")
# Prose and lists name a file without loading it.
LISTS_RE = re.compile(r"\.(?:md|txt|tsv|csv|jsonl|sql|css)$")
# Run or read by folder, so no file names them.
BY_FOLDER_RE = re.compile(r"^ibl5/migrations/|^\.github/|(?:^|/)docs/")
COMMENT = r"^(?!\s*(?:#(?!\[)|//(?!go:embed)|/\*|\*(?:[\s/]|$)))"
SHELL_PATHS = ["bin", "ibl5/bin", "tools", ".claude", ".github", *(f"*{end}" for end in shape.SH_EXT)]
PHP_PATHS = ["*.php", "bin", "ibl5/bin"]
JS_PATHS = [*(f"*{end}" for end in shape.JS_EXT), "*.php", "*.html"]
USE_PATHS = {"go": ["*.go"], "py": ["*.py", "bin", ".claude"], "php": PHP_PATHS, "js": JS_PATHS, "sh": SHELL_PATHS}
# The owner of code in a function that has no name to look for.
UNNAMED = "?"
# The value in `name = value` or `name: value` when it is a function.
FUNC_VALUE = r"(?:(?:async|function|func|fn|lambda)\b|\([^)]*\)\s*(?::[^={}]*)?=>|\w+\s*=>)"
GO_NAMES_RE = re.compile(r"^(?:func\s+(?:\([^)]*\)\s*)?|type\s+|var\s+|const\s+)(\w+)", re.M)
GO_GROUP_RE = re.compile(r"^(?:type|var|const)\s+\((.*?)^\)", re.M | re.S)


def kind(path):
    """The kind of file that does nothing until another file loads it, or None for an entry point."""
    if BY_FOLDER_RE.search(path):
        return None
    if path.startswith("bin/lib/"):
        return "lib"
    if path.endswith(".go"):
        return "go"
    if path.startswith("ibl5/classes/") and path.endswith(".php"):
        return "php"
    if path.endswith(shape.JS_EXT):
        return "js"
    return "data" if DATA_RE.search(path) else None


class Loads:
    """grep(text, line_re, paths) gives the files of the base that match, show(path) the text of
    one, ls() all names. is_test(path) covers every path that the other rules call a test."""

    def __init__(self, grep, show, ls, is_test):
        self.grep, self.show, self.ls = grep, show, ls
        self.is_test = lambda path: bool(is_test(path) or NAME_RE.search(posixpath.basename(path)))
        self.go = None
        self.known = {}

    def users(self, path):
        folder, name = posixpath.split(path)
        stem = name.split(".")[0] if path.endswith(shape.JS_EXT) else name.rsplit(".", 1)[0]
        word = re.escape(stem)
        what = kind(path)
        if what == "php":
            found = self.grep(stem, re.compile(rf"{COMMENT}.*\b{word}\b"), PHP_PATHS)
            # Another folder may hold a class of the same name, so a user from elsewhere spells the namespace.
            space = re.escape(posixpath.basename(folder))
            full = found if folder == "ibl5/classes" else self.grep(
                stem, re.compile(rf"{COMMENT}.*\b{space}\\{{1,2}}{word}\b"), PHP_PATHS)
            found = {user for user in found if user in full or posixpath.dirname(user) == folder}
        elif what == "js":
            found = self.grep(stem, re.compile(rf"{COMMENT}.*(?<![\w.-]){word}(?:\.\w+)*(?:['\"`?]|$)"),
                              [*JS_PATHS, "*package.json"])
        else:
            found = self.grep(name, re.compile(rf"{COMMENT}.*(?<![\w.-]){re.escape(name)}(?![\w-])"), ["."])
            if path.endswith(".py"):
                found |= self.grep(stem, shape.py_import(stem), ["*.py", "bin"])
        return found - {path}

    def loaded(self, path, new):
        """Whether an entry point of production loads the file, itself or through other libraries."""
        seen, todo, tested = {path}, [path], False
        while todo:
            one = todo.pop()
            users = self.users(one)
            # Nothing loads a script that is an entry point itself.
            if kind(one) == "js" and not users:
                return True
            for user in users - seen:
                seen.add(user)
                if self.is_test(user):
                    tested = True
                elif LISTS_RE.search(user):
                    continue
                elif kind(user) is None or user.endswith(".go") and user in self.go_files()[1]:
                    return True
                elif user.endswith(".go"):
                    continue
                else:
                    todo.append(user)
        # Nothing on the base can depend on a new file that it does not name.
        return new and not tested

    def go_files(self):
        """The Go files that a main package reaches through imports and names."""
        if self.go is None:
            text = {path: self.show(path) for path in self.ls() if path.endswith(".go") and not self.is_test(path)}
            words = {path: set(re.findall(r"\w+", re.sub(r"//[^\n]*", "", body))) for path, body in text.items()}
            names = {path: {*GO_NAMES_RE.findall(body), *(n for group in GO_GROUP_RE.findall(body) for n in re.findall(r"^\t(\w+)", group, re.M))}
                     for path, body in text.items()}
            imports = {path: set(re.findall(r'^\s*(?:import\s+)?(?:[\w.]+\s+)?"([^"]+)"', body, re.M)) for path, body in text.items()}
            todo = [path for path, body in text.items() if re.search(r"^package main\b", body, re.M)]
            reached = set(todo)
            while todo:
                user = todo.pop()
                for path in set(text) - reached:
                    folder = posixpath.dirname(path)
                    near = folder == posixpath.dirname(user)
                    if (near or any(("/" + i).endswith("/" + folder) for i in imports[user])) and (
                            names[path] & words[user] or "init" in names[path] or not names[path]):
                        reached.add(path)
                        todo.append(path)
            self.go = text, reached
        return self.go

    def go_loaded(self, path, new_text, is_new):
        text, reached = self.go_files()
        if re.search(r'^\s*(?:import\s+)?(?:\w+\s+)?"testing(?:/\w+)?"', new_text, re.M):
            return False
        if not is_new:
            return path in reached
        folder = posixpath.dirname(path)
        beside = [other for other in self.ls() if other.endswith(".go") and posixpath.dirname(other) == folder]
        return not beside or any(other in reached for other in beside)

    def runs(self, path):
        """Whether production runs this file of the base."""
        if self.is_test(path) or LISTS_RE.search(path):
            return False
        if path not in self.known:
            self.known[path] = path in self.go_files()[1] if path.endswith(".go") else kind(path) is None or self.loaded(path, False)
        return self.known[path]

    def test_function(self, path, old, new):
        """The name of a changed function that production does not use, UNNAMED for changed code in a
        function that nothing here can name, or None."""
        lang = shape.language(path, (new or old or [""])[0])
        if lang is None:
            # Data has no functions. A script in another language may have some.
            return UNNAMED if any(side[:1] and side[0].startswith("#!") for side in (old, new)) else None
        paths = USE_PATHS[lang]
        try:
            before, after = owners(lang, old), owners(lang, new)
        except (shape.ShapeError, SyntaxError, ValueError, RecursionError, IndexError):
            return UNNAMED
        if before.get(UNNAMED) != after.get(UNNAMED):
            return UNNAMED
        for name in sorted(before.keys() - {None, UNNAMED}):
            if before[name] != after.get(name) and not self.used(name, before, path, lang):
                return name
        # A shell harness that sources the library would run a new function instead of its own.
        for name in sorted(after.keys() - before.keys() - {None}) if lang == "sh" else ():
            if any(self.is_test(user) for user in self.callers(name, lang)) and not self.used(name, before, path, lang):
                return name
        return None

    def callers(self, name, lang):
        word = re.escape(name)
        # A line that defines a function of this name is no call. `name()` alone defines it only in
        # shell, and `name(...) {` only in a JS class or object.
        value = rf"(?!\s*(?:[a-z]+\s+)*(?:[\w$]+\.)*[$#]?{word}\s*(?::|(?::[^=]*)?=)\s*{FUNC_VALUE})"
        own = {"sh": rf"(?!\s*{word}\s*\(\))",
               "js": rf"(?!\s*(?:[a-z]+\s+)*[*#]?{word}\s*\([^'\"`]*\)\s*(?::[^={{}}]*)?\{{)"}.get(lang, "")
        return self.grep(name, re.compile(
            rf"{COMMENT}(?!\s*(?:[a-z]+\s+)*(?:function|func|def)\s+(?:\([^)]*\)\s*)?&?{word}\b){own}{value}"
            rf".*(?<![\w-]){word}(?![\w-])"), USE_PATHS[lang])

    def used(self, name, bodies, path, lang):
        """Whether production calls the function. A call from the same file counts when the
        function around it is used."""
        seen, todo = {name}, [name]
        while todo:
            one = todo.pop()
            # The language calls these itself.
            if one in ("main", "init") or one.startswith("__"):
                return True
            # Entry points first, because they need no search of their own.
            if any(self.runs(user) for user in sorted(self.callers(one, lang) - {path}, key=lambda user: kind(user) is not None)):
                return True
            call = re.compile(rf"{COMMENT}.*(?<![\w-]){re.escape(one)}(?![\w-])")
            around = {outer for outer, lines in bodies.items() if outer != one and any(call.search(line) for line in lines)}
            # The callback of a statement outside any function is set up when the file loads.
            if None in around or UNNAMED in around:
                return True
            todo += around - seen
            seen |= around
        return False


# ---- which function a line belongs to ----------------------------------------
def owners(lang, lines):
    """Each outermost function with its lines, letter by letter. None owns what runs when the file
    loads, and UNNAMED a function with no name. Raises when the file can not be read for sure."""
    text = "\n".join(lines)
    if lang == "py":
        spans = spans_py(text)
    elif lang == "sh":
        spans = spans_sh(text)
    else:
        spans = Statements(text, lang).spans
    out, at, spans = {}, 0, sorted(spans, key=lambda span: (span[0], -span[1]))
    outer = []
    for span in spans:
        if not outer or span[0] >= outer[-1][1]:
            outer.append(span)
    first = 0
    for line in lines:
        end, place = at + len(line), at
        while first < len(outer) and outer[first][1] <= at:
            first += 1
        for start, stop, name in outer[first:]:
            if start > end:
                break
            if text[place:max(place, start)].strip():
                out.setdefault(None, []).append(text[place:start])
            out.setdefault(name, []).append(text[max(place, start):min(end, stop)])
            place = max(place, min(end, stop))
        if text[place:end].strip():
            out.setdefault(None, []).append(text[place:end])
        at = end + 1
    return out


def spans_py(text):
    starts = [0]
    for line in text.split("\n"):
        starts.append(starts[-1] + len(line) + 1)
    out = []

    def add(node, name):
        first = min([node.lineno, *(d.lineno for d in getattr(node, "decorator_list", []))])
        out.append((starts[first - 1], starts[node.end_lineno] - 1, name))

    def walk(body):
        for node in body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                add(node, node.name)
                continue
            inner = [part for field in ("body", "orelse", "finalbody") for part in getattr(node, field, [])]
            for part in [*getattr(node, "handlers", []), *getattr(node, "cases", [])]:
                inner += part.body
            if inner:
                # A default, a decorator or a condition can hold a function too.
                rest = [part for part in ast.iter_child_nodes(node) if part not in inner]
                if any(isinstance(sub, ast.Lambda) for part in rest if not hasattr(part, "body") or isinstance(part, ast.Lambda) for sub in ast.walk(part)):
                    add(node, UNNAMED)
                else:
                    walk(inner)
            elif any(isinstance(sub, ast.Lambda) for sub in ast.walk(node)):
                targets = node.targets if isinstance(node, ast.Assign) else [getattr(node, "target", None)]
                add(node, targets[0].id if len(targets) == 1 and isinstance(targets[0], ast.Name) else UNNAMED)

    walk(ast.parse(text).body)
    return out


# What may stand between the parts of a shell function definition, and what its body starts with.
GAP_SH = r"(?:\s|\\\n|#[^\n]*\n)*"
BODY_SH = r"(?:[{(]|\[\[|(?:if|for|while|until|case|select)\b)"
# `function` starts a definition only where a command can start, so "one test function per case" is prose.
START_SH = r"(?:^|[;&|(){}!`\"']|\b(?:then|do|else|elif|if|while|until|time|coproc)\s)[ \t]*"
DEFINES_SH = re.compile(rf"\({GAP_SH}\){GAP_SH}{BODY_SH}|{START_SH}function(?:\s|\\\n)+[^\s(){{}}]+{GAP_SH}{BODY_SH}|^[ \t]*[^\s(){{}}]+[ \t]*\(\s*\)", re.M)


def spans_sh(text):
    if not re.search(rf"\({GAP_SH}\)|\bfunction\b", text):
        return []  # A prompt or a list in bin/ is no shell, and it can not define a function.
    try:
        found = shape.shape_sh(text, re.compile(r"(?!)"))
    except shape.ShapeError:
        # A prompt can name `f()` or the word function in its prose. Shell that can not be read stays refused.
        if text.startswith("#!") or DEFINES_SH.search(text):
            raise
        return []
    out = []
    for start, end, name in found.funcs:
        # `f() { cat; } <<EOF`: the text after the function is part of it.
        line = text.find("\n", end) + 1
        out.append((start, max([end, *(stop for at, stop in found.docs if line and at == line)]), name))
    return out


JS_MODS = r"(?:(?:export|default|declare|abstract|public|private|protected|static|readonly|override|accessor|async|get|set)\s+)*"
PHP_MODS = r"(?:(?:final|abstract|public|protected|private|static|readonly|var)\s+)*"
CONTROL = r"(?:if|else|elseif|for|foreach|while|do|try|catch|finally|switch|with)\b"
MARKS = {"js": re.compile(r"=>|\bfunction\b|\)\s*(?::[^(){};=]*)?\{"), "php": re.compile(r"\b(?:function|fn)\b"), "go": re.compile(r"\bfunc\b")}
NO_CODE = {"js": re.compile(r"(?:export\s+)?(?:declare\s+)?(?:type\s+[\w$]+\s*[<=]|interface\s|import\b(?!\s*\())|export\s+(?:type\s*)?\{"),
           "php": re.compile(r"use\s+function\b"), "go": re.compile(r"(?:type|import)\b(?!\s*\()")}
HOLDERS = {"js": re.compile(rf"{JS_MODS}(?:const\s+)?(?:class\b|enum\b|(?:namespace|module)\s+(?=[\w$]))\s*([\w$]*)"),
           "php": re.compile(rf"{PHP_MODS}(?:class|interface|trait|enum|namespace)\b\s*(\w*)"), "go": re.compile(r"(?!)()")}
NAMED = {
    "js": [re.compile(rf"{JS_MODS}function\s*\*?\s*([\w$]+)"),
           re.compile(rf"{JS_MODS}(?:const|let|var)\s+([\w$]+)\s*(?:!?\s*:|=(?![=>]))"),
           re.compile(r"(?:[\w$]+\s*\.\s*)*([\w$]+)\s*=(?![=>])")],
    "php": [re.compile(rf"{PHP_MODS}function\s*&?\s*(\w+)"), re.compile(r"\$(\w+)\s*=(?![=>])")],
    "go": [re.compile(r"func\s*(?:\([^)]*\)\s*)?(\w+)"), re.compile(r"var\s+(\w+)\b(?!\s*,)"), re.compile(r"(\w+)\b[^=,]*=(?!=)")],
}
MEMBER_JS = [re.compile(rf"{JS_MODS}\*?\s*#?([\w$]+)\s*[?!]?\s*(?:<[^(]*>)?\s*\("),
             re.compile(rf"{JS_MODS}#?([\w$]+)\s*[?!]?\s*(?::(?!:)|=(?![=>]))")]
AT_ONCE = re.compile(r"[!;+\s]*(?:void\s+)?\(\s*(?:async\s*)?(?:function\s*[\w$]*\s*\([^(){}=]*\)|\([^(){}=]*\)\s*=>)\s*\{")


class Statements:
    """Finds the functions of a PHP, JS or Go file. It goes through the statements outside any
    function and into classes, blocks and objects. A statement that holds a function counts as one
    with the name it gives the function, or as UNNAMED."""

    def __init__(self, text, lang):
        self.lang, self.spans = lang, []
        self.mask = shape.mask_c(php_only(text) if lang == "php" else text, lang)[1]
        self.walk(0, len(self.mask), "", None)

    def close(self, at):
        depth = 0
        for i in range(at, len(self.mask)):
            depth += (self.mask[i] in "([{") - (self.mask[i] in ")]}")
            if not depth:
                return i
        raise shape.ShapeError("unbalanced bracket")

    def breaks(self, i, start, stop):
        """Whether the line break at i ends a statement."""
        before, after = self.mask[start:i].rstrip(), self.mask[i:stop].lstrip()
        if self.lang == "go":
            return before[-1:].isalnum() or before[-1:] in tuple("_)]}\"`")
        if self.lang == "php" or not before or not after:
            return False
        if re.search(r"(?:[-+*/%=&|^<>?:,.(\[{!~]|\b(?:async|await|extends|implements|new|of|in|typeof|function|class|const|let|var|export|default|static))$", before):
            return before.endswith(("++", "--"))
        return not re.match(r"[-+*/%=&|^<>?:,.()\[\]{}`;]|(?:in|of|instanceof|as|satisfies|extends|implements|else|catch|finally|while)\b", after)

    def walk(self, i, stop, inside, holder):
        """Goes through the statements of a region. `inside` is class, object or empty."""
        mask = self.mask
        while i < stop:
            if mask[i].isspace() or mask[i] in ";,":
                i += 1
                continue
            if mask[i] in ")]}":
                raise shape.ShapeError("unbalanced bracket")
            start, braces, parens = i, [], []
            while i < stop:
                c = mask[i]
                if c == ";" or c == "," and inside == "object":
                    break
                if c == "\n" and self.breaks(i, start, stop):
                    break
                if c in "([{":
                    end = self.close(i)
                    if end >= stop:
                        raise shape.ShapeError("unbalanced bracket")
                    (braces if c == "{" else parens).append((i, end))
                    i = end + 1
                    # In `f(): Promise<{ a: number }> {` the first brace is a type.
                    if c == "{" and not re.match(r"\s*[>{\[|&]", mask[i:stop]) and self.ends_with_block(mask[start:end + 1], mask[start:braces[0][0]], inside):
                        break
                    continue
                if c in ")]}":
                    raise shape.ShapeError("unbalanced bracket")
                i += 1
            self.statement(start, i, braces, parens, inside, holder)

    def ends_with_block(self, text, head, inside):
        if self.lang == "go":
            return False
        head = self.bare(head)
        if not head.strip() or re.match(rf"(?:[\w$]+\s*:\s*)?{CONTROL}|case\b|default\s*:|declare\b", head) or HOLDERS[self.lang].match(head):
            return True
        if self.lang == "php":
            return bool(NAMED["php"][0].match(head))
        if inside:
            return bool(MEMBER_JS[0].match(head)) and not re.search(r"=>\s*$", head) or head.strip() == "static"
        return bool(re.match(rf"{JS_MODS}(?:function|interface)\b", head))

    @staticmethod
    def bare(head):
        """The statement without the attributes or decorators in front of it."""
        while m := re.match(r"\s*(?:#\[|@[\w$.]+\s*\()", head):
            depth, at = 0, m.end() - 1
            for at in range(m.end() - 1, len(head)):
                depth += (head[at] in "([{") - (head[at] in ")]}")
                if not depth:
                    break
            head = head[at + 1:]
        return re.sub(r"^\s*(?:@[\w$.]+\s+)*", "", head)

    def statement(self, start, end, braces, parens, inside, holder):
        text = self.bare(self.mask[start:end])
        head = self.bare(self.mask[start:braces[0][0]]) if braces else text
        into = braces[0] if braces else None
        if NO_CODE[self.lang].match(text):
            return
        if self.lang == "go" and re.match(r"(?:var|const|type|import)\s*\(", text):
            self.walk(parens[0][0] + 1, parens[0][1], "", None)
            return
        if into and (m := HOLDERS[self.lang].match(head)):
            if any(MARKS[self.lang].search(self.mask[a:b]) for a, b in parens):
                self.spans.append((start, end, UNNAMED))
            else:
                self.walk(into[0] + 1, into[1], "" if re.search(r"\b(?:namespace|module)\b", m[0]) else "class", m[1] or None)
            return
        if into and (not head.strip() or head.strip() == "static" or re.match(rf"(?:[\w$]+\s*:\s*)?{CONTROL}", head)):
            if any(MARKS[self.lang].search(self.mask[a:b]) for a, b in parens):
                self.spans.append((start, end, UNNAMED))
            else:
                for a, b in braces:
                    self.walk(a + 1, b, "", None)
            return
        if not MARKS[self.lang].search(text):
            return
        if self.lang == "js" and (m := AT_ONCE.match(text)):
            # The function that a file runs on the spot, `(() => { ... })();`.
            a = end - len(self.mask[start:end]) + (end - start - len(text)) + m.end() - 1
            b = self.close(a)
            if re.fullmatch(r"\s*(?:\)\s*\([^(){}=]*\)|\([^(){}=]*\)\s*\))\s*(?:\.\s*catch\s*\([\w$.\s]*\)\s*)?", self.mask[b + 1:end]):
                self.walk(a + 1, b, "", None)
                return
        if self.lang == "js" and into and re.search(r"(?:=|\bdefault|(?<!:):)\s*$", head) and not MARKS["js"].search(head):
            # An object: each member stands for itself.
            rest = self.mask[into[1] + 1:end]
            if not MARKS["js"].search(rest):
                self.walk(into[0] + 1, into[1], "object", None)
                return
        rules = NAMED[self.lang] + (MEMBER_JS if inside and self.lang == "js" else [])
        if inside and self.lang == "js":
            rules = MEMBER_JS
        name = next((m[1] for rule in rules if (m := rule.match(text))), None)
        if name == "constructor":
            name = holder
        # A string as a key is blank here, and two names in one statement hide which one a line is.
        if not name or set(name) == {"_"} or not inside and several(text, self.lang):
            name = UNNAMED
        self.spans.append((start, end, name))


def several(text, lang):
    """Whether a `const a = ..., b = ...` gives more than one name."""
    if not re.match(rf"{JS_MODS}(?:const|let|var)\b", text) or lang == "php":
        return False
    depth = 0
    for i, c in enumerate(text):
        depth += (c in "([{") - (c in ")]}")
        if c == "," and not depth and re.match(r",\s*[\w$]+\s*(?::[^=,]*)?=(?![=>])", text[i:]):
            return True
    return False


PHP_PART = re.compile(r"""(?P<out>\?>)|/\*.*?\*/|(?://|\#(?!\[))(?:(?!\?>)[^\n])*|'(?:\\.|[^'\\])*'|"(?:\\.|[^"\\])*"|`(?:\\.|[^`\\])*`"""
                      r"""|<<<[ \t]*(?P<q>['"]?)(?P<doc>\w+)(?P=q)\n.*?^[ \t]*(?P=doc)\b""", re.S | re.M)
PHP_OPEN = re.compile(r"<\?(?:php\b|=)")


def php_only(text):
    """The text with everything outside the PHP tags blank, and a `;` where a tag closes."""
    out, i, last = [], 0, len(text)

    def skip(at):
        opens = PHP_OPEN.search(text, at)
        end = opens.end() if opens else last
        out.append(re.sub(r"[^\n]", " ", text[at:end]))
        return end

    i = skip(0)
    while i < last:
        part = PHP_PART.search(text, i)
        if not part:
            break
        out.append(text[i:part.start()])
        if part["out"]:
            out.append("; ")
            i = skip(part.end())
        else:
            out.append(part[0])
            i = part.end()
    return "".join([*out, text[i:]])
