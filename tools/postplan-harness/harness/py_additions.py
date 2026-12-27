"""What a skip-fixer diff may add to Python tests (a-jay85/IBL5-backlog#2558).

Existing statements are frozen. Only the listed additions pass; anything else is refused.
New code may not write state that outlives the test.

Known limit: a product function that changes its own global when a new test calls it
cannot be seen from the test file. The slim review and /pr-review seats read that.
"""
from __future__ import annotations

import ast
import builtins
import sys
import types
from collections import Counter, deque
from collections.abc import Container, Iterator
from dataclasses import dataclass, replace

FUNCS = (ast.FunctionDef, ast.AsyncFunctionDef)
FunctionNode = ast.FunctionDef | ast.AsyncFunctionDef
# Names pytest reads as settings or hooks.
MAGIC_PREFIXES = ("__", "pytest", "setup", "teardown", "setUp", "tearDown")
MARKS = {"pytest.mark.parametrize", "pytest.mark.usefixtures"}
# A new test under one of these may never run.
IDLE_MARKS = {"skip", "skipif", "xfail"}
# An annotation runs at import too, so it may only name plain types.
ANNOTATION_NODES = (
    ast.Name, ast.Attribute, ast.Constant, ast.Subscript, ast.Tuple, ast.List, ast.BinOp, ast.BitOr, ast.Load
)
HEADER_CALLS = MARKS | {
    "pytest.param", "Path", "dict", "list", "set", "frozenset", "tuple", "range", "str", "bytes", "int", "float"
}
# No NamedExpr, Lambda, Await or comprehension: a header runs at module scope.
HEADER_NODES = (
    ast.Constant, ast.Name, ast.Attribute, ast.Subscript, ast.Slice, ast.Tuple, ast.List, ast.Dict, ast.Set,
    ast.UnaryOp, ast.BinOp, ast.unaryop, ast.operator, ast.Starred, ast.keyword, ast.Call, ast.JoinedStr,
    ast.FormattedValue, ast.arguments, ast.arg, ast.expr_context,
)

Origins = dict[str, set[tuple[str, str | None]]]  # local name -> (top module, imported attribute)
PROCESS_READS = {
    "os": {
        "path", "environ", "sep", "linesep", "pathsep", "name", "devnull", "fspath", "fsencode", "fsdecode",
        "getcwd", "getpid", "listdir", "stat", "lstat", "access", "R_OK", "W_OK", "X_OK", "makedirs", "mkdir",
        "symlink", "chmod", "utime",
    },
    "sys": {"executable", "version_info", "platform", "maxsize", "byteorder", "stdlib_module_names"},
}
# Refused as `other_module.<name>` too, e.g. `case_count.os.chdir`.
PROCESS_MODULES = {
    "os", "sys", "atexit", "builtins", "gc", "importlib", "locale", "logging", "random", "signal", "socket",
    "warnings",
}
SAFE_STDLIB = {
    "ast", "base64", "collections", "contextlib", "copy", "dataclasses", "datetime", "enum", "errno",
    "functools", "hashlib", "io", "itertools", "json", "math", "pathlib", "re", "shlex", "shutil", "string",
    "subprocess", "tempfile", "textwrap", "threading", "time", "types", "typing", "unittest", "urllib", "uuid",
    "xml", "zipfile", "__future__",
}
# Refused as a bare name, unless the file gives the name another meaning.
LEAK_NAMES = {
    "setattr", "delattr", "getattr", "exec", "eval", "compile", "globals", "locals", "vars", "patch",
    "MonkeyPatch", "request", "pytestconfig",
}
# Refused as `anything.<name>` too. The other names are builtins or fixtures, so `re.compile` is harmless.
LEAK_ATTRIBUTES = {
    "setattr", "delattr", "MonkeyPatch", "pytestconfig",
    # Each of these library functions changes the whole process.
    "install_opener", "register_namespace", "settrace", "setprofile", "settrace_all_threads",
    "setprofile_all_threads", "register_archive_format", "register_unpack_format", "unregister_archive_format",
    "unregister_unpack_format", "tzset", "stack_size", "clear_overloads", "installHandler", "removeHandler",
    "registerResult", "addModuleCleanup", "enterModuleContext", "global_enum",
    # `Sequence.register(case_count.Case)`, and a new branch of a `functools.singledispatch` function.
    "register",
}
# Refused as `x.<name>` only when x can be a module: `client.patch("/a")` is harmless.
MODULE_ATTRIBUTES = {"patch", "locale", "logging", "random", "signal", "socket", "warnings"}
# Each can turn off a test of another file. `reader.skip(3)` is harmless.
UNITTEST_SKIPS = {"skip", "skipIf", "skipUnless", "expectedFailure"}
# What `mock.patch` and its helpers call. Each one patches just as well when a test calls it itself.
PRIVATE_PATCHERS = {"_patch", "_patch_dict", "_patch_multiple", "_patch_object"}
# The documented names with one underscore: those of a named tuple and of an `ast` node class.
PUBLIC_UNDERSCORES = {"_asdict", "_attributes", "_field_defaults", "_fields", "_make", "_replace"}
# A name that is a standard module elsewhere, but a harmless value here.
NOT_MODULES = {
    ("collections", "abc"), ("ast", "operator"), ("ast", "keyword"), ("os", "stat"), ("sys", "platform"),
}
# What a pytest request object leads to.
REQUEST_READS = {
    "addfinalizer", "applymarker", "cls", "config", "fixturenames", "getfixturevalue", "instance", "keywords",
    "module", "node", "raiseerror", "session",
}
PLAIN_DECORATORS = {
    "property", "cached_property", "functools.cached_property", "pytest.fixture", "contextmanager",
    "contextlib.contextmanager",
}
DUNDER_READS = {"__file__", "__name__", "__doc__"}
# Every method that changes a list, dict, set or deque in place.
MUTATORS = {name for kind in (list, dict, set, deque) for name in dir(kind)} - {
    name for kind in (tuple, frozenset, types.MappingProxyType) for name in dir(kind)
} - {"fromkeys", "maxlen"} | {"subtract", "move_to_end"}
FRESH = (ast.List, ast.Dict, ast.Set, ast.ListComp, ast.DictComp, ast.SetComp)
FRESH_CALLS = {"dict", "list", "set", "SimpleNamespace"}
BINDERS = (
    *FUNCS, ast.ClassDef, ast.arg, ast.alias, ast.ExceptHandler, ast.MatchAs, ast.MatchStar, ast.MatchMapping,
    *(getattr(ast, name) for name in ("TypeVar", "ParamSpec", "TypeVarTuple") if hasattr(ast, name)),
)
# pytest undoes these when the test ends.
MONKEYPATCH_CALLS = {
    f"monkeypatch.{name}"
    for name in ("setattr", "delattr", "setitem", "delitem", "setenv", "delenv", "chdir", "syspath_prepend")
}
# These undo themselves only when a `with` item opens them.
PATCH_ORIGINS = {("unittest", "patch"), ("unittest", "mock"), ("unittest", None)}
PATCH_CALLS = {
    f"{prefix}{name}"
    for prefix in ("", "mock.", "unittest.mock.")
    for name in ("patch", "patch.object", "patch.dict")
}

