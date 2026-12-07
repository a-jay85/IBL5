"""Tests for harness/reviewcache.py: record I/O, version hash, key and PR matching, model pins."""
from __future__ import annotations

import glob
import inspect
import json
import os
import re
import shutil
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness.review
from harness import astclosure
from harness import reviewcache as rc

REAL_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SLUG = "s"
PROCEDURE = "procedure text"


def _valid_record(**over):
    doc = {
        "schema_version": rc.SCHEMA_VERSION, "slug": "s", "pr_number": 2345, "run_id": "r1",
        "key": {"diff_id": "a", "plan_hash": "b", "review_version": "c",
                "fidelity_version": "e", "pr_title": "t", "file_list": ["x.py"]},
        "per_file_ids": {"x.py": "d"},
        "review": None, "body_check": None, "fidelity": None,
    }
    doc.update(over)
    return doc


def _write_raw(state_dir, text):
    os.makedirs(state_dir, exist_ok=True)
    with open(rc.record_path(str(state_dir), SLUG), "w") as fh:
        fh.write(text)


def test_load_record_tolerates_legacy_body_check_arm(tmp_path):
    """Records written before the body-check removal carry a `body_check` arm.
    The loader ignores the extra arm; the record still loads at the current SCHEMA_VERSION
    (3 since the per-arm version split)."""
    legacy = _valid_record(
        review={"run_id": "r1", "gates": {}, "findings": [], "scored_findings": [],
                "degraded_agents": []},
        body_check={"run_id": "r1", "input_hash": "h" * 64,
                    "result": {"corrected_body": "x", "findings": []}})
    _write_raw(str(tmp_path), json.dumps(legacy))
    doc = rc.load_record(str(tmp_path), SLUG)
    assert doc is not None and doc["review"]["run_id"] == "r1"
    fresh = rc.build_record(slug="s", pr_number=2345, run_id="r2", key=legacy["key"],
                            per_file_ids={"x.py": "d"}, review=None, fidelity=None)
    assert "body_check" not in fresh
    assert fresh["schema_version"] == doc["schema_version"] == rc.SCHEMA_VERSION


MODEL_MAP_TEXT = 'MODEL_MAP = {\n    "sonnet": "s",\n}\n'
ALL_DOCS = rc.REVIEW_DOC_PATHS + rc.FIDELITY_DOC_PATHS


@pytest.fixture
def hroot(tmp_path):
    root = tmp_path / "hroot"
    (root / "harness" / "adapters").mkdir(parents=True)
    for src in glob.glob(os.path.join(REAL_ROOT, "harness", "*.py")):
        shutil.copy(src, root / "harness" / os.path.basename(src))
    (root / rc.MODEL_MAP_SOURCE).write_text(MODEL_MAP_TEXT)
    return root


def _docs(**over):
    docs = {rel: "text" for rel in ALL_DOCS}
    docs.update(over)
    return docs


def _hashes(root, docs=None, procedure=PROCEDURE):
    docs = _docs() if docs is None else docs
    return (rc.review_version_hash(str(root), docs),
            rc.fidelity_version_hash(str(root), procedure, docs))


def _key(**over):
    base = dict(diff_id="d1", plan_hash="p1", review_version="v1", fidelity_version="f1",
                pr_title="t", file_list=["a", "b"])
    base.update(over)
    return rc.make_key(**base)


# --------------------------------------------------------------------------- load / save / clear

def test_load_record_missing_file_returns_none(tmp_path):
    assert rc.load_record(str(tmp_path), SLUG) is None


def test_load_record_bad_json_returns_none(tmp_path):
    _write_raw(tmp_path, "{not json")
    assert rc.load_record(str(tmp_path), SLUG) is None


def test_load_record_schema_mismatch_returns_none(tmp_path):
    _write_raw(tmp_path, json.dumps(_valid_record(schema_version=0)))
    assert rc.load_record(str(tmp_path), SLUG) is None


def test_load_record_schema_version_1_is_a_miss(tmp_path):
    """Mutation: accept `in (1, 2)` => fails."""
    _write_raw(tmp_path, json.dumps(_valid_record(schema_version=1)))
    assert rc.load_record(str(tmp_path), SLUG) is None


