import os, pathlib, re, shlex, shutil, subprocess
import pytest

import ppn_launch

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
PPN = os.path.join(REPO, "bin", "post-plan-now")

_LAUNCHCTL_LIVE = (
    '#!/bin/sh\n'
    'printf "%s\\t%s\\t%s\\n" 12345 0 com.ibl5.postplan-now-wt-feature-20260916-144924-99\n'
)
_LAUNCHCTL_OTHER_SLUG = (
    '#!/bin/sh\n'
    'printf "%s\\t%s\\t%s\\n" 12345 0 com.ibl5.postplan-now-wt-feature-extra-20260916-144924-99\n'
)


def _bash(script):
    return subprocess.run(["bash", "-c", script], capture_output=True, text=True)


def test_shq_survives_a_second_shell_parse():
    """shq() output must reproduce its input byte-for-byte when a SECOND shell parses it.

    $CMD is re-parsed by `/bin/bash -lc` inside the launchd plist, so anything the
    prompt carries gets a second round of shell evaluation. Grepping the source for
    backticks would not catch this — only a real round-trip does.
    """
    hostile = [
        "plain",
        "has `backticks` here",
        "has $(cmd) and $VAR",
        "it's got a single quote",
        r"a\b backslash",
        "<slug>-N.md",
        "mix: `x` $y 'z' \\w",
    ]
    for s in hostile:
        script = f'source "{PPN}" >/dev/null 2>&1; q=$(shq "$1"); bash -c "printf %s $q"'
        r = subprocess.run(["bash", "-c", script, "_", s], capture_output=True, text=True)
        assert r.stderr == "", f"{s!r}: second parse wrote to stderr: {r.stderr!r}"
        assert r.stdout == s, f"{s!r}: round-tripped to {r.stdout!r}"


def test_embed_sites_are_shell_quoted():
    src = open(PPN).read()
    # The --plan path is free-form text re-parsed by the far-side shell: shq() it.
    assert '--plan $(shq "$PLAN_OVERRIDE")' in src


def test_plist_wiring_regression():
    src = open(PPN).read()
    assert "--live || " not in src               # old unconditional fallback chain removed
    assert r"rc=\$?" in src                       # harness exit code captured for the gate
    assert r'\"\$rc\" = 3' in src                 # fail-closed notice is rc=3-only (elif)
    # New wiring assertions
    assert "PLAN_ARG" in src
    assert "--live${PLAN_ARG}" in src
    assert "${PLAN_OVERRIDE:-$(plans_dir)/$SLUG.md}" in src


def test_plan_override_missing_file_aborts(tmp_path):
    r = subprocess.run(
        ["bash", "bin/post-plan-now", "--plan", "/nonexistent-plan.md"],
        capture_output=True, text=True, cwd=REPO)
    assert r.returncode == 1
    assert "does not exist — aborting" in r.stderr


def test_plan_arg_errors():
    r1 = subprocess.run(
        ["bash", "bin/post-plan-now", "--plan"],
        capture_output=True, text=True, cwd=REPO)
    assert r1.returncode == 1
    assert "--plan requires a path argument" in r1.stderr

    r2 = subprocess.run(
        ["bash", "bin/post-plan-now", "--pln", "/tmp/x.md"],
        capture_output=True, text=True, cwd=REPO)
    assert r2.returncode == 1
    assert "unknown argument" in r2.stderr


def test_arg_order_independent(tmp_path):
    for args in (
        ["--auto", "--plan", "/nonexistent.md"],
        ["--plan", "/nonexistent.md", "--auto"],
        ["--plan=/nonexistent.md"],
    ):
        r = subprocess.run(["bash", "bin/post-plan-now"] + args,
                           capture_output=True, text=True, cwd=REPO)
        assert r.returncode == 1
        assert "does not exist — aborting" in r.stderr, \
            f"args {args}: got {r.stderr!r}"


def test_plan_override_valid_path_passes_validation(tmp_path):
    plan = tmp_path / "myplan.md"
    plan.write_text("---\nauto_merge: false\n---\n# My Plan\n")
    r = subprocess.run(
        ["bash", PPN, "--plan", str(plan)],
        capture_output=True, text=True, cwd=str(tmp_path))
    assert r.returncode == 1
    assert "does not exist — aborting" not in r.stderr
    assert "not inside a git repo" in r.stderr



def _fixture_repo(tmp_path, dirty_default=True, dirty=None):
    """A dirty linked worktree on a non-master branch — enough to clear post-plan-now's guards.

    Creates a main checkout at tmp_path/wt (on some-feature) with bin/lib/git-helpers.sh
    committed, then adds a linked worktree at tmp_path/wt-base (on wt-feature).
    Returns tmp_path/wt-base so is_in_worktree() passes in callers.
    CI has no global git identity, so the fixture sets its own.

    `dirty_default=False` leaves `f.txt` clean so a caller can choose exactly which paths
    are dirty; `f.txt` is a production path as far as the exit-5 guard is concerned, so the
    default dirtying would mask a test-only working set.

    `dirty` maps repo-relative paths to their post-branch content. Those paths are COMMITTED
    into the base commit first and only then rewritten, so they show up as tracked
    modifications: the "nothing to ship" guard above tests `git diff --quiet`, which an
    untracked file does not trip, and zero commits ahead of origin/master is exactly the
    shape the exit-5 guard must handle.
    """
    repo = tmp_path / "wt"
    repo.mkdir()
    run = lambda *a: subprocess.run(a, cwd=str(repo), check=True, capture_output=True)
    run("git", "init", "-q", "-b", "master")
    run("git", "config", "user.email", "test@example.com")
    run("git", "config", "user.name", "Test")
    (repo / "bin" / "lib").mkdir(parents=True)
    shutil.copy(os.path.join(REPO, "bin", "lib", "git-helpers.sh"),
                str(repo / "bin" / "lib" / "git-helpers.sh"))
    shutil.copy(os.path.join(REPO, "bin", "lib", "session-id.sh"),
                str(repo / "bin" / "lib" / "session-id.sh"))
    (repo / "f.txt").write_text("one\n")
    for rel in (dirty or {}):
        p = repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("base\n")
    run("git", "add", "-A")
    run("git", "commit", "-qm", "base")
    run("git", "checkout", "-qb", "some-feature")
    linked = tmp_path / "wt-base"
    run("git", "worktree", "add", str(linked), "-b", "wt-feature")
    # Without an origin/master ref the `origin/master...HEAD` leg of the guard's changed-set
    # union errors out, and every guard test below would pass for the wrong reason.
    run("git", "update-ref", "refs/remotes/origin/master", "master")
    if dirty_default:
        (linked / "f.txt").write_text("two\n")    # dirty tree ⇒ "nothing to ship" guard passes
    for rel, text in (dirty or {}).items():
        (linked / rel).write_text(text)         # tracked-and-modified, so `git diff` sees it
    return linked


def _fixture_worktree(tmp_path, branch):
    """Return (main_root, wt_root) where wt_root is a linked worktree on `branch`.

    Uses _fixture_repo to build the main checkout, then adds another linked worktree.
    """
    feature_wt = _fixture_repo(tmp_path)
    # Derive main_root from the linked worktree's git-common-dir
    main_root = tmp_path / "wt"          # _fixture_repo always puts main here
    wt_root = tmp_path / f"wt-{branch}"
    subprocess.run(
        ["git", "worktree", "add", str(wt_root), "-b", branch],
        cwd=str(main_root), check=True, capture_output=True)
    (wt_root / "f.txt").write_text("wt-dirty\n")
    return main_root, wt_root


def _gh_stub(bin_dir, branch, rc=0):
    """Write a gh stub that answers headRefName queries with `branch`."""
    stub = pathlib.Path(bin_dir) / "gh"
    stub.write_text(
        "#!/bin/sh\n"
        f"case \"$*\" in\n"
        f"  *headRefName*) printf '%s\\n' {shlex.quote(branch)} ; exit 0 ;;\n"
        f"  *) exit {rc} ;;\n"
        f"esac\n"
    )
    stub.chmod(0o755)


def _run_ppn(tmp_path, args=(), extra_env=None, dirty=None, launchctl_stub=None):
    """Run bin/post-plan-now with launchctl + gh stubbed and HOME redirected.

    Returns the raw CompletedProcess — the guard tests need the return code, which
    _generate_cmd asserts away.

    The `gh` stub prints $FAKE_PR_NUMBER when it is non-empty and nothing otherwise, so a
    test selects the PR-exists / no-PR case purely through the environment.
    """
    home = tmp_path / "home"
    (home / "Library" / "LaunchAgents").mkdir(parents=True)
    shim = tmp_path / "shim"; shim.mkdir()
    (shim / "launchctl").write_text(launchctl_stub or ppn_launch.RECORDING_LAUNCHCTL)
    (shim / "launchctl").chmod(0o755)
    (shim / "gh").write_text(
        '#!/bin/sh\nif [ -n "${FAKE_PR_NUMBER:-}" ]; then echo "$FAKE_PR_NUMBER"; fi\nexit 0\n')
    (shim / "gh").chmod(0o755)
    harness = tmp_path / "fake-harness"; harness.mkdir()
    (harness / "run").write_text("#!/bin/sh\nexit 0\n")
    (harness / "run").chmod(0o755)

    env = dict(os.environ, HOME=str(home), HARNESS=str(harness),
               LCTL_ARGV_LOG=str(tmp_path / "launchctl.argv"),
               PATH=f"{shim}:{os.environ['PATH']}")
    env.pop("FAKE_PR_NUMBER", None)
    env.pop("POSTPLAN_FIRED_BY", None)
    env.update(extra_env or {})
    repo = _fixture_repo(tmp_path, dirty_default=dirty is None, dirty=dirty)
    return subprocess.run(["bash", PPN, *args], cwd=repo, env=env,
                          capture_output=True, text=True)

