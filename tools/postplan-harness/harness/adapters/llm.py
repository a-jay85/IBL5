"""Bounded LLM adapter — every retained model call goes through here.

Contract for a retained call:
  - one named purpose;
  - smallest sufficient input packet (caller-truncated, byte-capped here);
  - toolless calls: no model-controlled tools (--max-turns 1, run from a
    context-free cwd);
  - tool-enabled calls: built-in tools restricted to an explicit --tools allowlist
    plus a --disallowedTools deny list, run in the worktree, bounded by a turn
    ceiling + wall clock + process-group reap;
  - defined model;
  - typed JSON result validated by harness/schemas.py;
  - bounded retries (1 re-ask on invalid JSON);
  - usage + trace recorded (provider-reported by `claude -p --output-format json`).
"""
from __future__ import annotations

import contextlib
import copy
import json
import os
import re
import shutil
import signal
import subprocess
import tempfile
import time
import threading
from typing import Mapping

from .. import public_cut, usage_pause
from ..state import SUBPROCESS_TIMEOUT, HarnessError, LlmCallRecord, UsageLedger
from ..usage_pause import UsagePause

MAX_PROMPT_BYTES = 120_000        # hard cap on any single call's input packet
DEFAULT_TIMEOUT = 1500            # sonnet thinks long on large diffs; observed >600s
TOOLED_TIMEOUT = 2400             # a repo-reading reviewer needs many turns of tool I/O
TOOLED_MAX_TURNS = 60             # NEVER 1: a tool-enabled call must be able to iterate
ENVELOPE_ERROR_TEXT_CAP = 600     # bound result text in error details for diagnosis

# Twin of bin/automouse/run:1047 — same runtime-error signature set.  Keep the two
# in sync when extending either.  Patterns are anchored to Claude-runtime error
# vocabulary so a review that discusses rate-limiting in source code does NOT match.
_USAGE_LIMIT_RE = re.compile(
    r"hit your [a-z0-9 -]*limit"
    r"|usage limit reached"
    r"|api error:\s*(401|403|429|529)"
    r"|overloaded_error"
    r"|rate_limit_error",
    re.IGNORECASE,
)

# The CLI's reply when its OAuth login has lapsed. It is not malformed JSON, and a
# re-ask cannot fix it, so the final llm-invalid-output detail names it plainly.
_AUTH_FAILURE_RE = re.compile(r"Failed to authenticate|OAuth session expired", re.IGNORECASE)
_AUTH_REPLY_MAX = 400   # same bound as the call_tooled usage-limit guard


def _is_auth_failure(text: str) -> bool:
    """An expired-login reply from the CLI: short, and naming the auth failure."""
    return len(text.strip()) < _AUTH_REPLY_MAX and bool(_AUTH_FAILURE_RE.search(text))


# Popped at import so the gate and test subprocesses this harness starts do not inherit it.
_REFUSAL_FILE = os.environ.pop("POSTPLAN_REFUSAL_FILE", "")
_REFUSAL_MARKER = "automouse-model-refusal: v1"


def refusal_in(stdout: str) -> bool:
    """True when the CLI envelope itself says the model refused. Reply text never counts."""
    try:
        envelope = json.loads(stdout)
    except (TypeError, ValueError):
        return False
    if not isinstance(envelope, dict):
        return False
    return envelope.get("stop_reason") == "refusal" or envelope.get("subtype") == "model_refusal_no_fallback"


def note_refusal(refused: bool, purpose: str, model: str) -> None:
    """Record whether the LATEST model call was refused, for bin/automouse/run to read."""
    if not _REFUSAL_FILE:
        return
    try:
        if refused:
            with open(_REFUSAL_FILE, "w", encoding="utf-8") as fh:
                fh.write(f"{_REFUSAL_MARKER}\nsignal=harness\npurpose={purpose}\nmodel={model}\n")
        else:
            os.unlink(_REFUSAL_FILE)
    except OSError:
        pass


def _cut_reply(text: str) -> str:
    """The head of a CLI reply for an error detail. `keep` leaves the limit or auth
    wording readable when the scan cannot run."""
    keep = tuple(m.group(0) for rx in (_USAGE_LIMIT_RE, _AUTH_FAILURE_RE)
                 for m in rx.finditer(text))
    return public_cut.cut(text, 200, keep=keep).strip()


