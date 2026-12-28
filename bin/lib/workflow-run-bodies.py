"""Decode the run: and script: bodies of workflow and action files (backlog#2393).

Usage: workflow-run-bodies.py <outdir> <file>...
Writes <outdir>/<index> per file, one record per line, kind TAB line TAB text:
  H  start     T  boolean/number input name    P  on: names pull_request_target
  R  rejected shape    B  body start (text = key)    L  body line    Z  end
bin/check-workflow-run-interpolation reads the records in awk pass 3 and owns every rule
about expressions. This file only finds the bodies. It exits non-zero when it cannot finish.
"""
import os
import posixpath
import re
import sys

try:
    import yaml
except ImportError as e:
    sys.exit(f"workflow-run-bodies: PyYAML is required ({e}). Install python3-yaml (apt) or PyYAML (pip).")

# YAML 1.1 and 1.2 parsers disagree on whether these end a line.
BAD = {"\x85": "U+0085", "\u2028": "U+2028", "\u2029": "U+2029", "\ufeff": "U+FEFF"}


class Loader(yaml.SafeLoader):
    """Composes nodes and records the line of every explicit tag."""

    def __init__(self, stream):
        super().__init__(stream)
        self.tagged = []

    def compose_node(self, parent, index):
        event = self.peek_event()
        if getattr(event, "tag", None) is not None:
            self.tagged.append(event.start_mark.line + 1)
        return super().compose_node(parent, index)


def fold(s):
    # Action input names are case-insensitive: SCRIPT: reaches the action as script.
    return s.strip().upper().casefold()


def clean(s):
    # Every blank or control character becomes a space. awk stops at NUL, and
    # GitHub reads U+00A0 as whitespace inside an expression.
    return "".join(" " if c.isspace() or not c.isprintable() else c for c in s)


def is_scalar(n):
    return isinstance(n, yaml.ScalarNode)


def pairs(n):
    return n.value if isinstance(n, yaml.MappingNode) else []


def get(n, name):
    return [v for k, v in pairs(n) if is_scalar(k) and fold(k.value) == name]


def line_of(n):
    return n.start_mark.line + 1


def body_lines(n, text):
    """Yield (source line, decoded text) for a body, splitting it before each opener."""
    raw = text[n.start_mark.index:n.end_mark.index]
    # An anchor and comments can sit before the body, on lines of their own.
    skip = re.match(r"(?:&\S+)?(?:\s|#[^\n]*)*", raw).end()
    if n.style in ("|", ">"):
        skip = raw.find("\n", skip) + 1 or len(raw)
    first = n.start_mark.line + 1 + raw.count("\n", 0, skip)
    if n.style == "|":
        yield from enumerate(n.value.split("\n"), first)
        return
    # Decoding joins lines here, so pair each opener with the same one in the source.
    at = [first + raw.count("\n", skip, m.start()) for m in re.finditer(r"\$\{\{", raw) if m.start() >= skip]
    if len(at) != n.value.count("${{"):
        at = []
    line = first
    for part in n.value.split("\n"):
        for piece in re.split(r"(?=\$\{\{)", part):
            if at and piece.startswith("${{"):
                line = at.pop(0)
            yield line, piece


def trigger_and_types(doc, out, types):
    for on in get(doc, "on"):
        if is_scalar(on):
            names = [on]
        elif isinstance(on, yaml.SequenceNode):
            names = on.value
        else:
            names = [k for k, _ in pairs(on)]
        for n in names:
            if is_scalar(n) and fold(n.value) == "pull_request_target":
                out.append(f"P\t{line_of(n)}\t")
        for _, event in pairs(on):
            for inputs in get(event, "inputs"):
                for k, decl in pairs(inputs):
                    if is_scalar(k):
                        kinds = [t.value if is_scalar(t) else "" for t in get(decl, "type")]
                        ok = bool(kinds) and all(t in ("boolean", "number") for t in kinds)
                        types.setdefault(k.value.lower(), []).append((k.value, ok))


def bodies(docs, text, out, reject):
    # (node, is-env-map) pairs: one anchored map can be env: here and a step there.
    seen = set()
    stack = [(d, False) for d in reversed(docs)]
    while stack:
        node, env = stack.pop()
        if (id(node), env) in seen:
            continue
        seen.add((id(node), env))
        if isinstance(node, yaml.SequenceNode):
            stack += [(c, False) for c in node.value]
        for k, v in pairs(node):
            name = fold(k.value) if is_scalar(k) else ""
            if is_scalar(k) and "${{" in k.value:
                reject(line_of(k), "expression in a mapping key; this gate cannot tell which key it spells")
            if name == "uses" and not env and is_scalar(v) and v.value.strip().startswith("."):
                if not posixpath.normpath(v.value.strip()).startswith(".github/"):
                    reject(line_of(v), "local action outside .github/ is never scanned by this gate; move it under .github/actions/")
            if name in ("run", "script") and not env and is_scalar(v):
                out.append(f"B\t{line_of(v)}\t{name}")
                out += [f"L\t{line}\t{clean(part)}" for line, part in body_lines(v, text)]
            stack.append((k, False))
            stack.append((v, name == "env"))


def scan(raw):
    out = []

    def reject(line, msg):
        out.append(f"R\t{line}\t{msg}")

    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        reject(1, "file is not UTF-8")
        return out
    for i, line in enumerate(text.split("\n"), 1):
        body = line[:-1] if line.endswith("\r") else line
        if "\r" in body:
            reject(i, "lone carriage return; YAML reads it as a line break and awk does not")
        for c, label in BAD.items():
            if c in body:
                reject(i, f"{label} character; YAML parsers disagree on whether it breaks a line")
    if out:
        return out
    loader = None
    try:
        loader = Loader(text)
        docs = []
        while loader.check_node():
            docs.append(loader.get_node())
        for t in loader.tagged:
            reject(t, "explicit YAML tag; write the key or value without one")
        types = {}
        for doc in docs:
            trigger_and_types(doc, out, types)
        for decls in types.values():
            if all(ok for _, ok in decls):
                out += [f"T\t0\t{clean(name)}" for name, _ in decls]
        bodies(docs, text, out, reject)
    except (yaml.YAMLError, RecursionError, ValueError, OverflowError) as e:
        # PyYAML raises a plain ValueError or OverflowError for an escape past U+10FFFF.
        mark = getattr(e, "problem_mark", None)
        # For a redefined anchor PyYAML names the anchor only in `context`.
        parts = [getattr(e, "context", None), getattr(e, "problem", None)]
        why = clean(": ".join(p for p in parts if p) or type(e).__name__)
        if isinstance(e, yaml.reader.ReaderError):
            at = text.count("\n", 0, e.position) + 1
            why = f"U+{ord(text[e.position]):04X} character is not allowed in YAML"
        elif mark:
            at = mark.line + 1
        else:
            at = loader.line + 1 if loader else 1
        reject(at, "cannot parse as YAML: " + why)
    return out


def main(argv):
    outdir, files = argv[1], argv[2:]
    for i, path in enumerate(files):
        with open(path, "rb") as f:
            records = scan(f.read())
        with open(os.path.join(outdir, str(i)), "w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(["H\t0\t"] + records + ["Z\t0\t"]) + "\n")


if __name__ == "__main__":
    main(sys.argv)