def _generate_cmd(tmp_path, extra_env=None, args=()):
    """Run bin/post-plan-now with launchctl stubbed and HOME redirected; return $CMD."""
    home = tmp_path / "home"
    r = _run_ppn(tmp_path, args=args, extra_env=extra_env)
    assert r.returncode == 0, f"stdout={r.stdout!r} stderr={r.stderr!r}"

    return ppn_launch.launched_cmd(r.stdout, home)

_OUTCOME_START = "if postplan_killed"


def _outcome_seg(cmd):
    """OUTCOME_SEG sliced out of the generated CMD: from its first token to the brace
    that closes the harness group (the text before ``}; pp_rc=``)."""
    assert cmd.count(_OUTCOME_START) == 1, "expected exactly one OUTCOME_SEG in the CMD"
    return _OUTCOME_START + cmd.split(_OUTCOME_START, 1)[1].split("}; pp_rc=", 1)[0]


def _rc3_gate(tmp_path, log_text="", block=None):
    """The generated OUTCOME_SEG with $LOG repointed at a fixture this test controls and
    the harness run dir repointed at a tmp dir.
    `block` sets what the harness left there: None = no run dir at all, "" = an empty
    blocked-ship.txt, any other string = that file's text.
    Returns (gate_source, fixture_path)."""
    cmd = _generate_cmd(tmp_path)
    gate = _outcome_seg(cmd)
    real_log = re.search(r'blocked_ship_block "[^"]+" "[^"]+" "[^"]+" "([^"]+)"', gate).group(1)
    fixture = tmp_path / "ship-run.log"
    fixture.write_text(log_text)
    gate = gate.replace(real_log, str(fixture))   # rewrites every "Log: ..." / kill-check arg
    real_dir = re.search(r'blocked_ship_block "([^"]+)"', gate).group(1)
    run_dir = tmp_path / "ship-run-dir"
    if block is not None:
        run_dir.mkdir()
        (run_dir / "blocked-ship.txt").write_text(block)
    gate = gate.replace(real_dir, str(run_dir))
    return gate, fixture


def _gate_args(gate):
    """(slug, root) the generated gate hands to blocked_ship_block."""
    m = re.search(r'blocked_ship_block "[^"]+" "([^"]+)" "([^"]+)"', gate)
    return m.group(1), m.group(2)


def _gate_fix_root(gate):
    """The main-checkout root the generated gate hands to blocked_ship_block as its 5th arg."""
    m = re.search(r'blocked_ship_block "[^"]+" "[^"]+" "[^"]+" "[^"]+" "([^"]+)"', gate)
    assert m, "gate does not pass a 5th (main-root) arg to blocked_ship_block"
    return m.group(1)


def _marker_section(stdout):
    """Text between the two marker lines bin/post-plan-now prints around the block."""
    m = re.search(r"^=== post-plan blocked ship ===\n(.*?)\n=== end blocked ship ===$",
                  stdout, re.S | re.M)
    assert m, f"no marker pair in {stdout!r}"
    return m.group(1)

def _run_gate(gate, rc=3):
    return subprocess.run(
        ["bash", "-c",
         f'source "{PPN}" >/dev/null 2>&1; . "{REPO}/bin/lib/usage-gate.sh"; rc={rc}; {gate}'],
        capture_output=True, text=True)


def test_gate_selects_the_right_arm_per_rc(tmp_path):
    """Branch selection, exercised on the GENERATED OUTCOME_SEG with a literal rc.

    rc 0, 1, 2 and 4 print nothing and exit 0 (no session, no notice); rc 3 prints the
    blocked-ship block. Every condition under test is the generated text.
    """
    gate, _fixture = _rc3_gate(tmp_path)
    for rc in (0, 1, 2, 4):
        r = _run_gate(gate, rc=rc)
        assert r.returncode == 0, f"rc={rc}: {r.stderr!r}"
        assert r.stdout == "", f"rc={rc} must print nothing: {r.stdout!r}"
    r = _run_gate(gate, rc=3)
    assert r.returncode == 0, f"rc=3: {r.stderr!r}"
    assert "=== post-plan blocked ship ===" in r.stdout, "rc=3 lost its notice"
    assert "did not ship. No PR opened." in r.stdout


def test_every_other_failure_dms_with_the_rerun_command(tmp_path):
    """A failed run DMs on any exit but 0, 3 (already DM'd) and 143 (deliberate SIGTERM).

    Runs the GENERATED segment with post-plan-fail-dm and $LOG repointed at fixtures.
    The usage-limit line in the log fixture is the case that sent no DM before.
    """
    cmd = _generate_cmd(tmp_path)
    seg = cmd.split("then pp_rc=$rc; fi; ", 1)[1].split("conclude_status_badge", 1)[0]
    real_dm = re.search(r'"([^"]+/bin/post-plan-fail-dm)"', seg).group(1)
    real_log = re.search(r'tail -n 3 "([^"]+)"', seg).group(1)
    root = real_dm[: -len("/bin/post-plan-fail-dm")]
    log = tmp_path / "run.log"
    log.write_text("harness: failed\n$(touch pwned) `id`\nYou've hit your session limit\n")
    calls = tmp_path / "dm-calls.txt"
    stub = tmp_path / "fail-dm-stub"
    stub.write_text(f'#!/bin/sh\nprintf "%s\\n" "$4" >> "{calls}"\n')
    stub.chmod(0o755)
    seg = seg.replace(real_dm, str(stub)).replace(real_log, str(log))

    for pp_rc, dms in ((1, True), (2, True), (0, False), (3, False), (143, False)):
        if calls.exists():
            calls.unlink()
        r = subprocess.run(["bash", "-c", f"pp_rc={pp_rc}; {seg}"],
                           cwd=tmp_path, capture_output=True, text=True)
        assert r.returncode == 0, f"pp_rc={pp_rc}: {r.stderr!r}"
        assert calls.exists() == dms, f"pp_rc={pp_rc}: dm sent={calls.exists()}"
        if dms:
            msg = calls.read_text()
            assert f"exit {pp_rc}" in msg
            assert "You've hit your session limit" in msg
            assert f"Re-run: cd {root} && bin/post-plan-now." in msg
            assert "$(touch pwned)" in msg      # log text stays inert data
    assert not (tmp_path / "pwned").exists()


def test_generated_cmd_captures_the_harness_result_line(tmp_path):
    cmd = _generate_cmd(tmp_path)
    assert "HARNESS_RESULT=$(grep -m1 '^RESULT:'" in cmd
    assert "HARNESS_RESULT=${HARNESS_RESULT:" not in cmd   # cut happens after masking
    assert (cmd.index(" isolated ") < cmd.index("HARNESS_RESULT=$(grep")
            < cmd.index(_OUTCOME_START))


_ADR_HOOK_RESULT_LINE = (
    'RESULT: post-plan BLOCKED — local pre-commit/pre-push gate denied the commit;'
    ' ERROR terminal=failed, no PR opened.'
    ' local-gate: git push --force-with-lease origin HEAD:'
    ' pre-push-adr-hook: a decision-trigger surface is being pushed without an ADR.'
    ' Resolve with ONE of:'
    ' 1. Add an ADR under ibl5/docs/decisions/ (run: bin/next-adr "kebab-title").'
    ' 2. Add a bypass marker to a commit message on this branch (reason >=15 c…'
    ' Clear the gate then re-run bin/post-plan-now.'
)


def _harness_block(error, log, **extra):
    """A block from the real renderer, so these tests follow runner.human_block."""
    runner = _runner_module()
    from harness.state import RunResult, TerminalState
    res = RunResult(terminal=TerminalState.FAILED)
    res.error_kind = "local-gate"
    res.error = error
    res.slug = "feat/x"
    for k, v in extra.items():
        setattr(res, k, v)
    return runner.human_block(res, 3, "/wt/feat-x", str(log))


def test_exit3_prints_the_block_file_verbatim(tmp_path):
    adr_error = ("pre-push-adr-hook: Decision-trigger surfaces detected:\n"
                 "  - [bin-script] bin/foo — Tool script")
    block = _harness_block(adr_error, tmp_path / "harness-run.log")
    gate, fixture = _rc3_gate(tmp_path, _ADR_HOOK_RESULT_LINE + "\n", block=block + "\n")
    r = _run_gate(gate)
    assert r.returncode == 0, r.stderr
    assert _marker_section(r.stdout) == block
    assert "bin/next-adr" in r.stdout


def test_exit3_block_file_is_inert_data_not_shell(tmp_path):
    # Use non-overlapping sentinel tokens so count() checks prove no execution.
    # (PWNED / PWNED2 would overlap: "PWNED" appears in both, giving count == 2
    # even when no command ran.)
    block = ('x did not ship. No PR opened.\n\nWhy: run bin/next-adr "kebab-title" '
             '$(echo INJECT1) `echo INJECT2`\n\nLog: /tmp/x.log\n')
    gate, fixture = _rc3_gate(tmp_path, "", block=block)
    r = _run_gate(gate)
    assert r.returncode == 0, r.stderr
    assert '$(echo INJECT1)' in r.stdout
    assert '`echo INJECT2`' in r.stdout
    assert r.stdout.count("INJECT1") == 1
    assert r.stdout.count("INJECT2") == 1


@pytest.mark.parametrize("block", [None, "", "-dir-only"], ids=["no-run-dir", "empty-file", "run-dir-no-file"])
@pytest.mark.parametrize("log_text", ["", "harness: starting\n"], ids=["empty-log", "noise-log"])
def test_exit3_prints_plain_block_when_no_block_file(tmp_path, block, log_text):
    if block == "-dir-only":
        gate, fixture = _rc3_gate(tmp_path, log_text, block="")
        (tmp_path / "ship-run-dir" / "blocked-ship.txt").unlink()   # dir exists, file does not
    else:
        gate, fixture = _rc3_gate(tmp_path, log_text, block=block)
    r = _run_gate(gate)
    assert r.returncode == 0, r.stderr
    slug, root = _gate_args(gate)
    section = _marker_section(r.stdout)
    assert "did not ship. No PR opened." in section
    assert "Why: the ship step stopped and the log has the reason." in section
    assert f"  1. cd {root}" in section
    assert "  3. bin/post-plan-now" in section
    assert section.endswith(f"Log: {fixture}\nOr paste this to have Claude fix it:\n"
                            f"{_gate_fix_root(gate)}/bin/postplan-fix {slug}")
    assert "Or open Claude in that folder" not in section
    for word in ("harness", "sentinel", "fallback", "terminal", "rc="):
        assert word not in section.lower(), word


