"""Typed validation for every retained LLM call's output. Deterministic code
validates what the model returns; invalid output is a typed failure, never
silently accepted."""
from __future__ import annotations

import functools
import json
import re
from collections import Counter

from .state import Classification, HarnessError

# LLM purpose name for the PR-copy call; llm.py keys tolerant JSON recovery on it.
PR_COPY_PURPOSE = "pr-copy"

FINDING_KEYS = {"path", "line", "body"}
FINDING_OPTIONAL_KEYS = {"severity", "preexisting", "bug_class", "other_instances"}
SEVERITY_HINTS = {"important", "nit"}
FINDING_ALIASES = (
    ("path", ("file",)),
    ("body", ("detail", "description", "message")),
)
MANUAL_CATEGORIES = {"cli-executable", "phpunit", "api-test", "e2e",
                     "visual-regression", "truly-manual"}
COMMIT_TYPES = {"feat", "fix", "refactor", "perf", "test", "docs", "build", "ci", "chore"}
# Conventional-commit prefix: type, optional (scope), optional bang. Case-insensitive on the
# type token because validate_pr_copy compares lowercased. Same shape coerce_commit_subject uses.
_CC_PREFIX_RE = re.compile(r"^([a-z]+)(\([^)]*\))?(!)?:", re.IGNORECASE)


def _normalize_finding(item):
    """One finding dict -> exactly {path, line, body}. Anything non-dict passes through.

    Never raises. A shape this cannot repair is handed on for validate_findings to reject.
    """
    if not isinstance(item, dict):
        return item
    out = {}
    for canonical, aliases in FINDING_ALIASES:
        for key in (canonical,) + aliases:
            if key in item:
                out[canonical] = item[key]
                break
    if "line" in item:
        out["line"] = item["line"]
    elif out:
        out["line"] = 0
    sev = item.get("severity")
    if isinstance(sev, str) and sev.lower() in SEVERITY_HINTS:
        out["severity"] = sev.lower()
    if isinstance(item.get("preexisting"), bool):
        out["preexisting"] = item["preexisting"]
    bug_class = item.get("bug_class")
    if isinstance(bug_class, str) and bug_class.strip():
        out["bug_class"] = bug_class.strip()[:60]
    others = item.get("other_instances")
    if isinstance(others, list):
        out["other_instances"] = [o for o in others if isinstance(o, str)][:20]
    return out


def unwrap_findings_envelope(data):
    """Decoration layer: reshape the evidenced reply shapes into a bare findings array.

    Three tolerances, applied in this order:
      1. {"findings": [...]}                -> the inner list (unchanged behavior).
      2. a dict with TWO OR MORE keys whose values are ALL lists -> the concatenation of
         those lists, in key order. This is the sectioned reply an agent emits when it
         echoes the prompt's section headers as JSON keys.
      3. every item of the resulting list -> {path, line, body} plus any well-formed
         FINDING_OPTIONAL_KEYS (malformed optional keys are dropped, never rejected),
         resolving the aliases in FINDING_ALIASES and dropping every other key. A finding with no `line`
         gets the int sentinel 0, which passes validate_findings and routes to a file-level
         PR comment in bin/lib/post-review-findings.sh.

    Tolerance lives here, never in validate_findings. What this deliberately does NOT repair:
      * {} and any SINGLE-key dict other than {"findings": ...}. `findings` is the only
        evidenced envelope key, so a lone other key is a wrong envelope, not a section list.
        The two-key floor is what keeps {"not_findings": []} rejected, and it keeps {} from
        flattening into [] -- an empty object must never read downstream as a clean review.
      * a dict with any non-list value, e.g. {"findings": "none"}.
      * a present-but-wrong `line`: "123", None and 12.5 stay as they are and are rejected.
        Coercion there is unevidenced and would invent an anchor the model never gave.
      * list items that are not dicts; they pass through to the strict validator.
      * a finding carrying neither `path` nor `file`, or neither `body` nor any body alias.
      * any alias outside FINDING_ALIASES (`filename`, `text`, `summary`, ...).
    Everything in that list reaches the unchanged strict validator, raises HarnessError
    "llm-invalid-output", and degrades the agent loudly through review.py's existing path.
    """
    if isinstance(data, dict) and isinstance(data.get("findings"), list):
        data = data["findings"]
    elif (isinstance(data, dict) and len(data) >= 2
          and all(isinstance(v, list) for v in data.values())):
        data = [item for value in data.values() for item in value]
    if not isinstance(data, list):
        return data
    return [_normalize_finding(item) for item in data]


