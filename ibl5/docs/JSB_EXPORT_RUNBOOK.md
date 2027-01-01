---
description: Commissioner runbook for replacing IBL5.plr, IBL5.plb, and IBL5.trn with the site export, the offseason export (.plr and .lge), and the JSB format findings behind it.
last_verified: 2026-12-22
---

# JSB Export Runbook

The site export writes `IBL5_export.plr`, `IBL5_export.plb`, and `IBL5_export.trn`. The first two carry the GMs' depth charts and the trades the site recorded. The third is JSB's own transaction log with the site's trades added. The commissioner copies all three over `IBL5.plr`, `IBL5.plb`, and `IBL5.trn` in the JSB league folder. JSB then loads the charts directly, so nobody enters trades in JSB or runs Game Plan > Import All.

Format background lives in [JSB_FILE_FORMATS.md](JSB_FILE_FORMATS.md) (`ibl5/docs/JSB_FILE_FORMATS.md`) and [the JsbParser README](../classes/JsbParser/README.md) (`ibl5/classes/JsbParser/README.md`).

## When to use it

Run the export after the site has processed the trades and the GMs have submitted their depth charts. Run it before the next sim.

## Steps

1. Log in to the site as an admin and open `/ibl5/scripts/jsbExport.php`. Click Run Export.
2. Read the PLR, PLB, and TRN sections. Each lists its source file and its messages, and PLR and PLB add a change table. A WARNING line in PLR or PLB means a traded player found no empty slot on his new team. Fix that roster in JSB by hand before you sim. A WARNING line in TRN names a trade the export left out of the log. JSB's rosters do not read the log, so the sim still runs. Enter that trade in JSB by hand only if you want it in JSB's log.
3. Download `IBL5_export.plr`, `IBL5_export.plb`, and `IBL5_export.trn` from the site's `ibl5/` folder.
4. Close JSB. Back up `C:\JSB\IBL5.plr`, `C:\JSB\IBL5.plb`, and `C:\JSB\IBL5.trn`.
5. Rename the exports to `IBL5.plr`, `IBL5.plb`, and `IBL5.trn` and copy them into `C:\JSB\`.
6. Empty `C:\JSB\IBL5\imp\`, so Game Plan cannot import an old chart.
7. Open IBL5 in JSB. Check both rosters of every trade, then sim.

## What changes

The commissioner no longer enters trades in JSB. Game Plan > Import All is not needed when the export is used, because the depth and minutes are already in the files. The export writes `IBL5.plr`, `IBL5.plb`, and `IBL5.trn`. Every other league file stays JSB's own. The .trn export starts from JSB's own `IBL5.trn` and keeps every record in it byte-identical. It appends the site's trades for the season that the file does not hold yet, and raises the header count. Each new record carries the day after the last sim as its date. The export matches trades on season and items, in any order. It skips a site trade only when the file holds at least as many matching records as the site has matching trades. So running it twice adds nothing the second time, and a player traded to the same team twice in one season gets both trades. The 2026-11-16 VM acceptance run passed. A 2026-11-17 VM run settled F7 and F8 below.

## Offseason export

Run this after free agency closes. It is separate from the in-season export above.

1. Load the after-season save in JSB. Click Progress, End Season, then Yes, and close Season Awards. JSB writes the save, and the title changes to Begin Rookie Draft. End Season ages every player and rolls the career and history files.
2. Upload that save to the season's backup folder as the newest archive. Do not run the sim updater on it, because that would put next season's ages and ratings on the site early. The export stops and writes no file when the newest archive is from before End Season.
3. Log in as an admin, open `/ibl5/scripts/jsbExport.php`, and click Run Offseason Export.
4. Copy `IBL5_export.plr` and `IBL5_export.lge` over the league's `IBL5.plr` and `IBL5.lge` in JSB. Try the test VM first (A-Jay@192.168.64.3). Never use .2.
5. In JSB run Progress, then Camp, then Finalize Team Rosters, then Hall of Fame Selections, then End Training Camp. Then Cancel the Auto Scheduler.
6. Do not run `ibl5/scripts/plrAdvanceYearsOfExperience.php`, `ibl5/scripts/plrAdvanceBirdYears.php`, or `ibl5/scripts/plrDropUnsignedFreeAgentsToWaivers.php`. Camp already adds the experience year, adds the Bird year, and drops unsigned players to tid 0. Running a script as well counts the step twice.

The offseason export writes:

- New rows for rookies, each with a Calculate Stats line.
- New free agent rows for the draft-class players nobody drafted. In 2008 that was 13 of 67. Do not also add them in JSB by hand, or JSB holds each one twice.
- The free agent moves.
- The 5 `.lge` bytes that gate Camp.

The export writes undrafted players only when the draft is finished. It prints one of these warnings and writes none of them otherwise:

- `the draft has open picks`: finish the draft on the site, then run the export again.
- `no draft-class player is marked drafted`: the draft class on the site does not show who was picked. This happens after someone uploads the draft class again. Restore the drafted marks, then run the export again.

The export also skips an undrafted player whose name matches a player already on the site or in the file. For a match in the file it prints a warning with the name. For a match on the site it prints `undrafted prospect <name> got no .plr row because a player already has that name`. If they are two people, add the prospect in JSB by hand. It prints no warning when the name is on one draft-class row only and the player has the same ratings, age and position, because that is the same person. Also check the count in `Undrafted draft-class players written as free agents`.

Known approximations:

- The personality digits and the Phase 1 `varying_offsets.txt` bytes are copied from Tony Jackson's template row.
- PLB is skipped.
- The offseason checklist links to the export page. It cannot tell whether JSB took the files, so the step shows no status.

## Pre-FA snapshot

When an admin sets the phase to Free Agency on the League Control Panel, the site copies every player's team, ordinal and contract into `ibl_plr_snapshots` as phase `offseason-prefa`. The site keeps the first copy of each season. A later click on Free Agency leaves it as it is.

The offseason export reads that copy to write each player's previous team the way JSB does. When the season has no copy, the export stops with an error and writes no file. No site page rebuilds the copy after FA signings start, so set the phase before any signing.

Run the JSB export before Set Waivers To Free Agents. That action sets a waived player's teamid to 0, and the export needs the team to keep JSB's contract owner. The export prints one warning for each player it finds in that state.

The export copies these JSB rules. Byte offsets: cy 290-291, cyt 292-293, salaries 298-321, prev 335-336. Evidence files: s03 is the pre-FA save and a04 is the JSB result.

| Rule | JSB behavior | Evidence |
|------|--------------|----------|
| R1 | prev = -1 when the 03 contract is in its last year (cyt > 0, cy >= cyt), else the 03 team index (team - 1, or -1 at ordinal > 960) | 647/647 rows |
| R2 | cyt = last year with a nonzero salary | 16,065/16,065 non-blank rows over 44 files |
| R3 | cy 0 and cyt 0 stay; cyt > 0 and cy >= cyt clear; else cy + 1 | 477/477 rows; pid 183 went from cy 6, cyt 0 to cy 7 |
| R4 | a released player with no salary in any year ends at cy 1, cyt 0 | pids 31, 46, 54, 215, 280, 2055 (6/6) |
| R5 | a released player keeps his team as contract owner and sits at ordinal >= 961; a release with salary keeps the contract | 83 rows exact both ways |

The export treats a player as released by the site when his ordinal is above 960, his droptime is above 0 and his FA signing flag is 0. A waiver claim writes ordinal 800 and an FA signing writes no ordinal, so neither counts.

Only drops from this season count. Only a waiver claim clears droptime, so a player dropped in an earlier season still carries his old droptime. The export compares droptime with the season's start, which is the time of the first player snapshot the updater wrote for this season (the pre-FA snapshot does not count). Both are real clock times. If the season has no snapshot yet, the export counts every drop on record and prints a warning.

## Teams without a site chart

A team counts as charted when any of its players has minutes or a depth slot set on the site. Only values the current team's GM wrote count. A traded or signed player keeps the old team's values until the new GM submits a chart, and until then that player cannot make the new team charted. A player on waivers (ordinal above 960) never counts toward charting, even for the team that waived him. Waiving a player clears his chart author, so a player the same team signs back stays unsubmitted until that GM submits again. When the new team is charted anyway, the export writes the player with depth 0, 0 minutes and able to play. On a team that never charted, the player's relocated JSB bytes pass through unchanged. For a team with no chart, the export leaves its depth, active flag, and .plb bytes exactly as JSB last wrote them.

## Fallback

The per-team depth chart .txt files still work as before. `DepthChartProcessor::generateCsvContent` builds them, and Game Plan > Import All reads them. Use them whenever the export page shows an ERROR line or JSB rejects the files. Restore the backups from step 4 first.

## Research findings (2026-11-16)

I measured these on the real saves `08-09_19_reg-sim08.zip` (before the Grizzlies-Lakers trade) and `08-09_20_reg-sim09.zip` (after JSB applied it). The 2026-11-16 VM acceptance run passed every step. On 2026-11-17 I drove the same trade in the JSB GUI on the VM and logged every file JSB opened, read, and wrote. That run settled F7 and F8.

- **F1.** The .plr file is CRLF-separated. Line 0 is a 607-char header, and the record for ordinal N sits at line index N. Ordinals 1-1440 are player slots, followed by 164 other lines and a trailing empty segment. Every empty slot is a full 607-char line whose pid field (offset 38, width 6) trims to 0. Empty lines are not all identical: sim08 has 21 distinct empty-line bodies after the ordinal field, though neighbours in one team block match (583 and 584 are identical). The relocator finds lines by reading the ordinal field and treats pid 0 as empty.
- **F2.** JSB does not leave a hole when a player leaves. It re-packs the whole team block. After the trade Marcus Camby moved 579 to 580, Ricky Davis 610 to 605, Bruno Fernando 611 to 609, and Gani Lawal 613 to 612. No block in either save has an empty slot before a filled slot. So sim09 has no vacated slot to compare against, and the slots 582, 605, 608 hold shifted players. The export keeps the plan's swap rule: a vacated slot takes the target empty line's bytes with the vacated ordinal. This leaves holes JSB itself never writes. The 2026-11-16 VM run showed JSB accepts them: after the Turner and Martin trade it loaded the export, listed Lakers rows 605 and 608 as blank, and simmed a day.
- **F3.** For Turner, Martin, Kagami and Pittman, JSB set teamid, contractOwnedBy and currentTeamIndex (new tid minus 1) for the new team. previousTeamIndex kept its sim08 value (Turner 20, Kagami 19). Each mover's sim08 previousTeamIndex already equalled old tid minus 1, so keeping the old value and writing old tid minus 1 give the same bytes. The sample cannot separate the two rules (undetermined, default kept: `PlrTradeRelocator` restores the old previousTeamIndex).
- **F4.** The .plb file is exactly 160,000 bytes. It has 32 team lines of 360 chars, then 33 empty CRLF lines, then a final segment of 148,350 spaces with no trailing CRLF. Line index t holds team t+1, and slot k maps to ordinal t*30+k+1. Values are space-padded (`%2d`), so a 1 reads as a space and a 1. Slot values travel with the player: Turner 40 minutes at Lakers slot 7 then Grizzlies slot 8, Kagami 20, Pittman 1. In sim09 team-line 19 slot 11 (ordinal 582) holds Tremont Waters' value of 1, carried from his old slot 581. Team-line 20 slots 4 and 7 (605, 608) hold the shifted Davis and Biedrins values. The writer touches only line indices 0-31.
- **F5.** The rule "ascending source ordinal, first pid-0 slot of the target block, vacate at once" puts Martin at 575 (matches JSB), Turner at 582 (JSB: 579), Kagami at 614 (JSB: 611), and Pittman at 615 (JSB: 613). JSB re-sorts the block, so no rule that moves only the traded players can match sim09 exactly. The default stays. The real-save test asserts each block's pid set, the movers' team fields, and the unmoved players' ordinals.
- **F6.** No repo code writes `ibl5/IBL5.plr` (example) or `ibl5/IBL5.plb` (example) per sim. `ibl5/classes/Updater/JsbSourceResolver.php` reads `IBL5.<ext>` from the newest `backups/<season>/` archive and falls back to the disk file. The export page sources both inputs through it.
- **F7.** A trade in the JSB GUI changes three files: IBL5.plr, IBL5.plb, and IBL5.trn. I loaded the stock sim08 save and traded Kagami and Pittman to the Lakers for Turner and Martin. Both teams accepted. JSB wrote nothing to disk at Attempt Trade, at OK, or at its "save the player transactions?" prompt. The trade lived in memory until Setup League > Save IBL5. That save rewrote 12 files (.arf, .bud, .dub, .frn, .fro, .lge, .own, .plb, .plr, .rcb, .sch, .trn), and only .plr, .plb, and .trn changed content. The other nine came back byte-identical. JSB's .plb matched sim09 on every changed byte. Of the 526 .plr lines JSB changed, 471 match sim09 exactly; sim09 also holds a simmed day. The export writes all three. F8 covers how it treats .trn.
- **F8.** JSB reads IBL5.trn on load, but the rosters do not depend on it. IBL5.trn is JSB's transaction log: a 16-byte header with a record count, then 128-byte records. Injuries are type 1 and trades are type 2. At load JSB read 9,872 bytes of it, the header plus all 77 sim08 records. On Save it kept those 77 records byte-identical and appended two type-20 records for the trade, which match sim09's records except the date. I then loaded the league with IBL5.trn deleted, and again with 64,000 bytes of junk in it. Both loaded with no error dialog and built the Grizzlies roster from .plr. With the file deleted, JSB wrote a new blank IBL5.trn. I found no JSB screen that shows these records. The owner decided on 2026-11-17 that site trades should still reach JSB's own log. So `IBL5_export.trn` is JSB's IBL5.trn with the site's trades appended in the layout JSB writes. JSB writes one record per team that gives something up. Players come first, then draft picks, at most five items per record. A pick item holds the draft year, the round, and the team whose pick it is. The export's records for the Kagami trade match sim09's records 80 and 81 byte for byte when dated Jan 5. That date is the day JSB simmed in sim09; the VM save stamped Jan 4. Those two sim09 records also hold a 2009 first-round pick of the Grizzlies, which the VM trade left out.
