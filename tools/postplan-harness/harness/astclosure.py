"""Name-level AST closure digest for reviewcache.fidelity_version_hash."""
from __future__ import annotations

import ast
import hashlib
import os

_DYNAMIC_ATTR_CALLS = frozenset({"getattr", "hasattr", "setattr", "delattr"})
_BANNED_CALLS = frozenset({"globals", "locals", "vars", "__import__", "eval", "exec"})
_BANNED_NAMES = frozenset({"importlib", "inspect"})
_BANNED_ATTRS = frozenset({"__dict__", "__doc__"})
# Subpackage modules hashed as whole raw files instead of walked (relative imports of
# level 2 inside them would need package-aware resolution).
_OPAQUE_MODULES = frozenset({"adapters.llm"})


class FailClosed(Exception):
    """The walk cannot prove its closure complete; the caller hashes ""."""


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _import_bindings(stmt) -> dict:
    out = {}
    if isinstance(stmt, ast.Import):
        for a in stmt.names:
            harness = a.name == "harness" or a.name.startswith("harness.")
            out[a.asname or a.name.split(".")[0]] = ("unsupported",) if harness else ("external",)
        return out
    if any(a.name == "*" for a in stmt.names):
        raise FailClosed(f"import * at line {stmt.lineno}")
    top = (stmt.module or "").split(".")[0]
    if stmt.level == 0 and top != "harness":
        return {a.asname or a.name: ("external",) for a in stmt.names}
    if stmt.level > 1:
        return {a.asname or a.name: ("unsupported",) for a in stmt.names}
    sub = stmt.module or "" if stmt.level == 1 else (stmt.module or "")[len("harness"):].lstrip(".")
    for a in stmt.names:
        bound = a.asname or a.name
        if not sub:
            out[bound] = ("module", a.name)
        elif sub in _OPAQUE_MODULES:
            out[bound] = ("opaque", sub)
        elif "." in sub:
            out[bound] = ("unsupported",)
        else:
            out[bound] = ("member", sub, a.name)
    return out


def _bound_names(stmt) -> set:
    """FunctionDef/ClassDef name, else every Store-context Name, nested def/class name and
    import alias inside stmt."""
    if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return {stmt.name}
    names = set()
    for sub in ast.walk(stmt):
        if isinstance(sub, ast.Name) and isinstance(sub.ctx, ast.Store):
            names.add(sub.id)
        elif isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(sub.name)
        elif isinstance(sub, (ast.Import, ast.ImportFrom)):
            for a in sub.names:
                names.add(a.asname or a.name.split(".")[0])
    return names


def _is_main_guard(stmt) -> bool:
    """True for `if __name__ == "__main__":`."""
    if not isinstance(stmt, ast.If) or not isinstance(stmt.test, ast.Compare):
        return False
    t = stmt.test
    return (isinstance(t.left, ast.Name) and t.left.id == "__name__"
            and len(t.comparators) == 1 and isinstance(t.comparators[0], ast.Constant)
            and t.comparators[0].value == "__main__")


class _Module:
    def __init__(self, name, src):
        self.name, self.src = name, src
        self.tree = ast.parse(src)
        self.defs, self.imports, self.always = {}, {}, []
        for i, stmt in enumerate(self.tree.body):
            if i == 0 and isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant):
                continue  # module docstring
            if isinstance(stmt, (ast.Import, ast.ImportFrom)):
                self.imports.update(_import_bindings(stmt))
                continue
            if _is_main_guard(stmt):
                continue
            names = _bound_names(stmt)
            if not names:
                self.always.append(stmt)
            for n in names:
                self.defs.setdefault(n, []).append(stmt)


