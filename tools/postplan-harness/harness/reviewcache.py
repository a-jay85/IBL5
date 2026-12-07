"""Cross-run review cache keyed on the PR diff's patch-id.

One record per slug, `<state_dir>/<slug>.reviewcache.json`, holds two
independent reusable arms (review, fidelity) under one key: the
patch-id of the PR diff after Phase 4.5, the plan file hash, a computed
harness/prompt version hash per arm (review, fidelity), the PR title and the sorted file list.

Every reader fails closed: a missing, unreadable, schema-mismatched or
other-PR record is a miss, and the arm runs in full.
"""
from __future__ import annotations

import hashlib
import json
import os
import sys

from harness.statefile import safe_slug
from harness import astclosure

SCHEMA_VERSION = 4
# Prompt-defining sources per arm, relative to the harness root (tools/postplan-harness).
# runner.py is deliberately absent: it changes on every harness PR and would void
# the cache for edits that never touch a prompt.
REVIEW_SOURCE_FILES = (
    "harness/review.py",
    "harness/labels.py",
    "harness/schemas.py",
    "harness/reviewcache.py",
    "harness/classify.py",
    "harness/review_depth.py",
    "harness/gate_backtest.py",
    "harness/verdictcache.py",
)
# Fidelity roots hash whole (AST-normalized); astclosure hashes every harness name they
# reach. reviewcache.py is no root: only file_delta, subset_diff and per_file_patch_ids
# reach the reviewer, through fidelity_delta. SCHEMA_VERSION versions the self-hash code.
FIDELITY_ROOT_MODULES = ("fidelity", "fidelity_delta", "rules_budget_carveout")
# Used only after the verdict is written (remediate, compose_sticky): never walked.
FIDELITY_POST_VERDICT_MODULES = ("fidelity_filefix", "hold_text")
FIDELITY_SOURCE_FILES = tuple(f"harness/{m}.py" for m in FIDELITY_ROOT_MODULES)
# Repo-relative docs each arm's reviewer reads; runner._harness_versions reads them at master_sha.
REVIEW_DOC_PATHS = (
    ".claude/review-shared/_review-agents.md",
    ".claude/review-shared/_security-agents.md",
    ".claude/review-shared/_review-rubric.md",
)
FIDELITY_DOC_PATHS = (
    ".claude/agents/pr-ready-phase6.md",
    ".claude/review-shared/_engineering-principles.md",
    ".claude/review-shared/_prose-voice-contract.md",
    ".claude/review-shared/scripts/4b-probe.sh",
    ".claude/rules/prose-style.md",
    ".claude/skills/post-plan/_pr-body-claims.md",
)
MODEL_MAP_SOURCE = "harness/adapters/llm.py"
REVIEW_ARM_TAG = "arm:review"
FIDELITY_ARM_TAG = "arm:fidelity"
ABSENT = "<absent>"
# Literal pins the review hash also covers. test_model_pins_match_source greps review.py
# and runner.py so these cannot drift silently.
MODEL_PINS = (
    "review-agent-a:sonnet", "review-agent-d:sonnet",
    "security-audit:sonnet", "verify-findings:opus",
)
REQUIRED_KEYS = ("schema_version", "slug", "pr_number", "run_id", "key", "per_file_ids")
KEY_FIELDS = ("diff_id", "plan_hash", "review_version", "fidelity_version", "pr_title", "file_list")
VERSION_FIELDS = ("review_version", "fidelity_version")
REVIEW_KEY_FIELDS = tuple(f for f in KEY_FIELDS if f != "fidelity_version")


def record_path(state_dir: str, slug: str) -> str:
    return os.path.join(state_dir, f"{safe_slug(slug)}.reviewcache.json")


def load_record(state_dir, slug):
    try:
        with open(record_path(state_dir, slug)) as fh:
            doc = json.load(fh)
    except (OSError, ValueError):
        return None
    if not isinstance(doc, dict) or doc.get("schema_version") != SCHEMA_VERSION:
        return None
    if any(k not in doc for k in REQUIRED_KEYS):
        return None
    key = doc.get("key")
    if not isinstance(key, dict):
        return None
    if any(not isinstance(key.get(f), (str, list)) for f in KEY_FIELDS):
        return None
    if not isinstance(doc.get("pr_number"), int) or isinstance(doc.get("pr_number"), bool):
        return None
    if not isinstance(doc.get("per_file_ids"), dict):
        return None
    return doc