# Each changes the process until its `with` block ends.
CONTEXT_CALLS = {"chdir", "redirect_stdout", "redirect_stderr"}
# Each writes the function or class it gets. As a decorator that is the new one below it.
DECORATOR_CALLS = {
    "wraps", "dataclass", "total_ordering", "runtime_checkable", "final", "override", "no_type_check",
    "dataclass_transform", "coroutine",
}
# The only code a new file may run at import: none of these can change a module.
IMPORT_CALLS = HEADER_CALLS - MARKS - {"Path", "pytest.param"} | {"bool", "len", "max", "min", "sorted", "sum"}
IMPORT_LIBRARY_CALLS = {
    "pytest.param", "pytest.fixture", "pathlib.Path", "pathlib.PurePosixPath", "re.compile", "shutil.which",
    "textwrap.dedent", "json.dumps", "datetime.date", "datetime.datetime", "datetime.timedelta",
    "types.SimpleNamespace", "dataclasses.dataclass", "dataclasses.field", "enum.auto", "functools.wraps",
    "os.path.abspath", "os.path.basename", "os.path.dirname", "os.path.exists", "os.path.join",
    "os.path.realpath",
}
PATH_READS = {
    "resolve", "absolute", "joinpath", "with_name", "with_suffix", "relative_to", "as_posix", "exists",
    "is_dir", "is_file", "read_text", "read_bytes", "split", "splitlines", "strip",
}
IMPORT_DECORATORS = {
    "pytest.fixture", "contextlib.contextmanager", "dataclasses.dataclass", "functools.cached_property",
    "functools.total_ordering", "typing.runtime_checkable", "typing.final",
}
BUILTIN_DECORATORS = {"property", "staticmethod", "classmethod"}
# Python runs this method of a class when the file defines a subclass.
SUBCLASS_HOOK = "__init_subclass__"
# A value under one of these is only looked at, so nothing can call it later.
CARRIERS = (ast.List, ast.Tuple, ast.Set, ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.BoolOp)
LOOKERS = (ast.Assert, ast.Compare, ast.UnaryOp, ast.FormattedValue)


@dataclass(frozen=True)
class Known:
    taken: frozenset[str]  # every identifier or string the base file holds, plus builtins
    imports: dict[str, set[tuple[object, ...]]]  # local name -> each import that binds it
    stored: frozenset[str]  # names the base assigns, deletes or defines
    names: "Names"
    star: bool  # the base file has a real `from x import *`
    state: frozenset[str]  # base names that can hold state: all but functions and standard imports


def _strings(node: ast.AST) -> set[str]:
    """Each identifier the node itself holds: id, attr, arg, name, asname, Global names, match captures."""
    found: set[str] = set()
    for _, value in ast.iter_fields(node):
        for item in value if isinstance(value, list) else [value]:
            if isinstance(item, str):
                found |= {item, item.split(".")[0]}
    return found


def _bound(alias: ast.alias) -> str:
    return alias.asname or alias.name.split(".")[0]


def _origin(stmt: ast.Import | ast.ImportFrom, alias: ast.alias) -> tuple[object, ...]:
    return (type(stmt), getattr(stmt, "module", None), getattr(stmt, "level", 0), alias.name, alias.asname)


def _top(module: str) -> str:
    """`os.path` only computes strings, so it does not count as `os`."""
    return module if module == "os.path" else module.split(".")[0]


def _origins(tree: ast.AST) -> Origins:
    origins: Origins = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                top = _top(alias.name) if alias.asname else alias.name.split(".")[0]
                origins.setdefault(_bound(alias), set()).add((top, None))
        elif isinstance(node, ast.ImportFrom):
            top = _top(node.module or "")
            for alias in node.names:
                origin = (alias.name, None) if alias.name in PROCESS_MODULES else (top, alias.name)
                origins.setdefault(alias.asname or alias.name, set()).add(origin)
    return origins


def _binds(node: ast.AST) -> set[str]:
    """The names this node alone gives a value to."""
    if isinstance(node, ast.Name):
        return set() if isinstance(node.ctx, ast.Load) else {node.id}
    if isinstance(node, ast.alias):
        return {_bound(node)}
    if isinstance(node, ast.arg):
        return {node.arg}
    if isinstance(node, ast.MatchMapping):
        return {node.rest} if node.rest else set()
    return {node.name} if isinstance(node, BINDERS) and node.name else set()


@dataclass(frozen=True)
class Names:
    """What the whole file says about its names."""
    origins: Origins
    bound: frozenset[str]  # every name bound anywhere, except by an import
    top_imports: frozenset[str]  # names a plain import binds for the whole module
    classes: frozenset[str]
    writers: frozenset[str]  # methods that write a field of `self`
    self_exposes: bool  # some `self.x = ...` may store a module or a class
    lenders: frozenset[str]  # functions, and fixture names, that may give a module or a class
    aliased: frozenset[str]  # methods a class body reads by name, as in `g = f`
    marks: frozenset[str] = frozenset()  # names that only ever hold a `pytest.mark`

    @property
    def fresh_calls(self) -> set[str]:
        """The builtins that make a new container, unless the file rebinds the name."""
        plain = FRESH_CALLS - {"SimpleNamespace"} - self.bound - set(self.origins)
        if self.origins.get("types") == {("types", None)} and "types" not in self.bound:
            plain.add("types.SimpleNamespace")
        origin = self.origins.get("SimpleNamespace")
        ours = "SimpleNamespace" not in self.bound and origin == {("types", "SimpleNamespace")}
        return plain | ({"SimpleNamespace"} if ours else set())