MODEL_MAP = {
    "haiku": "claude-haiku-5-5",
    "sonnet": "claude-sonnet-5-6",
    "opus": "claude-opus-5-6",
}

# Explicit allowlist, NOT MODEL_MAP.get(model, model) pass-through: a typo or `fable`
# must never reach the CLI on a tool-enabled (expensive, repo-reading) call path.
TOOLED_MODELS = {"opus", "sonnet"}


def extract_json(text: str):
    """Pull the first JSON value out of a model reply (handles ``` fences)."""
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if fence:
        text = fence.group(1)
    text = text.strip()
    # take whichever bracketed value STARTS first, so an object wrapping an
    # inner array is parsed as the object (not sliced down to the array)
    candidates = [(text.find("["), text.rfind("]")), (text.find("{"), text.rfind("}"))]
    candidates = [(s, e) for s, e in candidates if s != -1 and e > s]
    for start, end in sorted(candidates):
        try:
            return json.loads(text[start:end + 1])
        except json.JSONDecodeError:
            continue
    raise ValueError("no parseable JSON in model reply")


def _extractor_for(purpose: str):
    """pr-copy gets its own tolerant extractor; every other purpose keeps extract_json."""
    from ..schemas import PR_COPY_PURPOSE, extract_pr_copy_json  # function-local: no import cycle
    if purpose == PR_COPY_PURPOSE:
        return extract_pr_copy_json
    return extract_json


# Process groups of in-flight _run_reaped children. Each child runs in its own session,
# so a SIGTERM aimed at the harness's group never reaches it. runner's SIGTERM handler
# calls reap_live_groups() before os._exit, which skips the finally below.
_LIVE_PGIDS: set[int] = set()
_LIVE_CHILDREN: dict = {}    # pgid -> (Popen, argv, wall-clock start)
REAP_CONFIRM_TIMEOUT = 5.0   # seconds, shared by all groups


def reap_live_groups() -> list[tuple[list[str], float]]:
    """SIGKILL every in-flight bounded child group. Safe in a signal handler: no lock
    of ours, and set.copy() runs as one C call under the GIL, so a worker thread adding
    or discarding a pgid cannot break the iteration.

    Returns (argv, start time) for each child this call saw die by that SIGKILL with
    its whole group gone, so a caller may treat files it was holding as abandoned."""
    live = _LIVE_PGIDS.copy()
    children = {pgid: _LIVE_CHILDREN.get(pgid) for pgid in live}
    for pgid in live:
        try:
            os.killpg(pgid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
    deadline = time.monotonic() + REAP_CONFIRM_TIMEOUT
    dead = []
    for pgid, child in children.items():
        if child is None:
            continue
        proc, argv, started = child
        try:
            if proc.wait(timeout=max(0.0, deadline - time.monotonic())) != -signal.SIGKILL:
                continue    # it finished by itself
        except subprocess.TimeoutExpired:
            continue
        if _group_gone(pgid, deadline):
            dead.append((argv, started))
    return dead


def _group_gone(pgid: int, deadline: float) -> bool:
    """True once no process is left in the group (grandchildren included)."""
    while True:
        try:
            os.killpg(pgid, 0)
        except ProcessLookupError:
            return True
        except PermissionError:
            pass    # macOS raises this while killed members wait to be reaped: keep polling
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.01)


@contextlib.contextmanager
def _sigterm_deferred():
    """Hold a SIGTERM until the block ends, then deliver it to the installed handler.

    Between Popen's fork and the _LIVE_PGIDS add, the handler cannot see the new child,
    and its os._exit would leave that child running. Python runs signal handlers on the
    main thread and only lets that thread swap them, so a worker's spawn is not covered.
    """
    prev = signal.getsignal(signal.SIGTERM)
    if threading.current_thread() is not threading.main_thread() or not callable(prev):
        yield
        return
    pending = []
    signal.signal(signal.SIGTERM, lambda signum, frame: pending.append(signum))
    try:
        yield
    finally:
        signal.signal(signal.SIGTERM, prev)
        if pending:
            signal.raise_signal(signal.SIGTERM)


