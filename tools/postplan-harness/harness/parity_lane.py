"""JSB parity lane path fence (ADR-0292). Read the ADR before editing.

armable.py lifts arming conditions (5) and (7) for a jsb-port-* or jsb-capture-* PR only
when this module returns "ok": every changed path is on its branch kind's allowlist, and
the committed HEAD tree holds it as a regular file (a port path HEAD lacks is a deletion and
passes). A symlink, gitlink or folder gets no lane. This file sits under
tools/postplan-harness/, which no allowlist entry covers, so a lane PR
cannot edit its own fence. Every unexpected input returns a reason string (fail closed)."""
import subprocess

from .armable import is_parity_branch
from .trace_pinned import (CAPTURE_DIR, GOLDEN_DRIVER, GOLDEN_FILES, INERT_DOC_SECTIONS,
                           MAX_CAPTURE_BYTES, PORT_PREFIX, evidence_rel)

SIM_GO_DIR = "engine/internal/sim/"
CAPTURE_SUFFIX = ".jsonl"
OK = "ok"
# git tree modes of a regular blob. 120000 symlink, 160000 gitlink and 040000 folder fail.
REGULAR_MODES = frozenset({"100644", "100755"})
GIT_TIMEOUT_S = 30


def _clean(path) -> bool:
    if not isinstance(path, str) or not path or path.startswith("/") or "\\" in path:
        return False
    return all(part not in ("", ".", "..") for part in path.split("/"))


def _port_path_ok(path, branch) -> bool:
    if path in GOLDEN_FILES or path == evidence_rel(branch) or path in INERT_DOC_SECTIONS:
        return True
    # Flat sim .go files only. The golden driver stays off the lane: a PR that edits it
    # and the golden files together could move the golden output with no owner look.
    name = path[len(SIM_GO_DIR):]
    return (path.startswith(SIM_GO_DIR) and "/" not in name and name.endswith(".go")
            and path != GOLDEN_DRIVER)


def _capture_name_ok(path) -> bool:
    name = path[len(CAPTURE_DIR) + 1:]
    if not path.startswith(CAPTURE_DIR + "/") or "/" in name:
        return False
    return name.endswith(CAPTURE_SUFFIX) and len(name) > len(CAPTURE_SUFFIX)


def head_entries(root, paths) -> dict:
    """{path: (mode, size)} for each path in the committed HEAD tree. A path HEAD lacks is
    absent. --literal-pathspecs keeps a path such as ":x" from parsing as pathspec magic.
    Any git failure or timeout raises, so arm_input_value fails closed."""
    out = subprocess.run(
        ["git", "--literal-pathspecs", "-C", str(root), "ls-tree", "-l", "-z", "--full-tree",
         "HEAD", "--", *paths],
        capture_output=True, check=True, timeout=GIT_TIMEOUT_S).stdout
    entries = {}
    for rec in out.split(b"\0"):
        if rec:
            meta, _, name = rec.partition(b"\t")
            mode, _kind, _sha, size = meta.split()
            entries[name.decode("utf-8", "surrogateescape")] = (mode.decode(), size.decode())
    return entries


def _entry_ok(entry, port) -> bool:
    if entry is None:
        return port  # a deletion: allowed on a port path, never a capture
    mode, size = entry
    if mode not in REGULAR_MODES:
        return False
    return port or 0 < int(size) <= MAX_CAPTURE_BYTES


def verdict(root, branch, changed_files) -> str:
    if not is_parity_branch(branch):
        return "not-parity-branch"
    files = list(changed_files or ())
    if not files:
        return "empty-range"
    port = branch.startswith(PORT_PREFIX)
    for path in files:
        if not _clean(path):
            return f"bad-path: {path!r}"
        if not (_port_path_ok(path, branch) if port else _capture_name_ok(path)):
            return f"outside-lane: {path}"
    entries = head_entries(root, files)
    for path in files:
        if not _entry_ok(entries.get(path), port):
            return f"outside-lane: {path}"
    return OK


def arm_input_value(root, branch, list_files) -> str:
    """The ArmInputs.parity_lane value. list_files is called here so its errors fail closed."""
    try:
        return verdict(root, branch, list_files())
    except Exception as exc:  # noqa: BLE001 -- fail closed, never raise into arming
        return f"error: {type(exc).__name__}"