def test_restore_finding_without_label_key_is_a_miss():
    """Mutation: delete the `"label" not in d` guard => fails."""
    old_shape = {"source": "code-review", "agent": "A", "path": "x.py", "line": 3,
                 "body": "b", "score": 85}
    arm = {"degraded_agents": [], "gates": {}, "findings": [old_shape], "scored_findings": []}
    assert rc.restore_review(arm, {}) is None
    arm["findings"] = [dict(old_shape, label="important")]
    assert rc.restore_review(arm, {}) is not None


def test_load_record_missing_required_key_returns_none(tmp_path):
    doc = _valid_record()
    del doc["per_file_ids"]
    _write_raw(tmp_path, json.dumps(doc))
    assert rc.load_record(str(tmp_path), SLUG) is None


def test_load_record_non_int_pr_number_returns_none(tmp_path):
    _write_raw(tmp_path, json.dumps(_valid_record(pr_number="2345")))
    assert rc.load_record(str(tmp_path), SLUG) is None


def test_save_then_load_roundtrip_and_no_tmp_left(tmp_path):
    doc = _valid_record()
    rc.save_record(str(tmp_path), SLUG, doc)
    assert rc.load_record(str(tmp_path), SLUG) == doc
    assert [p.name for p in tmp_path.iterdir() if p.name.endswith(".tmp")] == []
    with open(rc.record_path(str(tmp_path), SLUG)) as fh:
        text = fh.read()
    assert text == json.dumps(doc, indent=1, sort_keys=True)
    top_keys = list(json.loads(text).keys())
    assert top_keys == sorted(top_keys)


def test_save_swallows_oserror(tmp_path):
    not_a_dir = tmp_path / "file"
    not_a_dir.write_text("x")
    rc.save_record(str(not_a_dir), SLUG, _valid_record())  # must not raise
    assert not_a_dir.read_text() == "x"


def test_clear_record_idempotent(tmp_path):
    rc.save_record(str(tmp_path), SLUG, _valid_record())
    rc.clear_record(str(tmp_path), SLUG)
    assert rc.load_record(str(tmp_path), SLUG) is None
    rc.clear_record(str(tmp_path), SLUG)  # second clear: no raise


# --------------------------------------------------------------------------- arm version hashes

def test_version_hashes_ignore_master_sha(hroot):
    first, second = _hashes(hroot), _hashes(hroot)
    assert all(first) and first == second
    assert "master_sha" not in inspect.signature(rc.review_version_hash).parameters
    assert "master_sha" not in inspect.signature(rc.fidelity_version_hash).parameters


def test_version_hashes_change_on_shared_source_byte_change(hroot):
    before = _hashes(hroot)
    with open(hroot / "harness" / "classify.py", "ab") as fh:
        fh.write(b"\ndef strip_runner_blocks(text):\n    return text\n")
    after = _hashes(hroot)
    assert after[0] != before[0] and after[1] != before[1]


def test_procedure_change_moves_fidelity_hash_only(hroot):
    review_a, fid_a = _hashes(hroot, procedure="procedure one")
    review_b, fid_b = _hashes(hroot, procedure="procedure one ")
    assert review_a == review_b
    assert fid_a != fid_b


def test_threshold_change_moves_review_hash_only(hroot, monkeypatch):
    before = _hashes(hroot)
    monkeypatch.setattr(harness.review, "CODE_THRESHOLD", 81)
    after = _hashes(hroot)
    assert after[0] != before[0]
    assert after[1] == before[1]


def test_empty_procedure_blanks_fidelity_hash(hroot):
    review_v, fid_v = _hashes(hroot, procedure="")
    assert review_v and fid_v == ""


def test_review_hash_ignores_fidelity_only_inputs(hroot):
    before = _hashes(hroot)
    with open(hroot / "harness" / "fidelity.py", "ab") as fh:
        fh.write(b"\ndef _zz_fidelity_only():\n    return 1\n")
    after = _hashes(hroot)
    assert after[0] == before[0]
    assert after[1] != before[1]


def test_fidelity_hash_ignores_review_only_inputs(hroot):
    before = _hashes(hroot)
    with open(hroot / "harness" / "review.py", "ab") as fh:
        fh.write(b"\n# review-only change\n")
    after = _hashes(hroot)
    assert after[1] == before[1]
    assert after[0] != before[0]