def save_record(state_dir, slug, doc) -> None:
    path = record_path(state_dir, slug)
    tmp = f"{path}.{os.getpid()}.tmp"
    try:
        os.makedirs(os.path.dirname(path) or state_dir, exist_ok=True)
        with open(tmp, "w") as fh:
            fh.write(json.dumps(doc, indent=1, sort_keys=True))
        os.replace(tmp, path)
    except OSError as e:
        print(f"reviewcache: record write failed ({e!r}); continuing", file=sys.stderr)
        try:
            os.remove(tmp)
        except OSError:
            pass


def clear_record(state_dir, slug) -> None:
    try:
        os.remove(record_path(state_dir, slug))
    except OSError:
        pass


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def strip_last_verified(text: str) -> str:
    """Drop `last_verified:` lines inside the leading `---` frontmatter; every other byte counts."""
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].rstrip("\r\n") != "---":
        return text
    for end in range(1, len(lines)):
        if lines[end].rstrip("\r\n") == "---":
            head = [ln for ln in lines[1:end] if not ln.startswith("last_verified:")]
            return "".join([lines[0], *head, *lines[end:]])
    return text  # unterminated frontmatter: hash as-is


def _arm_hash(tag, harness_root, sources, doc_paths, doc_texts, extra_lines) -> str:
    """sha256 over one arm's inputs; "" (fail closed) when a source is unreadable or no doc read."""
    texts = doc_texts or {}
    if all(texts.get(rel) is None for rel in doc_paths):
        return ""  # no doc readable at master_sha: fail this arm closed
    h = hashlib.sha256()
    h.update(f"{tag}\n".encode())
    try:
        for rel in sources:
            with open(os.path.join(harness_root, rel), "rb") as fh:
                h.update(f"src:{rel}\0{_sha256(fh.read())}\n".encode())
    except OSError:
        return ""  # missing source: fail this arm closed
    for rel in doc_paths:
        text = texts.get(rel)
        digest = ABSENT if text is None else _sha256(text.encode())
        h.update(f"doc:{rel}\0{digest}\n".encode())
    for line in extra_lines:
        h.update(f"{line}\n".encode())
    return h.hexdigest()


def review_version_hash(harness_root, doc_texts) -> str:
    """Code-review arm: review.py and its imports, the MODEL_MAP block, pins, thresholds,
    and the three docs review.py's prompts are condensed from. Takes no master SHA."""
    from harness import review, reviewer_eval  # lazy: review.py never imports this module

    try:
        with open(os.path.join(harness_root, MODEL_MAP_SOURCE)) as fh:
            m = reviewer_eval.MODEL_MAP_RE.search(fh.read())
    except OSError:
        return ""
    if m is None:
        return ""
    extra = [f"model-map:{_sha256(m.group(0).encode())}"]
    extra += [f"pin:{p}" for p in MODEL_PINS]
    extra += [f"threshold:code:{review.CODE_THRESHOLD}", f"threshold:sec:{review.SEC_THRESHOLD}"]
    return _arm_hash(REVIEW_ARM_TAG, harness_root, REVIEW_SOURCE_FILES, REVIEW_DOC_PATHS,
                     doc_texts, extra)


def fidelity_version_hash(harness_root, procedure_text, doc_texts) -> str:
    """Fidelity arm and delta anchor: fidelity's prompt path, the pr-ready-phase6 agent def
    (its model pin rides with the file), the procedure text and the docs it names. The code
    half is the AST closure; frontmatter `last_verified:` lines never count."""
    if not procedure_text:
        return ""
    code = astclosure.closure_digest(harness_root, FIDELITY_ROOT_MODULES,
                                     FIDELITY_POST_VERDICT_MODULES)
    if not code:
        return ""
    docs = {rel: None if text is None else strip_last_verified(text)
            for rel, text in (doc_texts or {}).items()}
    procedure = strip_last_verified(procedure_text)
    return _arm_hash(FIDELITY_ARM_TAG, harness_root, (), FIDELITY_DOC_PATHS, docs,
                     [f"code:{code}", f"procedure:{_sha256(procedure.encode())}"])


def make_key(*, diff_id, plan_hash, review_version, fidelity_version, pr_title, file_list) -> dict:
    return {
        "diff_id": diff_id,
        "plan_hash": plan_hash,
        "review_version": review_version,
        "fidelity_version": fidelity_version,
        "pr_title": pr_title,
        "file_list": sorted(set(file_list)),
    }


def key_matches(record, key) -> bool:
    """True when the cached REVIEW arm's key matches; fidelity_reusable compares fidelity_version."""
    if not record or not key:
        return False
    for f in ("diff_id", "review_version", "plan_hash"):
        if not isinstance(key.get(f), str) or not key[f]:
            return False
    stored = record.get("key")
    if not isinstance(stored, dict):
        return False
    return all(stored.get(f) == key.get(f) for f in REVIEW_KEY_FIELDS)