def _deferred_dm_prefix():
    """The literal prefix bin/post-plan-fail-dm puts before $MSG on the deferred path."""
    src = open(os.path.join(REPO, "bin", "post-plan-fail-dm")).read()
    m = re.search(r'send_dm "(Nobody re-ran it[^"]*?)\$MSG"', src)
    assert m, "deferred send_dm line not found in bin/post-plan-fail-dm"
    return re.sub(r"\$\(\( DELAY / 60 \)\)", "9999", m.group(1))


def test_exit3_dm_keeps_log_line_under_discord_cap(tmp_path):
    prefix = _deferred_dm_prefix()
    # (i) worst-case harness block
    runner = _runner_module()
    from harness.state import RunResult, TerminalState
    res = RunResult(terminal=TerminalState.FAILED)
    res.error_kind = "rebase-conflict"
    res.slug = "z" * 200
    res.error = ("n" * 5000) + "\n" + "\n".join(f"Merge conflict in {'p' * 200}{i}" for i in range(20))
    harness_block = runner.human_block(res, 3, "w" * 200, "l" * 200)
    assert len(prefix) + len(harness_block) < 1900
    assert harness_block.split("\n")[-1] in (prefix + harness_block)[:1900]
    # (ii) worst-case plain block: 80-char slug, 120-char root and log
    slug, root = "s" * 80, "r" * 120
    long_log = "l" * 120
    fn = subprocess.run(
        ["bash", "-c", f'source "{PPN}" >/dev/null 2>&1; blocked_ship_block "{tmp_path}/none" '
                       f'"{slug}" "{root}" "{long_log}" "{root}"'],
        capture_output=True, text=True).stdout.rstrip("\n")
    assert len(prefix) + len(fn) < 1900
    assert f"Log: {long_log}" in (prefix + fn)[:1900]


def test_harness_seg_exports_log_path(tmp_path):
    bg = _generate_cmd(tmp_path)
    m = re.search(r'POSTPLAN_LOG_PATH="([^"]+)" caffeinate', bg)
    assert m, "background HARNESS_SEG lost POSTPLAN_LOG_PATH"
    assert m.group(1).endswith(".log")
    assert "blocked_ship_block ()" in bg,"blocked_ship_block not shipped into the detached job"
    src = open(PPN).read()
    segs = [ln for ln in src.splitlines() if ln.lstrip().lstrip("&").lstrip().startswith("HARNESS_SEG=\"CLAUDE_HEADLESS=1")]
    assert len(segs) == 2, "expected the background and foreground HARNESS_SEG lines"
    for ln in segs:
        assert 'POSTPLAN_LOG_PATH=\\"$LOG\\" caffeinate' in ln


def _masking_env():
    """The default harness path does not exist in CI, so point the mask at this checkout."""
    return dict(os.environ, POSTPLAN_HARNESS_DIR=str(pathlib.Path(__file__).resolve().parents[1]))


def test_failure_body_rc3_carries_the_captured_result():
    r = subprocess.run(["bash", "-c",
        f'source "{PPN}" >/dev/null 2>&1; '
        'HARNESS_RESULT="RESULT: pre-push-adr-hook denied the push"; '
        'postplan_failure_body 3 lbl "some time"'],
        capture_output=True, text=True, env=_masking_env())
    assert r.returncode == 0, r.stderr
    assert "pre-push-adr-hook denied the push" in r.stdout


