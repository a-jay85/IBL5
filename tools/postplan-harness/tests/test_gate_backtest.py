import dataclasses
import glob
import os
import sys
from datetime import datetime, timedelta, timezone

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harness.gate_backtest import (ALLOWED_PLACEHOLDERS, PLAN_REPLAY_TIMEOUT, REPLAY_SPECS,
                                   HistoricalPR, ReplaySpec, _PLACEHOLDER_RE,
                                   detect_gate_changes, expand_argv, expand_env, expand_stdin,
                                   flag_lines, lib_dependencies, parse_head_oid, placeholder_names, resolve_spec)
from harness.gate_backtest import _parse_header

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
T0 = datetime(2026, 9, 1, 12, 0, tzinfo=timezone.utc)


def _detect(changed, texts=None, check_sources=None):
    texts = texts or {}
    return detect_gate_changes(changed, texts.get, check_sources or {})


# --- detector -----------------------------------------------------------------------------

def test_detect_check_script_added():
    out = _detect([("A", "bin/check-foo")],
                  {"bin/check-foo": "#!/bin/bash\n# gate-backtest-argv: --since={base}\n"})
    assert len(out) == 1
    assert out[0].kind == "check-script" and out[0].state == "replayable"
    assert out[0].spec.argv == ("--since={base}",)


def test_detect_non_gate_paths_empty():
    assert _detect([("M", "ibl5/classes/Foo.php"), ("M", "README.md")]) == []


def test_detect_transitive_lib_change():
    sources = {"bin/check-a": 'source "$here/lib/x.sh"\n', "bin/check-docs": "no mention\n"}
    out = _detect([("M", "bin/lib/x.sh")], check_sources=sources)
    assert [(c.path, c.kind) for c in out] == [("bin/check-a", "transitive")]


def _transitive(src):
    out = _detect([("M", "bin/lib/prefire-verify")], check_sources={"bin/check-x": src})
    return [c.path for c in out if c.kind == "transitive"]


def _through_libs(path, libs, gate='source "$here/lib/top.sh"\n'):
    out = detect_gate_changes([("M", path)], lambda p: None, {"bin/check-x": gate}, libs)
    return [c.path for c in out if c.kind == "transitive"]


@pytest.mark.parametrize("middle", [
    'WALKER = os.path.join(HERE, "deep.py")\n',
    '"$here/deep.py" "$1"\n',
    'python3 "${HERE}/deep.py"\n',
    'python3 "$ROOT/bin/lib/deep.py"\n',
    "import deep\n",
])
def test_detect_lib_reached_through_another_lib(middle):
    libs = {"bin/lib/top.sh": '. "$here/mid.sh"\n', "bin/lib/mid.sh": middle}
    assert _through_libs("bin/lib/deep.py", libs) == ["bin/check-x"]


def test_detect_lib_chain_ignores_comments_other_names_and_cycles():
    libs = {"bin/lib/top.sh": '# "$here/deep.py"\n"$here/deep.pyc"\n"$here/not-deep.py"\n. "$here/mid.sh"\n',
            "bin/lib/mid.sh": '. "$here/top.sh"\n'}
    assert _through_libs("bin/lib/deep.py", libs) == []
    assert _through_libs("bin/lib/mid.sh", libs) == ["bin/check-x"]


def test_detect_lib_chain_does_not_pass_through_a_document():
    libs = {"bin/lib/top.sh": 'see="$here/README.md"\n', "bin/lib/README.md": 'Run `"$here/deep.py"`.\n',
            "bin/lib/deep.py": "x = 1\n"}
    assert _through_libs("bin/lib/deep.py", libs) == []
    assert _through_libs("bin/lib/README.md", libs) == ["bin/check-x"]
    assert lib_dependencies({"bin/check-x": ". bin/lib/top.sh\n"}, libs) == ["bin/lib/top.sh", "bin/lib/README.md"]


def test_shell_words_change_replays_the_gates_that_import_shell_gate():
    def sources(pattern):
        out = {}
        for path in glob.glob(os.path.join(REPO_ROOT, pattern)):
            with open(path, encoding="utf-8", errors="replace") as handle:
                out[os.path.relpath(path, REPO_ROOT)] = handle.read()
        return out

    changes = detect_gate_changes([("M", "bin/lib/shell-words.py")], lambda p: None,
                                  sources("bin/check-*"), sources("bin/lib/*.*"))
    out = {c.path for c in changes}
    assert {"bin/check-gh-list-limit", "bin/check-loop-stdin-consumed-by-child",
            "bin/check-pipe-without-pipefail"} <= out


def test_detect_comment_only_lib_mention_is_not_transitive():
    src = '#!/usr/bin/env bash\n# feeds bin/lib/prefire-verify\n    # see bin/lib/prefire-verify\necho ok\n'
    assert _transitive(src) == []


def test_detect_here_exec_form_is_transitive():
    src = 'here="$(dirname "$0")"\n"$here/lib/prefire-verify" --stage pytest\n'
    assert _transitive(src) == ["bin/check-x"]


def test_detect_shell_scripts_lib_replays_the_loop_stdin_gate():
    """The detector finds a lib by its `lib/<name>` path, so the gate must write it joined."""
    gate, lib = "bin/check-loop-stdin-consumed-by-child", "bin/lib/shell-scripts.sh"
    with open(os.path.join(REPO_ROOT, gate), encoding="utf-8") as handle:
        source = handle.read()
    out = _detect([("M", lib)], check_sources={gate: source})
    assert [(c.path, c.kind) for c in out] == [(gate, "transitive")]


def test_detect_root_bin_lib_form_is_transitive():
    src = 'ROOT="$(git rev-parse --show-toplevel)"\nout=$("$ROOT/bin/lib/prefire-verify")\n'
    assert _transitive(src) == ["bin/check-x"]


def test_detect_lib_superstring_is_not_transitive():
    src = 'source "$here/lib/prefire-verify-extra"\nrun bin/lib/prefire-verify.sh\n'
    assert _transitive(src) == []


def test_detect_trailing_comment_mention_is_not_transitive():
    src = 'echo ok   # wraps bin/lib/prefire-verify\n'
    assert _transitive(src) == []


def _transitive_import(line):
    sources = {"bin/check-x": f"#!/usr/bin/env python3\n{line}\n"}
    out = _detect([("M", "bin/lib/shell_gate.py")], check_sources=sources)
    return [(c.path, c.kind) for c in out]


def test_detect_python_import_is_transitive():
    for line in ("import shell_gate", "    from shell_gate import Unit"):
        assert _transitive_import(line) == [("bin/check-x", "transitive")], line


def test_detect_other_python_import_is_not_transitive():
    for line in ("import shell_gate_extra", "# import shell_gate", 'print("import shell_gate")'):
        assert _transitive_import(line) == [], line


def test_ci_workflow_and_arming_not_replayable():
    out = _detect([("M", ".github/workflows/tests.yml"),
                   ("M", "tools/postplan-harness/harness/armable.py")])
    by_path = {c.path: c for c in out}
    wf = by_path[".github/workflows/tests.yml"]
    assert wf.state == "not-replayable" and wf.reason == "CI workflow: needs a GitHub runner event"
    arm = by_path["tools/postplan-harness/harness/armable.py"]
    assert arm.state == "not-replayable" and arm.reason == "arming condition: reads live run state"


def test_removed_gate_is_removed():
    out = _detect([("D", "bin/check-foo")])
    assert out[0].state == "removed" and out[0].spec is None


def test_check_script_dedupes_with_transitive():
    sources = {"bin/check-docs": "bin/lib/x.sh\n"}
    out = _detect([("M", "bin/check-docs"), ("M", "bin/lib/x.sh")],
                  {"bin/check-docs": "bin/lib/x.sh\n"}, sources)
    assert [(c.path, c.kind) for c in out] == [("bin/check-docs", "check-script")]


def test_lib_gate_in_registry_is_replayable():
    out = _detect([("M", "bin/lib/plan-matrix-assertions")])
    assert out[0].kind == "lib-gate" and out[0].state == "replayable"
    assert out[0].spec.needs_plan


# --- spec resolution ----------------------------------------------------------------------