def validate_findings(data) -> None:
    """[{path, line, body, agent?}] — code-review / security-audit output."""
    if not isinstance(data, list):
        raise HarnessError("schema", "findings must be a JSON array")
    for i, f in enumerate(data):
        if not isinstance(f, dict) or not FINDING_KEYS.issubset(f):
            raise HarnessError("schema", f"finding[{i}] missing keys {FINDING_KEYS}")
        if not isinstance(f["line"], int):
            raise HarnessError("schema", f"finding[{i}].line must be int")
        if not isinstance(f["path"], str) or not isinstance(f["body"], str):
            raise HarnessError("schema", f"finding[{i}] path/body must be strings")


def unwrap_scores_envelope(data):
    """{"scores": [...]} or {"findings": [...]} -> the inner list; anything else passes through."""
    if isinstance(data, dict) and len(data) == 1:
        (key, inner), = data.items()
        if key in ("scores", "findings") and isinstance(inner, list):
            return inner
    return data


def validate_scores(data) -> None:
    """[{n, score}] — the rubric scoring call (0-100)."""
    if not isinstance(data, list):
        raise HarnessError("schema", "scores must be a JSON array")
    for i, s in enumerate(data):
        if not isinstance(s, dict) or "n" not in s or "score" not in s:
            raise HarnessError("schema", f"score[{i}] needs n and score")
        if not isinstance(s["score"], int) or not 0 <= s["score"] <= 100:
            raise HarnessError("schema", f"score[{i}].score must be int 0-100")
        if "preexisting" in s and not isinstance(s["preexisting"], bool):
            s["preexisting"] = False


VERDICT_VALUES = {"real", "not-real"}
_VERDICT_LIST_KEYS = ("verdicts", "votes", "results", "findings", "items")
_VERDICT_KEY_ALIASES = ("verdict", "vote", "decision")
_REAL_WORDS = {"real", "true", "valid", "confirmed", "yes"}
_NOT_REAL_WORDS = {"not-real", "notreal", "false", "invalid", "false-positive",
                   "rejected", "no", "fp"}


def _normalize_verdict_item(item):
    if not isinstance(item, dict):
        return item
    out = dict(item)
    if "n" in out and isinstance(out["n"], str) and out["n"].strip().isdigit():
        out["n"] = int(out["n"].strip())
    if "verdict" not in out:
        for k in _VERDICT_KEY_ALIASES[1:]:
            if k in out:
                out["verdict"] = out.pop(k)
                break
    if "verdict" not in out and isinstance(out.get("real"), bool):
        out["verdict"] = "real" if out.pop("real") else "not-real"
    v = out.get("verdict")
    if isinstance(v, bool):
        out["verdict"] = "real" if v else "not-real"
    elif isinstance(v, str):
        w = v.strip().lower().replace("_", "-").replace(" ", "-")
        if w in _REAL_WORDS:
            out["verdict"] = "real"
        elif w in _NOT_REAL_WORDS:
            out["verdict"] = "not-real"
    if "reason" not in out:
        out["reason"] = ""
    return out


def unwrap_verdicts_envelope(data):
    """Tolerant pre-pass for the 4D verifier reply. Unwraps a one-key dict envelope and
    folds verdict aliases; anything else reaches validate_verdicts unchanged."""
    if isinstance(data, dict):
        lists = [k for k in _VERDICT_LIST_KEYS if isinstance(data.get(k), list)]
        if len(lists) == 1:
            data = data[lists[0]]
    if isinstance(data, list):
        return [_normalize_verdict_item(i) for i in data]
    return data


def validate_verdicts(data) -> None:
    """[{n, verdict, reason}] — one verifier's votes over a numbered finding chunk."""
    if not isinstance(data, list):
        raise HarnessError("schema", "verdicts must be a JSON array")
    for i, v in enumerate(data):
        if not isinstance(v, dict) or "n" not in v or "verdict" not in v:
            raise HarnessError("schema", f"verdict[{i}] needs n and verdict")
        if not isinstance(v["n"], int) or isinstance(v["n"], bool) or v["n"] < 1:
            raise HarnessError("schema", f"verdict[{i}].n must be a positive int")
        if v["verdict"] not in VERDICT_VALUES:
            raise HarnessError("schema", f"verdict[{i}].verdict {v['verdict']!r} not in {sorted(VERDICT_VALUES)}")
        if not isinstance(v.get("reason", ""), str):
            raise HarnessError("schema", f"verdict[{i}].reason must be a string")


