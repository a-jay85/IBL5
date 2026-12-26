"""Whether production loads a changed file, for the diff judge in master_red_fix.py.

A shared test library has no test path of its own, so only what loads it tells it apart from
production code. Each rule asks for proof that production uses the file or the function. Without
that proof the edit goes to the owner. `git grep` reads the base, so a PR can not add the proof.
"""

import posixpath
import re

JS = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs")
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
DEFS = {
    ".go": r"^func\s+(?:\([^)]*\)\s*)?(\w+)",
    ".py": r"^\s*(?:async\s+)?def\s+(\w+)",
    ".php": r"^\s*(?:(?:final|abstract|public|protected|private|static)\s+)*function\s+&?(\w+)",
    **dict.fromkeys(JS, r"^\s*(?:export\s+)?(?:default\s+)?(?:async\s+)?function\s*\*?\s*(\w+)|^\s*(?:export\s+)?const\s+(\w+)\s*=\s*(?:async\s*)?\("),
}
SH_DEF = r"^\s*(?:function\s+)?([A-Za-z_][\w-]*)\s*\(\)|^\s*function\s+([A-Za-z_][\w-]*)"
SHELL_PATHS = ["bin", "ibl5/bin", "tools", ".claude", ".github", "*.sh", "*.bash"]
USE_PATHS = {".go": ["*.go"], ".py": ["*.py", "bin", ".claude"], ".php": ["*.php", "bin", "ibl5/bin"],
             **dict.fromkeys(JS, [*(f"*{end}" for end in JS), "*.php", "*.html"])}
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
    if path.endswith(JS):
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
        stem = name.split(".")[0] if path.endswith(JS) else name.rsplit(".", 1)[0]
        word = re.escape(stem)
        what = kind(path)
        if what == "php":
            found = self.grep(stem, re.compile(rf"{COMMENT}.*\b{word}\b"), ["*.php", "bin", "ibl5/bin"])
            # Another folder may hold a class of the same name, so a user from elsewhere spells the namespace.
            space = re.escape(posixpath.basename(folder))
            full = found if folder == "ibl5/classes" else self.grep(
                stem, re.compile(rf"{COMMENT}.*\b{space}\\{{1,2}}{word}\b"), ["*.php", "bin", "ibl5/bin"])
            found = {user for user in found if user in full or posixpath.dirname(user) == folder}
        elif what == "js":
            found = self.grep(stem, re.compile(rf"{COMMENT}.*(?<![\w.-]){word}(?:\.\w+)*(?:['\"`?]|$)"),
                              [*(f"*{end}" for end in JS), "*.php", "*.html", "*package.json"])
        else:
            found = self.grep(name, re.compile(rf"{COMMENT}.*(?<![\w.-]){re.escape(name)}(?![\w-])"), ["."])
            if path.endswith(".py"):
                found |= self.grep(stem, re.compile(rf"^\s*(?:from\s+|import\s+(?:.*,\s*)?){word}\b"), ["*.py", "bin"])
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
        """The name of a changed function that production does not use, or None."""
        end = posixpath.splitext(path)[1]
        shell = end in (".sh", ".bash") or not end and re.match(r"(?:ibl5/)?bin/", path)
        if end not in DEFS and not shell:
            return None
        rx = re.compile(SH_DEF if shell else DEFS[end])
        paths = SHELL_PATHS if shell else USE_PATHS[end]
        before, after = functions(rx, old, end == ".py"), functions(rx, new, end == ".py")
        for name in sorted(before.keys() - {None}):
            if before[name] != after.get(name) and not self.used(name, before, path, paths):
                return name
        # A shell harness that sources the library would run a new function instead of its own.
        for name in sorted(after.keys() - before.keys()) if shell else ():
            if any(self.is_test(user) for user in self.callers(name, paths)) and not self.used(name, before, path, paths):
                return name
        return None

    def callers(self, name, paths):
        word = re.escape(name)
        return self.grep(name, re.compile(
            rf"{COMMENT}(?!\s*(?:[a-z]+\s+)*(?:function|func|def)\s+(?:\([^)]*\)\s*)?&?{word}\b)(?!\s*{word}\s*\(\))"
            rf".*(?<![\w-]){word}(?![\w-])"), paths)

    def used(self, name, bodies, path, paths):
        """Whether production calls the function. A call from the same file counts when the
        function around it is used."""
        seen, todo = {name}, [name]
        while todo:
            one = todo.pop()
            # The language calls these itself.
            if one in ("main", "init") or one.startswith("__"):
                return True
            # Entry points first, because they need no search of their own.
            if any(self.runs(user) for user in sorted(self.callers(one, paths) - {path}, key=lambda user: kind(user) is not None)):
                return True
            call = re.compile(rf"{COMMENT}.*(?<![\w-]){re.escape(one)}(?![\w-])")
            around = {outer for outer, lines in bodies.items() if outer != one and any(call.search(line) for line in lines)}
            if None in around:
                return True
            todo += around - seen
            seen |= around
        return False


def functions(rx, lines, by_indent):
    """Each function with its lines, and the lines outside any function under None."""
    out, name, depth = {}, None, 0
    for line in lines:
        indent = len(line) - len(line.lstrip())
        if m := rx.search(line):
            name, depth = next(g for g in m.groups() if g), indent
            out.setdefault(name, []).append(line.strip())
            if not by_indent and line.rstrip().endswith(("}", "};")):
                name = None
            continue
        if by_indent and name and line.strip() and indent <= depth and not line.lstrip().startswith((")", "#")):
            name = None
        out.setdefault(name, []).append(line.strip())
        if not by_indent and indent == depth and line.lstrip().startswith("}"):
            name = None
    return out