def _handed_on(value: ast.AST, risky: Container[str]) -> Iterator[ast.Name]:
    """Each risky name a value holds by itself. In `mock.Mock()` the module is only called, so it is not one."""
    parents = {child: node for node in ast.walk(value) for child in ast.iter_child_nodes(node)}
    for name in ast.walk(value):
        if isinstance(name, ast.Name) and isinstance(name.ctx, ast.Load) and name.id in risky:
            node: ast.AST = name
            while isinstance(parents.get(node), ast.Attribute):
                node = parents[node]
            above = parents.get(node)
            if not (isinstance(above, ast.Call) and above.func is node):
                yield name


def _constants(node: ast.AST) -> set[str]:
    return {part.value for part in ast.walk(node) if isinstance(part, ast.Constant) and isinstance(part.value, str)}


def _class_scope(owner: ast.ClassDef) -> Iterator[ast.AST]:
    """What runs in the class body itself. Of a method that is its decorators and defaults."""
    for stmt in owner.body:
        if isinstance(stmt, FUNCS):
            for part in (*stmt.decorator_list, stmt.args):
                yield from ast.walk(part)
        else:
            yield from ast.walk(stmt)


def _names(tree: ast.Module) -> Names:
    nodes = list(ast.walk(tree))
    bound = {name for node in nodes if not isinstance(node, ast.alias) for name in _binds(node)}
    top_level = [stmt for stmt in tree.body if isinstance(stmt, (ast.Import, ast.ImportFrom))]
    top = {_bound(alias) for stmt in top_level for alias in stmt.names}
    classes = [node for node in nodes if isinstance(node, ast.ClassDef)]
    writers = {
        method.name
        for owner in classes
        for method in owner.body
        if isinstance(method, FUNCS)
        for node in ast.walk(method)
        if isinstance(node, ast.Attribute) and not isinstance(node.ctx, ast.Load) and ast.unparse(node.value) == "self"
    }
    origins, class_names = _origins(tree), frozenset(node.name for node in classes)
    self_exposes = any(
        isinstance(node, ast.Assign)
        and any(ast.unparse(target).startswith("self.") for target in node.targets)
        and next(_handed_on(node.value, class_names | set(origins)), None) is not None
        for node in nodes
    )
    aliased = {
        node.id for owner in classes for node in _class_scope(owner)
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load)
    }
    lenders = {
        name
        for node in nodes
        if isinstance(node, FUNCS)
        and any(next(_handed_on(part, class_names | set(origins)), None) is not None for part in node.body)
        # `@pytest.fixture(name="m")` gives the fixture another name.
        for name in {node.name}.union(*(_constants(mark) for mark in node.decorator_list))
    }
    names = Names(
        origins, frozenset(bound), frozenset(top - bound), class_names, frozenset(writers), self_exposes,
        frozenset(lenders), frozenset(aliased),
    )
    held = {target.id: stmt.value for stmt in tree.body if (target := _plain_target(stmt)) is not None}
    count = Counter(name for node in nodes for name in _binds(node))
    marks = {name for name, value in held.items() if count[name] == 1 and _is_mark(value, names)}
    return replace(names, marks=frozenset(marks))


def _state(base: ast.Module) -> frozenset[str]:
    state: set[str] = set()
    for stmt in base.body:
        if isinstance(stmt, (ast.Import, ast.ImportFrom)):
            for alias in stmt.names:
                module = stmt.module if isinstance(stmt, ast.ImportFrom) else alias.name
                standard = not getattr(stmt, "level", 0) and (module or "").split(".")[0] in sys.stdlib_module_names
                if not standard and alias.name != "pytest":
                    state.add(_bound(alias))
        elif isinstance(stmt, ast.ClassDef):
            state.add(stmt.name)
        elif not isinstance(stmt, FUNCS):
            state |= {
                node.id for node in ast.walk(stmt) if isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Load)
            }
    return frozenset(state)


def _known(base: ast.Module, fix: ast.Module) -> Known:
    nodes = list(ast.walk(base))
    taken = set(dir(builtins)).union(*map(_strings, nodes))
    imports: dict[str, set[tuple[object, ...]]] = {}
    stored: set[str] = set()
    for node in nodes:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                imports.setdefault(_bound(alias), set()).add(_origin(node, alias))
        elif isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Load):
            stored.add(node.id)
        elif isinstance(node, (*FUNCS, ast.ClassDef)):
            stored.add(node.name)
    star = any(isinstance(node, ast.ImportFrom) and node.names[0].name == "*" for node in nodes)
    return Known(frozenset(taken), imports, frozenset(stored), _names(fix), star, _state(base))


def _reaches_module(top: str, attr: str) -> bool:
    """`json.codecs` is the `codecs` module, so it must pass the same test as an import of it."""
    return (
        top in sys.stdlib_module_names
        and attr in sys.stdlib_module_names - SAFE_STDLIB
        and (top, attr) not in NOT_MODULES
    )


def _private(name: str) -> bool:
    return name.startswith("_") and not name.startswith("__")


def _bad_origin(top: str, attr: str | None, used: str | None) -> bool:
    if attr in LEAK_ATTRIBUTES | {"patch"} or top == "unittest" and attr in UNITTEST_SKIPS:
        return True
    if top in PROCESS_READS:
        return (attr or used) not in PROCESS_READS[top]
    if top not in sys.stdlib_module_names:
        return False
    name = attr or used or ""
    # `tempfile._os` is the `os` module, and any private name can be such a door.
    return top not in SAFE_STDLIB or _private(name) or _reaches_module(top, name)


def _dotted(node: ast.AST) -> bool:
    while isinstance(node, ast.Attribute):
        node = node.value
    return isinstance(node, ast.Name)


def _counts(node: ast.AugAssign) -> bool:
    """`x += 1`: a list, dict or set raises on it, so it cannot change one in place."""
    value = node.value.operand if isinstance(node.value, ast.UnaryOp) else node.value
    number = isinstance(value, ast.Constant) and isinstance(value.value, (int, float))
    return isinstance(node.op, (ast.Add, ast.Sub)) and number