def validate_manual_classification(data) -> None:
    """[{step, category, rationale}] — Phase 6 QA classification."""
    if not isinstance(data, list):
        raise HarnessError("schema", "classification must be a JSON array")
    for i, s in enumerate(data):
        if not isinstance(s, dict) or "step" not in s or "category" not in s:
            raise HarnessError("schema", f"item[{i}] needs step and category")
        if s["category"] not in MANUAL_CATEGORIES:
            raise HarnessError("schema", f"item[{i}].category {s['category']!r} not in {MANUAL_CATEGORIES}")


def validate_manual_recheck(data) -> None:
    """[{n, hold: true} | {n, probe: [str, ...]}] — Phase 6 re-check output."""
    if not isinstance(data, list):
        raise HarnessError("schema", "manual recheck must be a JSON array")
    for i, item in enumerate(data):
        if not isinstance(item, dict) or "n" not in item:
            raise HarnessError("schema", f"recheck[{i}] must be a dict with 'n'")
        if not isinstance(item["n"], int):
            raise HarnessError("schema", f"recheck[{i}].n must be int")
        has_hold = "hold" in item
        has_probe = "probe" in item
        if has_hold and has_probe:
            raise HarnessError("schema", f"recheck[{i}] must have hold OR probe, not both")
        if not has_hold and not has_probe:
            raise HarnessError("schema", f"recheck[{i}] must have hold or probe")
        if has_hold and item["hold"] is not True:
            raise HarnessError("schema", f"recheck[{i}].hold must be true")
        if has_probe:
            probe = item["probe"]
            if not isinstance(probe, list) or not probe:
                raise HarnessError("schema", f"recheck[{i}].probe must be a non-empty list")
            if not all(isinstance(s, str) for s in probe):
                raise HarnessError("schema", f"recheck[{i}].probe elements must be strings")


def normalize_pr_copy(data):
    """Reconcile type / title prefix / commit_subject prefix before validate_pr_copy.

    Runs before validation and can never lower a `feat`. Pure: returns a new dict, never
    mutates the input, idempotent. Conservative: acts only when `type` is a known
    COMMIT_TYPES member AND both title and commit_subject are strings whose prefix parses
    with a known type. Anything else is returned untouched so validate_pr_copy decides
    exactly as before (missing / non-string fields, unknown type, unparseable prefix,
    non-dict). Stricter-type rule: if any of the three says feat, all three become feat;
    otherwise `type` wins. Only the type token is rewritten; each field keeps its own
    scope, bang and text.
    """
    if not isinstance(data, dict):
        return data
    t = data.get("type")
    title = data.get("title")
    subject = data.get("commit_subject")
    if not isinstance(t, str) or t not in COMMIT_TYPES:
        return data
    if not isinstance(title, str) or not isinstance(subject, str):
        return data
    mt = _CC_PREFIX_RE.match(title)
    ms = _CC_PREFIX_RE.match(subject)
    if mt is None or ms is None:
        return data
    title_type = mt.group(1).lower()
    subject_type = ms.group(1).lower()
    if title_type not in COMMIT_TYPES or subject_type not in COMMIT_TYPES:
        return data
    winner = "feat" if "feat" in (t, title_type, subject_type) else t
    if t == winner and title_type == winner and subject_type == winner:
        return data
    out = dict(data)
    out["type"] = winner
    if title_type != winner:
        out["title"] = winner + title[mt.end(1):]
    if subject_type != winner:
        out["commit_subject"] = winner + subject[ms.end(1):]
    return out


def validate_pr_copy(data) -> None:
    """{type, title, commit_subject, summary_md} — commit/PR copy generation.

    `title` is the PR title; `commit_subject` is the git commit subject. They are separate
    artifacts and both must start with `type`.
    """
    if not isinstance(data, dict):
        raise HarnessError("schema", "pr copy must be a JSON object")
    for k in ("type", "title", "summary_md", "commit_subject"):
        if k not in data or not isinstance(data[k], str):
            raise HarnessError("schema", f"pr copy missing string field {k!r}")
    if data["type"] not in COMMIT_TYPES:
        raise HarnessError("schema", f"type {data['type']!r} not a conventional-commit type")
    if not data["title"].lower().startswith(data["type"]):
        raise HarnessError("schema", "title must start with its conventional-commit type")
    if not data["commit_subject"].lower().startswith(data["type"]):
        raise HarnessError("schema", "commit_subject must start with its conventional-commit type")