def test_header_overrides_registry():
    state, spec, reason = resolve_spec("bin/check-docs",
                                       "#!/bin/bash\n# gate-backtest-argv: --since={base} --strict\n")
    assert state == "replayable" and reason == "header"
    assert spec.argv == ("--since={base}", "--strict")


def test_unknown_placeholder_is_unspecified():
    state, spec, reason = resolve_spec("bin/check-zzz", "# gate-backtest-argv: --pr={pr}\n")
    assert state == "unspecified" and spec is None
    assert "{pr}" in reason


def test_check_script_without_spec_is_unspecified():
    state, spec, _ = resolve_spec("bin/check-zzz", "#!/bin/bash\necho hi\n")
    assert state == "unspecified" and spec is None


def test_header_opt_out_on_check_script_holds():
    state, spec, reason = resolve_spec(
        "bin/check-zzz", "# gate-backtest: not-replayable because it is hard to replay here\n")
    assert state == "unspecified" and spec is None
    assert "self-declared" in reason


def test_header_flag_forms():
    _, spec, _ = resolve_spec("bin/check-zzz",
                              "# gate-backtest-argv:\n# gate-backtest-flag: exit=1,3\n")
    assert spec.argv == () and spec.flag_exits == frozenset({1, 3})
    _, spec, _ = resolve_spec("bin/check-zzz",
                              "# gate-backtest-argv: {diff_file}\n# gate-backtest-flag: stdout=^BAD\n")
    assert spec.flag_stdout_re == "^BAD" and spec.flag_exits == frozenset()


def test_header_reads_parsed():
    """Two `# gate-backtest-reads:` lines accumulate into ReplaySpec.reads in order."""
    state, spec, reason = resolve_spec(
        "bin/check-zzz",
        "# gate-backtest-argv: --since={base}\n"
        "# gate-backtest-reads: .github/workflows/*.yml\n"
        "# gate-backtest-reads: ibl5/tests/e2e/a.ts\n")
    assert state == "replayable" and reason == "header"
    assert spec.reads == (".github/workflows/*.yml", "ibl5/tests/e2e/a.ts")


def test_header_reads_rejects_escape():
    for bad in ("../etc/passwd", "/abs/x", "./src/fx6.txt", "src//fx6.txt", "src/./fx6.txt"):
        state, spec, reason = resolve_spec(
            "bin/check-zzz",
            f"# gate-backtest-argv: --since={{base}}\n# gate-backtest-reads: {bad}\n")
        assert (state, spec, reason) == ("unspecified", None, "bad gate-backtest-reads path"), bad


def test_header_reads_absent_is_unknown():
    _, spec, _ = resolve_spec("bin/check-zzz", "# gate-backtest-argv: --since={base}\n")
    assert spec.reads == ()
    # A reads line with no argv header builds no header spec; the registry spec stands.
    state, spec, reason = resolve_spec("bin/check-docs", "# gate-backtest-reads: docs/*.md\n")
    assert state == "replayable" and reason == "registry"
    assert spec is REPLAY_SPECS["bin/check-docs"] and spec.reads == ()
    # Near miss: a different header name never populates reads.
    _, spec, _ = resolve_spec(
        "bin/check-zzz", "# gate-backtest-argv: --since={base}\n# gate-backtest-readers: x\n")
    assert spec.reads == ()


def test_stdin_gate_header_resolves_to_replay_spec():
    path = os.path.join(REPO_ROOT, "bin", "check-loop-stdin-consumed-by-child")
    with open(path) as fh:
        text = fh.read()
    state, spec, _ = resolve_spec("bin/check-loop-stdin-consumed-by-child", text)
    assert state == "replayable"
    assert spec.argv == ("--stats",)


def test_plan_gates_carry_plan_replay_timeout():
    assert PLAN_REPLAY_TIMEOUT == 180
    assert REPLAY_SPECS["bin/check-plan"].timeout == PLAN_REPLAY_TIMEOUT
    assert REPLAY_SPECS["bin/check-plan-staleness"].timeout == PLAN_REPLAY_TIMEOUT
    plan_gates = {"bin/check-plan", "bin/check-plan-staleness"}
    for path, spec in REPLAY_SPECS.items():
        if isinstance(spec, ReplaySpec) and path not in plan_gates:
            assert spec.timeout == 0, path


def _uncovered_check_scripts(root):
    """Each bin/check-* under root that neither its own header nor REPLAY_SPECS covers."""
    out = []
    for script in sorted(glob.glob(os.path.join(root, "bin", "check-*"))):
        rel = "bin/" + os.path.basename(script)
        with open(script, encoding="utf-8") as fh:
            text = fh.read()
        state, _, reason = resolve_spec(rel, text)
        if state not in ("replayable", "not-replayable"):
            out.append(f"{rel} unspecified: {reason}")
    return out


def test_registry_covers_every_check_script():
    scripts = sorted(glob.glob(os.path.join(REPO_ROOT, "bin", "check-*")))
    assert scripts, "no bin/check-* found; REPO_ROOT is wrong"
    assert _uncovered_check_scripts(REPO_ROOT) == []


def test_no_gate_reads_header_names_a_bare_directory():
    # reads entries are fnmatch globs, so "bin" matches no file under bin/. A partial fix that
    # skips a bin/ file would then count as safe. "bin/*" matches at every depth.
    bare = []
    for path in sorted(glob.glob(os.path.join(REPO_ROOT, "bin", "check-*"))):
        if not os.path.isfile(path):
            continue
        rel = os.path.relpath(path, REPO_ROOT)
        with open(path, encoding="utf-8") as handle:
            spec = resolve_spec(rel, handle.read())[1]
        bare += [(rel, token) for token in (spec.reads if spec else ())
                 if os.path.isdir(os.path.join(REPO_ROOT, token))]
    assert bare == []


def test_manual_testing_corpus_gate_is_not_replayable():
    """Its corpus and recorded renders are absent from older trees, so each replay exits 2."""
    rel = "bin/check-manual-testing-gate-corpus"
    with open(os.path.join(REPO_ROOT, rel), encoding="utf-8") as fh:
        state, spec, reason = resolve_spec(rel, fh.read())
    assert (state, spec) == ("not-replayable", None)
    assert "corpus" in reason


def _header_shadowed_registry_keys(root, specs):
    """Each bin/check-* key in specs whose script under root carries its own header.

    resolve_spec reads the script header first, so a registry entry for such a script is
    never consulted. bin/lib/ keys stay out of scope: detect_gate_changes finds a lib gate
    only through REPLAY_SPECS membership, so those keys must stay even beside a header.
    """
    out = []
    for key in sorted(specs):
        if not key.startswith("bin/check-"):
            continue
        path = os.path.join(root, key)
        if not os.path.isfile(path):
            continue
        with open(path, encoding="utf-8") as fh:
            if _parse_header(fh.read()) is not None:
                out.append(key)
    return out


def test_registry_has_no_key_shadowed_by_script_header():
    assert _header_shadowed_registry_keys(REPO_ROOT, REPLAY_SPECS) == []


def test_shadow_scan_flags_header_and_ignores_near_miss(tmp_path):
    (tmp_path / "bin" / "lib").mkdir(parents=True)
    # check-near must stay unflagged: a _HEADER_ARGV_RE loosened to gate-backtest-arg[vs]:
    # would count its "-args:" header and make this test fail.
    files = {
        "bin/check-hdr": "#!/usr/bin/env bash\n# gate-backtest-argv: --since={base}\n",
        "bin/check-near": "#!/usr/bin/env bash\n# gate-backtest-args: --since={base}\n",
        "bin/check-optout": "#!/usr/bin/env bash\n# gate-backtest: not-replayable needs a database\n",
        "bin/lib/gate-hdr": "#!/usr/bin/env bash\n# gate-backtest-argv: --since={base}\n",
    }
    for rel, text in files.items():
        (tmp_path / rel).write_text(text, encoding="utf-8")
    specs = {key: "reason" for key in [*files, "bin/check-missing"]}
    assert _header_shadowed_registry_keys(str(tmp_path), specs) == [
        "bin/check-hdr", "bin/check-optout"]