def test_arm_tags_separate_identical_inputs(hroot):
    args = (str(hroot), rc.REVIEW_SOURCE_FILES, rc.REVIEW_DOC_PATHS, _docs(), ["x"])
    review_v = rc._arm_hash(rc.REVIEW_ARM_TAG, *args)
    fid_v = rc._arm_hash(rc.FIDELITY_ARM_TAG, *args)
    assert review_v and fid_v and review_v != fid_v


def test_fidelity_hash_covers_agent_def(hroot):
    before = _hashes(hroot)
    after = _hashes(hroot, _docs(**{".claude/agents/pr-ready-phase6.md": "model: fable"}))
    assert after[1] != before[1]
    assert after[0] == before[0]


def test_fidelity_hash_covers_engineering_principles(hroot):
    before = _hashes(hroot)
    after = _hashes(hroot, _docs(**{".claude/review-shared/_engineering-principles.md": "new"}))
    assert after[1] != before[1]
    assert after[0] == before[0]


def test_review_hash_covers_review_agents_doc(hroot):
    before = _hashes(hroot)
    after = _hashes(hroot, _docs(**{".claude/review-shared/_review-agents.md": "new"}))
    assert after[0] != before[0]
    assert after[1] == before[1]


def test_absent_doc_changes_only_its_arm(hroot):
    before = _hashes(hroot)
    after = _hashes(hroot, _docs(**{".claude/review-shared/_engineering-principles.md": None}))
    assert after[1] and after[1] != before[1]
    assert after[0] == before[0]


def test_all_docs_absent_fails_arm_closed(hroot):
    none_docs = {rel: None for rel in ALL_DOCS}
    assert _hashes(hroot, none_docs) == ("", "")
    assert _hashes(hroot, {}) == ("", "")


def test_missing_review_source_leaves_fidelity_hash(hroot):
    before = _hashes(hroot)
    os.remove(hroot / "harness" / "review_depth.py")
    after = _hashes(hroot)
    assert after[0] == ""
    assert after[1] == before[1]


def test_review_hash_covers_model_map_block(hroot):
    before = _hashes(hroot)
    path = hroot / rc.MODEL_MAP_SOURCE
    path.write_text(MODEL_MAP_TEXT + "# a comment outside the block\n")
    assert _hashes(hroot)[0] == before[0]
    path.write_text(MODEL_MAP_TEXT.replace('"s"', '"s2"'))
    assert _hashes(hroot)[0] != before[0]
    # adapters/llm.py is an opaque fidelity input: its raw bytes are in that key too.
    assert _hashes(hroot)[1] != before[1]


def test_arm_inputs_exist_in_repo():
    from harness import reviewer_eval

    harness_root = Path(rc.__file__).resolve().parents[1]
    repo = Path(rc.__file__).resolve().parents[3]
    for rel in rc.REVIEW_SOURCE_FILES + rc.FIDELITY_SOURCE_FILES:
        assert (harness_root / rel).is_file(), rel
    model_map = (harness_root / rc.MODEL_MAP_SOURCE).read_text()
    assert reviewer_eval.MODEL_MAP_RE.search(model_map)
    for rel in rc.REVIEW_DOC_PATHS + rc.FIDELITY_DOC_PATHS:
        assert (repo / rel).is_file(), rel


# --------------------------------------------------------------------------- key / PR matching

@pytest.mark.parametrize("field", ["diff_id", "plan_hash", "review_version"])
def test_key_matches_requires_nonempty_diff_id_version_plan_hash(field):
    key = _key(**{field: ""})
    assert rc.key_matches({"key": dict(key)}, key) is False


@pytest.mark.parametrize("field,other", [
    ("diff_id", "d2"), ("plan_hash", "p2"), ("review_version", "v2"),
    ("pr_title", "t2"), ("file_list", ["a", "c"]),
])
def test_key_matches_rejects_any_field_change(field, other):
    assert set(rc.KEY_FIELDS) == {"diff_id", "plan_hash", "review_version", "fidelity_version",
                                  "pr_title", "file_list"}
    stored = _key()
    assert rc.key_matches({"key": stored}, _key()) is True
    assert rc.key_matches({"key": stored}, _key(**{field: other})) is False


