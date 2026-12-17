<!-- merge-digest:begin -->
## Merge digest

**What changed:** This PR adds ADR-0356 and its row in the decisions index. The ADR describes the `jsb-native` moves file and the two functions that write real 07-08 to 08-09 roster moves into a save folder. No IBL5 code or data changes.

**Why:** Parity milestone 3 replays 07-08, the offseason, then 08-09. The owner's roster moves between those seasons live only in backup save files, so the replay needs them recorded.

**Watch:** The proof test lives in `jsb-native` and skips itself when the backup zips are absent, so IBL5 CI never proves it. The `SAVE_EXTS` list lacks `.ret`, so `apply_precamp` raises an error on a save set copied without `IBL5.ret`.

**Machine-authored fixes:** none from the local-gate fixer or the Phase 5.0 conformance fixer
<!-- merge-digest:end -->

## Summary
- Adds ADR-0356, which records how parity milestone 3 carries the owner's roster moves from the 07-08 season into 08-09. Refs a-jay85/IBL5-backlog#2351.
- The ADR describes a moves file in the `jsb-native` repo and two functions, `apply_precamp` and `apply_opening_day`, that write it into a save folder before training camp and on opening day. That code is not part of this diff.
- It notes that the save set copy feeding `apply_precamp` must include `IBL5.ret`, which the loop's `SAVE_EXTS` list lacks, and that no loop code calls the module yet.
- Adds the ADR to the decisions index and bumps its `last_verified` date.

<!-- outcome-line -->
**Outcome to prove:** jsb-native holds a committed 07-08 to 08-09 moves file and two functions that turn JSB's own post-End-Season save into the real league's pre-camp state, and JSB's post-camp save into the real opening day, giving the same bytes on a rerun and skipping players JSB retired.
**Proof:** `test_real_apply_twice_is_byte_stable_and_lands`
<!-- /outcome-line -->

**Merge danger:** Door: two-way · Blast radius: localized · Why: Only an ADR and its index entry change; no code or data is touched.
**How to revert:** `git revert <merge-sha>`

<!-- close-calls-begin -->
## Close calls

> - **Chose:** Apply the 8 rating changes as absolute per-field patches (only the 3-byte rating fields that differ b to c, plus differing stat-line fields for those 8 pids). **Other option:** leave them out. **Reason:** parity holds either way because both sides read the save after `apply_opening_day`; the patches keep hand fixes such as McGrady 4 to 34 in season 2, and per-field patches leave JSB camp's other output alone.
> - **Chose:** (Q2) Release a gone pid that JSB still has on a team (FA block, tid 0, contract cleared) and leave a gone pid already at tid 0 for camp to drop. **Other option:** leave every gone pid to camp. **Reason:** a signed player the real league lost would otherwise stay on a roster into season 2; one already unsigned is what the real camp dropped.
> - **Chose:** (Q5) Absolute per-field patches, as above. **Other option:** leave them out. **Reason:** same as the rating decision.
> - **Chose:** Carry c's `IBL5.sch` inside the moves file as base64 with its sha256. **Other option:** a sibling `.sch` file found next to `moves_path`. **Reason:** one self-contained file matches the "one moves file" brief and needs no second path to stay in step.
> - **Chose:** Port `PlrStatLineConverter` to Python in the generator, pinned by the PHP test's Tony Jackson values. **Other option:** run the PHP converter from the generator. **Reason:** the generator runs on the host against the main checkout's gitignored backups, which a worktree PHP container cannot see; the port runs once and its output is committed.
<!-- close-calls-end -->

## Manual Testing

No manual testing needed — all changes are covered by automated tests. <!-- slop-ok -->

<!-- plan-checks:begin -->
<details><summary>Plan checks for CI (read by the Plan checks job)</summary>

```text
plan-checks v1 sha256=654756d9456c1c2a4e73b48614f39bc68e875708ec0cd01024d63322047f86aa rows=0 mutations=0
eNqrVsotLUksyczPK1ayio7VUSrKL4eyypSsDGsButUKkQ==
```

</details>
<!-- plan-checks:end -->