PR_COPY_JSON_HINT = (
    'escape every " inside summary_md as \\", write newlines as \\n, '
    "and put no triple-backtick fences inside summary_md"
)
_PR_COPY_KEYS = ("type", "title", "commit_subject", "summary_md")
_SHORT_KEYS = ("type", "title", "commit_subject")


def _salvage_pr_copy(body: str):
    """Key-anchored repair of unescaped interior quotes in summary_md. Returns a dict, or
    None when the boundaries are ambiguous. type/title/commit_subject are copied verbatim
    or the salvage gives up."""
    anchors = []
    for key in _PR_COPY_KEYS:
        found = list(re.finditer(r'"%s"\s*:\s*"' % key, body))
        if len(found) != 1:
            return None
        anchors.append((found[0].start(), found[0].end(), key))
    anchors.sort()
    final_brace = body.rfind("}")
    values = {}
    for i, (_, value_start, key) in enumerate(anchors):
        last = i == len(anchors) - 1
        region_end = final_brace if last else anchors[i + 1][0]
        region = body[value_start:region_end]
        close = region.rfind('"')
        if close == -1:
            return None
        gap = region[close + 1:]
        if not re.fullmatch(r"\s*" if last else r"\s*,\s*", gap):
            return None
        values[key] = region[:close]
    for key in _SHORT_KEYS:
        if any(ch in values[key] for ch in ('"', "\n", "\\")):
            return None
    fixed = re.sub(r'(?<!\\)"', r'\\"', values["summary_md"])
    try:
        values["summary_md"] = json.loads('"' + fixed + '"', strict=False)
    except json.JSONDecodeError:
        return None
    return {key: values[key] for key in _PR_COPY_KEYS}


def extract_pr_copy_json(text: str):
    """pr-copy-only JSON extraction. Tries the shared extract_json first, then a
    first-{ .. last-} slice of the whole reply, then a key-anchored salvage that
    re-escapes interior quotes in summary_md only. Never invents or rewrites
    type/title/commit_subject: salvage copies them byte-for-byte or gives up."""
    from .adapters.llm import extract_json  # function-local: no import cycle
    try:
        return extract_json(text)
    except ValueError:
        pass
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        raise ValueError(f"no JSON object in pr-copy reply; {PR_COPY_JSON_HINT}")
    body = text[start:end + 1]
    try:
        return json.loads(body)
    except json.JSONDecodeError as e:
        parse_err = str(e)
    salvaged = _salvage_pr_copy(body)
    if salvaged is not None:
        return salvaged
    raise ValueError(
        f"no parseable JSON in pr-copy reply ({parse_err}); {PR_COPY_JSON_HINT}")


BODY_RECHECK_FINDING_STATUSES = ("resolved", "unresolved")
BODY_RECHECK_HUNK_STATUSES = ("supported", "unsupported")
_BODY_RECHECK_ENVELOPE_KEYS = ("result", "body_recheck", "recheck", "data", "output")
_BODY_RECHECK_ITEM_KEYS = {"id", "status", "evidence"}


def unwrap_body_edits_envelope(data):
    """{"edits": [...]} from a bare list or a one-key wrapper; None for anything else."""
    if isinstance(data, list):
        return {"edits": data}
    if isinstance(data, dict) and isinstance(data.get("edits"), list):
        return data
    if isinstance(data, dict) and len(data) == 1:
        inner = next(iter(data.values()))
        if isinstance(inner, dict) and isinstance(inner.get("edits"), list):
            return inner
    return None