def pr_matches(record, pr_number) -> bool:
    try:
        return bool(record) and record.get("pr_number") == int(pr_number)
    except (TypeError, ValueError):
        return False


def split_diff_by_file(diff: str) -> dict:
    """{post-image path: section} for each `diff --git` section; preamble dropped."""
    sections: dict = {}
    path = None
    buf: list = []
    for line in (diff or "").splitlines(keepends=True):
        if line.startswith("diff --git "):
            if path is not None:
                sections[path] = "".join(buf)
            header = line.rstrip("\n")
            idx = header.rfind(" b/")
            path = header[idx + 3:] if idx >= 0 else header[len("diff --git "):]
            buf = [line]
        elif path is not None:
            buf.append(line)
    if path is not None:
        sections[path] = "".join(buf)
    return sections


def per_file_patch_ids(diff: str) -> dict:
    """{path: patch-id} per file section; {} when any section's id fails (fail closed)."""
    from harness import fidelity  # lazy: keeps the module import graph flat

    out = {}
    for path, section in split_diff_by_file(diff).items():
        pid = fidelity.diff_patch_id(section)
        if not pid:
            return {}
        out[path] = pid
    return out


def restore_review(arm, gates):
    """Rebuild ReviewPhase.run's 4-tuple from a cached `review` arm, or None (= miss)."""
    from harness.state import Finding

    if not isinstance(arm, dict) or arm.get("degraded_agents") != []:
        return None
    if arm.get("gates") != gates:
        return None
    raw, scored = arm.get("findings"), arm.get("scored_findings")
    if not isinstance(raw, list) or not isinstance(scored, list):
        return None
    findings = []
    for d in raw:
        if not isinstance(d, dict) or not isinstance(d.get("score"), int) \
                or isinstance(d.get("score"), bool):
            return None
        try:
            if not isinstance(d, dict) or "label" not in d:
                raise TypeError("pre-label finding record")
            findings.append(Finding(**d))
        except TypeError:
            return None
    return (findings, gates, [dict(s) for s in scored], [])


def file_delta(prior, current) -> set:
    """Paths added, removed, or whose per-file patch-id changed."""
    prior, current = prior or {}, current or {}
    return {p for p in set(prior) | set(current) if prior.get(p) != current.get(p)}


def subset_diff(diff: str, paths) -> str:
    return "".join(s for p, s in split_diff_by_file(diff).items() if p in paths)


def reusable_by_path(findings, scored, delta, current_files):
    """Cached findings (and scored rows) on files that are still present and unchanged.

    Path-less findings are dropped: the agents that produce them re-run on the subset
    with the full PR metadata and regenerate them.
    """
    def keep(path) -> bool:
        return isinstance(path, str) and bool(path) and path in current_files and path not in delta

    return ([f for f in findings if keep(getattr(f, "path", None))],
            [s for s in scored if isinstance(s, dict) and keep(s.get("path"))])


FIDELITY_REUSABLE_VERDICTS = ("READY", "READY WITH NOTES")


def body_hash_of(summary_md):
    """Hash of the Phase 2 PR-copy prose, or "" when Phase 2 wrote no body (clean-tree rerun)."""
    return hashlib.sha256(summary_md.encode("utf-8")).hexdigest() if summary_md else ""


def fidelity_reusable(record, version, diff_id, plan_hash, body_hash=""):
    """The producing run id when the cached fidelity arm may stand in, else None.

    `body_hash` is non-empty when this run's Phase 2 rewrote the PR body. Check 4 judges
    the body against the diff, and the key does not cover body prose, so the arm stands in
    only when it graded that same prose."""
    if not isinstance(record, dict):
        return None
    arm = record.get("fidelity")
    key = record.get("key")
    if not isinstance(arm, dict) or not isinstance(key, dict):
        return None
    if not version or key.get("fidelity_version") != version:
        return None
    if not diff_id or not plan_hash:
        return None
    if arm.get("diff_id") != diff_id or arm.get("plan_hash") != plan_hash:
        return None
    if body_hash and arm.get("body_hash") != body_hash:
        return None
    if arm.get("verdict") not in FIDELITY_REUSABLE_VERDICTS or arm.get("remediated") is not False:
        return None
    run_id = arm.get("run_id") or record.get("run_id")
    return run_id if isinstance(run_id, str) and run_id else None