def test_key_matches_ignores_fidelity_version():
    assert rc.key_matches({"key": _key()}, _key(fidelity_version="f2")) is True


def test_key_matches_misses_on_review_version_change():
    assert rc.key_matches({"key": _key()}, _key(review_version="v2")) is False


def _fid_record(**key_over):
    return {"run_id": "r1", "key": _key(**key_over),
            "fidelity": {"run_id": "r1", "verdict": "READY", "diff_id": "d1",
                         "plan_hash": "p1", "remediated": False}}


def test_fidelity_reusable_ignores_review_version():
    """A reader that compared key.get("review_version") would wrongly miss here."""
    rec = _fid_record(review_version="v-old")
    assert rc.fidelity_reusable(rec, "f1", "d1", "p1") == "r1"


def test_fidelity_reusable_misses_on_fidelity_version_change():
    rec = _fid_record()
    assert rc.fidelity_reusable(rec, "f1", "d1", "p1") == "r1"
    assert rc.fidelity_reusable(rec, "f2", "d1", "p1") is None


OLD_ID, NEW_ID = "a" * 40, "b" * 40


def _conflict_record(**key_over):
    rec = _fid_record(diff_id=OLD_ID, **key_over)
    rec["review"] = {"run_id": "r1"}
    rec["per_file_ids"] = {"a": "1", "b": "2"}
    return rec


def _conflict_reason(rec, key):
    return rc.conflict_only_failure(rec, key, {"a": "1", "b": "3"}, OLD_ID, ["b"], True)


def test_conflict_only_refuses_fidelity_version_change():
    rec = _conflict_record()
    assert _conflict_reason(rec, _key(diff_id=NEW_ID)) == ""  # the proof holds otherwise
    assert _conflict_reason(rec, _key(diff_id=NEW_ID, fidelity_version="f2")) != ""


@pytest.mark.parametrize("field", ["review_version", "fidelity_version"])
def test_conflict_only_keeps_version_changed_reason(field):
    rec = _conflict_record()
    key = _key(diff_id=NEW_ID, **{field: "changed"})
    assert _conflict_reason(rec, key) == "version-changed"


def test_old_schema_record_misses(tmp_path):
    _write_raw(tmp_path, json.dumps(_valid_record(schema_version=2)))
    assert rc.load_record(str(tmp_path), SLUG) is None
    _write_raw(tmp_path, json.dumps(_valid_record()))
    assert rc.load_record(str(tmp_path), SLUG) is not None


def test_legacy_single_version_key_misses(tmp_path):
    legacy_key = {"diff_id": "a", "plan_hash": "b", "version": "c",
                  "pr_title": "t", "file_list": ["x.py"]}
    _write_raw(tmp_path, json.dumps(_valid_record(key=legacy_key)))
    assert rc.load_record(str(tmp_path), SLUG) is None


def test_key_matches_file_list_order_insensitive():
    assert rc.key_matches({"key": _key(file_list=["b", "a"])}, _key(file_list=["a", "b"])) is True


def test_pr_matches_rejects_other_pr():
    rec = _valid_record(pr_number=1)
    assert rc.pr_matches(rec, 1) is True
    assert rc.pr_matches(rec, 2) is False


# --------------------------------------------------------------------------- model pins

def test_model_pins_match_source():
    sources = ""
    for rel in ("harness/review.py", "runner.py"):
        with open(os.path.join(REAL_ROOT, rel)) as fh:
            sources += fh.read() + "\n"
    for pin in rc.MODEL_PINS:
        purpose, model = pin.split(":")
        pattern = rf'"{re.escape(purpose)}",\s*"{re.escape(model)}"'
        assert re.search(pattern, sources), f"pin {pin} not found in review.py or runner.py"


def test_vet_fidelity_skips_cache_after_fix_round_rejudge():
    """A fix-round re-judge sets verdict_2 with no remediation_sha and no rounds.

    The stale verdict-1 arm must not be cached then: the next run judges fidelity again."""
    fid = {"verdict_1": "READY WITH NOTES", "error_kind": None, "diff_id": "d" * 40,
           "plan_hash": "p" * 40, "verdict_2": "READY", "reviewed_tree_2": "b" * 40}
    assert rc.vet_fidelity(fid, "run1") is None
    assert rc.vet_fidelity(dict(fid, verdict_2=None, reviewed_tree_2=None), "run1") is not None