def unwrap_body_recheck_envelope(data):
    """Tolerant pre-pass for the body-only recheck reply.

    A one-key dict whose key is in _BODY_RECHECK_ENVELOPE_KEYS and whose value is a dict
    is unwrapped once. Inside a dict, a missing 'hunks' key becomes [] and each item's
    str 'status' is stripped and lower-cased. Anything else (a bare list, a string, a
    dict with two keys) is returned unchanged for the validator to reject.
    """
    if (isinstance(data, dict) and len(data) == 1
            and next(iter(data)) in _BODY_RECHECK_ENVELOPE_KEYS
            and isinstance(next(iter(data.values())), dict)):
        data = next(iter(data.values()))
    if not isinstance(data, dict):
        return data
    data = dict(data)
    data.setdefault("hunks", [])
    for key in ("findings", "hunks"):
        items = data.get(key)
        if not isinstance(items, list):
            continue
        fixed = []
        for item in items:
            if isinstance(item, dict) and isinstance(item.get("status"), str):
                item = {**item, "status": item["status"].strip().lower()}
            fixed.append(item)
        data[key] = fixed
    return data


def _check_recheck_items(items, kind: str, expected: list[str], statuses) -> None:
    if not isinstance(items, list):
        raise HarnessError("schema", f"body recheck '{kind}' must be a JSON array")
    ids = []
    for i, item in enumerate(items):
        if not isinstance(item, dict) or set(item) != _BODY_RECHECK_ITEM_KEYS:
            raise HarnessError("schema", f"body recheck {kind}[{i}] must have exactly "
                                         "the keys id, status, evidence")
        if not isinstance(item["id"], str):
            raise HarnessError("schema", f"body recheck {kind}[{i}].id must be a string")
        if not isinstance(item["evidence"], str) or not item["evidence"].strip():
            raise HarnessError("schema", f"body recheck {kind}[{i}].evidence is empty")
        if item["status"] not in statuses:
            raise HarnessError("schema", f"body recheck {kind}[{i}].status "
                                         f"{item['status']!r} not in {statuses}")
        ids.append(item["id"])
    # Counter, never set: a duplicate F1 must not stand in for a missing F2.
    if Counter(ids) != Counter(expected):
        raise HarnessError("schema", f"body recheck {kind} ids {ids} != {expected}")


def validate_body_recheck(data, *, finding_ids: list[str], hunk_ids: list[str]) -> None:
    """Every expected finding and hunk id exactly once, closed statuses, no extra keys."""
    if not isinstance(data, dict) or set(data) != {"findings", "hunks"}:
        raise HarnessError("schema", "body recheck must be a JSON object with exactly "
                                     "the keys findings, hunks")
    _check_recheck_items(data["findings"], "findings", finding_ids,
                         BODY_RECHECK_FINDING_STATUSES)
    _check_recheck_items(data["hunks"], "hunks", hunk_ids, BODY_RECHECK_HUNK_STATUSES)


def body_recheck_validator(finding_ids, hunk_ids):
    """The `validate` callable handed to llm.call, with the expected ids bound."""
    return functools.partial(validate_body_recheck, finding_ids=list(finding_ids),
                             hunk_ids=list(hunk_ids))


def body_recheck_passed(data) -> bool:
    """True iff findings is non-empty, every finding resolved and every hunk supported."""
    findings = data.get("findings") or []
    if not findings:
        return False
    return (all(f.get("status") == "resolved" for f in findings)
            and all(h.get("status") == "supported" for h in data.get("hunks") or []))


def coerce_commit_subject(subject: str, cls: Classification) -> str:
    """Decoration layer: re-type a commit subject against what the diff actually contains.

    Never raises — the caller always gets a usable subject back. An unparseable subject is
    returned byte-identical (that is `validate_pr_copy`'s problem, not this function's), and a
    classification with no *_only flag set leaves the subject unchanged.

    The flag check order is load-bearing: `count_non_code = count_md + count_lock +
    count_snapshot` in classify.py, so a docs-only set also satisfies `non_code_only`. Checking
    `docs_only` first is what makes `chore:` + docs-only coerce to `docs:` rather than being
    waved through as an already-allowed `chore` on the `non_code_only` branch.
    """
    m = re.match(r"^([a-z]+)(\([^)]*\))?(!)?:", subject)
    if not m:
        return subject
    parsed, scope, bang = m.group(1), m.group(2) or "", m.group(3) or ""
    if cls.docs_only:
        allowed, coerce_to = {"docs"}, "docs"
    elif cls.test_only:
        allowed, coerce_to = {"test", "chore"}, "test"
    elif cls.non_code_only:
        allowed, coerce_to = {"chore", "docs", "build", "ci"}, "chore"
    else:
        return subject
    if parsed in allowed:
        return subject
    return coerce_to + scope + bang + subject[m.end() - 1:]


