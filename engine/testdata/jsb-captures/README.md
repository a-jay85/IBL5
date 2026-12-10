# JSB trace captures

This directory holds raw per-call captures taken from the original JSB binary. A trace-pinned test loads one through `jsbtrace.MustLoad` and checks a ported engine function against it.

## Format

A capture is a file named `<name>.jsonl`. The loader reads only `*.jsonl` files.

Line 1 is a JSON header object with these keys:

- `format`: exactly `"jsb-trace/1"`.
- `source`: `"frida"` or `"x32dbg"`.
- `jsb_build`: a non-empty string naming the JSB build.
- `function`: a non-empty string naming the JSB routine.
- `address`: a string matching `^0x[0-9a-f]+$`.

Every later non-empty line is one record object with the keys `in` and `out`. Each is a JSON object. A capture holds at least one record.

A hook on the original JSB binary produces the file. The Go engine never writes one. See `engine/docs/jsb-trace-capture.md` for the runbook.

## Override

The env var `JSB_TRACE_CAPTURE_DIR` replaces this directory when it is non-empty. Empty means this directory.

A missing capture fails the test. No test skips for an absent file.

## Older copies

Five files end in a jsb-native commit id: `pl-0005-06fe31c.jsonl`, `pl-0010-d322a86.jsonl`, `pl-0025-90b5298.jsonl`, `pl-0027-3c70714.jsonl` and `pl-0028-2ba5afc.jsonl`. Each holds the bytes that an older evidence file under `engine/trace-evidence/` pins. The tests load the plain names, such as `pl-0010.jsonl`. One test also loads an older copy: `TestTracePinnedPl0009Opening` reads `pl-0005-06fe31c.jsonl`, because the re-captured `pl-0005.jsonl` dropped the `caller` field that test sorts records by. `trace_pinned` cannot verify an entry that names an older copy, because the pinned test never loads that file. The copies exist so each recorded sha256 still matches a committed file.

One more older copy ends in an IBL5 commit id: `pl-0032-c36b6a1.jsonl`, the four-game pl-0032 capture from IBL5 commit c36b6a1. The re-captured `pl-0032.jsonl` holds seven games. `TestTracePinnedPl0032LiveDraw` loads both files and needs at least two games in each, so the per-game reset of the shot-variety row stays covered.

`pl-0014-3f0e600.jsonl` is the 59-record pl-0014 capture from IBL5 commit 3f0e600. It holds the only steal roll with a negative roll, which the re-captured `pl-0014.jsonl` lacks. `TestTracePinnedPl0014StealRoll` and `TestTracePinnedPl0014LiveCapOperand` load both files, and the steal-roll test needs a negative roll across them.

`pl-0001-part2.jsonl` is the second half of the pl-0001 capture, which is over the 8 MiB cap as one file. `TestTracePinnedPl0001CompositeCopy` loads both halves.

The seven evidence files that moved to in-repo paths under ADR-0286 are records of merged port branches. Each one names a `test_blob` from an earlier version of its test file, so `trace_pinned` holds every one of them at the test-blob step.

## Review

A capture committed to this directory lands in its own PR. The JSB parity lane arms a `jsb-capture-*` PR on green CI when it changes only flat `.jsonl` files in this directory (ADR-0292). Any other capture PR waits for the owner (Phase 4 condition 5 detection).

The parity loop writes each capture into an IBL5 worktree named `jsb-capture-<row>`, under this directory. The loop's capture PR ships through the parity lane (ADR-0292). The port PR records its evidence only after the capture is on `origin/master`.

Each file is at most 8 MiB (8388608 bytes). `tools/postplan-harness/harness/trace_pinned.py` holds a larger one as `capture-too-large`. `.gitattributes` marks `*.jsonl` here as `binary`, so git stores the bytes as written and keeps them out of review diffs. ADR-0286 records the decision.
