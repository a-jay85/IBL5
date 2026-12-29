---
description: ADR-0344. A CI lint gate, bin/check-octal-arithmetic, fails a shell script that checks an outside value as digits and then does bash arithmetic on it without forcing base 10, because bash reads 010 as octal 8 and fails on 08.
last_verified: 2026-12-28
---

# ADR-0344: CI gate for digit-checked values that reach bash arithmetic as octal

**Status:** Accepted
**Date:** 2026-12-12
**Deciders:** automouse implementation run

## Context

Bash arithmetic reads a number with a leading zero as octal. `010` becomes 8 and `08` is an error. A digit check such as `case "$v" in ''|*[!0-9]*)` accepts both. `$(( ))`, `(( ))`, `let`, and `[[ -gt ]]` all read the value this way. `[ -gt ]` reads it as decimal.

The repo had fixed this twice by hand: PR [#3455](https://github.com/a-jay85/IBL5/pull/3455) in `bin/lib/wt-gc-reap.sh` and PR [#4248](https://github.com/a-jay85/IBL5/pull/4248) in `bin/dev-inbox`. Backlog issue [backlog#2043](https://github.com/a-jay85/IBL5-backlog/issues/2043) asked for a check. The issue's own search printed 1129 lines. A first prototype that reported every validated variable printed 89, almost all epochs and counters.

## Decision

`bin/check-octal-arithmetic` reports a name in a file only when all three hold:

1. **Validated.** The file checks the value as digits. A `[[ =~ ]]` regex that starts with `^[1-9]` also counts.
2. **Seam.** The value comes from outside the script: an argument, an option, or the environment.
3. **Not normalized.** Nothing in the file forces the value to base 10.

The gate reports a use in `$(( ))`, `(( ))`, `let`, or a `[[ ]]` number comparison. It also follows a value one call deep into a function that does arithmetic on its argument. A line that ends with `# octal-ok: <reason>` is exempt.

The fix is to normalize once at the digit check with `V=$((10#$V))`. A positional parameter cannot be assigned, so write `10#$1` at the use.

The gate reads each file as a whole and ignores statement order. It is one POSIX awk program, so it runs on macOS awk and CI mawk. It runs awk under `LC_ALL=C`, because macOS awk under a UTF-8 locale can crash on non-ASCII text such as an em-dash. It exits 0 when clean, 1 on a hit, and 2 on a usage error. `bin/test-check-octal-arithmetic` runs first in `tests.yml`, so a broken matcher fails CI before the gate can pass by mistake.

## Alternatives Considered

- **Report every validated variable.** Rejected: nearly all of its 89 lines held values that cannot carry a leading zero, and the markers to silence them would teach readers to ignore the gate.
- **Report every outside value, checked or not.** Rejected: an unchecked value in arithmetic is a different bug, its count was never measured, and it would make this an open-ended sweep.
- **Track data flow in statement order.** Rejected: it needs a real shell parser, which POSIX awk cannot hold at a reasonable size.
- **Write `10#` at every use.** Rejected: the next new use would be unguarded. One normalizing line also covers non-arithmetic uses such as `jq --argjson`.
- **Extend `bin/check-shell-portability`.** Rejected: that gate covers BSD and GNU differences, and this bug happens on every platform.

## Consequences

False positives the gate accepts:

- An outside value that is in practice an epoch is reported. The fix is one `10#` line that changes nothing for a value with no leading zero.
- A positional digit checked in one function marks `$1` as checked in the whole file. Use `10#$1` or the marker.

False negatives the gate accepts:

- A value read from a file counts as computed by the script.
- A check in one file and a use in another.
- A normalization placed after the use.
- A normalizing line for a name clears that name for the whole file, including other functions.
- Arithmetic spread over several lines, array subscripts `${a[V]}`, substring offsets `${s:V}`, and `declare -i`.
- A function chain deeper than one call, and calls through wrappers such as `timeout 5 f`.
- `run:` blocks in `.github/workflows/*.yml`, which are not scanned.

## Corpus

The list below is the gate's output on the tree before any fix. No line got an `octal-ok` marker and no file is skipped.

- **A** means a `V=$((10#$V))` line after the digit check.
- **B** means `10#` written at the use, with the stored value left as it was. A positional parameter needs this form.
- **C** means no edit at that line. The script computes the value itself, or the reader function already normalized it. The gate flagged it because another part of the file checks the same name, and the normalizing line there cleared both.

```text
bin/alert-fix:511: AF_ARG reaches bash arithmetic without 10# (validated as digits, so 010 reads as octal 8) => A
bin/bug-pipeline-tick:1330: n reaches bash arithmetic without 10# (validated as digits, so 010 reads as octal 8) => C
bin/bug-pipeline-tick:1431: n reaches bash arithmetic without 10# (validated as digits, so 010 reads as octal 8) => C
bin/bug-pipeline-tick:1434: n reaches bash arithmetic without 10# (validated as digits, so 010 reads as octal 8) => C
bin/burndown-loop:342: 1 reaches bash arithmetic without 10# (validated as digits, so 010 reads as octal 8) => B
bin/burndown-loop:368: 1 reaches bash arithmetic without 10# (validated as digits, so 010 reads as octal 8) => B
bin/dev-inbox:158: 1 reaches bash arithmetic without 10# (validated as digits, so 010 reads as octal 8) => B
bin/dm-volume:40: DAYS reaches bash arithmetic without 10# (validated as digits, so 010 reads as octal 8) => A
bin/fleet-status:414: max reaches bash arithmetic without 10# (validated as digits, so 010 reads as octal 8) => C
bin/fleet-status:1083: max reaches bash arithmetic without 10# (validated as digits, so 010 reads as octal 8) => A
bin/fleet-status:1524: cols reaches bash arithmetic without 10# (validated as digits, so 010 reads as octal 8) => B
bin/fleet-status:1526: cols reaches bash arithmetic without 10# (validated as digits, so 010 reads as octal 8) => B
bin/fleet-status:1671: epoch reaches bash arithmetic without 10# (validated as digits, so 010 reads as octal 8) => A
bin/fleet-status:1721: resets reaches bash arithmetic without 10# (validated as digits, so 010 reads as octal 8) => B
bin/fleet-status:1728: paused_at reaches bash arithmetic without 10# (validated as digits, so 010 reads as octal 8) => B
bin/fleet-status:1783: paused_at reaches bash arithmetic without 10# (validated as digits, so 010 reads as octal 8) => B
bin/fleet-status:1881: max reaches bash arithmetic without 10# (validated as digits, so 010 reads as octal 8) => C
bin/fleet-status:1882: max reaches bash arithmetic without 10# (validated as digits, so 010 reads as octal 8) => C
bin/jsb-parity-watch:231: NOW reaches bash arithmetic without 10# (validated as digits, so 010 reads as octal 8) => A
bin/jsb-parity-watch:323: NOW reaches bash arithmetic without 10# (validated as digits, so 010 reads as octal 8) => A
bin/jsb-parity-watch:327: NOW reaches bash arithmetic without 10# (validated as digits, so 010 reads as octal 8) => A
bin/jsb-parity-watch:708: fired reaches bash arithmetic without 10# (validated as digits, so 010 reads as octal 8) => B
bin/jsb-parity-watch:708: NOW reaches bash arithmetic without 10# (validated as digits, so 010 reads as octal 8) => A
bin/jsb-parity-watch:768: NOW reaches bash arithmetic without 10# (validated as digits, so 010 reads as octal 8) => A
bin/jsb-parity-watch:769: NOW reaches bash arithmetic without 10# (validated as digits, so 010 reads as octal 8) => A
bin/jsb-parity-watch:822: attempt reaches bash arithmetic without 10# (validated as digits, so 010 reads as octal 8) => A
bin/jsb-parity-watch:1214: NOW reaches bash arithmetic without 10# (validated as digits, so 010 reads as octal 8) => A
bin/jsb-parity-watch:1224: NOW reaches bash arithmetic without 10# (validated as digits, so 010 reads as octal 8) => A
bin/jsb-parity-watch:1225: NOW reaches bash arithmetic without 10# (validated as digits, so 010 reads as octal 8) => A
bin/lib/burndown.sh:1889: now reaches bash arithmetic without 10# (validated as digits, so 010 reads as octal 8) => A
bin/lib/gh-retry.sh:172: IBL5_GH_RL_DEADLINE reaches bash arithmetic without 10# (validated as digits, so 010 reads as octal 8) => B
bin/lib/headless-elapsed-hook.sh:37: START reaches bash arithmetic without 10# (validated as digits, so 010 reads as octal 8) => A
bin/lib/headless-elapsed-hook.sh:44: BUDGET reaches bash arithmetic without 10# (validated as digits, so 010 reads as octal 8) => A
bin/lib/human-signoff-classifier.sh:500: tries reaches bash arithmetic without 10# (validated as digits, so 010 reads as octal 8) => A
bin/lib/pr-cycle-watch.sh:473: 2 reaches bash arithmetic without 10# (validated as digits, so 010 reads as octal 8) => B
bin/lib/usage-fetch.sh:153: a reaches bash arithmetic without 10# (validated as digits, so 010 reads as octal 8) => A
bin/lib/usage-fetch.sh:202: at reaches bash arithmetic without 10# (validated as digits, so 010 reads as octal 8) => B
bin/lib/usage-fetch.sh:218: at reaches bash arithmetic without 10# (validated as digits, so 010 reads as octal 8) => B
bin/lib/usage-fetch.sh:239: at reaches bash arithmetic without 10# (validated as digits, so 010 reads as octal 8) => B
bin/lib/usage-fetch.sh:302: s reaches bash arithmetic without 10# (validated as digits, so 010 reads as octal 8) => A
bin/lib/usage-fetch.sh:331: a reaches bash arithmetic without 10# (validated as digits, so 010 reads as octal 8) => C
bin/lib/usage-fetch.sh:386: at reaches bash arithmetic without 10# (validated as digits, so 010 reads as octal 8) => B
bin/lib/usage-gate.sh:312: now reaches bash arithmetic without 10# (validated as digits, so 010 reads as octal 8) => C
bin/lib/usage-gate.sh:433: now reaches bash arithmetic without 10# (validated as digits, so 010 reads as octal 8) => C
bin/lib/usage-gate.sh:586: now reaches bash arithmetic without 10# (validated as digits, so 010 reads as octal 8) => C
bin/pr-refire-after-job:104: cool reaches bash arithmetic without 10# (validated as digits, so 010 reads as octal 8) => A
bin/run-shell-harnesses:55: n reaches bash arithmetic without 10# (validated as digits, so 010 reads as octal 8) => A
bin/sim-recap-tick:1011: timeout_s reaches bash arithmetic without 10# (validated as digits, so 010 reads as octal 8) => A
ibl5/bin/flake-ledger-report:79: THRESHOLD reaches bash arithmetic without 10# (validated as digits, so 010 reads as octal 8) => A
```

## References

- `bin/check-octal-arithmetic`
- `bin/test-check-octal-arithmetic`
- `.github/workflows/tests.yml`

## Addendum 2026-12-26: three shapes from backlog#2354

[backlog#2354](https://github.com/a-jay85/IBL5-backlog/issues/2354) reported two misses and one false report.

- The gate now reads every comparison in a `[[ ]]` test. A comparison after the first one can mark a name as digit-checked. It cannot clear a name on its own. A test joined only by `||` clears a name that it compares with both `*[!0-9]*` and `0*`, because a leading zero then goes the same way as a non-number. That way must leave the code with `exit`, `return`, `continue` or `die`, either after `&&` or in the body of an `if`. A test that only prints a note clears nothing.
- `${2:?msg}` and `${2?msg}` count as outside values, the same as `${2:-x}`. So do `${2:=5}` and `${2=5}`.
- A `case` arm that lists both `*[!0-9]*` and `0*` as whole patterns counts as rejecting a leading zero. A `0*` in its own arm does not count, because that arm may accept the value. For a positional such as `$1`, either form counts only in a file that defines no function and has no `shift` or `set --`. Neither form counts for `OPTARG`, because `getopts` gives it a new value on each pass. Neither form counts for a name that the file sets in two places, such as a `local n` in two functions, because the check covers only one of the values. A default that is a plain number, such as `n=14`, is not a second value.

The reject has to run every time. An exit that sits in an inner block, a subshell, a pipeline or a `&&` or `||` list does not count. A `case` or a test that itself follows `&&` or `||` does not count either. An arm above the reject that a padded value can match, such as `[0-9]*[0-9])`, takes that value first, so the reject arm does not count. An assignment in an `if` or `while` condition counts as a second value.

The gate does not track blocks that span lines. A check inside an `if` or a function that may not run still clears the name.

One false negative comes with the third change. An arm that lists both patterns and then goes on to use the value is treated as a reject.

## Addendum 2026-12-28: heredoc bodies, eval and `#` lines inside a string

Review found three places where bash runs a check that the gate did not read.

- A `$( )` in the body of an unquoted heredoc is code, so a check inside it counts. The rest of the body is text. A name or a quote in that text no longer counts as a call or opens a string.
- `eval '...'` runs its string in the current shell. The gate reads that string in place, so it can mark a name as digit-checked or clear it. An `eval` with more than one word is still not read.
- A line that starts with `#` can close a string that an earlier line opened. The code after the closing quote now counts.

The addendum of 2026-12-26 says that the gate does not track blocks that span lines. That is now true only for blocks that run in the same shell, such as an `if`. A block that spans lines and runs in a subshell is tracked, and a check inside it does not clear a name.

Two scripts accepted `00` where a value of zero makes no sense: `LOGIN_PROBE_TIMEOUT_S` in `bin/lib/login-preflight.sh`, where zero means no time limit, and `--scale` in `bin/lib/plan-exec-mutations`, where it cut each limit to the `--timeout` floor. Both now treat a leading zero as an invalid value.