def test_failure_body_rc3_unset_result_names_every_cause():
    r = subprocess.run(["bash", "-c",
        f'source "{PPN}" >/dev/null 2>&1; unset HARNESS_RESULT; '
        'postplan_failure_body 3 lbl "some time"'],
        capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert ("The harness hit a fail-closed wall and deliberately did not fall back. "
            "Cause: a rebase conflict, a local pre-commit/pre-push gate denial, a Claude "
            "usage limit, or an expired Claude login; the RESULT line in the log names "
            "which\n") in r.stdout


def test_failure_body_rc3_percent_is_safe_and_falls_back():
    # (a) percent characters in RESULT must not cause printf format-string confusion
    r = subprocess.run(["bash", "-c",
        f'source "{PPN}" >/dev/null 2>&1; '
        "HARNESS_RESULT='RESULT: 100% of gates %s %d denied'; "
        'postplan_failure_body 3 lbl "some time"'],
        capture_output=True, text=True, env=_masking_env())
    assert r.returncode == 0, r.stderr
    assert "100% of gates %s %d denied" in r.stdout
    assert "(null)" not in r.stdout

    # (b) HARNESS_RESULT unset → fallback text names both causes
    r2 = subprocess.run(["bash", "-c",
        f'source "{PPN}" >/dev/null 2>&1; '
        'unset HARNESS_RESULT; '
        'postplan_failure_body 3 lbl "some time"'],
        capture_output=True, text=True, env=_masking_env())
    assert r2.returncode == 0, r2.stderr
    assert "rebase conflict" in r2.stdout
    assert "gate denial" in r2.stdout


def test_bare_invocation_cmd_has_no_plan_slug_export(tmp_path):
    """Bare invocation (no --pr) must not inject PLAN_SLUG into $CMD."""
    cmd = _generate_cmd(tmp_path)
    assert "PLAN_SLUG" not in cmd, f"bare path must not export PLAN_SLUG; got {cmd!r}"

    # Boundary: PLAN_SLUG explicitly empty in caller env — still must not appear in CMD
    tmp2 = tmp_path / "b2"
    tmp2.mkdir()
    cmd2 = _generate_cmd(tmp2, extra_env={"PLAN_SLUG": ""})
    assert "PLAN_SLUG" not in cmd2, f"PLAN_SLUG='' must not be injected; got {cmd2!r}"

    # Boundary: PLAN_SLUG non-empty in caller env — bare path must still not inject it
    tmp3 = tmp_path / "b3"
    tmp3.mkdir()
    cmd3 = _generate_cmd(tmp3, extra_env={"PLAN_SLUG": "SOME-OTHER-BRANCH"})
    assert "PLAN_SLUG" not in cmd3, f"ambient PLAN_SLUG must not be injected on bare path; got {cmd3!r}"


def test_foreground_exit3_message_quotes_the_harness_result(tmp_path, _private_log_dir):
    """--foreground (the automouse path) runs with no plist, so nothing sent the harness's
    stdout to $LOG. The RESULT capture then read a file that never existed, and the rc=3
    DM said only "the RESULT line above names it" plus "See <missing file>". Runs the real
    foreground chain end to end with a stub harness that exits 3."""
    result = ("RESULT: post-plan BLOCKED — rebase conflict, human required; "
              "rebase-conflict: incomplete merge stages: a/SKILL.md (stages [1, 2])")
    home = tmp_path / "home"; home.mkdir()
    shim = tmp_path / "shim"; shim.mkdir()
    for name, body in (("launchctl", "exit 0"), ("gh", "exit 1"),
                       ("caffeinate", 'shift; exec "$@"')):
        (shim / name).write_text(f"#!/bin/sh\n{body}\n")
        (shim / name).chmod(0o755)
    harness = tmp_path / "fake-harness"; harness.mkdir()
    (harness / "run").write_text(
        f"#!/bin/sh\necho 'harness: starting'\necho '{result}'\nexit 3\n")
    (harness / "run").chmod(0o755)
    plan = tmp_path / "plan.md"; plan.write_text("# plan\n")
    env = dict(os.environ, HOME=str(home), HARNESS=str(harness),
               GH_CMD=str(shim / "gh"), PATH=f"{shim}:{os.environ['PATH']}")
    repo = _fixture_repo(tmp_path)
    # $ROOT is `git rev-parse --show-toplevel` of the cwd, i.e. the linked worktree `repo`.
    # On rc=3 post-plan-now runs "$ROOT/bin/post-plan-fail-dm" "$ROOT" "$SAFE_SLUG" "$LOG" "$msg";
    # the fixture ships no such file, so record its 4th argument to observe the DM payload.
    dm_msg = tmp_path / "fail-dm-msg.txt"
    dm_stub = repo / "bin" / "post-plan-fail-dm"
    dm_stub.write_text(f'#!/bin/sh\nprintf \'%s\' "$4" > "{dm_msg}"\n')
    dm_stub.chmod(0o755)
    r = subprocess.run(["bash", PPN, "--foreground", "--plan", str(plan)], cwd=repo,
                       env=env, capture_output=True, text=True, timeout=120)
    log = re.search(rf"^Log: ({re.escape(str(_private_log_dir))}/post-plan-now-\S+\.log)$",
                    r.stdout, re.M)
    try:
        assert r.returncode == 3, f"stdout={r.stdout!r} stderr={r.stderr!r}"
        assert dm_msg.exists(), f"post-plan-fail-dm stub was never called: {r.stdout!r}"
        dm_text = dm_msg.read_text()
        # The DM body is the generic blocked-ship block (no blocked-ship.txt in the fake
        # harness): the RESULT line lives in the log, and the DM must name THAT log.
        assert "did not ship. No PR opened." in dm_text
        assert log and f"Log: {log.group(1)}" in dm_text, f"DM does not name the log: {dm_text!r}"
        assert "the RESULT line above names it" not in dm_text
        assert "did not ship. No PR opened." in r.stdout
        assert "the RESULT line above names it" not in r.stdout
        assert log, f"no 'Log: <log>' line: {r.stdout!r}"
        assert result in pathlib.Path(log.group(1)).read_text(), "the named log lacks RESULT"
    finally:
        if log:
            for suffix in (".log", ".session"):
                pathlib.Path(log.group(1)[:-4] + suffix).unlink(missing_ok=True)


def test_harness_default_is_the_main_checkout(tmp_path):
    """ADR-0092: the seam must not become $ROOT/tools/postplan-harness."""
    src = open(PPN).read()
    assert 'HARNESS="${HARNESS:-/Users/ajaynicolas/GitHub/IBL5/tools/postplan-harness}"' in src
    assert '$ROOT/tools/postplan-harness' not in src


def test_plan_override_reaches_the_python_harness_in_live_mode():
    """--plan must land in the HARNESS invocation, not only the skill-fallback prompt.

    plan_source (harness/state.py) is recorded by harness/planfile.py::locate_plan, which
    only sees an explicit path via runner.py's --plan. runner.py rejects --plan outside
    --mode isolated, and --live is itself isolated-only, so the INSTALLED live mode is the
    one place both apply. If PLAN_ARG were interpolated into $PROMPT instead, a live
    override would resolve through bin/lib/plan-resolve.sh, which writes no result.json —
    and the audit trail this field exists for would not cover the live run class.
    """
    src = open(PPN).read()
    segs = [l for l in src.splitlines() if 'HARNESS_SEG="CLAUDE_HEADLESS=1' in l]
    assert len(segs) == 2, "expected the background and foreground HARNESS_SEG lines"
    for seg in segs:
        assert "--live${PLAN_ARG}" in seg


def _runner_module():
    """Import tools/postplan-harness/runner.py the way test_skill_block_matches_resolver
    imports harness.planfile. runner.py's CLI sits behind `if __name__ == "__main__":`
    (runner.py:580), so importing it executes no argparse and touches no run dir."""
    import sys as _sys
    _sys.path.insert(0, os.path.join(REPO, "tools", "postplan-harness"))
    import runner
    return runner




def test_harness_run_dir_artifacts_are_gitignored():
    """Boundary: the two new files live in the run dir, so they must never be committable.
    Asserted behaviorally via git, not just by reading the line, because an ignore rule can
    be overridden later by a negation pattern further down the file."""
    gi = [l.strip() for l in open(os.path.join(REPO, ".gitignore")).read().splitlines()]
    assert "tools/postplan-harness/out/" in gi

    runner = _runner_module()
    for name in (runner.CONFORMANCE_DONE_NAME, runner.CONFORMANCE_BRIDGE_NAME):
        rel = f"tools/postplan-harness/out/live-probe-ts/{name}"
        r = subprocess.run(["git", "check-ignore", "-q", rel], cwd=REPO)
        assert r.returncode == 0, f"{rel} is NOT gitignored (git check-ignore rc={r.returncode})"


# ---------------------------------------------------------------------------
# Rows 1-7: --foreground mode (Verification Matrix, Phase 5)
# ---------------------------------------------------------------------------

def _run_foreground(tmp_path, harness_rc, with_claude_stub=False, extra_args=(),
                    harness_body=None):
    """Run post-plan-now --foreground with a fake harness exiting harness_rc.

    Stubs placed in HOME/.bun/bin/ land at position 3 of the CMD-exported PATH
    (/usr/local/bin:/opt/homebrew/bin:$HOME/.bun/bin:…), ahead of /usr/bin and
    the original $PATH tail, so they shadow any system caffeinate and, when
    with_claude_stub=True, any real claude.
    """
    home = tmp_path / "home"
    bun_bin = home / ".bun" / "bin"
    la_dir = home / "Library" / "LaunchAgents"
    la_dir.mkdir(parents=True)
    bun_bin.mkdir(parents=True)

    # caffeinate stub: swallow leading flags (-s etc.), exec the rest.
    caffeinate_log = tmp_path / "caffeinate-log.txt"
    (bun_bin / "caffeinate").write_text(
        '#!/bin/sh\nwhile [ $# -gt 0 ] && [ "${1#-}" != "$1" ]; do shift; done\n'
        'printf "%s\\n" "$*" >> "$CAFFEINATE_LOG"\nexec "$@"\n')
    (bun_bin / "caffeinate").chmod(0o755)

    # fake harness: ignore all args, exit with the requested code.
    harness = tmp_path / "fake-harness"
    harness.mkdir(exist_ok=True)
    (harness / "run").write_text(
        harness_body if harness_body is not None else f"#!/bin/sh\nexit {harness_rc}\n")
    (harness / "run").chmod(0o755)

    env = dict(os.environ, HOME=str(home), HARNESS=str(harness),
               CAFFEINATE_LOG=str(caffeinate_log))

    if with_claude_stub:
        # claude stub: record each argv item on its own line via CLAUDE_LOG, exit 0.
        claude_log = tmp_path / "claude-log.txt"
        env["CLAUDE_LOG"] = str(claude_log)
        (bun_bin / "claude").write_text(
            '#!/bin/sh\nprintf "CLAUDE-ARG: %s\\n" "$@" >> "$CLAUDE_LOG"\nexit 0\n')
        (bun_bin / "claude").chmod(0o755)

    repo = _fixture_repo(tmp_path)
    return subprocess.run(
        ["bash", PPN, "--foreground", *extra_args],
        cwd=repo, env=env, capture_output=True, text=True
    )


def test_detached_default_submits_script(tmp_path):
    """Row 1: detached default (no flag) submits a per-run script and writes no plist.

    One `launchctl submit` carries the label, the log twice, and a /bin/bash -lc wrapper
    that runs the script; the script's CMD ends by removing itself.
    """
    r = _run_ppn(tmp_path)
    assert r.returncode == 0, f"stdout={r.stdout!r} stderr={r.stderr!r}"
    home = tmp_path / "home"
    assert list((home / "Library" / "LaunchAgents").iterdir()) == [], "detached mode must write no plist"
    cmd = ppn_launch.launched_cmd(r.stdout, home)
    script = re.search(r"^  script: (\S+)", r.stdout, re.M).group(1)
    log = re.search(r"^  log:    (\S+)", r.stdout, re.M).group(1)
    calls = ppn_launch.submit_calls(tmp_path / "launchctl.argv")
    assert len(calls) == 1, calls
    call = calls[0]
    label = call[2]
    assert re.match(r"^com\.ibl5\.postplan-now-wt-feature-\d{8}-\d{6}-\d+$", label), label
    assert call[1:5] == ["-l", label, "-o", log], call
    assert call[5:7] == ["-e", log], call
    assert call[7:9] == ["--", "/usr/bin/env"], call
    assert f"HOME={home}" in call[9:], call
    assert any(a.startswith("PATH=") and "/usr/bin" in a for a in call[9:]), call
    assert call[-3] == "/bin/bash" and call[-2] == "-lc", call
    wrapper = call[-1]
    assert script in wrapper and f"{script}.once" in wrapper, wrapper
    assert "bootout" not in cmd
    assert cmd.endswith(f"""conclude_status_badge "$pp_rc"; rm -f '{script}'"""), cmd[-160:]


def test_script_sets_path_and_cwd_first(tmp_path):
    """The script runs under a bare launchd env: PATH is exported and the cd happens
    before the harness launch."""
    cmd = _generate_cmd(tmp_path)
    assert cmd.startswith("export PATH="), cmd[:60]
    assert cmd.index('cd "') < cmd.index(" isolated ")


def test_submit_failure_removes_script(tmp_path):
    """A failed `launchctl submit` exits 1, says so, and leaves no per-run script behind."""
    r = _run_ppn(tmp_path, extra_env={"LCTL_SUBMIT_RC": "1"})
    assert r.returncode == 1, f"stdout={r.stdout!r} stderr={r.stderr!r}"
    assert "launchctl submit failed" in r.stderr
    leftovers = list(pathlib.Path(os.environ["POSTPLAN_LOG_DIR"]).glob("post-plan-now-wt-feature-*.sh"))
    assert leftovers == [], leftovers


def test_rejects_misspelled_foreground():
    """Row 2: --foregound (misspelled) exits non-zero with 'unknown argument' on stderr."""
    r = subprocess.run(
        ["bash", PPN, "--foregound"],
        capture_output=True, text=True, cwd=REPO
    )
    assert r.returncode != 0
    assert "unknown argument" in r.stderr
    assert "foreground mode" not in r.stdout


def test_foreground_writes_no_plist(tmp_path):
    """Row 3: the foreground path writes neither a plist nor a script, and submits nothing."""
    r = _run_foreground(tmp_path, 0)
    home = tmp_path / "home"
    plists = list((home / "Library" / "LaunchAgents").glob("*.plist"))
    assert len(plists) == 0, \
        f"--foreground must write no plist (exec happens before launch code), found: {plists}"
    scripts = list(pathlib.Path(os.environ["POSTPLAN_LOG_DIR"]).glob("post-plan-now-*.sh"))
    assert scripts == [], f"--foreground must write no per-run script, found: {scripts}"
    assert ppn_launch.submit_calls(tmp_path / "launchctl.argv") == []
    # Secondary: no 'launchctl bootstrap' should appear in stdout or stderr.
    assert "launchctl bootstrap" not in r.stdout + r.stderr


def test_foreground_marker_wording_harness_ok(tmp_path):
    """Row 4: harness exit 0 → FULL marker wording in stdout, exit 0.

    Asserts the entire marker token-for-token; the harness-run-dir path is
    anchored on the actual fake-harness path and a timestamp wildcard.
    """
    r = _run_foreground(tmp_path, 0)
    assert r.returncode == 0, \
        f"expected exit 0, got {r.returncode}: stderr={r.stderr!r}"
    harness = tmp_path / "fake-harness"
    pattern = re.compile(
        r'^post-plan-now: postplan-rc=0 harness-rc=0 harness-run-dir='
        + re.escape(str(harness))
        + r'/out/live-wt-feature-\S+$',
        re.MULTILINE
    )
    assert pattern.search(r.stdout), \
        f"full marker not found in stdout:\n{r.stdout!r}"


def test_foreground_exit3_fails_closed(tmp_path):
    """Row 5: harness exit 3 fails closed — no claude fallback, postplan-rc=3 harness-rc=3, exit 3."""
    r = _run_foreground(tmp_path, 3)
    assert r.returncode == 3, \
        f"expected exit 3 (fail-closed), got {r.returncode}: stderr={r.stderr!r}"
    assert re.search(
        r'^post-plan-now: postplan-rc=3 harness-rc=3 harness-run-dir=\S+$',
        r.stdout, re.MULTILINE
    ), f"postplan-rc=3 harness-rc=3 marker not found in stdout:\n{r.stdout!r}"


def test_foreground_exit0_launches_no_claude(tmp_path):
    """Row 8: harness exit 0 → success; claude must NOT be invoked."""
    r = _run_foreground(tmp_path, 0, with_claude_stub=True)
    assert r.returncode == 0
    assert not (tmp_path / "claude-log.txt").exists(), \
        "claude must not be invoked on harness-rc=0"


# Harness exit code -> (process exit code, marker). Baseline recorded from the engine
# before the skill fallback was retired: a harness crash now exits with the harness rc.
@pytest.mark.parametrize("harness_rc, expected_rc, marker", [
    (1, 1, "post-plan-now: postplan-rc=1 harness-rc=1"),
    (2, 2, "post-plan-now: postplan-rc=2 harness-rc=2"),
    (4, 4, "post-plan-now: postplan-rc=4 harness-rc=4"),
])
def test_foreground_harness_crash_exits_with_harness_rc(tmp_path, harness_rc, expected_rc, marker):
    r = _run_foreground(tmp_path, harness_rc, with_claude_stub=True)
    assert r.returncode == expected_rc, f"stdout={r.stdout!r} stderr={r.stderr!r}"
    assert re.search(rf"^{re.escape(marker)} harness-run-dir=\S+$", r.stdout, re.MULTILINE), \
        f"marker {marker!r} not found in stdout:\n{r.stdout!r}"


def test_foreground_harness_crash_launches_no_claude(tmp_path):
    r = _run_foreground(tmp_path, 1, with_claude_stub=True)
    assert r.returncode == 1, f"stdout={r.stdout!r} stderr={r.stderr!r}"
    claude_log = tmp_path / "claude-log.txt"
    assert not claude_log.exists() or claude_log.read_text() == "", \
        "claude must not be invoked when the harness crashes"
    harness_run = str(tmp_path / "fake-harness" / "run")
    calls = (tmp_path / "caffeinate-log.txt").read_text().splitlines()
    assert len(calls) == 1 and calls[0].startswith(f"{harness_run} isolated "), calls


def test_generated_cmd_launches_no_claude(tmp_path):
    cmd = _generate_cmd(tmp_path)
    assert "claude -p" not in cmd
    assert "--dangerously-skip-permissions" not in cmd
    assert "POSTPLAN_HARNESS_RC" not in cmd


def test_generated_cmd_concludes_badge_with_pp_rc(tmp_path):
    """The foreground CMD tail concludes the badge with pp_rc, then prints the marker.

    The foreground form is exec'd, so its CMD is not observable from outside; this
    evaluates the real CMD_TAIL assignment out of bin/post-plan-now.
    """
    src = open(PPN).read().splitlines()
    i = next(n for n, l in enumerate(src) if l.strip().startswith('CMD_TAIL="conclude_status_badge')
             and "postplan-rc=" in l)
    r = subprocess.run(["bash", "-c", f'HARNESS_RUN_DIR=/x; {src[i].strip()}; printf %s "$CMD_TAIL"'],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert 'conclude_status_badge "$pp_rc"; echo "post-plan-now: postplan-rc=' in r.stdout, r.stdout
    assert r.stdout.endswith("exit $pp_rc"), r.stdout


def test_missing_harness_refuses_before_launch(tmp_path):
    empty = tmp_path / "empty-harness"
    empty.mkdir()
    state = tmp_path / "home" / "ugstate"
    r = _run_ppn(tmp_path, extra_env={"HARNESS": str(empty), "IBL5_USAGE_GATE_STATE_DIR": str(state)})
    assert r.returncode == 1, f"stdout={r.stdout!r} stderr={r.stderr!r}"
    assert "no executable harness" in r.stderr
    # The in-flight guard runs `launchctl list` before the refusal, so the log is not empty;
    # what must be absent is any submit (no job was launched).
    assert ppn_launch.submit_calls(tmp_path / "launchctl.argv") == [], "no launchctl submit may run"
    written = [q for q in (tmp_path / "home").rglob("*.json") if q.is_file()]
    assert written == [], f"no usage marker may be written under HOME: {written}"
    assert not any(state.rglob("*")) if state.exists() else True, "the usage state dir must stay empty"


# --pr flag tests
# ---------------------------------------------------------------------------

def test_pr_flag_requires_an_argument():
    r = subprocess.run(["bash", PPN, "--pr"],
                       capture_output=True, text=True, cwd=REPO)
    assert r.returncode == 1
    assert "--pr requires a PR number argument" in r.stderr


def test_pr_flag_rejects_non_numeric():
    for bad in ("abc", "-3", "12x", "0"):
        r = subprocess.run(["bash", PPN, "--pr", bad],
                           capture_output=True, text=True, cwd=REPO)
        assert r.returncode == 1, f"--pr {bad!r}: expected rc=1, got {r.returncode}"
        assert "--pr needs a positive integer PR number" in r.stderr, \
            f"--pr {bad!r}: {r.stderr!r}"
        assert bad in r.stderr, f"--pr {bad!r}: bad value not echoed in {r.stderr!r}"


def test_unknown_argument_message_lists_pr():
    r = subprocess.run(["bash", PPN, "--prr", "5"],
                       capture_output=True, text=True, cwd=REPO)
    assert r.returncode == 1
    assert "unknown argument" in r.stderr
    assert "--pr" in r.stderr


def test_pr_flag_unresolvable_branch_errors(tmp_path):
    """gh returns empty/failure → no worktree found error."""
    stub_dir = tmp_path / "stub-bin"
    stub_dir.mkdir()
    gh = stub_dir / "gh"
    gh.write_text("#!/bin/sh\nexit 1\n")
    gh.chmod(0o755)
    env = dict(os.environ, PATH=f"{stub_dir}:{os.environ['PATH']}")
    r = subprocess.run(["bash", PPN, "--pr", "99"],
                       capture_output=True, text=True, cwd=REPO, env=env)
    assert r.returncode == 1
    assert "could not resolve a head branch" in r.stderr


def test_pr_flag_refuses_to_create_when_fork_status_is_indeterminate(tmp_path):
    """No worktree has the branch, and the fork probe returns nothing → refuse to create.

    post-plan-now creates the missing worktree via `bin/wt-new --existing`, but only
    once it has confirmed the PR is not from a fork. `_gh_stub` answers headRefName
    and nothing else, so `isCrossRepository` comes back empty: the create path must
    bail rather than guess. Deleting the `[ -z "$IS_FORK" ]` arm invokes wt-new and
    fails the worktree-count assertion below.
    """
    main_root, _ = _fixture_worktree(tmp_path, "some-branch")
    before = subprocess.run(["git", "worktree", "list", "--porcelain"],
                            cwd=str(main_root), capture_output=True, text=True,
                            check=True).stdout
    stub_dir = tmp_path / "stub-bin"
    stub_dir.mkdir()
    _gh_stub(stub_dir, "orphan-branch")
    env = dict(os.environ,
               PATH=f"{stub_dir}:{os.environ['PATH']}",
               POST_PLAN_MAIN_ROOT=str(main_root))
    r = subprocess.run(["bash", PPN, "--pr", "7"],
                       capture_output=True, text=True,
                       cwd=str(main_root), env=env)
    assert r.returncode == 1, r.stderr
    assert "could not determine whether PR #7 is from a fork" in r.stderr, r.stderr
    after = subprocess.run(["git", "worktree", "list", "--porcelain"],
                           cwd=str(main_root), capture_output=True, text=True,
                           check=True).stdout
    assert after == before, f"worktree created despite indeterminate fork status:\n{after}"


def test_pr_flag_refuses_a_fork_pr(tmp_path):
    """The branch has no worktree and the PR is from a fork → refuse, create nothing.

    post-plan commits and pushes to the PR head branch, which it cannot do on a fork.
    Deleting the `[ "$IS_FORK" = "true" ]` arm lets wt-new run and fails this test.
    """
    main_root, _ = _fixture_worktree(tmp_path, "some-branch")
    before = subprocess.run(["git", "worktree", "list", "--porcelain"],
                            cwd=str(main_root), capture_output=True, text=True,
                            check=True).stdout
    stub_dir = tmp_path / "stub-bin"
    stub_dir.mkdir()
    stub = stub_dir / "gh"
    stub.write_text(
        "#!/bin/sh\n"
        "case \"$*\" in\n"
        "  *isCrossRepository*) printf 'true\\n' ; exit 0 ;;\n"
        "  *headRefName*) printf 'orphan-branch\\n' ; exit 0 ;;\n"
        "  *) exit 0 ;;\n"
        "esac\n"
    )
    stub.chmod(0o755)
    env = dict(os.environ,
               PATH=f"{stub_dir}:{os.environ['PATH']}",
               POST_PLAN_MAIN_ROOT=str(main_root))
    r = subprocess.run(["bash", PPN, "--pr", "7"],
                       capture_output=True, text=True,
                       cwd=str(main_root), env=env)
    assert r.returncode == 1, r.stderr
    assert "comes from a fork" in r.stderr, r.stderr
    after = subprocess.run(["git", "worktree", "list", "--porcelain"],
                           cwd=str(main_root), capture_output=True, text=True,
                           check=True).stdout
    assert after == before, f"worktree created for a fork PR:\n{after}"


def test_pr_flag_targets_the_matching_worktree_and_exports_plan_slug(tmp_path):
    """--pr resolves the worktree, writes one script, and injects PLAN_SLUG before cd."""
    main_root, wt_root = _fixture_worktree(tmp_path, "pr-branch")
    home = tmp_path / "home"
    (home / "Library" / "LaunchAgents").mkdir(parents=True)
    shim = tmp_path / "shim"; shim.mkdir()
    (shim / "launchctl").write_text("#!/bin/sh\nexit 0\n")
    (shim / "launchctl").chmod(0o755)
    harness = tmp_path / "fake-harness"; harness.mkdir()
    (harness / "run").write_text("#!/bin/sh\nexit 0\n")
    (harness / "run").chmod(0o755)
    stub_dir = tmp_path / "stub-bin"; stub_dir.mkdir()
    _gh_stub(stub_dir, "pr-branch")
    env = dict(os.environ,
               HOME=str(home),
               HARNESS=str(harness),
               PATH=f"{shim}:{stub_dir}:{os.environ['PATH']}",
               POST_PLAN_MAIN_ROOT=str(main_root))
    r = subprocess.run(["bash", PPN, "--pr", "42"],
                       capture_output=True, text=True,
                       cwd=str(wt_root), env=env)
    assert r.returncode == 0, f"stdout={r.stdout!r} stderr={r.stderr!r}"
    cmd = ppn_launch.launched_cmd(r.stdout, home)
    assert "export PLAN_SLUG=" in cmd
    assert "pr-branch" in cmd
    assert f'cd "{wt_root}"' in cmd
    # PLAN_SLUG export must precede the cd to the worktree root
    assert cmd.index("export PLAN_SLUG=") < cmd.index(f'cd "')


def test_pr_flag_plan_blind_when_no_plan_file_exists(tmp_path):
    """--pr succeeds even when no plan file exists for the branch (plan-blind mode)."""
    main_root, wt_root = _fixture_worktree(tmp_path, "pr-branch")
    home = tmp_path / "home"
    (home / "Library" / "LaunchAgents").mkdir(parents=True)
    (home / "claude-plans").mkdir(parents=True)   # plans dir exists but empty
    shim = tmp_path / "shim"; shim.mkdir()
    (shim / "launchctl").write_text("#!/bin/sh\nexit 0\n")
    (shim / "launchctl").chmod(0o755)
    harness = tmp_path / "fake-harness"; harness.mkdir()
    (harness / "run").write_text("#!/bin/sh\nexit 0\n")
    (harness / "run").chmod(0o755)
    stub_dir = tmp_path / "stub-bin"; stub_dir.mkdir()
    _gh_stub(stub_dir, "pr-branch")
    env = dict(os.environ,
               HOME=str(home),
               HARNESS=str(harness),
               PATH=f"{shim}:{stub_dir}:{os.environ['PATH']}",
               POST_PLAN_MAIN_ROOT=str(main_root))
    r = subprocess.run(["bash", PPN, "--pr", "42"],
                       capture_output=True, text=True,
                       cwd=str(wt_root), env=env)
    assert r.returncode == 0, f"stdout={r.stdout!r} stderr={r.stderr!r}"
    assert "plan-blind" in r.stderr or "no plan at" in r.stderr, \
        f"expected plan-missing warning in stderr: {r.stderr!r}"
    cmd = ppn_launch.launched_cmd(r.stdout, home)
    assert "export PLAN_SLUG=" in cmd, "PLAN_SLUG must be in CMD even in plan-blind mode"
    assert "pr-branch" in cmd


def test_refuses_to_run_in_the_main_checkout(tmp_path):
    """post-plan-now exits 7 with ADR-0062 message when run from main checkout."""
    main_root, _ = _fixture_worktree(tmp_path, "some-branch")
    home = tmp_path / "home"
    (home / "Library" / "LaunchAgents").mkdir(parents=True)
    shim = tmp_path / "shim"; shim.mkdir()
    (shim / "launchctl").write_text("#!/bin/sh\nexit 0\n")
    (shim / "launchctl").chmod(0o755)
    env = dict(os.environ, HOME=str(home),
               PATH=f"{shim}:{os.environ['PATH']}")
    # Run from the main checkout itself (which is on some-feature, not master/main/HEAD)
    r = subprocess.run(["bash", PPN],
                       capture_output=True, text=True,
                       cwd=str(main_root), env=env)
    assert r.returncode == 7
    assert "refusing to run in the main checkout" in r.stderr
    assert "ADR-0062" in r.stderr
    plists = list((home / "Library" / "LaunchAgents").glob("*.plist"))
    assert plists == [], "no plist should be written when refusing"
    src = open(PPN).read()
    assert len(re.findall(r'^\s*exit 7\b', src, re.M)) == 1


# ---------------------------------------------------------------------------
# bin/post-plan-now pre-launch guards
# ---------------------------------------------------------------------------

_TEST_ONLY_DIRTY = {"ibl5/tests/Foo/BarTest.php": "<?php\n// test-only change\n"}


def test_guard_exits_5_when_pr_exists_and_no_production_files(tmp_path):
    """Catches: the guard block deleted, the exit code changed, or the message no longer
    naming the cheaper command."""
    r = _run_ppn(tmp_path, extra_env={"FAKE_PR_NUMBER": "2186"}, dirty=_TEST_ONLY_DIRTY)
    assert r.returncode == 5, f"stdout={r.stdout!r} stderr={r.stderr!r}"
    assert "/commit-commands:commit-push-pr" in r.stderr
    assert "PR #2186" in r.stderr


def test_guard_proceeds_when_pr_exists_and_uncommitted_production_files(tmp_path):
    """The false-block case: zero commits ahead of origin/master, one UNCOMMITTED
    production file. Catches narrowing the changed set back to
    `git diff --name-only origin/master...HEAD` alone, which sees nothing here."""
    dirty = dict(_TEST_ONLY_DIRTY)
    dirty["ibl5/modules/Player/index.php"] = "<?php\n// production change\n"
    r = _run_ppn(tmp_path, extra_env={"FAKE_PR_NUMBER": "2186"}, dirty=dirty)
    assert r.returncode == 0, f"stdout={r.stdout!r} stderr={r.stderr!r}"
    assert "no production files" not in r.stderr


def test_guard_force_flag_overrides_exit_5(tmp_path):
    """Catches: the --force arm dropped, or the guard reading FORCE before the arg loop
    assigns it (which under `set -u` is exit 2, not 0)."""
    r = _run_ppn(tmp_path, args=("--force",),
                 extra_env={"FAKE_PR_NUMBER": "2186"}, dirty=_TEST_ONLY_DIRTY)
    assert r.returncode == 0, f"stdout={r.stdout!r} stderr={r.stderr!r}"


def _holdrepeat_harness(tmp_path):
    """A stub HARNESS whose `harness.holdrepeat check` exits 10 (decline). Also carries `run`."""
    h = tmp_path / "hr-harness"
    (h / "harness").mkdir(parents=True)
    (h / "harness" / "__init__.py").write_text("")
    (h / "harness" / "holdrepeat.py").write_text(
        "import sys\n"
        "if sys.argv[1:2] == ['check']:\n"
        "    print('held on the same reason; nothing changed')\n"
        "    sys.exit(10)\n")
    (h / "run").write_text("#!/bin/sh\nexit 0\n")
    (h / "run").chmod(0o755)
    return h


def test_char_unknown_argument_rejected_loudly(tmp_path):
    """Characterization: an unrecognised flag exits nonzero and names the flag. Catches
    deleting the `*)` arm's exit."""
    r = _run_ppn(tmp_path, args=("--bogus",))
    assert r.returncode != 0, f"stdout={r.stdout!r} stderr={r.stderr!r}"
    assert "unknown argument '--bogus'" in r.stderr, f"stderr={r.stderr!r}"


def test_holdrepeat_decline_removed(tmp_path):
    """bin/post-plan-now no longer consults `harness.holdrepeat check`: every PR is armed and
    CI decides the merge. A stub that would decline (exit 10) is ignored, so a plain run,
    a --force run and an --allow-test-only run all fire. Catches the exit-8 decline coming back."""
    h = _holdrepeat_harness(tmp_path)
    for name, args in (("plain", ()), ("forced", ("--force",)),
                       ("allow", ("--allow-test-only",))):
        r = _run_ppn(tmp_path / name, args=args, extra_env={"HARNESS": str(h)})
        assert r.returncode == 0, f"{name}: stdout={r.stdout!r} stderr={r.stderr!r}"
        assert "post-plan DECLINED" not in r.stdout


def test_guard_allow_test_only_skips_exit_5(tmp_path):
    """Catches: dropping the ALLOW_TEST_ONLY branch from the exit-5 guard."""
    r = _run_ppn(tmp_path, args=("--allow-test-only",),
                 extra_env={"FAKE_PR_NUMBER": "2186"}, dirty=_TEST_ONLY_DIRTY)
    assert r.returncode != 5, f"stdout={r.stdout!r} stderr={r.stderr!r}"
    assert r.returncode == 0, f"stdout={r.stdout!r} stderr={r.stderr!r}"
    assert "--allow-test-only: PR #" in r.stderr


def test_guard_allow_test_only_rejects_value_form(tmp_path):
    """--allow-test-only is a BARE flag. Catches a permissive `--allow-test-only=*)` arm."""
    r = _run_ppn(tmp_path, args=("--allow-test-only=1",),
                 extra_env={"FAKE_PR_NUMBER": "2186"}, dirty=_TEST_ONLY_DIRTY)
    assert r.returncode != 0
    assert "unknown argument '--allow-test-only=1'" in r.stderr, f"got {r.stderr!r}"


def test_guard_proceeds_when_no_pr_exists(tmp_path):
    """The hard stop: the guard must NOT widen to the no-PR case. Catches removing or
    inverting `[ -n "$PR_NUM" ]`."""
    r = _run_ppn(tmp_path, dirty=_TEST_ONLY_DIRTY)      # FAKE_PR_NUMBER unset ⇒ gh prints nothing
    assert r.returncode == 0, f"stdout={r.stdout!r} stderr={r.stderr!r}"
    assert "no production files" not in r.stderr


def test_force_flag_rejected_forms_fail_loudly(tmp_path):
    """--force is a BARE flag only. Catches a permissive `--force=*)` arm, under which a
    typo'd `--force=0` would silently ENABLE the override."""
    # index, not a slug of `args` — both forms slugify to "force1" and would collide on
    # the same tmp dir, making the second iteration blow up in setup instead of asserting.
    for i, args in enumerate((("--force=1",), ("--force", "1"))):
        r = _run_ppn(tmp_path / f"case{i}",
                     args=args, extra_env={"FAKE_PR_NUMBER": "2186"},
                     dirty=_TEST_ONLY_DIRTY)
        assert r.returncode != 0, f"{args}: expected failure, got 0"
        assert "unknown argument" in r.stderr, f"{args}: got {r.stderr!r}"


def _outcome_seg_source_line():
    src = open(PPN).read()
    line = [l for l in src.splitlines() if l.startswith('OUTCOME_SEG="')]
    assert len(line) == 1, f"expected one OUTCOME_SEG assignment, got {len(line)}"
    return line[0]


def test_exit3_message_is_shell_safe_and_reads_the_block():
    """OUTCOME_SEG is re-parsed by /bin/bash -lc on the far side of the launch: a backtick
    there silently mangles the message (see the file's own comments). Its one
    command substitution must be the escaped call to blocked_ship_block, and it must
    no longer carry the old fixed wording."""
    body = _outcome_seg_source_line()
    assert "`" not in body, "backtick in OUTCOME_SEG survives to a second shell parse"
    assert body.count("$(") == 1 and "\\$(blocked_ship_block " in body, \
        "the only command substitution must be the far-side blocked_ship_block call"
    assert "fail-closed sentinel" not in body and "SKIPPING" not in body


def test_failure_body_rc3_names_both_fail_closed_causes():
    """The PR badge must not blame a rebase for a gate denial.

    Exit 3 carries two kinds since #2259; a banner naming only one sends the operator
    to the wrong recovery.
    """
    src = open(PPN).read()
    line = [l for l in src.splitlines() if l.strip().startswith("3) printf")]
    assert len(line) == 1, f"expected one rc=3 banner arm, got {len(line)}"
    body = line[0]
    assert "gate denial" in body and "rebase conflict" in body
    assert "`" not in body and "$(" not in body, "banner body is re-parsed via declare -f"


def test_exit3_dm_and_echo_send_the_same_single_string():
    """Pins the single-string invariant: echo and post-plan-fail-dm (which owns the DM)
    both receive the same $msg, assigned exactly once. Tests 3-6 rely on stdout as a
    valid proxy for the DM text."""
    body = _outcome_seg_source_line()
    assert "'=== post-plan blocked ship ===' \\\"\\$msg\\\" '=== end blocked ship ==='" in body
    assert 'bin/post-plan-fail-dm\\" ' in body and body.rstrip('"').endswith('\\"\\$msg\\" || true; fi; ')
    assert body.count("msg=") == 1


def test_generated_cmd_is_syntactically_valid_bash(tmp_path):
    cmd = _generate_cmd(tmp_path)
    path = tmp_path / "cmd.sh"
    path.write_text(cmd)
    assert subprocess.run(["bash", "-n", str(path)]).returncode == 0


def _launched_session_id(cmd):
    """The one session uuid in the generated harness env. The capture accepts uppercase,
    so an uppercase id reaches the caller's assert."""
    sids = re.findall(r"IBL5_USAGE_GATE_SESSION_ID='?([0-9A-Fa-f-]{36})'?(?=\s|$)", cmd)
    assert len(sids) == 1, f"expected one session id in the CMD, got {sids}"
    return sids[0]


def test_session_id_matches_the_sidecar(tmp_path, _private_log_dir):
    """bin/fleet-status reads the sidecar through session_sidecar_path, so it must sit
    next to the run log and hold the uuid the harness is launched with."""
    sid = _launched_session_id(_generate_cmd(tmp_path))
    sidecars = list(_private_log_dir.glob("*.session"))
    assert len(sidecars) == 1, f"expected one sidecar, got {sidecars}"
    assert sidecars[0].with_suffix(".log").is_file(), f"no run log beside {sidecars[0]}"
    assert sidecars[0].read_text() == f"{sid}\n"


def test_session_id_is_lowercase_canonical(tmp_path):
    """macOS uuidgen emits uppercase, which is_session_id rejects."""
    sid = _launched_session_id(_generate_cmd(tmp_path))
    assert re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", sid), \
        f"session id {sid!r} is not lowercase canonical"


def test_mint_failure_aborts_before_bootstrap(tmp_path):
    """Stub uuidgen and python3 to fail: post-plan-now must exit non-zero and write no plist.

    The plist-count assertion is the load-bearing one: a version that warns and continues
    would still exit non-zero on some other path while having fired a progressless run.
    """
    home = tmp_path / "home"
    shim = tmp_path / "shim"; shim.mkdir()
    (shim / "launchctl").write_text("#!/bin/sh\nexit 0\n")
    (shim / "launchctl").chmod(0o755)
    (shim / "gh").write_text("#!/bin/sh\nexit 0\n")
    (shim / "gh").chmod(0o755)
    (shim / "uuidgen").write_text("#!/bin/sh\nexit 1\n")
    (shim / "uuidgen").chmod(0o755)
    (shim / "python3").write_text("#!/bin/sh\nexit 1\n")
    (shim / "python3").chmod(0o755)
    harness = tmp_path / "fake-harness"; harness.mkdir()
    (harness / "run").write_text("#!/bin/sh\nexit 0\n")
    (harness / "run").chmod(0o755)

    env = dict(os.environ, HOME=str(home), HARNESS=str(harness),
               PATH=f"{shim}:{os.environ['PATH']}")
    repo = _fixture_repo(tmp_path)
    r = subprocess.run(["bash", PPN], cwd=repo, env=env, capture_output=True, text=True)

    assert r.returncode != 0, f"expected non-zero exit, got 0 (stderr: {r.stderr!r})"
    assert "session uuid" in r.stderr, f"stderr should name the uuid; got {r.stderr!r}"
    plists = list((home / "Library" / "LaunchAgents").glob("*.plist"))
    assert len(plists) == 0, f"plist written despite mint failure: {plists}"


def test_guard_refuses_when_a_run_is_in_flight(tmp_path):
    r = _run_ppn(tmp_path, launchctl_stub=_LAUNCHCTL_LIVE)
    assert r.returncode == 6
    assert "already in flight" in r.stdout
    plist_dir = tmp_path / "home" / "Library" / "LaunchAgents"
    assert plist_dir.exists(), f"plist dir missing -- the glob below would be vacuous: {plist_dir}"
    plists = list(plist_dir.glob("com.ibl5.postplan-now-wt-feature-*.plist"))
    assert len(plists) == 0, "guard must not submit a plist when refusing"


def test_guard_allows_when_no_run_is_in_flight(tmp_path):
    r = _run_ppn(tmp_path)
    assert r.returncode != 6
    assert "already in flight" not in r.stdout


def test_guard_force_flag_overrides_inflight_refusal(tmp_path):
    r = _run_ppn(tmp_path, args=("--force",), launchctl_stub=_LAUNCHCTL_LIVE)
    assert r.returncode != 6
    assert "already in flight" not in r.stdout


def test_guard_allow_test_only_does_not_bypass_inflight_refusal(tmp_path):
    """Catches the flag also setting FORCE=1, which would skip the in-flight refusal."""
    r = _run_ppn(tmp_path, args=("--allow-test-only",), launchctl_stub=_LAUNCHCTL_LIVE)
    assert r.returncode == 6, f"stdout={r.stdout!r} stderr={r.stderr!r}"
    assert "already in flight" in r.stdout


def test_guard_slug_prefix_does_not_match_a_longer_slug(tmp_path):
    r = _run_ppn(tmp_path, launchctl_stub=_LAUNCHCTL_OTHER_SLUG)
    assert r.returncode != 6


def test_inflight_label_matching_is_anchored(tmp_path):
    shim = tmp_path / "bin"; shim.mkdir()
    lc = shim / "lc"
    lc.write_text(
        '#!/bin/sh\n'
        'printf "%s\\t%s\\t%s\\n" 1 0 com.ibl5.postplan-now-slug-extra-20260916-144924-7\n'
        'printf "%s\\t%s\\t%s\\n" 2 0 com.ibl5.postplan-now-slug-20260916-144924-7\n'
        'printf "%s\\t%s\\t%s\\n" 3 0 com.ibl5.postplan-now-slug-notatimestamp\n'
    )
    lc.chmod(0o755)
    def call(want):
        return subprocess.run(
            ["bash", "-c",
             f'export LAUNCHCTL_CMD={lc}; source "{PPN}" >/dev/null 2>&1; postplan_inflight_label "{want}"'],
            capture_output=True, text=True).stdout.strip()
    assert call("slug") == "com.ibl5.postplan-now-slug-20260916-144924-7"
    assert call("slug-extra") == "com.ibl5.postplan-now-slug-extra-20260916-144924-7"
    assert call("nosuch") == ""
    assert call("") == ""


def test_gate_denial_fails_closed_then_allows_a_refire(tmp_path):
    # Leg 1 -- job A: the harness dies on a local gate denial (rc=3, fail-closed).
    r = _run_foreground(tmp_path, 3, with_claude_stub=True)
    assert r.returncode == 3
    assert re.search(
        r"^post-plan-now: postplan-rc=3 harness-rc=3 harness-run-dir=\S+$",
        r.stdout, re.M), r.stdout
    assert "did not ship. No PR opened." in r.stdout
    assert not (tmp_path / "claude-log.txt").exists(), \
        "rc=3 must NOT spawn a /post-plan skill session"
    # Leg 2 -- job B at 14:49:24: job A is gone, so its label is gone, so a re-fire is
    # ALLOWED. A guard that refuses here is a failed implementation, not a stricter one.
    r2 = _run_ppn(tmp_path / "leg2")  # default launchctl stub: silent, no live job
    assert r2.returncode != 6, r2.stdout
    assert "already in flight" not in r2.stdout


# ── Bug 2: SIGTERM reported as success ────────────────────────────────────────

def test_generated_cmd_passes_sigterm_flag_to_kill_check(tmp_path):
    """OUTCOME_SEG must hand _sigterm_received to the kill check, first in the chain.

    Without it, a SIGTERM'd run whose harness exited non-zero would be reported as an
    ordinary failure (or a blocked ship) instead of a kill.
    """
    cmd = _generate_cmd(tmp_path)
    seg = _outcome_seg(cmd)
    assert 'postplan_killed "$rc" "${_sigterm_received:-0}"' in seg
    assert seg.startswith(_OUTCOME_START), "the kill check must lead the outcome chain"
    assert seg.index("postplan_killed") < seg.index('[ "$rc" = 3 ]')


def test_generated_cmd_overrides_pp_rc_to_143_on_sigterm(tmp_path):
    """After the compound command, the pp_rc line must override to 143 when the flag is set.

    Without this, a run where the harness exits 0 then SIGTERM fires would report
    postplan-rc=0 (success) instead of the correct 143 (killed).
    """
    cmd = _generate_cmd(tmp_path)
    assert "pp_rc=143" in cmd, (
        "CMD must override pp_rc to 143 when _sigterm_received flag is set"
    )
    # The override must come AFTER the compound command exits (after pp_rc=$?)
    pp_rc_pos = cmd.index("pp_rc=$?")
    override_pos = cmd.index("pp_rc=143")
    assert override_pos > pp_rc_pos, "pp_rc=143 override must appear after pp_rc=$?"


_FORCE_PROBE_HARNESS = (
    '#!/bin/sh\nprintf \'%s\' "${POSTPLAN_FORCE-unset}" > "$FORCE_PROBE"\nexit 0\n')


def test_force_threads_postplan_force_to_harness(tmp_path, monkeypatch):
    """--force reaches the harness process as POSTPLAN_FORCE=1 (foreground path)."""
    probe = tmp_path / "force-probe.txt"
    monkeypatch.setenv("FORCE_PROBE", str(probe))
    monkeypatch.delenv("POSTPLAN_FORCE", raising=False)
    _run_foreground(tmp_path, 0, with_claude_stub=True, extra_args=("--force",),
                    harness_body=_FORCE_PROBE_HARNESS)
    assert probe.read_text() == "1"


def test_no_force_passes_postplan_force_zero(tmp_path, monkeypatch):
    """Without --force the harness sees POSTPLAN_FORCE=0 even if the caller exported 1."""
    probe = tmp_path / "force-probe.txt"
    monkeypatch.setenv("FORCE_PROBE", str(probe))
    monkeypatch.setenv("POSTPLAN_FORCE", "1")
    _run_foreground(tmp_path, 0, with_claude_stub=True,
                    harness_body=_FORCE_PROBE_HARNESS)
    assert probe.read_text() == "0"


def test_detached_cmd_carries_postplan_force(tmp_path):
    """The detached HARNESS_SEG carries POSTPLAN_FORCE too, not only the foreground one."""
    cmd = _generate_cmd(tmp_path, args=("--force",))
    assert ("POSTPLAN_FORCE=1 POSTPLAN_FIRED_BY='post-plan-now' "
            "POSTPLAN_CLOSES='' POSTPLAN_CONFORMANCE_FIX='' POSTPLAN_FIX_ROUND='' POSTPLAN_LOG_PATH=") in cmd
    plain = _generate_cmd(tmp_path / "plain")
    assert ("POSTPLAN_FORCE=0 POSTPLAN_FIRED_BY='post-plan-now' "
            "POSTPLAN_CLOSES='' POSTPLAN_CONFORMANCE_FIX='' POSTPLAN_FIX_ROUND='' POSTPLAN_LOG_PATH=") in plain
    fleet = _generate_cmd(tmp_path / "fleet",
                          extra_env={"POSTPLAN_FIRED_BY": "post-plan-fleet"})
    assert ("POSTPLAN_FORCE=0 POSTPLAN_FIRED_BY='post-plan-fleet' "
            "POSTPLAN_CLOSES='' POSTPLAN_CONFORMANCE_FIX='' POSTPLAN_FIX_ROUND='' POSTPLAN_LOG_PATH=") in fleet


_STATE_CHANGED_PROBE_HARNESS = (
    '#!/bin/sh\nprintf \'%s\' "${POSTPLAN_STATE_CHANGED-unset}" > "$FORCE_PROBE"\nexit 0\n')


def test_state_changed_threads_env_to_harness(tmp_path, monkeypatch):
    """--state-changed reaches the harness process as POSTPLAN_STATE_CHANGED=1 (foreground)."""
    probe = tmp_path / "sc-probe.txt"
    monkeypatch.setenv("FORCE_PROBE", str(probe))
    monkeypatch.delenv("POSTPLAN_STATE_CHANGED", raising=False)
    _run_foreground(tmp_path, 0, with_claude_stub=True, extra_args=("--state-changed",),
                    harness_body=_STATE_CHANGED_PROBE_HARNESS)
    assert probe.read_text() == "1"


def test_rebase_only_threads_state_changed_env_to_harness(tmp_path, monkeypatch):
    """--rebase-only implies --state-changed, so the harness also sees POSTPLAN_STATE_CHANGED=1."""
    probe = tmp_path / "sc-probe.txt"
    monkeypatch.setenv("FORCE_PROBE", str(probe))
    monkeypatch.delenv("POSTPLAN_STATE_CHANGED", raising=False)
    _run_foreground(tmp_path, 0, with_claude_stub=True, extra_args=("--rebase-only",),
                    harness_body=_STATE_CHANGED_PROBE_HARNESS)
    assert probe.read_text() == "1"


def test_no_state_changed_passes_zero_not_ambient(tmp_path, monkeypatch):
    """Without the flag the harness sees POSTPLAN_STATE_CHANGED=0 even if the caller exported 1."""
    probe = tmp_path / "sc-probe.txt"
    monkeypatch.setenv("FORCE_PROBE", str(probe))
    monkeypatch.setenv("POSTPLAN_STATE_CHANGED", "1")
    _run_foreground(tmp_path, 0, with_claude_stub=True,
                    harness_body=_STATE_CHANGED_PROBE_HARNESS)
    assert probe.read_text() == "0"


def test_detached_cmd_carries_postplan_state_changed(tmp_path):
    """Both HARNESS_SEG lines carry the var; the detached one is checked here, FORCE order intact."""
    cmd = _generate_cmd(tmp_path, args=("--state-changed",))
    tail = "POSTPLAN_FIRED_BY='post-plan-now' POSTPLAN_CLOSES='' POSTPLAN_CONFORMANCE_FIX='' POSTPLAN_FIX_ROUND='' POSTPLAN_LOG_PATH="
    assert f"POSTPLAN_STATE_CHANGED=1 POSTPLAN_FORCE=0 {tail}" in cmd
    rebase = _generate_cmd(tmp_path / "rebase", args=("--rebase-only",))
    assert f"POSTPLAN_STATE_CHANGED=1 POSTPLAN_FORCE=0 {tail}" in rebase
    plain = _generate_cmd(tmp_path / "plain")
    assert f"POSTPLAN_STATE_CHANGED=0 POSTPLAN_FORCE=0 {tail}" in plain
    assert "POSTPLAN_STATE_CHANGED=1" not in plain


def test_state_changed_rejects_value_form(tmp_path):
    """--state-changed is a BARE flag. Catches a permissive `--state-changed=*)` arm."""
    r = _run_ppn(tmp_path, args=("--state-changed=1",),
                 extra_env={"FAKE_PR_NUMBER": "2186"}, dirty=_TEST_ONLY_DIRTY)
    assert r.returncode != 0
    assert "unknown argument '--state-changed=1'" in r.stderr, f"got {r.stderr!r}"


@pytest.mark.parametrize("argv_log_mode", ["unset", "empty"])
@pytest.mark.parametrize("submit_rc_mode", ["unset", "empty"])
def test_recording_stub_env_unset_and_empty(tmp_path, argv_log_mode, submit_rc_mode):
    """LCTL_ARGV_LOG and LCTL_SUBMIT_RC: unset and empty both mean no log, rc 0.

    An empty LCTL_SUBMIT_RC must never reach int(""), which raises ValueError, and an
    empty LCTL_ARGV_LOG must never be opened as a path.
    """
    stub = tmp_path / "launchctl"
    stub.write_text(ppn_launch.RECORDING_LAUNCHCTL)
    stub.chmod(0o755)
    env = {k: v for k, v in os.environ.items()
           if k not in ("LCTL_ARGV_LOG", "LCTL_SUBMIT_RC")}
    if argv_log_mode == "empty":
        env["LCTL_ARGV_LOG"] = ""
    if submit_rc_mode == "empty":
        env["LCTL_SUBMIT_RC"] = ""
    r = subprocess.run([str(stub), "submit", "-l", "com.ibl5.x"], cwd=tmp_path,
                       env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert sorted(p.name for p in tmp_path.iterdir()) == ["launchctl"]