_SUBJECT_TYPE_RE = re.compile(r"^([a-z]+)(\([^)]*\))?(!)?:")


def retype_tooling_feat(subject: str, cls: Classification) -> str:
    """Tooling rule: a diff with no GM-visible runtime file cannot be `feat:`.

    Retypes ONLY feat -> chore, preserving `(scope)` and `!`. Everything else passes through
    byte-identical: any other type, an unparseable subject (same lowercase regex as
    `coerce_commit_subject`), an empty file list (nothing to judge), and every diff that
    touches at least one GM-visible path (`Classification.has_gm_visible`, Phase 1 denylist).
    Never raises.
    """
    m = _SUBJECT_TYPE_RE.match(subject)
    if not m or m.group(1) != "feat":
        return subject
    if cls.has_gm_visible or cls.count_total == 0:
        return subject
    return "chore" + (m.group(2) or "") + (m.group(3) or "") + subject[m.end() - 1:]


def coerce_copy_type(subject: str, cls: Classification) -> str:
    """The whole deterministic typing layer: the *_only ladder first, the tooling rule second.

    Ladder first is load-bearing: `feat:` + test_only must still become `test:`; the tooling
    rule only ever sees a `feat` the ladder waved through.
    """
    return retype_tooling_feat(coerce_commit_subject(subject, cls), cls)


def coerce_pr_copy(copy: dict, cls: Classification) -> dict:
    """Coerce `title` and `commit_subject` together and refresh `type` when the key exists,
    so `validate_pr_copy`'s shared-prefix invariant survives coercion. Mutates and returns
    `copy`. Dicts without `type` (the skip and degraded shapes) get no `type` key added.
    """
    for key in ("title", "commit_subject"):
        if isinstance(copy.get(key), str):
            copy[key] = coerce_copy_type(copy[key], cls)
    if "type" in copy:
        m = _SUBJECT_TYPE_RE.match(copy.get("commit_subject", ""))
        if m:
            copy["type"] = m.group(1)
    return copy


def validate_safety_verdict(data) -> None:
    """{holds: [str]} — condition (9) bounded verdict; may only ADD holds."""
    if not isinstance(data, dict) or "holds" not in data or not isinstance(data["holds"], list):
        raise HarnessError("schema", "safety verdict must be {holds: [...]}")
    for h in data["holds"]:
        if not isinstance(h, str):
            raise HarnessError("schema", "each hold must be a string")


# Shadow-mode arming block inside the Phase 5.5 plan-fidelity verdict. The reviewer writes
# this heading, then one fenced json block, above the terminal verdict word. It stands in for
# conditions (3) and (18) and the body-number checks, and it never controls arming.
FIDELITY_SHADOW_HEADING = "## SHADOW-ARMING"
FIDELITY_SHADOW_SCHEMA = "fidelity-shadow/1"
SHADOW_MISSING_KINDS = {"file", "test", "method", "phase"}
SHADOW_ENVELOPE_KEYS = ("shadow", "fidelity_shadow", "SHADOW-ARMING")
_SHADOW_TOP_KEYS = {"schema", "planned_landed", "merge_danger", "body_numbers"}
_SHADOW_DETAIL_CAP = 300
# Same literal as fidelity.DIGEST_CUT, restated to keep schemas free of a fidelity import.
_SHADOW_DIGEST_CUT = "## DIGEST"


def unwrap_fidelity_shadow_envelope(data):
    """A one-key `{"shadow": {...}}`-style wrapper -> the inner dict; anything else unchanged."""
    if isinstance(data, dict) and len(data) == 1:
        (key, inner), = data.items()
        if key in SHADOW_ENVELOPE_KEYS and isinstance(inner, dict):
            return inner
    return data


def _shadow_keys(obj, want: set, where: str) -> None:
    if not isinstance(obj, dict):
        raise HarnessError("schema", f"{where} must be an object")
    if set(obj) != want:
        raise HarnessError("schema", f"{where} keys must be {sorted(want)}, got {sorted(obj)}")


def _shadow_str(v, where: str) -> None:
    if not isinstance(v, str):
        raise HarnessError("schema", f"{where} must be a string")