def test_vet_fidelity_refuses_body_only_remediation():
    """A body-only round rewrote the PR body after verdict 1; the arm is never cached."""
    fid = {"verdict_1": "READY", "error_kind": None, "diff_id": "d" * 40,
           "plan_hash": "p" * 40, "remediation_sha": "body-only", "rounds_completed": 1,
           "rounds": [{"remediation_sha": "body-only"}]}
    assert rc.vet_fidelity(fid, "run1") is None


# --------------------------------------------------------------------------- AST-closure fidelity key

REBIND_STRIP = "\ndef strip_runner_blocks(text):\n    return text\n"
UNREACHABLE = "\ndef _zz_unreachable():\n    return 1\n"


def _append(root, rel, text):
    with open(root / rel, "a") as fh:
        fh.write(text)


def _fid(root, docs=None, procedure=PROCEDURE):
    return _hashes(root, docs, procedure)[1]


def _copy_root(root, name):
    return Path(shutil.copytree(root, root.parent / name))


def test_fidelity_hash_ignores_comment_only_edit(hroot):
    """Mutation: hash the root line from m.src instead of the AST dump => fails."""
    before = _fid(hroot)
    _append(hroot, "harness/fidelity.py", "\n# comment only\n")
    _append(hroot, "harness/llm_calls.py", "\n# comment only\n")
    assert before and _fid(hroot) == before


def _verified(day):
    doc = f"---\ndescription: d\nlast_verified: {day}\n---\nbody\n"
    return (_docs(**{".claude/rules/prose-style.md": doc}),
            f"---\nlast_verified: {day}\n---\nproc\n")


def test_fidelity_hash_ignores_last_verified_edit(hroot):
    before = _fid(hroot, *_verified("2026-01-01"))
    assert before and _fid(hroot, *_verified("2026-02-02")) == before


def test_fidelity_hash_counts_body_last_verified_line(hroot):
    rel = ".claude/rules/prose-style.md"
    one = _docs(**{rel: "---\ndescription: d\n---\nlast_verified: 2026-01-01\n"})
    two = _docs(**{rel: "---\ndescription: d\n---\nlast_verified: 2026-02-02\n"})
    before = _fid(hroot, one)
    assert before and _fid(hroot, two) != before


def test_strip_last_verified_leaves_non_frontmatter_text_unchanged():
    script = "#!/usr/bin/env bash\nlast_verified: x\necho\n"
    unterminated = "---\nlast_verified: x\nbody\n"
    assert rc.strip_last_verified(script) == script
    assert rc.strip_last_verified(unterminated) == unterminated
    both = "---\nlast_verified: x\nlast_verified_by: y\n---\nb\n"
    assert rc.strip_last_verified(both) == "---\nlast_verified_by: y\n---\nb\n"


def test_fidelity_hash_changes_on_reachable_helper_edit(hroot):
    """Rebinds classify.strip_runner_blocks, reached through a member import."""
    before = _fid(hroot)
    _append(hroot, "harness/classify.py", REBIND_STRIP)
    after = _fid(hroot)
    assert before and after and after != before


def test_fidelity_hash_ignores_unreachable_helper_edit(hroot):
    before = _fid(hroot)
    for mod in ("classify", "schemas", "llm_calls"):
        _append(hroot, f"harness/{mod}.py", UNREACHABLE)
    assert before and _fid(hroot) == before


def test_fidelity_hash_changes_on_kept_begin_edit(hroot):
    """The only edge is a cross-module mod.attr reference from llm_calls."""
    before = _fid(hroot)
    _append(hroot, "harness/unplanned_scope.py", '\nKEPT_BEGIN = "<!-- zz -->"\n')
    after = _fid(hroot)
    assert before and after and after != before


def test_fidelity_hash_syntax_error_fails_closed(hroot):
    fresh = _copy_root(hroot, "fresh")
    assert _fid(hroot)
    _append(hroot, "harness/llm_calls.py", "\ndef (\n")
    assert _fid(hroot) == ""
    _append(fresh, "harness/fidelity.py", "\ndef (\n")
    assert _fid(fresh) == ""