def conflict_only_failure(record, key, current_files, pre_patch_id, manifest_paths, verdict_ok) -> str:
    """"" when the delta since the cached diff is proven conflict-resolution only; else
    the first failing clause."""
    if not isinstance(record, dict) or not isinstance(record.get("key"), dict):
        return "no-record"
    if not isinstance(record.get("review"), dict) or not isinstance(record.get("fidelity"), dict):
        return "arm-missing"
    stored = record["key"]
    for f in KEY_FIELDS:
        if f == "diff_id":
            continue
        if not stored.get(f) or stored.get(f) != (key or {}).get(f):
            return "version-changed" if f in VERSION_FIELDS else f"{f}-changed"
    if not key.get("diff_id") or key["diff_id"] == stored.get("diff_id"):
        return "diff-unchanged"
    if not isinstance(pre_patch_id, str) or len(pre_patch_id) != 40 \
            or any(c not in "0123456789abcdef" for c in pre_patch_id):
        return "no-pre-patch-id"
    if pre_patch_id != stored.get("diff_id"):
        return "pre-patch-id-mismatch"
    manifest = set(manifest_paths or ())
    if not manifest:
        return "empty-manifest"
    delta = file_delta(record.get("per_file_ids"), current_files)
    if not delta:
        return "empty-delta"
    if not delta <= manifest:
        return "delta-outside-manifest"
    if verdict_ok is not True:
        return "conflict-review-not-clean"
    return ""


def conflict_only_delta(record, key, current_files, pre_patch_id, manifest_paths, verdict_ok) -> bool:
    return conflict_only_failure(record, key, current_files, pre_patch_id,
                                 manifest_paths, verdict_ok) == ""


REVIEW_PURPOSES = ("review-agent-a", "review-agent-d",
                   "security-audit")


def build_record(*, slug, pr_number, run_id, key, per_file_ids,
                 review=None, fidelity=None, now=None) -> dict:
    import datetime

    now = now or datetime.datetime.now(datetime.timezone.utc)
    return {"schema_version": SCHEMA_VERSION, "slug": slug, "pr_number": int(pr_number),
            "run_id": run_id, "written_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "key": dict(key), "per_file_ids": dict(per_file_ids),
            "review": review, "fidelity": fidelity}


def vet_review(findings, scored, degraded_agents, gates, run_id):
    import dataclasses

    if any(p in (degraded_agents or ()) for p in REVIEW_PURPOSES):
        return None
    if not isinstance(findings, list) or not isinstance(scored, list):
        return None
    out = []
    for f in findings:
        d = dataclasses.asdict(f) if dataclasses.is_dataclass(f) else f
        if not isinstance(d, dict) or not isinstance(d.get("score"), int) \
                or isinstance(d.get("score"), bool):
            return None
        out.append(d)
    return {"run_id": run_id, "gates": dict(gates), "findings": out,
            "scored_findings": [dict(s) for s in scored], "degraded_agents": []}


def vet_fidelity(fid, run_id):
    """A fresh, un-remediated READY / READY WITH NOTES verdict, else None."""
    fid = fid or {}
    verdict = fid.get("verdict_1")
    if verdict not in FIDELITY_REUSABLE_VERDICTS or fid.get("error_kind"):
        return None
    if fid.get("review_kind") == "delta":   # a partial-scope verdict never stands in for a full one
        return None
    # The sticky's **Re-reviewed tree:** line derives from verdict_2; any remediation
    # round means the verdict judged a tree this run changed, so it is never cached.
    if fid.get("verdict_2") is not None or fid.get("remediation_sha") \
            or fid.get("rounds_completed") or fid.get("rounds"):
        return None
    if not fid.get("diff_id") or not fid.get("plan_hash"):
        return None
    rec = {"run_id": run_id, "verdict": verdict, "diff_id": fid["diff_id"],
           "plan_hash": fid["plan_hash"], "remediated": False}
    # Only a validated shadow is cached; a carried verdict copies it (fidelity.carried_shadow).
    shadow = fid.get("shadow")
    if isinstance(shadow, dict) and shadow.get("status") == "present":
        rec["shadow"] = shadow
    return rec


def avoided_cost(sample_calls, absent_purposes) -> float:
    """Sum of `cost_usd` over `sample_calls` whose `purpose` is in `absent_purposes`.

    Prices what a cache hit skipped: `sample_calls` is a real run's ledger (dicts with
    `purpose`, `model`, `cost_usd`) and `absent_purposes` the purposes the hit never
    called. Carries no pricing table of its own."""
    absent = set(absent_purposes)
    return sum(float(c.get("cost_usd") or 0.0) for c in sample_calls
               if c.get("purpose") in absent)
