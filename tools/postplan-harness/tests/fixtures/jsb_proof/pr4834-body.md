<!-- merge-digest:begin -->
## Merge digest

**What changed:** ADR-0354 gains an addendum for the jsb-native offseason recorder. It documents the output folder, the `record_phase` entry point, the exit codes, the retry rules and the VM baseline copy. No IBL5 code changes, and GMs will notice nothing.

**Why:** The commissioner's go-live loop must run JSB End Season or Camp without a click. Other milestone 3 work needs a fixed agreement for the saves and draws it gets back.

**Watch:** The recorder code and its proof test live in jsb-native, so IBL5 checks do not cover them. The recorder returns code 7 while the test VM lacks its baseline copy.

**Machine-authored fixes:** none from the local-gate fixer or the Phase 5.0 conformance fixer
<!-- merge-digest:end -->

## Summary
- Adds an addendum to ADR-0354 for the jsb-native recorder that runs JSB End Season or Training Camp and saves the random draws. Other milestone 3 work reads its output and calls it, so the addendum writes that agreement down. This PR changes only the ADR.
- Describes the output folder layout (Contract B), the `record_phase` entry point, the exit codes and which failures are tried again.
- Describes how each attempt restores the VM's live folder, the clean baseline copy the recorder needs before its first run, and the files End Season starts from.
- Notes that the milestone 1 and 2 staged files did not change, and records the results of the probe run on the test VM.
- Updates the ADR's `last_verified` date.

<!-- outcome-line -->
**Outcome to prove:** the commissioner's go-live loop can run JSB End Season or Camp from a season save and get back the saves before and after plus every random draw, with no click by a person.
**Proof:** `cd /Users/ajaynicolas/GitHub/IBL5-worktrees/jsb-m3-offseason-record/jsb-native && python3 -m pytest tools/parity_loop/tests/test_offseason_record.py -q -k test_happy_path_writes_contract_b`
<!-- /outcome-line -->

**Merge danger:** Door: two-way · Blast radius: localized · Why: Only an ADR markdown file changes, so no running code is affected.
**How to revert:** `git revert <merge-sha>`

<!-- close-calls-begin -->
## Close calls

> - **Chose:** `attempts=2` by default. **Other option:** 3 attempts. **Reason:** a second identical failure after a clean restore points at code or JSB behavior the loop's fixer owns, and each attempt costs minutes on the VM.
> - **Chose:** tests inject Python fakes for `run` and `copy`. **Other option:** drive the shell fakes in `tests/fakes/ssh` and `tests/fakes/scp`. **Reason:** the crash and restore cases need a VM state machine (live folder contents per attempt), which a Python fake holds directly.
> - **Chose:** commit the probe's Contract B output under `parity/offseason-probe/`. **Other option:** keep it in `/tmp`. **Reason:** the repo already commits recordings, and sibling plan 4 gets a real fixture for its replay command.
> - **Chose:** the probe's camp pre save sets only `.lge` bytes 12002 and 12004 and logs the other three. **Other option:** write all five camp-report bytes. **Reason:** recent saves already carry both flags as 1, and the year is read before anything is written.
> - **Chose:** the pre copy on the VM is named by a hash of all 13 save files. **Other option:** hash only `IBL5.plr` and `IBL5.lge`, as Phase 4 step 2 says. **Reason:** two saves can share those two files and differ in `.sco`, and the old name would then reuse the wrong copy.
> - **Chose:** the saves after the phase are pulled inside each attempt. **Other option:** pull them once after the last attempt, as Phase 4 step 5 says. **Reason:** one failed scp would throw away a finished recording, and the code table says 13 is tried again.
<!-- close-calls-end -->

## Manual Testing

No manual testing needed — all changes are covered by automated tests. <!-- slop-ok -->

<!-- plan-checks:begin -->
<details><summary>Plan checks for CI (read by the Plan checks job)</summary>

```text
plan-checks v1 sha256=5d8ac417af3944ada8bca0b44b59f2a8c250d8c2b75ef614ab65025be0bd2330 rows=1 mutations=0
eNptjTEKwzAQBL8itnBlEZxSkJcYF8r5SESsu6CT48L475GrNOmWWYbZkdcaa1IxhHHqUXQ71w7K
MwLuSS70ZHr5Wcmc95aE+KYlPdqTo1UujYp6q3FhYTPXde6nvYsa//fQQ9bcItcBR0t/EIbjC1Jm
MRI=
```

</details>
<!-- plan-checks:end -->

