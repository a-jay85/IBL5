---
description: Parses and writes the JSB simulation engine's .plr fixed-width player-record files.
last_verified: 2026-12-09
---

# PlrParser

Parses and reconstructs the JSB simulation engine's `.plr` format, which holds 607-byte fixed-width records describing every player's accumulated stats and ratings. `PlrParserService` runs a two-pass import: the first pass calculates a league-wide foul baseline, and the second upserts each player record into the database. `PlrLineParser` handles a single record using documented byte offsets. `PlrReconstructionService` goes the other way. It rebuilds a missing `.plr` snapshot using `ibl_box_scores` as the source of truth. `PlrExportService` patches changed team, contract and depth-chart fields from the database into an existing `.plr` file before the next engine run. It also moves a traded player's record into the new team's slot block, and the file keeps its size.

| Class | Role |
|---|---|
| `PlrParserService` | Two-pass import orchestrator; upserts parsed records |
| `SnapshotPriorSeasonCopyGuard` | Refuses a Snapshot-mode archive whose played rows repeat the same players' prior-season lines (the match migration 224 uses) |
| `PlrLineParser` | Pure parser for a single 607-byte record |
| `PlrReconstructionService` | Reconstructs `.plr` files from database state |
| `PlrExportService` | Writes changed DB player fields into an existing `.plr` (read-modify-write) |
| `PlrBoxScoreRepository` | Box score data access for reconstruction |
| `PlrFileWriter` | Writes serialized `.plr` output to disk |
| `PlrFieldSerializer` | Serializes individual fields to fixed-width format |
| `PlrSimDateInferrer` | Infers a file's sim date by matching a player's season totals against box scores |
