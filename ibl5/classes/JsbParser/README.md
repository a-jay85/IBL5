---
description: Parse and write JSB simulation engine file formats for import/export between the DB and the engine.
last_verified: 2026-12-09
---

# JsbParser

Handles all file I/O between IBL5's database and the JSB simulation engine. On import, `JsbImportService` orchestrates ingestion of all JSB file types produced after a sim run. Each `*FileParser` reads a specific format (`.asw`, `.awa`, `.car`, `.dra`, `.his`, `.hof`, `.plb`, `.rcb`, `.ret`, `.sch`, `.sco`, `.trn`), and the corresponding class in `Importers/` persists the parsed data. On export, `JsbExportService` appends the site's completed trades to JSB's own `.trn` as input for the next engine run. The `.plr` export lives in `PlrParser\PlrExportService`. `PlayerIdResolver` maps JSB player identifiers to database PIDs; `ScoFileWriter` and `TrnFileWriter` serialize DB state back to the engine's text formats.

| Class | Role |
|---|---|
| `JsbImportService` | Orchestrates post-sim import of all JSB file types |
| `JsbExportService` | Appends the site's trades to JSB's own `.trn` and skips trades it already holds |
| `*FileParser` classes | Parse individual JSB file formats |
| `Importers/` | Persist parsed data to the database |
| `PlayerIdResolver` | Maps JSB player IDs to database PIDs |
| `ScoFileWriter` / `TrnFileWriter` | Serialize DB state to engine file formats |

The offseason export uses three classes outside this directory. `PlrParser\PlrNewRowWriter` builds new rookie rows in `.plr`, `PlrParser\PlrStatLineConverter` ports JSB's Calculate Stats button for those rows, and `LeagueConfig\LgeFileWriter` writes the 5 `.lge` bytes that gate training camp. See [the export runbook](../../docs/JSB_EXPORT_RUNBOOK.md) (`ibl5/docs/JSB_EXPORT_RUNBOOK.md`).
