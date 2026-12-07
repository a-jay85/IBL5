# Plan-fidelity eval corpus

`corpus.json` holds paired cases for `harness.fidelity_eval`. Each PR gives two cases.

- `pr<N>-clean` replays the merged diff. The reviewer should pass it.
- `pr<N>-omit` replays the same diff with one planned file left out. The reviewer should answer NOT READY.

Each `pr<N>/` directory holds `plan.txt`, the plan snapshot the saved review saw, and `pr-body.txt`, the PR body as GitHub showed it at mining time. They use `.txt` because they are verbatim copies and git ignores files named `pr-body.md`. `mine` never edits them. It skips a PR whose plan or body holds a decompile token, because `bin/check-engine-freeze` bans those outside `engine/` and `jsb-native/`.

## Selection rule

The miner reads saved fidelity packets under `tools/postplan-harness/out/`, newest run first. It keeps up to 6 PRs. A PR is kept when all of these hold.

- The saved review said READY or READY WITH NOTES.
- The PR merged between 2026-10-01 and 7 days before the mining run, without the `needs-a-human` label.
- The saved diff is at most 40,000 characters and has the same patch id as the merged diff.
- The plan and the PR body pass the token and email screen.
- Neither the plan nor the PR body holds a decompile token.
- At least two files the plan marks as must-appear are in the diff.
- One of those files can be left out. It is named in the plan, it is not a test path, and it is not part of the reviewer surface.
- No follow-up fix touched those files within 14 days.

## Regenerate

```bash
cd tools/postplan-harness
python3 -m harness.fidelity_eval mine --write
python3 -m harness.fidelity_eval validate
```

A maintainer adds cases only through `mine --write`. Hand edits to a snapshot would break the link between a case and the packet it came from. The pr4212, pr4215 and pr4223 pairs were removed by hand, because their snapshots had been rewritten.