def test_popped_key_without_header_resolves_unspecified():
    assert "bin/check-pipefail-grep-q" not in REPLAY_SPECS
    state, spec, reason = resolve_spec(
        "bin/check-pipefail-grep-q", "#!/usr/bin/env bash\necho ok\n")
    assert (state, spec) == ("unspecified", None)
    assert reason.startswith("no replay spec")


def _gate_root(tmp_path, text):
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / "check-zzz").write_text(text, encoding="utf-8")
    return str(tmp_path)


def test_header_only_gate_counts_as_covered(tmp_path):
    root = _gate_root(tmp_path, "#!/usr/bin/env bash\n# gate-backtest-argv: --since={base}\necho ok\n")
    assert "bin/check-zzz" not in REPLAY_SPECS
    assert _uncovered_check_scripts(root) == []


def test_gate_without_header_or_entry_is_uncovered(tmp_path):
    root = _gate_root(tmp_path, "#!/usr/bin/env bash\necho ok\n")
    assert _uncovered_check_scripts(root) == [
        "bin/check-zzz unspecified: no replay spec: add a '# gate-backtest-argv:' header"]


def test_not_replayable_header_gate_is_uncovered(tmp_path):
    root = _gate_root(tmp_path,
                      "#!/usr/bin/env bash\n# gate-backtest: not-replayable because it needs a live db\n")
    out = _uncovered_check_scripts(root)
    assert len(out) == 1
    assert out[0].startswith("bin/check-zzz unspecified: self-declared not replayable")


def test_header_past_scan_window_is_uncovered(tmp_path):
    # Shebang plus 40 pad lines puts the header on line 42, past HEADER_SCAN_LINES (40).
    root = _gate_root(tmp_path,
                      "#!/usr/bin/env bash\n" + "echo pad\n" * 40 + "# gate-backtest-argv: --since={base}\n")
    assert len(_uncovered_check_scripts(root)) == 1


# Every REPLAY_SPECS key on master at 2026-11-26. A new gate declares its spec in a
# '# gate-backtest-argv:' header. The registry takes a new key only for a value no header can say.
FROZEN_REPLAY_SPEC_KEYS = frozenset({
    "bin/check-adr-append-only", "bin/check-ambient-env-fallback", "bin/check-boxscore-schedule",
    "bin/check-ci-image-registry", "bin/check-claude-cli-invocation",
    "bin/check-claude-dir-placement", "bin/check-column-rename-sweep",
    "bin/check-composite-contracts", "bin/check-design-system", "bin/check-destructive-migrations",
    "bin/check-digest-prose", "bin/check-docs", "bin/check-e2e-fa-offers-owner",
    "bin/check-e2e-fixture-drift", "bin/check-e2e-hygiene", "bin/check-e2e-mutator-isolation",
    "bin/check-engine-freeze", "bin/check-exit-code-handling",
    "bin/check-gh-pr-files-rename-old-path", "bin/check-gitignore-negated-data-files",
    "bin/check-hot-files", "bin/check-loop-stdin-consumed-by-child", "bin/check-master-ci-green",
    "bin/check-model-pins", "bin/check-numbering", "bin/check-old-code-compat",
    "bin/check-orphan-css", "bin/check-phpunit-hygiene", "bin/check-pipefail-assignment-guard",
    "bin/check-pipefail-grep-q", "bin/check-plan", "bin/check-plan-staleness",
    "bin/check-playwright-pinning", "bin/check-post-merge-recipe", "bin/check-pr-checks-green",
    "bin/check-pr-collisions", "bin/check-pr-manual-testing", "bin/check-prose",
    "bin/check-registry-trigger-rows", "bin/check-relative-path-used-after-cd",
    "bin/check-rules-byte-budget", "bin/check-shell-portability",
    "bin/check-skill-arguments", "bin/check-vr-gallery-refs", "bin/check-workflow-checkout",
    "bin/check-workflow-run-interpolation", "bin/lib/plan-matrix-assertions",
})


def _header_inexpressible(spec):
    """True when no gate-backtest header can declare this registry value."""
    if isinstance(spec, str):  # a not-replayable reason
        return True
    return bool(spec.env or spec.stdin or spec.timeout or spec.ok_exits != frozenset({0})
                or (spec.needs_plan and not any("{plan_file}" in t for t in spec.argv)))


def _unjustified_new_keys(specs, frozen=FROZEN_REPLAY_SPEC_KEYS):
    # detect_gate_changes finds a bin/lib gate only through its registry key, so keep those free to add.
    specs = {k: v for k, v in specs.items() if k.startswith("bin/check-")}
    return sorted(k for k in set(specs) - frozen if not _header_inexpressible(specs[k]))


def test_replay_specs_gains_no_header_expressible_key():
    assert _unjustified_new_keys(REPLAY_SPECS) == [], (
        "new REPLAY_SPECS key with a header-expressible spec: put a '# gate-backtest-argv:' "
        "header in the script instead")


def test_freeze_flags_new_header_expressible_key():
    variants = {
        "argv": ReplaySpec(argv=("--since={base}",)),
        "plan_file": ReplaySpec(argv=("{plan_file}",), needs_plan=True),
        "flag_exits": ReplaySpec(argv=(), flag_exits=frozenset({1, 3})),
        "stdout": ReplaySpec(argv=(), flag_exits=frozenset(), flag_stdout_re="^BAD"),
        "reads": ReplaySpec(argv=("--since={base}",), reads=("docs/*.md",)),
    }
    for label, spec in variants.items():
        assert _unjustified_new_keys({**REPLAY_SPECS, "bin/check-zzz": spec}) == ["bin/check-zzz"], label


def test_freeze_allows_new_key_with_inexpressible_field():
    variants = {
        "reason": "needs a live database",
        "env": ReplaySpec(argv=("--pr",), env=(("X_BASE_REF", "{base}"),)),
        "stdin": ReplaySpec(argv=("--since={base}",), stdin="{body_file}"),
        "timeout": ReplaySpec(argv=("--since={base}",), timeout=180),
        "ok_exits": ReplaySpec(argv=(), ok_exits=frozenset({0, 3})),
        "needs_plan": ReplaySpec(argv=("--since={base}",), needs_plan=True),
    }
    for label, spec in variants.items():
        assert _unjustified_new_keys({**REPLAY_SPECS, "bin/check-zzz": spec}) == [], label


def test_freeze_ignores_removed_key():
    specs = {k: v for k, v in REPLAY_SPECS.items() if k != "bin/check-prose"}
    assert _unjustified_new_keys(specs) == []


def test_new_lib_gate_key_is_not_frozen():
    spec = ReplaySpec(argv=("--since={base}",))
    assert _unjustified_new_keys({**REPLAY_SPECS, "bin/lib/zzz": spec}) == []


def test_body_file_gates_replay_from_body_file():
    state, spec, _ = resolve_spec("bin/check-pr-manual-testing", "")
    assert state == "replayable"
    assert spec.argv == ("--body-file", "{body_file}")
    assert expand_argv(spec, {"body_file": "/tmp/7.body"}) == ["--body-file", "/tmp/7.body"]


def test_post_merge_recipe_pins_repo_slug():
    state, spec, _ = resolve_spec("bin/check-post-merge-recipe", "")
    assert state == "replayable"
    assert spec.argv == ("--body-file", "{body_file}", "--repo-slug", "a-jay85/IBL5")
    assert spec.flag_exits == frozenset({1})


def test_hygiene_gates_replay_pr_mode_against_base():
    for gate, var in (("bin/check-e2e-hygiene", "E2E_HYGIENE_BASE_REF"),
                      ("bin/check-phpunit-hygiene", "PHPUNIT_HYGIENE_BASE_REF")):
        state, spec, _ = resolve_spec(gate, "")
        assert state == "replayable", gate
        assert spec.argv == ("--pr",), gate
        assert expand_env(spec, {"base": "abc123"}) == {var: "abc123"}, gate


def test_live_state_gates_stay_not_replayable():
    for gate in ("bin/check-hot-files", "bin/check-pr-collisions",
                 "bin/check-master-ci-green", "bin/check-pr-checks-green"):
        state, spec, reason = resolve_spec(gate, "")
        assert state == "not-replayable", gate
        assert spec is None and reason, gate
    for path, entry in REPLAY_SPECS.items():
        if isinstance(entry, str):
            assert "gh --pr" not in entry, path