def test_fidelity_hash_dynamic_getattr_hashes_whole_module(hroot):
    other = _copy_root(hroot, "dynamic")
    _append(hroot, "harness/classify.py",
            '\ndef strip_runner_blocks(text):\n    return getattr(text, "strip")()\n')
    _append(other, "harness/classify.py",
            '\nNAME = "strip"\n\ndef strip_runner_blocks(text):\n    return getattr(text, NAME)()\n')
    results = []
    for root in (hroot, other):
        h1 = _fid(root)
        _append(root, "harness/classify.py", UNREACHABLE)
        h2 = _fid(root)
        assert h1 and h2
        results.append(h1 == h2)
    assert results == [True, False]


def test_fidelity_hash_globals_dispatch_fails_closed(hroot):
    assert _fid(hroot)
    _append(hroot, "harness/classify.py",
            '\ndef strip_runner_blocks(text):\n    name = "_zz"\n    return globals()[name](text)\n')
    assert _fid(hroot) == ""


def test_fidelity_hash_star_import_fails_closed(hroot):
    assert _fid(hroot)
    _append(hroot, "harness/llm_calls.py", "\nfrom .state import *\n")
    assert _fid(hroot) == ""


def test_fidelity_hash_missing_helper_module_fails_closed(hroot):
    assert _fid(hroot)
    (hroot / "harness" / "unplanned_scope.py").unlink()
    assert _fid(hroot) == ""


def test_fidelity_hash_changes_when_root_gains_helper_reference(hroot):
    base = _fid(hroot)
    _append(hroot, "harness/llm_calls.py", "\ndef _zz_probe():\n    return 1\n")
    h1 = _fid(hroot)
    assert base and h1 == base
    _append(hroot, "harness/fidelity.py", "\n_ZZ = llm_calls._zz_probe\n")
    h2 = _fid(hroot)
    _append(hroot, "harness/llm_calls.py", "\ndef _zz_probe():\n    return 2\n")
    h3 = _fid(hroot)
    assert h2 and h3 and h2 != h3


def test_fidelity_hash_ignores_post_verdict_module_edit(hroot):
    before = _fid(hroot)
    _append(hroot, "harness/hold_text.py", "\ndef plain_hold(c):\n    return ''\n")
    _append(hroot, "harness/fidelity_filefix.py", "\ndef snapshot(*a, **k):\n    return None\n")
    assert before and _fid(hroot) == before


def test_fidelity_hash_ignores_reviewcache_self_hash_edit(hroot):
    before = _fid(hroot)
    _append(hroot, "harness/reviewcache.py", "\ndef fidelity_version_hash(*a):\n    return 'x'\n")
    assert before and _fid(hroot) == before


def test_fidelity_hash_changes_on_reviewcache_file_delta_edit(hroot):
    before = _fid(hroot)
    _append(hroot, "harness/reviewcache.py", "\ndef file_delta(*a, **k):\n    return None\n")
    after = _fid(hroot)
    assert before and after and after != before


def test_fidelity_hash_real_tree_non_empty():
    failure = astclosure.closure_failure(REAL_ROOT, rc.FIDELITY_ROOT_MODULES,
                                         rc.FIDELITY_POST_VERDICT_MODULES)
    assert failure is None, failure
    assert _fid(Path(REAL_ROOT))


def test_review_hash_still_counts_comment_only_edit(hroot):
    before = _hashes(hroot)[0]
    _append(hroot, "harness/review.py", "\n# comment only\n")
    after = _hashes(hroot)[0]
    assert before and after and after != before


def test_schema_version_bumped_for_closure_key():
    assert rc.SCHEMA_VERSION == 4


def test_fidelity_hash_changes_on_adapters_llm_edit(hroot):
    before = _fid(hroot)
    _append(hroot, "harness/adapters/llm.py", "\n# comment only\n")
    after = _fid(hroot)
    assert before and after and after != before


def test_fidelity_hash_missing_adapters_llm_fails_closed(hroot):
    assert _fid(hroot)
    (hroot / "harness" / "adapters" / "llm.py").unlink()
    assert _fid(hroot) == ""