class Leaks:
    """Finds the nodes of one new statement that can write state living past the test."""

    def __init__(self, root: ast.AST, names: Names, method: bool) -> None:
        self.root, self.names, self.method = root, names, method
        self.nodes = list(ast.walk(root))
        self.parents = {child: node for node in self.nodes for child in ast.iter_child_nodes(node)}
        self.fresh = _fresh_names(root, names.fresh_calls) if isinstance(root, FUNCS) else set()
        self.augmentable = _augmentable(root, names.fresh_calls)
        self.binders: dict[str, list[ast.AST]] = {}
        for node in self.nodes:
            for name in _binds(node):
                self.binders.setdefault(name, []).append(node)
        self.allowed = self._allowed()
        # A module or class that is passed or stored may come back out of any container here.
        risky = names.classes | set(names.origins)
        self.exposed = any(name not in self.allowed for name in _handed_on(root, risky))

    def first(self) -> ast.AST | None:
        return next((node for node in self.nodes if node not in self.allowed and self._leaks(node)), None)

    def _holder(self, node: ast.AST, name: str) -> ast.AST | None:
        """The nearest function whose body holds the node and whose parameters bind the name."""
        child, above = node, self.parents.get(node)
        while above is not None:
            if isinstance(above, (*FUNCS, ast.Lambda)):
                body = above.body if isinstance(above.body, list) else [above.body]
                args = [arg for arg in ast.walk(above.args) if isinstance(arg, ast.arg)]
                if child in body and any(arg.arg == name for arg in args):
                    return above
            child, above = above, self.parents.get(above)
        return None

    def _own_self(self, node: ast.AST) -> bool:
        """True when `self` here is the object a method was called on, so its fields are the test's own."""
        method = self._holder(node, "self")
        if not isinstance(method, FUNCS):
            return False
        first = [*method.args.posonlyargs, *method.args.args][:1]
        if not first or first[0].arg != "self":
            return False
        # After `g = f` in the class body, `A.g(mod)` runs the method with a module as `self`.
        if method.name in self.names.aliased:
            return False
        if method is self.root:
            return self.method
        owner = self.parents.get(method)
        if not isinstance(owner, ast.ClassDef) or owner.keywords:
            return False
        # A metaclass or a `__new__` can make `self` something other than a new object.
        makes_self = any(isinstance(part, FUNCS) and part.name == "__new__" for part in owner.body)
        return _binds_self(method) and not makes_self

    def _allowed(self) -> set[ast.AST]:
        """Annotations, and the parts of a patch call that the test framework undoes."""
        allowed: set[ast.AST] = set()
        with_calls = {
            item.context_expr
            for node in self.nodes
            if isinstance(node, (ast.With, ast.AsyncWith))
            for item in node.items
        }
        for node in self.nodes:
            annotation = node.returns if isinstance(node, FUNCS) else getattr(node, "annotation", None)
            if annotation is not None and all(
                isinstance(part, HEADER_NODES) and not isinstance(part, ast.Call) for part in ast.walk(annotation)
            ):
                allowed.update(ast.walk(annotation))
            if not isinstance(node, ast.Call):
                continue
            callee = ast.unparse(node.func)
            if self._undone(node, callee, node in with_calls):
                allowed.update(ast.walk(node.func))
                if node.args and _dotted(node.args[0]):
                    allowed.update(ast.walk(node.args[0]))
        return allowed

    def _undone(self, call: ast.Call, callee: str, opened: bool) -> bool:
        if callee in MONKEYPATCH_CALLS:
            # Only the fixture undoes its writes, and only a parameter can be the fixture.
            return "monkeypatch" not in self.names.origins and self._holder(call, "monkeypatch") is not None
        if not opened or not self._closes_in_test(call):
            return False
        top = callee.split(".")[0]
        origin = self.names.origins.get(top, set())
        if not origin or top in self.names.bound:
            return False
        if callee in PATCH_CALLS and origin <= PATCH_ORIGINS:
            return True
        attr = callee.removeprefix(f"{top}.") if "." in callee else None
        return all(module == "contextlib" and (name or attr) in CONTEXT_CALLS for module, name in origin)

    def _closes_in_test(self, node: ast.AST) -> bool:
        """True when a `with` block here surely ends before the next test starts.

        A paused generator or coroutine keeps the block open. pytest closes a function-scoped fixture in time.
        """
        above = self.parents.get(node)
        while above is not None and not isinstance(above, FUNCS):
            above = self.parents.get(above)
        if above is None:
            return True
        if isinstance(above, ast.AsyncFunctionDef):
            return False
        if not any(isinstance(part, (ast.Yield, ast.YieldFrom)) for part in _own_scope(above)):
            return True
        return len(above.decorator_list) == 1 and self._function_fixture(above.decorator_list[0])

    def _function_fixture(self, mark: ast.expr) -> bool:
        """`@pytest.fixture` with no scope, or with `scope="function"`."""
        call = mark if isinstance(mark, ast.Call) else None
        plain = self.names.origins.get("pytest") == {("pytest", None)} and "pytest" not in self.names.bound
        if not plain or ast.unparse(call.func if call else mark) != "pytest.fixture":
            return False
        if call is None:
            return True
        return not call.args and all(
            word.arg is not None
            and (word.arg != "scope" or isinstance(word.value, ast.Constant) and word.value.value == "function")
            for word in call.keywords
        )

    def _bad_helper(self, node: ast.AST, name: str | None) -> bool:
        """A library helper that changes the process, or the function or class it is given."""
        if name in CONTEXT_CALLS or name == "update_wrapper":
            return True
        if name not in DECORATOR_CALLS:
            return False
        if isinstance(node, ast.Attribute) and (self._only_looked_at(node) or not self._maybe_module(node.value)):
            return False
        above = self.parents.get(node)
        if isinstance(above, ast.Call) and above.func is node:
            node, above = above, self.parents.get(above)
        return not (isinstance(above, (*FUNCS, ast.ClassDef)) and node in above.decorator_list)

    def _only_looked_at(self, node: ast.AST) -> bool:
        """True for a plain field read, such as `assert result.final` or `r.final == 3`."""
        above = self.parents.get(node)
        while isinstance(above, CARRIERS):
            above = self.parents.get(above)
        return isinstance(above, LOOKERS)

    def _redefined(self, name: str) -> bool:
        """True when a name spelled like a builtin or a fixture surely means something else here."""
        if name in self.names.top_imports:
            return True
        if not isinstance(self.root, FUNCS):
            return False
        # A parameter holds the fixture, and `request = request` or a branch can keep it.
        if any(isinstance(part, ast.arg) and part.arg == name for part in ast.walk(self.root.args)):
            return False
        own = {bound for node in _own_scope(self.root) for bound in _binds(node)}
        # A name bound in a class body or a comprehension leaves the builtin visible around it.
        partial = any(
            name in _binds(part)
            for node in self.nodes
            if isinstance(node, (ast.ClassDef, ast.comprehension))
            for part in ast.walk(node)
        )
        return name in own and not partial

    def _exposes(self, value: ast.AST) -> bool:
        """True when a value can hand on a module or a class of this file by itself."""
        return next(_handed_on(value, self.names.classes | set(self.names.origins)), None) is not None

    def _new_object(self, call: ast.Call) -> bool:
        """`Client()` of a class in this file gives an object. Any other call may return what a container holds."""
        return isinstance(call.func, ast.Name) and call.func.id in self.names.classes

    def _maybe_module(self, node: ast.AST) -> bool:
        """True unless the expression surely gives an object, and no module or class."""
        whole = node
        while isinstance(node, (ast.Attribute, ast.Subscript)):
            node = node.value
        # `d["m"] = mock` makes `d["m"]` a module, although `d` itself is a plain dict.
        if self.exposed and (node is not whole or isinstance(node, ast.Call) and not self._new_object(node)):
            return True
        if isinstance(node, ast.Call):
            called = ast.unparse(node.func).split(".")[-1]
            return called == "type" or called in self.names.lenders or any(map(self._exposes, [*node.args, *node.keywords]))
        if not isinstance(node, ast.Name):
            return not isinstance(node, (ast.Constant, ast.JoinedStr, ast.BinOp))
        if node.id == "self" and self._own_self(node):
            return self.names.self_exposes
        if node.id in self.names.origins or node.id in self.names.classes or node.id not in self.binders:
            return True
        return not all(self._gives_object(binder, node) for binder in self.binders[node.id])

    def _lent(self, name: str) -> bool:
        """True when a fixture of this file, or a parametrize mark of the test, may pass a module or a class."""
        marks = self.root.decorator_list if isinstance(self.root, FUNCS) else []
        return name in self.names.lenders or any(map(self._exposes, marks))

    def _gives_object(self, binder: ast.AST, use: ast.Name) -> bool:
        above = self.parents.get(binder)
        if isinstance(binder, ast.arg):
            # pytest passes a fixture to a test. Any other function takes what its caller passes.
            is_test = isinstance(self.root, FUNCS) and self.root.name.startswith("test")
            return is_test and self.parents.get(above) is self.root and not self._lent(binder.arg)
        if isinstance(above, ast.Assign):
            value: ast.expr = above.value
        elif isinstance(above, ast.withitem):
            value = above.context_expr
        else:
            return False
        inner = [part for part in ast.walk(value) if isinstance(part, ast.Name) and part.id == use.id]
        return isinstance(value, ast.Call) and not inner and not self._maybe_module(value)

    def _set_just_before(self, node: ast.AugAssign) -> bool:
        """`self.x = []` above `self.x += [1]` in one method body, with no other use of `self` between."""
        method = self._holder(node, "self")
        if not isinstance(method, FUNCS) or node not in method.body:
            return False
        for stmt in reversed(method.body[: method.body.index(node)]):
            targets = [ast.dump(target) for target in stmt.targets] if isinstance(stmt, ast.Assign) else []
            if targets == [ast.dump(node.target)]:
                return isinstance(stmt.value, ast.Constant) or _is_fresh(stmt.value, self.names.fresh_calls)
            if any(isinstance(part, ast.Name) and part.id == "self" for part in ast.walk(stmt)):
                return False
        return False

    def _bad_augment(self, node: ast.AugAssign) -> bool:
        """`x += [1]` changes the list `x` points at, which may belong to the module or the class."""
        if isinstance(node.target, ast.Name):
            # In a class body, even inside an `if` there, the name can still be the module's.
            scope = self.parents.get(node)
            while scope is not None and not isinstance(scope, (*FUNCS, ast.ClassDef)):
                scope = self.parents.get(scope)
            in_function = isinstance(scope, FUNCS)
            return not _counts(node) and not (in_function and node.target.id in self.augmentable)
        return not _counts(node) and not self._set_just_before(node)

    def _bad_request(self, node: ast.Attribute) -> bool:
        """`capsys.request.config` leads to pytest itself. `urllib.request` and `client.request(...)` do not."""
        above = self.parents.get(node)
        origin = self.names.origins.get(node.value.id, set()) if isinstance(node.value, ast.Name) else set()
        if origin == {("urllib", None)} or (isinstance(above, ast.Call) and above.func is node):
            return False
        return not isinstance(above, ast.Attribute) or above.attr in REQUEST_READS

    def _bad_attribute(self, node: ast.Attribute, used: str | None) -> bool:
        if node.attr in LEAK_ATTRIBUTES or (node.attr.startswith("__") and node.attr not in DUNDER_READS):
            return True
        if node.attr == "request" and self._bad_request(node):
            return True
        # `Fake.write(mod)` runs a method with any object as its `self`.
        if node.attr in self.names.writers and self._may_unbind(node.value):
            return True
        name = node.attr.lstrip("_")
        if name in MODULE_ATTRIBUTES and not self._maybe_module(node.value):
            return False
        if node.attr == "patch" or name in PROCESS_MODULES and _bad_origin(name, None, used):
            return True
        if node.attr in PRIVATE_PATCHERS | UNITTEST_SKIPS and self._maybe_module(node.value):
            return True
        root = ast.unparse(node.value).split(".")[0] if _dotted(node.value) else ""
        tops = {top for top, _ in self.names.origins.get(root, ())}
        # In `mock._patch_dict` the name `mock` is harmless, and only the next one is the way in.
        if _private(node.attr) and node.attr not in PUBLIC_UNDERSCORES and tops & sys.stdlib_module_names:
            return True
        return any(_reaches_module(top, node.attr) for top in tops)

    def _may_unbind(self, value: ast.expr) -> bool:
        """True when a value can be a class of this file."""
        if isinstance(value, ast.Name) and value.id in self.names.origins:
            return False
        return self._maybe_module(value)

    def _in_class_body(self, node: ast.AST) -> bool:
        above = self.parents.get(node)
        while above is not None and not isinstance(above, (*FUNCS, ast.Lambda, ast.ClassDef)):
            above = self.parents.get(above)
        return isinstance(above, ast.ClassDef)

    def _leaks(self, node: ast.AST) -> bool:
        if isinstance(node, ast.Global):
            return True
        if isinstance(node, (ast.Import, ast.ImportFrom)) and self._in_class_body(node):
            return True
        if isinstance(node, ast.AugAssign) and self._bad_augment(node):
            return True
        # `self` and `monkeypatch` are trusted by name, so only a parameter may bind them.
        if not isinstance(node, ast.arg) and _binds(node) & {"self", "monkeypatch"}:
            return True
        above = self.parents.get(node)
        used = above.attr if isinstance(above, ast.Attribute) else None
        if isinstance(node, (ast.Attribute, ast.Subscript)):
            owner = node.value.id if isinstance(node.value, ast.Name) else None
            own_field = owner == "self" and isinstance(node, ast.Attribute) and self._own_self(node)
            if not isinstance(node.ctx, ast.Load) and owner not in self.fresh and not own_field:
                return True
        fresh = self.fresh
        if isinstance(node, ast.Attribute):
            if node.attr in MUTATORS and owner not in fresh:
                return True
            return self._bad_helper(node, node.attr) or self._bad_attribute(node, used)
        if isinstance(node, ast.MatchClass):
            # `case object(clear=wipe)` reads any attribute, so it would pass every check on attributes.
            return bool(node.kwd_attrs)
        if isinstance(node, ast.Name):
            if node.id in LEAK_NAMES and not self._redefined(node.id):
                return True
            if node.id.startswith("__") and node.id not in DUNDER_READS:
                return True
            origins = self.names.origins.get(node.id, ())
            return any(_bad_origin(top, attr, used) or self._bad_helper(node, attr) for top, attr in origins)
        return False