def _run_reaped(argv, stdin_text, timeout, cwd, env, errors=None, text=True):
    """Run argv with its own process group, always reaping the group on exit.

    `claude -p` spawns children that a plain subprocess timeout never touches, so the
    killpg lives in `finally` and fires on the success path too. TimeoutExpired is
    re-raised so callers keep today's exception contract.
    text=False returns bytes unchanged, for callers that write output back verbatim.
    """
    started = time.time()
    with _sigterm_deferred():
        proc = subprocess.Popen(
            argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=text, cwd=cwd, env=env, start_new_session=True, errors=errors if text else None,
        )
        _LIVE_CHILDREN[proc.pid] = (proc, list(argv), started)
        _LIVE_PGIDS.add(proc.pid)
    try:
        out, err = proc.communicate(stdin_text, timeout=timeout)
        return subprocess.CompletedProcess(argv, proc.returncode, out, err)
    except subprocess.TimeoutExpired:
        raise
    finally:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
        _LIVE_PGIDS.discard(proc.pid)
        _LIVE_CHILDREN.pop(proc.pid, None)


def run_bounded(argv, *, step, timeout, cwd=None, stdin_text=None, env=None, errors=None,
                text=True):
    """_run_reaped plus the typed timeout contract for deterministic phase-2 steps.

    Returns the CompletedProcess unchanged (a nonzero rc is the caller's business).
    A hang past `timeout` reaps the whole process group (via _run_reaped's finally)
    and raises HarnessError(SUBPROCESS_TIMEOUT) naming the step, so runner.run exits 3.
    OSError (missing binary) propagates unchanged; callers keep their own handling.
    """
    try:
        return _run_reaped(list(argv), stdin_text, timeout, cwd, env, errors, text)
    except subprocess.TimeoutExpired as e:
        out = e.output
        partial = (out.decode("utf-8", errors="replace") if isinstance(out, bytes)
                   else out if isinstance(out, str) else "")
        raise HarnessError(
            SUBPROCESS_TIMEOUT,
            f"step '{step}' timed out after {timeout}s",
            cmd=" ".join(str(a) for a in argv),
            output=partial,
        ) from None


# Tools that let a session persist a file. A tooled call granted none of them cannot
# satisfy ~/.claude/hooks/subagent-persist-gate.py, which then blocks the stop and
# forces an extra "I have no Write tool" turn. That forced turn REPLACES the envelope's
# `result`, so a fidelity reviewer's verdict document was lost behind the complaint.
PERSIST_TOOLS = ("Write", "Edit", "NotebookEdit", "Bash")


# Inherited, these point a child's git at the caller's repo instead of its cwd. Twin of
# backlog_eval.GIT_LOCATION_ENV, which this module cannot import (backlog_eval leads back here).
GIT_LOCATION_ENV = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR",
                    "GIT_OBJECT_DIRECTORY")


def _inherited_env() -> dict:
    """The parent env a claude child starts from: headless, minus the git location variables."""
    env = {k: v for k, v in os.environ.items() if k not in GIT_LOCATION_ENV}
    env["CLAUDE_HEADLESS"] = "1"
    return env


def _tooled_env(allowed_tools, denied_tools) -> dict:
    """Subprocess env for a tooled call. Write-less calls opt out of the persist gate."""
    env = _inherited_env()
    usable = set(allowed_tools) - set(denied_tools or ())
    if usable.isdisjoint(PERSIST_TOOLS):
        env["PERSIST_GATE_SKIP"] = "1"
    else:
        # never inherit a skip from the parent onto a call that can write
        env.pop("PERSIST_GATE_SKIP", None)
    return env


def _apply_extra_env(env: dict, extra_env) -> dict:
    """Overlay `extra_env` on `env`. A `None` value deletes the key. `None` changes nothing."""
    if not extra_env:
        return env
    out = dict(env)
    for key, value in extra_env.items():
        if value is None:
            out.pop(key, None)
        else:
            out[key] = str(value)
    return out