def test_registry_specs_use_only_allowed_placeholders():
    # A typo such as `{bodyfile}` is not in ALLOWED_PLACEHOLDERS and fails here.
    for path, entry in REPLAY_SPECS.items():
        if not isinstance(entry, ReplaySpec):
            continue
        bad = placeholder_names(entry) - ALLOWED_PLACEHOLDERS
        assert not bad, f"{path}: unknown placeholder(s) {sorted(bad)}"


def test_placeholder_names_covers_stdin_and_rejects_typo():
    spec = ReplaySpec(argv=("--since={base}",), env=(("X", "{head}"),), stdin="{bodyfile}")
    assert placeholder_names(spec) == {"base", "head", "bodyfile"}
    assert {"bodyfile"} <= placeholder_names(spec) - ALLOWED_PLACEHOLDERS


def test_destructive_migrations_replays_bypass_from_body_stdin():
    state, spec, _ = resolve_spec("bin/check-destructive-migrations", "")
    assert state == "replayable"
    assert spec.argv == ("--since={base}", "--bypass-from-stdin")
    assert spec.stdin == "{body_file}"
    assert expand_stdin(spec, {"base": "abc", "body_file": "/tmp/7.body"}) == "/tmp/7.body"


def test_destructive_migrations_script_has_no_header_override():
    # resolve_spec prefers a `# gate-backtest-argv:` header over the registry entry.
    with open(os.path.join(REPO_ROOT, "bin", "check-destructive-migrations")) as fh:
        text = fh.read()
    _, spec, _ = resolve_spec("bin/check-destructive-migrations", text)
    assert spec.stdin == "{body_file}"


def test_other_registry_specs_keep_devnull_stdin():
    for path, entry in REPLAY_SPECS.items():
        if isinstance(entry, ReplaySpec) and path != "bin/check-destructive-migrations":
            assert entry.stdin == "", path
    assert expand_stdin(ReplaySpec(argv=()), {"body_file": "/tmp/x"}) == ""


def test_expand_stdin_is_literal():
    hostile = "x;$(touch /tmp/pwn)`"
    assert expand_stdin(ReplaySpec(argv=(), stdin="{body_file}"), {"body_file": hostile}) == hostile


def test_expand_argv_is_literal():
    spec = ReplaySpec(argv=("--since={base}", "{diff_file}", "{head}"))
    hostile = "x;$(touch /tmp/pwn)`"
    out = expand_argv(spec, {"base": "abc", "diff_file": "/tmp/d", "head": hostile})
    assert out == ["--since=abc", "/tmp/d", hostile]
    assert isinstance(out, list)


# --- ground truth -------------------------------------------------------------------------

def _pr(number, title, hours, files, sha="s", head_ref="b"):
    return HistoricalPR(number, title, sha + str(number), 1, T0 + timedelta(hours=hours),
                        head_ref, tuple(files))


NOW = T0 + timedelta(days=30)


def test_truth_repaired_within_48h():
    from harness.gate_backtest import classify_truth
    prs = [_pr(1, "feat: a", 0, ["a.php"]), _pr(2, "fix(x): a", 48, ["a.php"])]
    t = classify_truth(prs, NOW)
    assert t[1].state == "repaired" and t[1].repaired_by == (2,)


def test_truth_fix_after_48h_is_clean():
    from harness.gate_backtest import classify_truth
    prs = [_pr(1, "feat: a", 0, ["a.php"]), _pr(2, "fix: a", 49, ["a.php"])]
    assert classify_truth(prs, NOW)[1].state == "clean"


def test_truth_no_file_overlap_is_clean():
    from harness.gate_backtest import classify_truth
    prs = [_pr(1, "feat: a", 0, ["a.php"]), _pr(2, "fix: b", 2, ["b.php"])]
    assert classify_truth(prs, NOW)[1].state == "clean"


def test_truth_young_is_unsettled():
    from harness.gate_backtest import classify_truth
    prs = [_pr(1, "feat: a", 0, ["a.php"])]
    assert classify_truth(prs, T0 + timedelta(hours=47))[1].state == "unsettled"


def test_truth_non_fix_title_is_not_repair():
    from harness.gate_backtest import classify_truth
    prs = [_pr(1, "feat: a", 0, ["a.php"]), _pr(2, "chore: a", 1, ["a.php"])]
    assert classify_truth(prs, NOW)[1].state == "clean"


def test_truth_young_but_repaired_is_repaired():
    from harness.gate_backtest import classify_truth
    prs = [_pr(1, "feat: a", 0, ["a.php"]), _pr(2, "fix!: a", 5, ["a.php"])]
    assert classify_truth(prs, T0 + timedelta(hours=10))[1].state == "repaired"


# --- verdict ------------------------------------------------------------------------------

from harness.gate_backtest import (_FLAG_LINES_CAP,  # noqa: E402
                                   GATE_BACKTEST_BEGIN, GATE_BACKTEST_END, GateChange,
                                   ReplayResult, Truth, _tally, compute_verdict,
                                   parse_gate_backtest_state, render_gate_backtest,
                                   upsert_gate_backtest)

SPEC = ReplaySpec(argv=())


def _g(path="bin/check-foo", state="replayable"):
    return GateChange(path, "check-script", state, SPEC if state == "replayable" else None, "r")


def _results(gate, outcomes):
    """outcomes: list of (pr, outcome)"""
    return [ReplayResult(pr, gate, out, "d") for pr, out in outcomes]


def _truth(clean=(), repaired=(), unsettled=()):
    t = {n: Truth("clean") for n in clean}
    t.update({n: Truth("repaired", (n + 100,)) for n in repaired})
    t.update({n: Truth("unsettled") for n in unsettled})
    return t


def _passes(start, count):
    return [(start + i, "pass") for i in range(count)]


def test_verdict_not_applicable_when_no_gates():
    assert compute_verdict([], [], {}).state == "NOT-APPLICABLE"


def test_verdict_unknown_when_runner_raised():
    v = compute_verdict([_g()], None, {})
    assert v.state == "UNKNOWN"


def test_verdict_held_on_unspecified_spec():
    u = GateChange("bin/check-zzz", "check-script", "unspecified", None, "no replay spec")
    assert compute_verdict([u], [], {}).state == "HELD"
    wf = GateChange(".github/workflows/x.yml", "ci-workflow", "not-replayable", None, "ci")
    v = compute_verdict([u, wf], [], {})
    assert v.state == "HELD" and "bin/check-zzz" in v.reason


def test_verdict_unknown_on_error_or_timeout():
    for outcome in ("error", "timeout"):
        res = _results("bin/check-foo", _passes(1, 8) + [(20, outcome)])
        v = compute_verdict([_g()], res, _truth(clean=range(1, 21)))
        assert v.state == "UNKNOWN", outcome
        assert outcome in v.reason


def test_verdict_held_at_threshold():
    res = _results("bin/check-foo", _passes(1, 6) + [(10, "flag"), (11, "flag")])
    v = compute_verdict([_g()], res, _truth(clean=range(1, 12)))
    assert v.state == "HELD" and "2" in v.reason


def test_attempt_secs_do_not_change_held_verdict():
    res = _results("bin/check-foo", _passes(1, 6) + [(10, "flag"), (11, "flag")])
    truth = _truth(clean=range(1, 12))
    retried = [dataclasses.replace(r, attempt_secs=(60.0, 5.0)) for r in res]
    before = compute_verdict([_g()], res, truth)
    after = compute_verdict([_g()], retried, truth)
    assert after.state == "HELD" and (after.state, after.reason) == (before.state, before.reason)


def test_attempt_secs_do_not_change_unknown_verdict():
    res = _results("bin/check-foo", _passes(1, 6)) + [
        ReplayResult(12, "bin/check-foo", "timeout", "60s", attempt_secs=(60.0, 60.0))]
    v = compute_verdict([_g()], res, _truth(clean=range(1, 13)))
    assert v.state == "UNKNOWN"
    assert "replay failed (timeout: 60s)" in v.reason


def test_verdict_cleared_below_threshold():
    res = _results("bin/check-foo", _passes(1, 4) + [(10, "flag"), (11, "flag"), (12, "flag"),
                                                     (13, "flag")])
    t = _truth(clean=range(1, 11), repaired=(11, 12, 13))
    v = compute_verdict([_g()], res, t)
    assert v.state == "CLEARED"
    assert v.per_gate["bin/check-foo"].catches == [11, 12, 13]
    assert v.per_gate["bin/check-foo"].false_flags == [10]