def _own_scope(func: FunctionNode) -> Iterator[ast.AST]:
    stack: list[ast.AST] = list(func.body)
    while stack:
        node = stack.pop()
        yield node
        if not isinstance(node, (*FUNCS, ast.Lambda, ast.ClassDef)):
            stack.extend(ast.iter_child_nodes(node))


def _is_fresh(value: ast.expr, calls: set[str]) -> bool:
    if isinstance(value, ast.Call):
        return _dotted(value.func) and ast.unparse(value.func) in calls
    return isinstance(value, FRESH)


def _plain_target(node: ast.AST) -> ast.Name | None:
    """The one name that `x = ...` or `x: T = ...` sets."""
    if isinstance(node, ast.Assign) and len(node.targets) == 1:
        target = node.targets[0]
    elif isinstance(node, ast.AnnAssign) and node.value is not None:
        target = node.target
    else:
        return None
    return target if isinstance(target, ast.Name) else None


def _fresh_names(func: FunctionNode, calls: set[str]) -> set[str]:
    """Names that surely hold an object the test made."""
    plain = {
        target
        for node in _own_scope(func)
        if (target := _plain_target(node)) is not None and _is_fresh(node.value, calls)
    }
    rebound = {name for node in ast.walk(func) if isinstance(node, BINDERS) for name in _strings(node)}
    stores = [
        node for node in ast.walk(func) if isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Load)
    ]
    # `x += [1]` keeps the object x already holds.
    kept = {node.target for node in _own_scope(func) if isinstance(node, ast.AugAssign)}
    dirty = {node.id for node in stores if node not in plain | kept}
    return {node.id for node in stores if node in plain} - dirty - rebound


