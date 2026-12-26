"""The post-plan safety-verdict LLM call stays removed.

Condition (9) itself is retired; `evaluate` emits no condition (9).
"""
import dataclasses
import json
import os
import sys

HARNESS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HARNESS_DIR)

from harness import armable, arming_replay_driver, llm_calls, schemas
from harness.armable import ArmInputs
from harness.state import Classification, Finding


def test_arm_inputs_has_no_llm_safety_holds_field():
    assert "llm_safety_holds" not in {f.name for f in dataclasses.fields(ArmInputs)}


def test_arming_corpus_decodes_under_head_inputs():
    path = os.path.join(HARNESS_DIR, "harness", "arming_replay_corpus.json")
    with open(path, encoding="utf-8") as fh:
        records = json.load(fh)
    assert records
    for record in records:
        assert "llm_safety_holds" not in record["inputs"], record["id"]
        # decode() raises KeyError on any key the head ArmInputs lacks
        arming_replay_driver.decode(record, ArmInputs, Classification, Finding)


def test_safety_verdict_builder_and_validator_are_gone():
    assert not hasattr(llm_calls, "safety_verdict_prompt")
    assert not hasattr(schemas, "validate_safety_verdict")


def test_deterministic_safety_holds_is_gone():
    assert not hasattr(armable, "deterministic_safety_holds")


def test_runner_never_names_safety_verdict_purpose():
    with open(os.path.join(HARNESS_DIR, "runner.py"), encoding="utf-8") as fh:
        source = fh.read()
    assert "safety-verdict" not in source
    assert "llm_safety_holds" not in source