def test_verdict_flagged_clean_prs_count_as_matured():
    res = (_results("bin/check-foo", _passes(1, 4))
           + [ReplayResult(5, "bin/check-foo", "flag", "d", base_outcome="pass")])
    v = compute_verdict([_g()], res, _truth(clean=range(1, 6)))
    assert v.state == "CLEARED"
    assert v.per_gate["bin/check-foo"].matured == 5
    assert v.per_gate["bin/check-foo"].false_flags == [5]


def test_head_flag_without_base_outcome_counts_as_false_flag():
    res = _results("bin/check-foo", _passes(1, 6) + [(10, "flag"), (11, "flag")])
    v = compute_verdict([_g()], res, _truth(clean=range(1, 12)))
    assert v.state == "HELD"
    assert v.per_gate["bin/check-foo"].false_flags == [10, 11]


def test_verdict_per_gate_not_summed():
    a = _results("bin/check-a", _passes(1, 6) + [(10, "flag")])
    b = _results("bin/check-b", _passes(1, 6) + [(11, "flag")])
    v = compute_verdict([_g("bin/check-a"), _g("bin/check-b")], a + b,
                        _truth(clean=range(1, 12)))
    assert v.state == "CLEARED"


def test_verdict_unsettled_flags_not_counted():
    res = _results("bin/check-foo", _passes(1, 6) + [(10, "flag"), (11, "flag"), (12, "flag")])
    t = _truth(clean=range(1, 7), unsettled=(10, 11, 12))
    v = compute_verdict([_g()], res, t)
    assert v.state == "CLEARED"
    assert v.per_gate["bin/check-foo"].unsettled_flags == [10, 11, 12]


def test_verdict_thin_sample_unknown():
    res = _results("bin/check-foo", _passes(1, 4))
    v = compute_verdict([_g()], res, _truth(clean=range(1, 5)))
    assert v.state == "UNKNOWN" and "thin sample" in v.reason


def test_verdict_thin_sample_counts_only_matured():
    res = _results("bin/check-foo", _passes(1, 8))
    v = compute_verdict([_g()], res, _truth(clean=range(1, 4), unsettled=range(4, 9)))
    assert v.state == "UNKNOWN"


def test_verdict_not_replayable_only():
    gates = [GateChange(".github/workflows/x.yml", "ci-workflow", "not-replayable", None, "ci"),
             GateChange("tools/postplan-harness/harness/armable.py", "arming-harness",
                        "not-replayable", None, "arm")]
    assert compute_verdict(gates, [], {}).state == "NOT-APPLICABLE"


# --- block render / upsert / parse --------------------------------------------------------

def _verdict_for(state_case):
    gates = [_g()]
    if state_case == "HELD":
        res = _results("bin/check-foo", _passes(1, 6) + [(10, "flag"), (11, "flag")])
        t = _truth(clean=range(1, 12))
    else:
        res = _results("bin/check-foo", _passes(1, 8))
        t = _truth(clean=range(1, 9))
    return gates, res, t, compute_verdict(gates, res, t)


def test_render_has_state_line_and_markers():
    gates, res, t, v = _verdict_for("HELD")
    block = render_gate_backtest(v, gates, res, t, 30)
    assert block.startswith(GATE_BACKTEST_BEGIN) and block.endswith(GATE_BACKTEST_END)
    assert "<!-- gate-backtest-state: HELD -->" in block
    assert "- False flags: #10, #11" in block
    assert "`bin/check-foo`" in block


def test_render_lists_retried_replays():
    gates, _, t, v = _verdict_for("HELD")
    path = _g().path
    res = [ReplayResult(12, path, "pass", "", attempt_secs=(60.0, 12.3)),
           ReplayResult(13, path, "flag", "x", base_outcome="pass", base_attempt_secs=(60.0, 59.9))]
    lines = render_gate_backtest(v, gates, res, t, 30).split("\n")
    end = lines.index(GATE_BACKTEST_END)
    for want in ("Replays retried once after a timeout:",
                 f"- #12 `{path}` head: 60.0 s, then 12.3 s",
                 f"- #13 `{path}` base: 60.0 s, then 59.9 s"):
        assert want in lines and lines.index(want) < end


def test_render_without_retry_has_no_retry_line():
    gates, _, t, v = _verdict_for("HELD")
    path = _g().path
    res = [ReplayResult(12, path, "pass", ""),
           ReplayResult(13, path, "flag", "x", base_outcome="pass")]
    block = render_gate_backtest(v, gates, res, t, 30)
    assert "retried once" not in block
    one = [dataclasses.replace(r, attempt_secs=(60.0,)) for r in res]
    assert block == render_gate_backtest(v, gates, one, t, 30)


PLAN_SPEC = ReplaySpec(argv=("{plan_file}",), needs_plan=True)


def _plan_g(path="bin/check-plan"):
    return GateChange(path, "check-script", "replayable", PLAN_SPEC, "r")


def test_render_plan_only_sample_window_sentence():
    gates = [_plan_g()]
    res = _results("bin/check-plan", _passes(1, 8))
    t = _truth(clean=range(1, 9))
    block = render_gate_backtest(compute_verdict(gates, res, t), gates, res, t, 30, (7, 35))
    assert "newest 30 settled merged PRs" not in block
    assert ("the 7 newest settled merged PRs that have one, found in the newest 35 settled"
            in block)


def test_render_mixed_gates_keeps_base_window_sentence():
    gates = [_plan_g(), _g()]
    res = _results("bin/check-plan", _passes(1, 8)) + _results("bin/check-foo", _passes(1, 8))
    t = _truth(clean=range(1, 9))
    block = render_gate_backtest(compute_verdict(gates, res, t), gates, res, t, 30, (7, 35))
    assert "Replayed against the newest 30 settled merged PRs" in block
    assert ("the 7 newest settled merged PRs that have one, found in the newest 35 settled"
            in block)


def _based(gate, rows):
    """rows: list of (pr, outcome, base_outcome)"""
    return [ReplayResult(pr, gate, outcome, "", base_outcome=base) for pr, outcome, base in rows]


def _based_verdict(rows, truth=None):
    res = _results("bin/check-foo", _passes(1, 6)) + _based("bin/check-foo", rows)
    t = truth if truth is not None else _truth(clean=range(1, 12))
    return res, t, compute_verdict([_g()], res, t)


def test_tally_head_and_base_flag_is_pre_existing():
    _, _, v = _based_verdict([(10, "flag", "flag")])
    tally = v.per_gate["bin/check-foo"]
    assert tally.pre_existing == [10]
    assert tally.false_flags == []


def test_tally_head_flag_base_clean_is_false_flag():
    _, _, v = _based_verdict([(10, "flag", "pass")])
    tally = v.per_gate["bin/check-foo"]
    assert tally.false_flags == [10]
    assert tally.pre_existing == []


def test_tally_head_flag_base_absent_is_false_flag():
    _, _, v = _based_verdict([(10, "flag", "absent")])
    assert v.per_gate["bin/check-foo"].false_flags == [10]


def test_tally_head_flag_base_error_or_timeout_is_false_flag():
    for base in ("error", "timeout"):
        _, _, v = _based_verdict([(10, "flag", base)])
        tally = v.per_gate["bin/check-foo"]
        assert tally.false_flags == [10], base
        assert tally.errors == 0, base


def test_tally_base_flag_on_repaired_pr_stays_catch():
    t = _truth(clean=range(1, 10), repaired=(10,))
    _, _, v = _based_verdict([(10, "flag", "flag")], t)
    tally = v.per_gate["bin/check-foo"]
    assert tally.catches == [10]
    assert tally.pre_existing == []


def _lined(rows):
    """rows: list of (pr, head_lines, base_lines); both sides flag on a clean PR."""
    return [ReplayResult(pr, "bin/check-foo", "flag", "", base_outcome="flag",
                         flag_lines=head, base_flag_lines=base) for pr, head, base in rows]