def _tooled_argv(model, *, agent, allowed_tools, denied_tools, add_dirs,
                 append_system_prompt, setting_sources, max_turns,
                 max_budget_usd: float | None = None,
                 minimal_context: bool = False,
                 builtin_tools=None) -> list[str]:
    """Pure argv builder so replay can record a live run's exact command line."""
    argv = ["claude", "-p", "--output-format", "json",
            "--max-turns", str(max_turns),
            "--permission-prompts", "none",
            "--setting-sources", setting_sources]
    if max_budget_usd is not None:
        argv += ["--max-budget-usd", f"{max_budget_usd:.2f}"]
    if agent:
        # no --model: the agent def's own `model:` pin wins, mirroring the skill's spawn
        argv += ["--agent", agent]
    else:
        argv += ["--model", MODEL_MAP[model]]
    tools_csv = ",".join(allowed_tools)
    # --allowedTools only auto-approves; --tools is what restricts the built-in set.
    # Both are always passed, and --tools is never "" nor "default".
    argv += ["--allowedTools", tools_csv]
    # --tools takes plain tool names; a caller with pattern rules such as Bash(curl:*)
    # passes the plain names as builtin_tools (default: the allow list itself).
    argv += ["--tools", ",".join(builtin_tools) if builtin_tools else tools_csv]
    if denied_tools:
        argv += ["--disallowedTools", ",".join(denied_tools)]
    for d in add_dirs:
        argv += ["--add-dir", d]
    if append_system_prompt:
        argv += ["--append-system-prompt", append_system_prompt]
    if minimal_context:
        # No MCP servers, no skills listing. Hooks stay (setting sources unchanged).
        # The slim review seat passes this.
        argv += ["--strict-mcp-config", "--disable-slash-commands"]
    return argv