class _Walk:
    def __init__(self, harness_root, roots, skip):
        self.dir = os.path.join(harness_root, "harness")
        self.roots, self.skip = tuple(roots), frozenset(skip)
        self.mods, self.lines, self.seen, self.included, self.queue = {}, set(), set(), set(), []

    def _load(self, mod):
        if mod not in self.mods:
            with open(os.path.join(self.dir, mod + ".py"), encoding="utf-8") as fh:
                m = _Module(mod, fh.read())
            self.mods[mod] = m
            if mod not in self.roots:
                for stmt in m.always:
                    self._include(m, stmt)
        return self.mods[mod]

    def digest(self) -> str:
        for mod in self.roots:
            m = self._load(mod)
            self.lines.add(f"root:{mod}\0{_sha(ast.dump(m.tree))}")
            self._refs(m, m.tree)
        while self.queue:
            self._resolve(*self.queue.pop())
        return _sha("".join(f"{line}\n" for line in sorted(self.lines)))

    def _resolve(self, mod, name):
        if (mod, name) in self.seen or mod in self.skip or mod in self.roots:
            return
        self.seen.add((mod, name))
        m = self._load(mod)
        if name in m.defs:
            for stmt in m.defs[name]:
                self._include(m, stmt)
        elif name in m.imports:
            self._follow(m.imports[name], bare=True)
        else:
            raise FailClosed(f"{mod}.{name} unresolved")

    def _include(self, m, stmt):
        if (m.name, id(stmt)) in self.included:
            return
        self.included.add((m.name, id(stmt)))
        self._guard(m, stmt)
        bound = ",".join(sorted(_bound_names(stmt))) or "-"
        self.lines.add(f"node:{m.name}:{bound}\0{_sha(ast.dump(stmt))}")
        self._refs(m, stmt)

    def _whole(self, mod):
        if mod in self.skip or mod in self.roots:
            return
        m = self._load(mod)
        self.queue.extend((mod, n) for n in list(m.defs) + list(m.imports))

    def _follow(self, b, bare=False):
        if b[0] == "unsupported":
            raise FailClosed("unsupported harness import")
        if b[0] == "opaque":
            self._opaque(b[1])
        elif b[0] == "member":
            self.queue.append((b[1], b[2]))
        elif b[0] == "module" and bare:
            self._whole(b[1])

    def _opaque(self, sub):
        path = os.path.join(self.dir, *sub.split(".")) + ".py"
        with open(path, "rb") as fh:
            self.lines.add(f"file:{sub}\0{hashlib.sha256(fh.read()).hexdigest()}")

    def _refs(self, m, node):
        local = dict(m.imports)
        for sub in ast.walk(node):
            if isinstance(sub, (ast.Import, ast.ImportFrom)):
                local.update(_import_bindings(sub))
        bases = set()
        for sub in ast.walk(node):
            if isinstance(sub, ast.Attribute) and isinstance(sub.value, ast.Name):
                b = local.get(sub.value.id)
                if b and b[0] == "module":
                    bases.add(id(sub.value))
                    self.queue.append((b[1], sub.attr))
        for sub in ast.walk(node):
            if not isinstance(sub, ast.Name) or id(sub) in bases:
                continue
            if sub.id in local:
                self._follow(local[sub.id], bare=True)
            if sub.id in m.defs:
                self.queue.append((m.name, sub.id))

    def _guard(self, m, stmt):
        for sub in ast.walk(stmt):
            if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Name):
                if sub.func.id in _BANNED_CALLS:
                    raise FailClosed(f"{m.name}: {sub.func.id}() at line {sub.lineno}")
                arg = sub.args[1] if len(sub.args) > 1 else None
                literal = isinstance(arg, ast.Constant) and isinstance(arg.value, str)
                if sub.func.id in _DYNAMIC_ATTR_CALLS and not literal:
                    self._whole(m.name)
            elif isinstance(sub, ast.Name) and sub.id in _BANNED_NAMES:
                raise FailClosed(f"{m.name}: {sub.id} at line {sub.lineno}")
            elif isinstance(sub, ast.Attribute) and (sub.attr in _BANNED_ATTRS or (
                    sub.attr == "modules" and isinstance(sub.value, ast.Name) and sub.value.id == "sys")):
                raise FailClosed(f"{m.name}: .{sub.attr} at line {sub.lineno}")
            elif isinstance(sub, ast.ImportFrom) and any(a.name == "*" for a in sub.names):
                raise FailClosed(f"{m.name}: import * at line {sub.lineno}")


def closure_failure(harness_root, roots, skip=()):
    """The reason the walk fails closed, or None. Tests print it on a red real-tree check."""
    try:
        _Walk(harness_root, roots, skip).digest()
    except (FailClosed, OSError, SyntaxError, UnicodeDecodeError, ValueError) as e:
        return f"{type(e).__name__}: {e}"
    return None


def closure_digest(harness_root, roots, skip=()) -> str:
    """sha256 over the roots' normalized ASTs and every harness statement they reach; "" fails closed."""
    try:
        return _Walk(harness_root, roots, skip).digest()
    except (FailClosed, OSError, SyntaxError, UnicodeDecodeError, ValueError):
        return ""