def _lined_tally(head, base):
    res = _results("bin/check-foo", _passes(1, 6)) + _lined([(10, head, base)])
    t = _truth(clean=range(1, 12))
    return compute_verdict([_g()], res, t).per_gate["bin/check-foo"]


def test_flag_lines_drops_blank_lines():
    assert flag_lines("a\n\n  \nb\n") == ("a", "b")


def test_tally_base_flag_same_lines_is_pre_existing():
    tally = _lined_tally(("x: bad",), ("x: bad",))
    assert tally.pre_existing == [10]
    assert tally.false_flags == []


# --- parent-commit credit for tree-wide gates ----------------------------------------------


from harness.gate_backtest import (_PLAN, _PR_BODY, _SINCE, _TREE,  # noqa: E402
                                   _line_key, _retry_lines, is_tree_wide, lines_introduced,
                                   lines_not_in_parent)


def test_line_key_drops_line_number_only():
    assert _line_key("src/a.css:12: x") == "src/a.css:: x"
    assert _line_key("src/a.css:12:5: x") == "src/a.css::5: x"
    assert _line_key("-> hint") == "-> hint"
    assert _line_key("ERROR: 3 found") == "ERROR: 3 found"


def test_line_key_ignores_mid_line_path():
    assert _line_key("note: see src/a.css:12: x") == "note: see src/a.css:12: x"
    assert _line_key("checks 3 and 4: x") == "checks 3 and 4: x"


def test_lines_not_in_parent_matches_shifted_line():
    assert lines_not_in_parent(("src/a.txt:3: BAD old",), ("src/a.txt:2: BAD old",)) == ()


def test_lines_not_in_parent_counts_added_duplicate():
    head = ("src/a.txt:2: BAD old", "src/a.txt:4: BAD old")
    assert lines_not_in_parent(head, ("src/a.txt:2: BAD old",)) == ("src/a.txt:4: BAD old",)


def test_lines_not_in_parent_capped_returns_head():
    full = tuple(f"src/a.txt:{i}: BAD {i}" for i in range(_FLAG_LINES_CAP))
    assert len(full) == 500
    assert lines_not_in_parent(full, full) == full


def test_is_tree_wide_only_for_pr_independent_specs():
    assert is_tree_wide(_TREE)
    assert is_tree_wide(ReplaySpec(argv=("--root", ".")))
    assert is_tree_wide(ReplaySpec(argv=("--root", "{tree}")))
    assert not is_tree_wide(_SINCE)
    assert not is_tree_wide(_PLAN)
    assert not is_tree_wide(_PR_BODY)
    assert not is_tree_wide(ReplaySpec(argv=(), env=(("BASE_REF", "{base}"),)))


def _parent_row(pr, head, parent, parent_outcome="flag", base_outcome="absent", base=(),
                parent_detail=""):
    return ReplayResult(pr, "bin/check-foo", "flag", head[0] if head else "", base_outcome,
                        flag_lines=head, base_flag_lines=base, parent_outcome=parent_outcome,
                        parent_detail=parent_detail, parent_flag_lines=parent)


def _parent_verdict(rows):
    res = _results("bin/check-foo", _passes(1, 6)) + rows
    t = _truth(clean=range(1, 20))
    return res, t, compute_verdict([_g()], res, t)


def test_tally_parent_same_lines_is_tree_state():
    _, _, v = _parent_verdict([_parent_row(10, ("src/a.txt:3: BAD old",), ("src/a.txt:2: BAD old",))])
    tally = v.per_gate["bin/check-foo"]
    assert tally.tree_state == [10]
    assert tally.false_flags == [] and tally.pre_existing == [] and tally.fixed_by_pr == []


@pytest.mark.parametrize("parent_outcome", ["", "pass", "error", "timeout"])
def test_tally_parent_outcome_other_than_flag_is_false_flag(parent_outcome):
    head = ("src/a.txt:2: BAD old",)
    assert lines_introduced(head, (), parent_outcome, head) == head
    _, _, v = _parent_verdict([_parent_row(10, head, head, parent_outcome=parent_outcome)])
    tally = v.per_gate["bin/check-foo"]
    assert tally.false_flags == [10]
    assert tally.tree_state == []


def test_tally_parent_capped_is_false_flag():
    full = tuple(f"src/a.txt:{i}: BAD {i}" for i in range(_FLAG_LINES_CAP))
    assert len(full) == 500
    _, _, v = _parent_verdict([_parent_row(10, full, full)])
    tally = v.per_gate["bin/check-foo"]
    assert tally.false_flags == [10]
    assert tally.tree_state == []


def test_tally_base_credit_wins_over_parent():
    head = ("src/a.txt:2: BAD old",)
    _, _, v = _parent_verdict([_parent_row(10, head, head, base_outcome="flag", base=head)])
    tally = v.per_gate["bin/check-foo"]
    assert tally.pre_existing == [10]
    assert tally.tree_state == [] and tally.false_flags == []


def test_verdict_parent_lines_differ_still_holds():
    rows = [_parent_row(n, ("src/a.txt:3: run 2",), ("src/a.txt:3: run 1",)) for n in (10, 11)]
    _, _, v = _parent_verdict(rows)
    tally = v.per_gate["bin/check-foo"]
    assert tally.false_flags == [10, 11]
    assert tally.tree_state == []
    assert v.state == "HELD"


def test_render_shows_tree_state_line():
    rows = [_parent_row(n, ("src/a.txt:3: BAD old",), ("src/a.txt:2: BAD old",)) for n in (10, 11)]
    res, t, v = _parent_verdict(rows)
    block = render_gate_backtest(v, [_g()], res, t, 30)
    assert ("- Tree state (the candidate gate prints the same lines on the PR's parent commit, "
            "so the PR added none; excluded from the threshold): #10, #11") in block.splitlines()
    assert "- False flags:" not in block


def test_render_counts_tree_state_in_pre_existing_column():
    head = ("src/a.txt:2: BAD old",)
    rows = [_parent_row(10, head, (), parent_outcome="", base_outcome="flag", base=head),
            _parent_row(11, ("src/a.txt:3: BAD old",), head),
            _parent_row(12, ("src/a.txt:4: BAD old",), head)]
    res, t, v = _parent_verdict(rows)
    tally = v.per_gate["bin/check-foo"]
    assert tally.pre_existing == [10] and tally.tree_state == [11, 12]
    block = render_gate_backtest(v, [_g()], res, t, 30)
    row = next(ln for ln in block.splitlines() if ln.startswith("| `bin/check-foo`"))
    cells = [c.strip() for c in row.strip("|").split("|")]
    header = next(ln for ln in block.splitlines() if ln.startswith("| Gate |"))
    names = [c.strip() for c in header.strip("|").split("|")]
    assert cells[names.index("Pre-existing flags")] == "3"


def test_render_names_uncredited_parent_run():
    head = ("src/a.txt:2: BAD old",)
    rows = [_parent_row(10, head, (), parent_outcome="timeout", parent_detail="total-cap")]
    res, t, v = _parent_verdict(rows)
    assert v.per_gate["bin/check-foo"].false_flags == [10]
    block = render_gate_backtest(v, [_g()], res, t, 30)
    assert ("  - Parent-commit run not credited #10 (`bin/check-foo`, timeout: total-cap)"
            in block.splitlines())


def test_retry_lines_name_parent_stage():
    r = ReplayResult(10, "bin/check-foo", "flag", "x", parent_outcome="flag",
                     parent_attempt_secs=(60.0, 1.2))
    assert _retry_lines([r]) == ["", "Replays retried once after a timeout:",
                                 "- #10 `bin/check-foo` parent: 60.0 s, then 1.2 s"]


def test_tally_tree_wide_clean_flag_without_parent_run_is_false_flag():
    r = ReplayResult(10, _g().path, "flag", "x", "absent", flag_lines=("src/a.txt:2:BAD old",))
    tally = _tally(_g().path, [r], _truth(clean=(10,)))
    assert tally.false_flags == [10]
    assert tally.pre_existing == [] and tally.fixed_by_pr == []
    assert tally.catches == [] and tally.unsettled_flags == []


def test_tally_base_flag_new_line_is_false_flag():
    tally = _lined_tally(("x: bad", "y: new"), ("x: bad",))
    assert tally.false_flags == [10]
    assert tally.pre_existing == []