class ClaudeCli:
    """Live adapter for `claude -p`, with two call paths that differ on every axis.

    `call` is the cheap one: single turn, no tools, neutral temp cwd. `call_tooled` is
    the expensive one: up to TOOLED_MAX_TURNS turns, an explicit --tools allowlist, and
    cwd set to the worktree under review. Read the method you are calling before
    assuming which set of constraints applies.
    """

    def __init__(self, ledger: UsageLedger, workdir: str | None = None,
                 out_dir: str | None = None):
        self.ledger = ledger
        self._owns_workdir = workdir is None
        self.workdir = workdir or tempfile.mkdtemp(prefix="postplan-llm-")
        self.out_dir = out_dir      # None => raw-attempt persistence disabled
        self.gate, self.gate_reason = usage_pause.context_from_env()
        self.paused = threading.Event()   # one pause stops every thread's next call
        # Two write-capable calls in flight at once share one worktree, so a pause
        # record cannot say which call made which edit; the runner then refuses it.
        self._write_inflight = 0
        self._write_lock = threading.Lock()
        self.write_overlap = False

    @contextlib.contextmanager
    def _write_call(self, can_write: bool):
        if not can_write:
            yield
            return
        with self._write_lock:
            self._write_inflight += 1
            if self._write_inflight >= 2:
                self.write_overlap = True
        try:
            yield
        finally:
            with self._write_lock:
                self._write_inflight -= 1

    def close(self) -> None:
        """Phase 11: remove the temp cwd this adapter created. Idempotent; never raises."""
        if self._owns_workdir:
            shutil.rmtree(self.workdir, ignore_errors=True)

    def _persist_raw(self, purpose: str, attempt: int, text: str) -> None:
        """Best-effort raw-reply dump for post-mortem; never fails a run."""
        if not self.out_dir:
            return
        try:
            os.makedirs(self.out_dir, exist_ok=True)
            path = os.path.join(self.out_dir, f"raw-{purpose}-attempt{attempt}.txt")
            with open(path, "w") as fh:
                fh.write(text)
        except OSError:
            pass

    def _child_env(self, base: dict, model_label: str) -> dict:
        env = dict(base)
        # 5-minute prompt cache: a 1-hour cache write costs more, and these calls rarely wait.
        # Of 5,268 post-plan calls, 66 waited over 5 minutes (2026-11-29 to 2026-12-10). A step
        # that shares a large prompt across calls over 5 minutes apart costs more this way.
        env["FORCE_PROMPT_CACHING_5M"] = "1"
        if self.gate is None:
            env.pop("IBL5_USAGE_GATE", None)   # no valid context: children run ungated
            return env
        env["IBL5_USAGE_GATE"] = "1"
        env["IBL5_USAGE_GATE_MODEL"] = model_label
        return env

    def _gate_before_spawn(self, purpose: str, cwd: str) -> None:
        if self.paused.is_set():
            raise UsagePause(purpose)
        if self.gate is not None and usage_pause.prespawn_decide(self.gate, cwd):
            self.paused.set()
            raise UsagePause(purpose)

    def _usage_limit_pause(self, purpose: str, cwd=None, pre=None, can_write=False) -> None:
        """Limit text seen: pause only if a limit-hit marker lands on disk; else return
        so the caller's existing HarnessError('llm-usage-limit') (exit 3) stands."""
        if self.gate is None or not usage_pause.limit_hit_marker(self.gate):
            return
        self.paused.set()
        dirty = cwd is not None and can_write and usage_pause.edit_since(cwd, pre)
        raise UsagePause(purpose, dirty=dirty, prespawn=pre, cwd=cwd)

    def call(self, purpose: str, model: str, prompt: str, validate,
             max_retries: int = 1, normalizer=None):
        if len(prompt.encode()) > MAX_PROMPT_BYTES:
            prompt = prompt.encode()[:MAX_PROMPT_BYTES].decode(errors="ignore") + "\n[TRUNCATED]"
        model_id = MODEL_MAP.get(model, model)
        rec = LlmCallRecord(purpose=purpose, model=model_id)
        attempt_prompt = prompt
        last_err = ""
        auth_reply = ""
        for attempt in range(max_retries + 1):
            try:
                self._gate_before_spawn(purpose, self.workdir)
                proc = _run_reaped(
                    ["claude", "-p", "--model", model_id, "--output-format", "json",
                     "--max-turns", "1", "--tools", ""],
                    attempt_prompt, DEFAULT_TIMEOUT, self.workdir,
                    self._child_env(_inherited_env(), model_id),
                )
                refused = refusal_in(proc.stdout)
                note_refusal(refused, purpose, model)
                if self.paused.is_set():
                    raise UsagePause(purpose)   # a sibling paused while this ran: discard
            except subprocess.TimeoutExpired:
                last_err = f"call exceeded {DEFAULT_TIMEOUT}s wall clock"
                auth_reply = ""
                rec.retries = attempt
                continue
            try:
                envelope = json.loads(proc.stdout)
            except json.JSONDecodeError:
                raw = f"{proc.stdout} {proc.stderr}"
                if _USAGE_LIMIT_RE.search(raw):
                    rec.ok = False
                    rec.retries = attempt
                    self.ledger.add(rec)
                    self._usage_limit_pause(purpose)
                    raise HarnessError("llm-usage-limit",
                                       f"{purpose}: {_cut_reply(raw)}")
                auth_reply = _cut_reply(raw) if _is_auth_failure(raw) else ""
                last_err = f"CLI non-JSON output (rc={proc.returncode}): {public_cut.cut(proc.stdout, 200)} {public_cut.cut(proc.stderr, 200)}"
                rec.retries = attempt
                continue
            u = envelope.get("usage") or {}
            rec.input_tokens += u.get("input_tokens", 0) or 0
            rec.cache_creation_input_tokens += u.get("cache_creation_input_tokens", 0) or 0
            rec.cache_read_input_tokens += u.get("cache_read_input_tokens", 0) or 0
            rec.output_tokens += u.get("output_tokens", 0) or 0
            rec.duration_ms += envelope.get("duration_ms", 0) or 0
            rec.cost_usd += envelope.get("total_cost_usd", 0.0) or 0.0
            result_text = envelope.get("result", "") or ""
            self._persist_raw(purpose, attempt, result_text)
            if refused:
                rec.ok = False
                rec.retries = attempt
                self.ledger.add(rec)
                raise HarnessError("llm-refusal",
                                   f"{purpose}: the model refused the request; it was not asked again")
            try:
                data = _extractor_for(purpose)(result_text)
                if normalizer is not None:
                    data = normalizer(data)
                validate(data)
                rec.retries = attempt
                self.ledger.add(rec)
                return data
            except (ValueError, HarnessError) as e:
                # When extract_json/validate fails, check whether the model
                # returned a usage-limit message rather than a JSON reply.
                # Only raise here (inside the retry loop) — valid JSON that
                # happens to mention "rate_limit_error" in a field value will
                # have already returned above, so no false-positive risk.
                if _USAGE_LIMIT_RE.search(result_text):
                    rec.ok = False
                    rec.retries = attempt
                    self.ledger.add(rec)
                    self._usage_limit_pause(purpose)
                    raise HarnessError("llm-usage-limit",
                                       f"{purpose}: {_cut_reply(result_text)}")
                auth_reply = _cut_reply(result_text) if _is_auth_failure(result_text) else ""
                last_err = str(e)
                attempt_prompt = (prompt + "\n\nYour previous reply was not valid per the "
                                  f"required JSON schema ({e}). Reply with ONLY the JSON.")
        rec.ok = False
        rec.retries = max_retries
        self.ledger.add(rec)
        if auth_reply:
            raise HarnessError("llm-auth-expired", f"{purpose}: auth-expired: {auth_reply}")
        raise HarnessError("llm-invalid-output", f"{purpose}: {last_err}")

    def call_tooled(self, purpose: str, model: str, prompt: str, *, cwd: str,
                    agent: str | None = None, allowed_tools=(),
                    denied_tools=("Bash", "Agent"), add_dirs=(),
                    append_system_prompt: str | None = None,
                    setting_sources: str = "user,project",
                    timeout: int = TOOLED_TIMEOUT,
                    max_turns: int = TOOLED_MAX_TURNS,
                    max_retries: int = 1,
                    max_budget_usd: float | None = None,
                    minimal_context: bool = False,
                    extra_env: Mapping[str, str | None] | None = None,
                    builtin_tools=None) -> str:
        """Bounded, tool-enabled call. Returns the envelope's RAW `result` text.

        The verdict this exists to fetch is a prose document, so parsing belongs to the
        caller. Degradation is fail-closed and typed: a degraded envelope raises rather
        than returning text that could be mistaken for a clean verdict.
        """
        if model not in TOOLED_MODELS:
            raise HarnessError("llm-model-not-allowed", model)
        if not allowed_tools:
            # An empty --tools is the toolless call wearing a tool-enabled budget; a
            # silently toolless reviewer returns a verdict it never grounded in the repo.
            raise HarnessError("llm-tooled-no-tools", purpose)
        if len(prompt.encode()) > MAX_PROMPT_BYTES:
            prompt = prompt.encode()[:MAX_PROMPT_BYTES].decode(errors="ignore") + "\n[TRUNCATED]"
        argv = _tooled_argv(model, agent=agent, allowed_tools=allowed_tools,
                            denied_tools=denied_tools, add_dirs=add_dirs,
                            append_system_prompt=append_system_prompt,
                            setting_sources=setting_sources, max_turns=max_turns,
                            max_budget_usd=max_budget_usd,
                            minimal_context=minimal_context, builtin_tools=builtin_tools)
        rec = LlmCallRecord(purpose=purpose, model=MODEL_MAP[model])
        # A read-only call cannot edit the worktree, so its pause is never dirty.
        can_write = usage_pause.tools_can_write(allowed_tools, denied_tools)
        last_err = ""
        auth_reply = ""
        for attempt in range(max_retries + 1):
            try:
                self._gate_before_spawn(purpose, cwd)
                pre = usage_pause.capture_prespawn(cwd) if (self.gate and can_write) else None
                with self._write_call(can_write):
                    proc = _run_reaped(argv, prompt, timeout, cwd,
                                       self._child_env(
                                           _apply_extra_env(
                                               _tooled_env(allowed_tools, denied_tools),
                                               extra_env),
                                           MODEL_MAP[model]))
                    refused = refusal_in(proc.stdout)
                    note_refusal(refused, purpose, model)
                if self.gate is not None and usage_pause.marker_exists(self.gate):
                    self.paused.set()   # the hook paused this child (marker keyed on S)
                if self.paused.is_set():
                    raise UsagePause(purpose,
                                     dirty=can_write and usage_pause.edit_since(cwd, pre),
                                     prespawn=pre, cwd=cwd)
            except subprocess.TimeoutExpired:
                last_err = f"tooled call exceeded {timeout}s wall clock"
                auth_reply = ""
                rec.retries = attempt
                continue
            try:
                envelope = json.loads(proc.stdout)
            except json.JSONDecodeError:
                raw = f"{proc.stdout} {proc.stderr}"
                if _USAGE_LIMIT_RE.search(raw):
                    rec.ok = False
                    rec.retries = attempt
                    self.ledger.add(rec)
                    self._usage_limit_pause(purpose, cwd, pre=pre, can_write=can_write)
                    raise HarnessError("llm-usage-limit",
                                       f"{purpose}: {_cut_reply(raw)}")
                auth_reply = _cut_reply(raw) if _is_auth_failure(raw) else ""
                last_err = (f"CLI non-JSON output (rc={proc.returncode}): "
                            f"{public_cut.cut(proc.stdout, 200)} {public_cut.cut(proc.stderr, 200)}")
                rec.retries = attempt
                continue
            u = envelope.get("usage") or {}
            rec.input_tokens += u.get("input_tokens", 0) or 0
            rec.cache_creation_input_tokens += u.get("cache_creation_input_tokens", 0) or 0
            rec.cache_read_input_tokens += u.get("cache_read_input_tokens", 0) or 0
            rec.output_tokens += u.get("output_tokens", 0) or 0
            rec.duration_ms += envelope.get("duration_ms", 0) or 0
            rec.cost_usd += envelope.get("total_cost_usd", 0.0) or 0.0
            result_text = envelope.get("result", "") or ""
            self._persist_raw(purpose, attempt, result_text)
            rec.retries = attempt
            if refused:
                rec.ok = False
                self.ledger.add(rec)
                raise HarnessError("llm-refusal",
                                   f"{purpose}: the model refused the request; it was not asked again")
            # Detect usage limits before any other classification.
            # Error envelopes: result_text is the CLI's own error explanation (always
            # short — match unconditionally).  Success envelopes: only match when the
            # whole reply is short; a multi-page verdict quoting the pattern in passing
            # must never be misclassified (genuine verdict documents are ≥ 1 KB).
            _is_error_env = (bool(envelope.get("is_error"))
                             or envelope.get("subtype") not in (None, "success"))
            if (_is_error_env or len(result_text.strip()) < 400) and _USAGE_LIMIT_RE.search(result_text):
                rec.ok = False
                self.ledger.add(rec)
                self._usage_limit_pause(purpose, cwd, pre=pre, can_write=can_write)
                raise HarnessError("llm-usage-limit",
                                   f"{purpose}: {_cut_reply(result_text)}")
            if _is_auth_failure(result_text):
                rec.ok = False
                self.ledger.add(rec)
                raise HarnessError("llm-auth-expired", f"{purpose}: auth-expired: {_cut_reply(result_text)}")
            # Content failures are never re-asked: a reviewer that errored out mid-review
            # would only error again, and its partial text must not escape as a verdict.
            subtype = envelope.get("subtype")
            if envelope.get("is_error") or subtype not in (None, "success"):
                rec.ok = False
                self.ledger.add(rec)
                # Name the cause. The bare "envelope is_error" string hid error_max_turns
                # across three dead remediation rounds. `result` on an error envelope is
                # the CLI's own explanation and is the only place the turn count or the
                # denied tool appears, so carry a bounded slice of it.
                # Mask before flattening: the mask rules are line-based.
                why = public_cut.cut(" ".join(public_cut.mask(result_text).split()),
                                     ENVELOPE_ERROR_TEXT_CAP)
                raise HarnessError(
                    "llm-tooled-error",
                    f"{purpose}: envelope is_error={bool(envelope.get('is_error'))} "
                    f"subtype={subtype or 'none'}"
                    + (f" result={why!r}" if why else ""))
            if not result_text.strip():
                rec.ok = False
                self.ledger.add(rec)
                raise HarnessError("llm-tooled-empty", purpose)
            self.ledger.add(rec)
            return result_text
        rec.ok = False
        rec.retries = max_retries
        self.ledger.add(rec)
        if auth_reply:
            raise HarnessError("llm-auth-expired", f"{purpose}: auth-expired: {auth_reply}")
        raise HarnessError("llm-tooled-cli", f"{purpose}: {last_err}")