def _augmentable(root: ast.AST, calls: set[str]) -> set[str]:
    """Names `+=` may touch: every other store gives them a literal or an object the test made."""
    plain = {
        target
        for node in ast.walk(root)
        if (target := _plain_target(node)) is not None
        and (isinstance(node.value, ast.Constant) or _is_fresh(node.value, calls))
    }
    augmented = {node.target for node in ast.walk(root) if isinstance(node, ast.AugAssign)}
    dirty = {
        node.id
        for node in ast.walk(root)
        if isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Load) and node not in plain | augmented
    }
    rebound = {name for node in ast.walk(root) if isinstance(node, BINDERS) for name in _strings(node)}
    return {node.id for node in plain} - dirty - rebound


def first_leak(stmt: ast.AST, names: Names, method: bool = False) -> ast.AST | None:
    """The first node of a new statement that can write state living past the test.

    method says that a class holds the statement.
    """
    if isinstance(stmt, ast.ClassDef):
        marks = [mark for mark in stmt.decorator_list if not _plain_decorator(mark, names)]
        header = [*marks, *stmt.bases, *stmt.keywords]
        found = [first_leak(part, names) for part in header]
        # A metaclass or a `__new__` can make `self` something other than a new object.
        makes_self = any(isinstance(part, FUNCS) and part.name == "__new__" for part in stmt.body)
        plain = not stmt.keywords and not makes_self
        found += [first_leak(part, names, plain and _binds_self(part)) for part in stmt.body]
        return next((bad for bad in found if bad is not None), None)
    return Leaks(stmt, names, method).first()


def _binds_self(stmt: ast.stmt) -> bool:
    """A decorator other than these can pass something else as `self`."""
    if not isinstance(stmt, FUNCS):
        return False
    marks = [ast.unparse(mark.func if isinstance(mark, ast.Call) else mark) for mark in stmt.decorator_list]
    return all(mark in PLAIN_DECORATORS or mark.startswith("pytest.mark.") for mark in marks)


def _shell(node: ast.ClassDef) -> list[list[str]]:
    parts = (node.decorator_list, node.bases, node.keywords, getattr(node, "type_params", []))
    return [[ast.dump(item) for item in part] for part in parts]


def _plain_mark(mark: ast.expr) -> bool:
    """`pytest.mark.<name>`, bare or called once on literals, so it runs no other code at import."""
    if isinstance(mark, ast.Call) and ast.unparse(mark.func) in MARKS:
        return True
    values: list[ast.expr] = []
    if isinstance(mark, ast.Call):
        values = [*mark.args, *(keyword.value for keyword in mark.keywords)]
        mark = mark.func
    if not isinstance(mark, ast.Attribute) or ast.unparse(mark.value) != "pytest.mark" or mark.attr in IDLE_MARKS:
        return False
    return all(map(_literal, values))


def _literal(node: ast.expr) -> bool:
    try:
        ast.literal_eval(node)
    except (ValueError, TypeError):
        return False
    return True


def _plain_annotations(func: FunctionNode, state: frozenset[str]) -> bool:
    """False for a note that runs code. Indexing a defaultdict changes it, so old state may not be indexed."""
    notes = [part.annotation for part in ast.walk(func.args) if isinstance(part, ast.arg)]
    parts = [part for note in [*notes, func.returns] if note is not None for part in ast.walk(note)]
    indexed = {
        name.id
        for part in parts
        if isinstance(part, ast.Subscript)
        for name in ast.walk(part.value)
        if isinstance(name, ast.Name)
    }
    return all(isinstance(part, ANNOTATION_NODES) for part in parts) and not indexed & state