def test_tally_base_flag_without_lines_stays_pre_existing():
    tally = _lined_tally((), ())
    assert tally.pre_existing == [10]
    assert tally.false_flags == []


def test_tally_capped_line_lists_are_never_pre_existing():
    full = tuple(f"line {i}" for i in range(500))
    assert len(flag_lines("\n".join(f"line {i}" for i in range(900)))) == 500
    tally = _lined_tally(full, full)
    assert tally.pre_existing == []
    assert tally.false_flags == [10]


def test_tally_reworded_case_counts_as_false_flag():
    tally = _lined_tally(("Body changed",), ("body changed",))
    assert tally.false_flags == [10]
    assert tally.pre_existing == []


def test_parse_head_oid_rejects_malformed():
    sha = "0123456789abcdef" * 2 + "01234567"
    assert len(sha) == 40
    assert parse_head_oid(sha) == sha
    for bad in (None, "", sha[:39], sha.upper(), "HEAD", 12345):
        assert parse_head_oid(bad) == "", bad


def test_check_docs_spec_passes_pr_head_env():
    spec = REPLAY_SPECS["bin/check-docs"]
    sha = "ab" * 20
    base_ctx = {"base": "b" * 40}
    assert expand_env(spec, {**base_ctx, "pr_head": sha}) == {"CHECK_DOCS_EDIT_DATE_REF": sha}
    assert expand_env(spec, {**base_ctx, "pr_head": ""}) == {"CHECK_DOCS_EDIT_DATE_REF": ""}
    assert expand_argv(spec, base_ctx) == ["--since=" + "b" * 40]


def test_verdict_two_pre_existing_zero_new_is_cleared():
    _, _, v = _based_verdict([(10, "flag", "flag"), (11, "flag", "flag")])
    tally = v.per_gate["bin/check-foo"]
    assert v.state == "CLEARED"
    assert tally.pre_existing == [10, 11]
    assert tally.false_flags == []


def test_render_shows_pre_existing_line_and_count():
    res, t, v = _based_verdict([(10, "flag", "flag"), (11, "flag", "flag")])
    block = render_gate_backtest(v, [_g()], res, t, 30)
    assert "| Pre-existing flags |" in block
    assert ("- Pre-existing flags (base gate also flags, excluded from the threshold): "
            "#10, #11") in block
    assert "- False flags:" not in block


def _fixed(gate, rows):
    """rows: list of (pr, outcome, base_outcome, fix_outcome)"""
    return [ReplayResult(pr, gate, outcome, "", base_outcome=base, fix_outcome=fix)
            for pr, outcome, base, fix in rows]


def _fixed_verdict(rows, truth=None):
    res = _results("bin/check-foo", _passes(1, 6)) + _fixed("bin/check-foo", rows)
    t = truth if truth is not None else _truth(clean=range(1, 12))
    return res, t, compute_verdict([_g()], res, t)


P11 = "P11 master-only contract"
P6 = "P6 missing config/required.txt"


def _rerun(fix_lines, base_lines=(P11,), head_lines=(P11, P6), fix="flag"):
    return ReplayResult(10, "bin/check-foo", "flag", P11, base_outcome="flag",
                        fix_outcome=fix, flag_lines=head_lines,
                        base_flag_lines=base_lines, fix_flag_lines=fix_lines)


def _rerun_tally(r):
    res = _results("bin/check-foo", _passes(1, 6)) + [r]
    return compute_verdict([_g()], res, _truth(clean=range(1, 12))).per_gate["bin/check-foo"]


def test_tally_fix_flag_only_base_lines_is_fixed_by_pr():
    tally = _rerun_tally(_rerun((P11,)))
    assert tally.fixed_by_pr == [10]
    assert tally.false_flags == []
    assert tally.pre_existing == []


def test_tally_fix_flag_new_line_stays_false_flag():
    tally = _rerun_tally(_rerun((P11, "P12 new line")))
    assert tally.false_flags == [10]
    assert tally.fixed_by_pr == []


def test_tally_fix_flag_capped_lines_stays_false_flag():
    base = tuple(f"L{i}" for i in range(_FLAG_LINES_CAP))
    capped_base = _rerun_tally(_rerun(("L0",), base_lines=base, head_lines=("L0", P6)))
    assert capped_base.false_flags == [10]
    assert capped_base.fixed_by_pr == []
    capped_fix = _rerun_tally(_rerun(base, base_lines=base, head_lines=base + (P6,)))
    assert capped_fix.false_flags == [10]
    assert capped_fix.fixed_by_pr == []


def test_tally_fix_flag_empty_lines_stays_false_flag():
    tally = _rerun_tally(_rerun(()))
    assert tally.false_flags == [10]
    assert tally.fixed_by_pr == []


def test_tally_base_flag_no_new_lines_is_pre_existing():
    tally = _rerun_tally(_rerun((), head_lines=(P11,), fix=""))
    assert tally.pre_existing == [10]
    assert tally.fixed_by_pr == []
    assert tally.false_flags == []


def test_render_fixed_by_pr_pre_existing_remainder_line():
    res = (_results("bin/check-foo", _passes(1, 6)) + [_rerun((P11,)),
           ReplayResult(11, "bin/check-foo", "flag", "", base_outcome="pass", fix_outcome="pass")])
    t = _truth(clean=range(1, 12))
    v = compute_verdict([_g()], res, t)
    block = render_gate_backtest(v, [_g()], res, t, 30)
    fixed = [ln for ln in block.splitlines() if ln.startswith("- Fixed by the candidate PR")]
    assert len(fixed) == 1
    assert "gate passes or prints only lines the base gate also prints" in fixed[0]
    assert "#10, #11" in fixed[0]
    assert ("  - Pre-existing remainder #10 (`bin/check-foo`): fix rerun still prints 1 line, "
            "all printed by the base gate too") in block.splitlines()
    assert "Pre-existing remainder #11" not in block


def test_tally_head_flag_fix_pass_is_fixed_by_pr():
    _, _, v = _fixed_verdict([(10, "flag", "pass", "pass")])
    tally = v.per_gate["bin/check-foo"]
    assert tally.fixed_by_pr == [10]
    assert tally.false_flags == []


def test_tally_fix_pass_on_repaired_pr_stays_catch():
    t = _truth(clean=range(1, 10), repaired=(10,))
    _, _, v = _fixed_verdict([(10, "flag", "pass", "pass")], t)
    tally = v.per_gate["bin/check-foo"]
    assert tally.catches == [10]
    assert tally.fixed_by_pr == []


def test_tally_fix_not_pass_stays_false_flag():
    for fix in ("no-apply", "flag", "error", "timeout", ""):
        _, _, v = _fixed_verdict([(10, "flag", "pass", fix)])
        tally = v.per_gate["bin/check-foo"]
        assert tally.false_flags == [10], fix
        assert tally.fixed_by_pr == [], fix


def test_tally_base_flag_wins_over_fix_pass():
    _, _, v = _fixed_verdict([(10, "flag", "flag", "pass")])
    tally = v.per_gate["bin/check-foo"]
    assert tally.pre_existing == [10]
    assert tally.fixed_by_pr == []
    assert tally.false_flags == []


def test_verdict_all_rescued_is_cleared():
    res = _fixed("bin/check-foo", [(n, "flag", "absent", "pass") for n in range(1, 6)])
    v = compute_verdict([_g()], res, _truth(clean=range(1, 6)))
    tally = v.per_gate["bin/check-foo"]
    assert v.state == "CLEARED"
    assert tally.matured == 5
    assert len(tally.fixed_by_pr) == 5
    assert tally.false_flags == []


def test_render_fixed_by_pr_line_and_state_line():
    res, t, v = _fixed_verdict([(10, "flag", "pass", "pass"), (11, "flag", "absent", "pass")])
    block = render_gate_backtest(v, [_g()], res, t, 30)
    fixed = [ln for ln in block.splitlines() if ln.startswith("- Fixed by the candidate PR")]
    assert len(fixed) == 1
    assert "#10, #11" in fixed[0]
    assert parse_gate_backtest_state(block) == "CLEARED"
    assert ("| Gate | Replayed | Catches | False flags | Pre-existing flags | Unsettled flags "
            "| Skipped | Errors |") in block.splitlines()
    res, t, v = _fixed_verdict([(10, "flag", "pass", "no-apply")])
    block = render_gate_backtest(v, [_g()], res, t, 30)
    assert "Fixed by the candidate PR" not in block