def _fake_pause(purpose: str, spec: dict, cwd) -> None:
    """Raise a fixture pause. With an `edit` spec and a cwd, make a real partial edit
    first, so the pause carries a real pre-spawn capture. Without one, `dirty` comes
    straight from the spec and no capture rides along."""
    edit = spec.get("edit")
    if not edit or not cwd:
        raise UsagePause(purpose, dirty=bool(spec.get("dirty")))
    pre = usage_pause.capture_prespawn(cwd)
    target = os.path.join(cwd, edit["path"])
    os.makedirs(os.path.dirname(target), exist_ok=True)
    with open(target, "w") as fh:
        fh.write(edit["content"])
    if spec.get("move_head"):
        subprocess.run(["git", "commit", "-q", "--allow-empty", "-m", "fake"], cwd=cwd,
                       check=True, capture_output=True)
    if spec.get("merge_head"):
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=cwd, check=True,
                              capture_output=True, text=True).stdout.strip()
        git_dir = subprocess.run(["git", "rev-parse", "--absolute-git-dir"], cwd=cwd,
                                 check=True, capture_output=True, text=True).stdout.strip()
        with open(os.path.join(git_dir, "MERGE_HEAD"), "w") as fh:
            fh.write(head + "\n")
    raise UsagePause(purpose, dirty=usage_pause.edit_since(cwd, pre), prespawn=pre, cwd=cwd)