def validate_fidelity_shadow(data) -> None:
    """The `fidelity-shadow/1` object. Every flag must agree with its list or door."""
    from .merge_danger import DOORS   # lazy: merge_danger imports armable at module load
    _shadow_keys(data, _SHADOW_TOP_KEYS, "shadow block")
    if data["schema"] != FIDELITY_SHADOW_SCHEMA:
        raise HarnessError("schema", f"schema must be {FIDELITY_SHADOW_SCHEMA!r}")
    pl = data["planned_landed"]
    _shadow_keys(pl, {"hold", "missing"}, "planned_landed")
    if not isinstance(pl["hold"], bool) or not isinstance(pl["missing"], list):
        raise HarnessError("schema", "planned_landed needs bool hold and list missing")
    for m in pl["missing"]:
        _shadow_keys(m, {"kind", "token", "why"}, "planned_landed.missing item")
        for k in ("kind", "token", "why"):
            _shadow_str(m[k], f"planned_landed.missing.{k}")
        if m["kind"] not in SHADOW_MISSING_KINDS:
            raise HarnessError("schema", f"unknown missing kind {m['kind']!r}")
    if pl["hold"] != (len(pl["missing"]) > 0):
        raise HarnessError("schema", "planned_landed.hold contradicts its missing list")
    md = data["merge_danger"]
    _shadow_keys(md, {"door", "hold", "why"}, "merge_danger")
    if not isinstance(md["hold"], bool):
        raise HarnessError("schema", "merge_danger.hold must be a bool")
    _shadow_str(md["why"], "merge_danger.why")
    if md["door"] not in DOORS:
        raise HarnessError("schema", f"merge_danger.door must be one of {list(DOORS)}")
    if md["hold"] != (md["door"] == "one-way"):
        raise HarnessError("schema", "merge_danger.hold contradicts its door")
    bn = data["body_numbers"]
    _shadow_keys(bn, {"consistent", "mismatches"}, "body_numbers")
    if not isinstance(bn["consistent"], bool) or not isinstance(bn["mismatches"], list):
        raise HarnessError("schema", "body_numbers needs bool consistent and list mismatches")
    for mm in bn["mismatches"]:
        _shadow_keys(mm, {"claim", "actual"}, "body_numbers.mismatches item")
        _shadow_str(mm["claim"], "body_numbers.mismatches.claim")
        _shadow_str(mm["actual"], "body_numbers.mismatches.actual")
    if bn["consistent"] != (len(bn["mismatches"]) == 0):
        raise HarnessError("schema", "body_numbers.consistent contradicts its mismatches list")


def extract_fidelity_shadow(text: str) -> dict:
    """The shadow record for one verdict text. Never raises; bad input is a typed `invalid:*`."""
    lines = (text or "").splitlines()
    for i, ln in enumerate(lines):
        if ln.strip() == _SHADOW_DIGEST_CUT:
            lines = lines[:i]
            break
    heads = [i for i, ln in enumerate(lines) if ln.rstrip() == FIDELITY_SHADOW_HEADING]
    if not heads:
        return {"status": "invalid:missing-block"}
    if len(heads) > 1:
        return {"status": "invalid:duplicate-block"}
    body: list[str] | None = None
    j = heads[0] + 1
    while j < len(lines) and not lines[j].startswith("## "):
        if lines[j].startswith("```"):
            k = j + 1
            while k < len(lines) and not lines[k].startswith("```"):
                k += 1
            if k < len(lines):
                body = lines[j + 1:k]
            break
        j += 1
    if body is None:
        return {"status": "invalid:no-fence"}
    try:
        data = json.loads("\n".join(body))
    except ValueError:
        return {"status": "invalid:bad-json"}
    data = unwrap_fidelity_shadow_envelope(data)
    try:
        validate_fidelity_shadow(data)
    except HarnessError as e:
        return {"status": "invalid:schema", "detail": str(e)[:_SHADOW_DETAIL_CAP]}
    return {"status": "present", "fields": data}


def shadow_condition_states(record: dict) -> dict:
    """{"3", "18", "body_numbers"} states. Any record without present fields is all `unknown`."""
    fields = record.get("fields") if isinstance(record, dict) else None
    if not isinstance(record, dict) or record.get("status") not in ("present", "carried") \
            or not isinstance(fields, dict):
        return {"3": "unknown", "18": "unknown", "body_numbers": "unknown"}
    return {
        "3": "hold" if fields["planned_landed"]["hold"] else "clear",
        "18": "hold" if fields["merge_danger"]["hold"] else "clear",
        "body_numbers": "consistent" if fields["body_numbers"]["consistent"] else "mismatch",
    }