def _plain_header(func: FunctionNode, state: frozenset[str]) -> bool:
    if func.args.defaults or any(func.args.kw_defaults) or getattr(func, "type_params", []):
        return False
    if not all(map(_plain_mark, func.decorator_list)) or not _plain_annotations(func, state):
        return False
    parts = [*func.decorator_list, func.args, *([func.returns] if func.returns else [])]
    return all(
        isinstance(node, HEADER_NODES)
        and (not isinstance(node, ast.Call) or node in func.decorator_list or ast.unparse(node.func) in HEADER_CALLS)
        for part in parts
        for node in ast.walk(part)
    )


def _known_module(stmt: ast.Import | ast.ImportFrom, alias: ast.alias) -> bool:
    """The standard library, `pytest`, `harness` or `runner`, and no test file."""
    module = stmt.module if isinstance(stmt, ast.ImportFrom) else alias.name
    top = (module or "").split(".")[0]
    # Importing a fixture from a tests helper switches it on for the whole file.
    if getattr(stmt, "level", 0) or top == "__future__" or top not in sys.stdlib_module_names | {"harness", "pytest", "runner"}:
        return False
    # The fixer can write any test file, and importing one runs its code before every old test.
    return not any(part.startswith("test_") for part in f"{module}.{alias.name}".split("."))


def _helper_import(test: ast.AST, known: Known) -> ast.AST | None:
    """An import inside a new test that runs a helper or test file the old file does not import."""
    for node in ast.walk(test):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                if not _known_module(node, alias) and _origin(node, alias) not in known.imports.get(_bound(alias), ()):
                    return node
    return None


def _safe_import(stmt: ast.Import | ast.ImportFrom, alias: ast.alias, known: Known) -> bool:
    name = _bound(alias)
    # A repeat of the only binding changes nothing, unless the file later wraps the name.
    if known.imports.get(name) == {_origin(stmt, alias)} and name not in known.stored:
        return True
    if not _known_module(stmt, alias):
        return False
    # pytest collects an imported name that starts like a test, and runs it first.
    if name.startswith(("test", "Test")):
        return False
    if alias.name == "*" or name in known.taken:
        return False
    return _plain_binding(stmt, alias)


def _plain_binding(stmt: ast.Import | ast.ImportFrom, alias: ast.alias) -> bool:
    """False if the name is one pytest calls or reads, because it does so for an imported name too."""
    plain_pytest = isinstance(stmt, ast.Import) and alias.name == "pytest" and alias.asname is None
    return plain_pytest or not (alias.asname or alias.name).startswith(MAGIC_PREFIXES)


def _refusal(stmt: ast.stmt, known: Known, new_class: bool = False) -> ast.AST | None:
    """The node that makes a new statement unacceptable, or None. new_class says a new class holds it."""
    if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant):
        return None
    # A star import can bind any name, so nothing is provably new beside one.
    if known.star:
        return stmt
    if isinstance(stmt, FUNCS):
        if not stmt.name.startswith("test") or stmt.name in known.taken or not _plain_header(stmt, known.state):
            return stmt
        return _helper_import(stmt, known) or first_leak(stmt, known.names, new_class)
    if isinstance(stmt, ast.ClassDef):
        if not stmt.name.startswith("Test") or stmt.name in known.taken or any(_shell(stmt)):
            return stmt
        inner = replace(known, taken=frozenset(dir(builtins)))
        return next((bad for child in stmt.body if (bad := _refusal(child, inner, True)) is not None), None)
    if isinstance(stmt, (ast.Import, ast.ImportFrom)):
        # The leak checks read a bare name's origin, so `self.putenv` after such an import looks harmless.
        if new_class:
            return stmt
        return None if all(_safe_import(stmt, alias, known) for alias in stmt.names) else stmt
    if not isinstance(stmt, ast.Assign):
        return stmt
    if not _literal(stmt.value):
        return stmt
    new_names = all(
        isinstance(target, ast.Name)
        and target.id not in known.taken
        and not target.id.startswith((*MAGIC_PREFIXES, "test", "Test"))
        for target in stmt.targets
    )
    return None if new_names else stmt


def _changes(base: list[ast.stmt], fix: list[ast.stmt], known: Known) -> list[str]:
    expected = [ast.dump(node) for node in base]
    left = Counter(expected)
    kept: list[str] = []
    found: list[str] = []
    for stmt in fix:
        key = ast.dump(stmt)
        if left[key]:
            left[key] -= 1
            kept.append(key)
            continue
        bad = _refusal(stmt, known)
        # pytest runs a file top down, so a new test above old code can change what an old test reads.
        if bad is None and isinstance(stmt, (*FUNCS, ast.ClassDef)) and len(kept) < len(expected):
            bad = stmt
        if bad is not None:
            why = "adds code that can change an existing test"
            if known.star:
                why += ", because `import *` can bind any name"
            found.append(f"line {bad.lineno} {why}")
    if not found and +left:
        found.append("an existing statement is gone, or an added string hides it")
    elif not found and kept != expected:
        # `LIMIT = 1` above `LIMIT = 2` means something else the other way round.
        found.append("existing statements changed their order")
    return found


def unsafe_additions(label: str, base_source: bytes, fix_source: bytes) -> list[str]:
    """An existing file may only gain new tests, and harmless imports and constants."""
    base, fix = ast.parse(base_source), ast.parse(fix_source)
    return [f"{label}: {reason}" for reason in _changes(base.body, fix.body, _known(base, fix))]


def _full_name(node: ast.expr, names: Names) -> str | None:
    """`P` is `pathlib.Path` after `from pathlib import Path as P`. A plain builtin keeps its own name."""
    if not _dotted(node):
        return None
    first, *rest = ast.unparse(node).split(".")
    if first in names.bound:
        return None
    origin = names.origins.get(first)
    if origin is None:
        return first if hasattr(builtins, first) and not rest else None
    if len(origin) != 1:
        return None
    [(module, attr)] = origin
    return ".".join([module, *([attr] if attr else []), *rest])


def _is_mark(node: ast.expr, names: Names) -> bool:
    """`pytest.mark.slow`, `pytest.mark.skipif(...)`, or a name every binding of which is one of these."""
    if isinstance(node, ast.Name) and node.id in names.marks:
        return True
    name = _full_name(node.func if isinstance(node, ast.Call) else node, names)
    return name is not None and name.startswith("pytest.mark.")


