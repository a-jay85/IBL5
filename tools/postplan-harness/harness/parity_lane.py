"""JSB parity lane path fence (ADR-0292). Read the ADR before editing.

armable.py lifts arming conditions (5) and (7) for a jsb-port-* or jsb-capture-* PR only
when this module returns "ok": every changed path is on its branch kind's allowlist. This
file sits under tools/postplan-harness/, which no allowlist entry covers, so a lane PR
cannot edit its own fence. Every unexpected input returns a reason string (fail closed)."""
from pathlib import Path

from .armable import is_parity_branch
from .trace_pinned import (CAPTURE_DIR, GOLDEN_DRIVER, GOLDEN_FILES, INERT_DOC_SECTIONS,
                           MAX_CAPTURE_BYTES, PORT_PREFIX, evidence_rel)

SIM_GO_DIR = "engine/internal/sim/"
CAPTURE_SUFFIX = ".jsonl"
OK = "ok"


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


def _capture_path_ok(root, path) -> bool:
    name = path[len(CAPTURE_DIR) + 1:]
    if not path.startswith(CAPTURE_DIR + "/") or "/" in name:
        return False
    if not name.endswith(CAPTURE_SUFFIX) or len(name) <= len(CAPTURE_SUFFIX):
        return False
    size = (Path(root) / path).stat().st_size  # a missing file raises: no lane
    return 0 < size <= MAX_CAPTURE_BYTES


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
        if not (_port_path_ok(path, branch) if port else _capture_path_ok(root, path)):
            return f"outside-lane: {path}"
    return OK


def arm_input_value(root, branch, list_files) -> str:
    """The ArmInputs.parity_lane value. list_files is called here so its errors fail closed."""
    try:
        return verdict(root, branch, list_files())
    except Exception as exc:  # noqa: BLE001 -- fail closed, never raise into arming
        return f"error: {type(exc).__name__}"