class FixtureLlm:
    """Test adapter: serves canned responses by purpose; records zero-usage calls. Each call returns a deep copy, so a caller that edits a reply never changes the shared canned dict."""

    def __init__(self, ledger: UsageLedger, canned: dict):
        self.ledger = ledger
        self.canned = canned
        self.tooled_argvs: list[tuple[str, list[str]]] = []
        self.tooled_extra_envs: list[tuple[str, dict | None]] = []

    def call(self, purpose: str, model: str, prompt: str, validate,
             max_retries: int = 1, normalizer=None):
        if purpose not in self.canned:
            raise HarnessError("llm-fixture-missing", purpose)
        data = copy.deepcopy(self.canned[purpose])
        if isinstance(data, dict) and data.get("kind") == "usage-pause":
            _fake_pause(purpose, data, None)
        if normalizer is not None:
            data = normalizer(data)
        validate(data)
        self.ledger.add(LlmCallRecord(purpose=purpose, model=f"fixture:{model}"))
        return data

    def call_tooled(self, purpose: str, model: str, prompt: str, *, cwd: str,
                    agent: str | None = None, allowed_tools=(),
                    denied_tools=("Bash", "Agent"), add_dirs=(),
                    append_system_prompt: str | None = None,
                    setting_sources: str = "user,project",
                    timeout: int = TOOLED_TIMEOUT,
                    max_turns: int = TOOLED_MAX_TURNS,
                    max_retries: int = 1,
                    max_budget_usd: float | None = None,
                    minimal_context: bool = False,
                    extra_env: Mapping[str, str | None] | None = None,
                    builtin_tools=None) -> str:
        if not allowed_tools:
            raise HarnessError("llm-tooled-no-tools", purpose)
        self.tooled_argvs.append((purpose, _tooled_argv(
            model, agent=agent, allowed_tools=allowed_tools, denied_tools=denied_tools,
            add_dirs=add_dirs, append_system_prompt=append_system_prompt,
            setting_sources=setting_sources, max_turns=max_turns,
            max_budget_usd=max_budget_usd,
            minimal_context=minimal_context, builtin_tools=builtin_tools)))
        self.tooled_extra_envs.append((purpose, dict(extra_env) if extra_env else None))
        if purpose not in self.canned:
            raise HarnessError("llm-fixture-missing", purpose)
        val = self.canned[purpose]
        if isinstance(val, dict) and val.get("kind") == "usage-pause":
            _fake_pause(purpose, val, cwd)
        if isinstance(val, dict) and "raise" in val:
            spec = val["raise"]
            if spec["kind"] == "usage-pause":
                _fake_pause(purpose, spec, cwd)
            raise HarnessError(spec["kind"], spec.get("detail", ""))
        self.ledger.add(LlmCallRecord(purpose=purpose, model=f"fixture:{model}"))
        return val
