---
description: The jsb-native offseason moves file records 07-08 to 08-09 roster changes, and apply_precamp and apply_opening_day write them into a save folder.
last_verified: 2026-12-16
---

# ADR-0356: JSB offseason moves file and apply tool

**Status:** Accepted
**Date:** 2026-12-16
**Deciders:** repo owner

## Context

Parity milestone 3 replays the 07-08 season, then the offseason, then 08-09. The owner's roster moves between those two seasons live only in backup save files. No backup holds the league at the point before training camp. The `08-09_01_preseason` backup already contains the camp results.

## Decision

The `jsb-native` repo holds a moves file at `tools/parity_loop/offseason_moves_0708_0809.json`, schema version 1. The file stores absolute values keyed by player id, plus the sha256 of each input backup. Two functions write it into a save folder.

`apply_precamp(saveset_dir, moves_path)` requires `IBL5.ret` in that folder. It writes team, bird rights, contract and bytes 331-336 for every listed player. It inserts the 64 rookies with rows that carry no camp results. It releases rostered players who are gone in 08-09, and it sets five bytes in the `.lge` league file.

`apply_opening_day(saveset_dir, moves_path)` writes the 7 team moves and the bird and contract changes. It applies the rating fixes for 8 players, and stat-line fixes for 7 of those 8. It installs the real 08-09 `.sch` schedule, which the moves file carries. It also moves 2 players the real league released before opening day into the free-agent rows. Those rows keep the old team id, as JSB leaves them.

Both functions skip a player that JSB retired or removed. Neither one writes sim settings. For every player except the 64 rookies, neither one writes experience, age, position or depth chart. `apply_precamp` writes each rookie's whole row, so it does set those fields for rookies. All other save files stay as they were.

## Consequences

- The copy of the save set that feeds `apply_precamp` must include `IBL5.ret`. The loop's `SAVE_EXTS` list lacks that extension.
- No loop code calls the module yet.
- Search the code for `apply_precamp`, `apply_opening_day`, `missing IBL5.ret`, `lge byte mismatch` and `no empty slot`.

## References

- [ADR-0354: JSB parity milestone 2 segments](0354-jsb-parity-m2-segments.md)
- [backlog#2351](https://github.com/a-jay85/IBL5-backlog/issues/2351)