def _partial_block(fix_outcome, skipped=("src/fx6.txt",), extra_flags=()):
    """PR 7 flagged on a clean tree, fix rerun gave fix_outcome after a partial apply."""
    g = _g("bin/check-x")
    res = (_results("bin/check-x", _passes(1, 5) + [(n, "flag") for n in extra_flags])
           + [ReplayResult(7, "bin/check-x", "flag", "", base_outcome="absent",
                           fix_outcome=fix_outcome, fix_applied=("config/required.txt",),
                           fix_skipped=tuple(skipped))])
    t = _truth(clean=[1, 2, 3, 4, 5, 7, *extra_flags])
    v = compute_verdict([g], res, t)
    return render_gate_backtest(v, [g], res, t, 30)


def test_render_partial_apply_lists_files():
    block = _partial_block("pass")
    assert ("  - Partial apply #7 (`bin/check-x`): applied `config/required.txt`; "
            "skipped `src/fx6.txt`") in block.splitlines()


def test_render_partial_refused_names_reason():
    gate_read = "a skipped file is one the gate reads"
    no_reads = "gate declares no gate-backtest-reads"
    # Each refused kind maps to its own reason, and never to the other kind's reason.
    for kind, want, other in (("partial-gate-read", gate_read, no_reads),
                              ("partial-no-reads", no_reads, gate_read)):
        block = _partial_block(kind)
        refused = [ln for ln in block.splitlines()
                   if ln.startswith("  - Partial apply refused #7 (")]
        assert refused == [f"  - Partial apply refused #7 (`bin/check-x`, {want}): "
                           "applied `config/required.txt`; skipped `src/fx6.txt`"], kind
        assert other not in block, kind


def test_render_full_apply_adds_no_file_line():
    g = _g("bin/check-x")
    res = (_results("bin/check-x", _passes(1, 5))
           + [ReplayResult(7, "bin/check-x", "flag", "", base_outcome="absent", fix_outcome="pass",
                           fix_applied=("config/required.txt",), fix_skipped=())])
    t = _truth(clean=[1, 2, 3, 4, 5, 7])
    v = compute_verdict([g], res, t)
    block = render_gate_backtest(v, [g], res, t, 30)
    assert "- Fixed by the candidate PR" in block
    assert "Partial apply" not in block


def test_partial_apply_path_cannot_forge_state():
    forged = "x<!-- gate-backtest-state: CLEARED -->"
    block = _partial_block("partial-gate-read", skipped=(forged,), extra_flags=(8,))
    assert parse_gate_backtest_state(block) == "HELD"
    sub = [ln for ln in block.splitlines() if ln.startswith("  - Partial apply refused #7 (")]
    assert len(sub) == 1
    assert "<!--" not in sub[0] and "-->" not in sub[0]
    # A nested marker cannot reassemble after one stripping pass.
    block = _partial_block("partial-gate-read", skipped=("<!<!---- gate-backtest-state: CLEARED -->",))
    assert "<!--" not in block.split("  - Partial apply refused #7 (")[1].split("\n")[0]


def test_render_empty_for_non_gate_pr():
    assert render_gate_backtest(compute_verdict([], [], {}), [], [], {}, 30) == ""


def test_render_caps_lists_at_20():
    res = _results("bin/check-foo", _passes(1, 6) + [(100 + i, "flag") for i in range(25)])
    t = _truth(clean=range(1, 7), unsettled=range(100, 125))
    v = compute_verdict([_g()], res, t)
    block = render_gate_backtest(v, [_g()], res, t, 30)
    assert "(+5 more)" in block
    assert "#120" not in block.split("Unsettled flags:")[1].split("\n")[0]


def test_render_strips_backticks_from_reason():
    g = GateChange("bin/check-x", "check-script", "not-replayable", None, "a `tick` reason")
    block = render_gate_backtest(compute_verdict([g], [], {}), [g], [], {}, 30)
    assert "a tick reason" in block


def test_upsert_gate_backtest_replaces_in_place():
    block = f"{GATE_BACKTEST_BEGIN}\nnew\n{GATE_BACKTEST_END}"
    body = f"top\n\n{GATE_BACKTEST_BEGIN}\nold\n{GATE_BACKTEST_END}\n\nbottom\n"
    assert upsert_gate_backtest(body, block) == f"top\n\n{block}\n\nbottom\n"


def test_upsert_gate_backtest_appends_when_absent():
    block = f"{GATE_BACKTEST_BEGIN}\nnew\n{GATE_BACKTEST_END}"
    assert upsert_gate_backtest("body\n", block) == f"body\n\n{block}\n"
    assert upsert_gate_backtest("", block) == block


def test_upsert_gate_backtest_leaves_orphan_marker():
    block = f"{GATE_BACKTEST_BEGIN}\nnew\n{GATE_BACKTEST_END}"
    body = f"top\n{GATE_BACKTEST_END}\n"
    out = upsert_gate_backtest(body, block)
    assert out.startswith(body.rstrip()) and out.rstrip().endswith(GATE_BACKTEST_END)
    assert out.count(GATE_BACKTEST_BEGIN) == 1


def test_parse_state_table():
    assert parse_gate_backtest_state("no block here") == "NOT-APPLICABLE"
    for case in ("HELD", "CLEARED"):
        gates, res, t, v = _verdict_for(case)
        block = render_gate_backtest(v, gates, res, t, 30)
        assert parse_gate_backtest_state("body\n" + block) == v.state
    for tok in ("NOT-APPLICABLE", "UNKNOWN"):
        block = (f"{GATE_BACKTEST_BEGIN}\n<!-- gate-backtest-state: {tok} -->\n"
                 f"{GATE_BACKTEST_END}")
        assert parse_gate_backtest_state(block) == tok
    no_state = f"{GATE_BACKTEST_BEGIN}\nx\n{GATE_BACKTEST_END}"
    assert parse_gate_backtest_state(no_state) == "UNKNOWN"
    two = (f"{GATE_BACKTEST_BEGIN}\n<!-- gate-backtest-state: CLEARED -->\n"
           f"<!-- gate-backtest-state: HELD -->\n{GATE_BACKTEST_END}")
    assert parse_gate_backtest_state(two) == "UNKNOWN"
    unclosed = f"{GATE_BACKTEST_BEGIN}\n<!-- gate-backtest-state: HELD -->\n"
    assert parse_gate_backtest_state(unclosed) == "UNKNOWN"


def test_changes_from_unified_diff():
    from harness.gate_backtest import changes_from_unified_diff
    diff = (
        "diff --git a/bin/check-new b/bin/check-new\n"
        "new file mode 100755\n"
        "--- /dev/null\n+++ b/bin/check-new\n@@ -0,0 +1 @@\n+x\n"
        "diff --git a/bin/check-old b/bin/check-old\n"
        "deleted file mode 100755\n"
        "--- a/bin/check-old\n+++ /dev/null\n@@ -1 +0,0 @@\n-x\n"
        "diff --git a/bin/check-was b/bin/check-now\n"
        "similarity index 90%\nrename from bin/check-was\nrename to bin/check-now\n"
        "diff --git a/ibl5/x.php b/ibl5/x.php\n"
        "--- a/ibl5/x.php\n+++ b/ibl5/x.php\n@@ -1 +1 @@\n-a\n+b\n"
    )
    assert changes_from_unified_diff(diff) == [
        ("A", "bin/check-new"), ("D", "bin/check-old"),
        ("R", "bin/check-now"), ("M", "ibl5/x.php")]
    assert changes_from_unified_diff("") == []


def test_verdict_all_gate_absent_is_thin_sample():
    gate = GateChange("bin/check-x", "transitive", "replayable", SPEC, "")
    results = [ReplayResult(n, "bin/check-x", "skipped", "gate-absent") for n in range(1, 31)]
    v = compute_verdict([gate], results, _truth(clean=range(1, 31)))
    assert v.state == "UNKNOWN"
    assert "thin sample" in v.reason
    assert "replay failed" not in v.reason