def _may_mark_its_argument(call: ast.Call) -> bool:
    """`pytest.mark.skip(f)` marks `f` itself, so `f` can be a test of another file.

    pytest does this when a mark gets one function or class and no keyword.
    """
    if any(word.arg is not None for word in call.keywords):
        return False
    if any(isinstance(arg, ast.Starred) for arg in call.args):
        return True
    return len(call.args) == 1 and not isinstance(call.args[0], (*FRESH, ast.Constant, ast.JoinedStr, ast.Compare))


def _harmless_call(call: ast.Call, names: Names) -> bool:
    """True when a call at import only makes a value.

    `ids=f` is refused, because pytest calls `f` while it collects.
    """
    if any(
        word.arg in (None, "ids", "key") and not isinstance(word.value, (*FRESH, ast.Constant)) for word in call.keywords
    ):
        return False
    if _is_mark(call, names):
        return not _may_mark_its_argument(call)
    name = _full_name(call.func, names)
    if name is not None:
        return name in IMPORT_CALLS | IMPORT_LIBRARY_CALLS
    return isinstance(call.func, ast.Attribute) and call.func.attr in _value_methods(call.func.value, names)


def _value_methods(value: ast.expr, names: Names) -> set[str]:
    """The methods import code may call on a string literal, or on a path it made."""
    while isinstance(value, (ast.Attribute, ast.Subscript, ast.Call, ast.BinOp)):
        if isinstance(value, ast.Call) and _full_name(value.func, names) == "pathlib.Path":
            return PATH_READS
        if isinstance(value, ast.BinOp):
            value = value.left
        else:
            value = value.func if isinstance(value, ast.Call) else value.value
    text = isinstance(value, ast.JoinedStr) or isinstance(value, ast.Constant) and isinstance(value.value, str)
    return set(dir(str)) if text else set()


def _runs_only_values(node: ast.AST, names: Names) -> bool:
    """True when nothing under the node can run other code while Python imports the file."""
    if isinstance(node, ast.Lambda):
        return _runs_only_values(node.args, names)
    if isinstance(node, (ast.Await, ast.Yield, ast.YieldFrom, ast.NamedExpr)):
        return False
    if isinstance(node, ast.Call) and not _harmless_call(node, names):
        return False
    return all(_runs_only_values(child, names) for child in ast.iter_child_nodes(node))


def _plain_decorator(mark: ast.expr, names: Names) -> bool:
    if isinstance(mark, ast.Call) or _is_mark(mark, names):
        return _runs_only_values(mark, names)
    return _full_name(mark, names) in IMPORT_DECORATORS | BUILTIN_DECORATORS


def _quiet_at_import(stmt: ast.stmt, names: Names) -> bool:
    """True when a function, class or assignment runs no other code while Python imports the file."""
    if isinstance(stmt, FUNCS):
        header = [stmt.args, *([stmt.returns] if stmt.returns else [])]
        return stmt.name != SUBCLASS_HOOK and all(_plain_decorator(mark, names) for mark in stmt.decorator_list) and all(
            _runs_only_values(part, names) for part in header
        )
    if isinstance(stmt, ast.ClassDef):
        # A base class of the product can run its `__init_subclass__`, and a metaclass runs too.
        return (
            all(_plain_decorator(mark, names) for mark in stmt.decorator_list)
            and all(_plain_base(base, names) for base in stmt.bases)
            and all(isinstance(word.value, ast.Constant) for word in stmt.keywords)
            and all(_quiet_at_import(part, names) for part in stmt.body)
        )
    if isinstance(stmt, (ast.Assign, ast.AnnAssign)):
        targets = stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target]
        values = [stmt.value, getattr(stmt, "annotation", None)]
        return all(isinstance(target, ast.Name) and target.id != SUBCLASS_HOOK for target in targets) and all(
            _runs_only_values(part, names) for part in values if part is not None
        )
    return isinstance(stmt, ast.Pass) or isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant)


def _plain_base(base: ast.expr, names: Names) -> bool:
    if isinstance(base, ast.Subscript):
        return _plain_base(base.value, names) and _runs_only_values(base.slice, names)
    if isinstance(base, ast.Name) and base.id in names.classes and base.id not in names.origins:
        return True
    name = _full_name(base, names)
    return name is not None and name.split(".")[0] in sys.stdlib_module_names | set(dir(builtins))


def _safe_at_import(stmt: ast.stmt, names: Names) -> bool:
    """A statement of a new file that cannot change a test in another file."""
    if isinstance(stmt, ast.Expr):
        return isinstance(stmt.value, ast.Constant)
    if isinstance(stmt, (ast.Import, ast.ImportFrom)):
        return all(alias.name != "*" and _plain_binding(stmt, alias) for alias in stmt.names)
    if isinstance(stmt, (*FUNCS, ast.ClassDef)):
        named = not stmt.name.startswith(MAGIC_PREFIXES)
        return named and _quiet_at_import(stmt, names) and first_leak(stmt, names) is None
    if isinstance(stmt, (ast.Assign, ast.AnnAssign)) and stmt.value is not None:
        targets = stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target]
        named = all(
            isinstance(target, ast.Name) and not target.id.startswith((*MAGIC_PREFIXES, "test", "Test"))
            for target in targets
        )
        return named and _quiet_at_import(stmt, names) and first_leak(stmt.value, names) is None
    return False


def new_file_additions(label: str, source: bytes) -> list[str]:
    """Fixtures and helpers pass, because pytest scopes them to the file that defines them."""
    tree = ast.parse(source)
    names = _names(tree)
    return [
        f"{label}: line {stmt.lineno} adds code that can change tests in other files"
        for stmt in tree.body
        if not _safe_at_import(stmt, names)
    ]


def declared_tests(source: bytes) -> Counter[tuple[tuple[str, ...], str]]:
    """Every test function at any depth, keyed by its enclosing class and function names."""
    found: Counter[tuple[tuple[str, ...], str]] = Counter()

    def walk(node: ast.AST, scope: tuple[str, ...]) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, FUNCS) and child.name.startswith("test"):
                found[(scope, child.name)] += 1
            walk(child, (*scope, child.name) if isinstance(child, (*FUNCS, ast.ClassDef)) else scope)

    walk(ast.parse(source), ())
    return found
