<?php

declare(strict_types=1);

namespace JsbParser\Contracts;

/**
 * Interface for database operations related to JSB file imports.
 */
interface JsbImportRepositoryInterface
{
    /**
     * Upsert a transaction record from .trn data.
     *
     * @param array{season_year: int, transaction_month: int, transaction_day: int, transaction_type: int, pid: int, player_name: string|null, from_teamid: int, to_teamid: int, injury_games_missed: int|null, injury_description: string|null, trade_group_id: int|null, is_draft_pick: int, draft_pick_year: int|null, source_file: string|null} $record
     * @return int Affected rows (1=inserted, 2=updated, 0=unchanged)
     */
    public function upsertTransaction(array $record): int;

    /**
     * Upsert a history record from .his data.
     *
     * @param array{season_year: int, team_name: string, teamid: int|null, wins: int, losses: int, made_playoffs: int, playoff_result: string|null, playoff_round_reached: string|null, won_championship: int, source_file: string|null} $record
     * @return int Affected rows (1=inserted, 2=updated, 0=unchanged)
     */
    public function upsertHistoryRecord(array $record): int;

    /**
     * Upsert an All-Star roster entry from .asw data.
     *
     * @param array{season_year: int, event_type: string, roster_slot: int, pid: int|null, player_name: string|null} $record
     * @return int Affected rows (1=inserted, 2=updated, 0=unchanged)
     */
    public function upsertAllStarRoster(array $record): int;

    /**
     * Upsert an All-Star contest score from .asw data.
     *
     * @param array{season_year: int, contest_type: string, round: int, participant_slot: int, pid: int|null, score: int} $record
     * @return int Affected rows (1=inserted, 2=updated, 0=unchanged)
     */
    public function upsertAllStarScore(array $record): int;

    /**
     * Return another season whose six stored All-Star roster lists equal $rosters, or null.
     *
     * @param array<string, list<int>> $rosters event_type => pids in slot order
     */
    public function findOtherSeasonWithIdenticalRosters(int $seasonYear, array $rosters): ?int;

    /**
     * Conference ('Eastern'|'Western') of the player's team that season, or null when unmapped.
     */
    public function findAllStarConference(int $pid, int $seasonYear): ?string;

    /**
     * Give a player an award unless he already holds it or its family sibling.
     *
     * @param int|null $pid The winner. Null falls back to matching rows by name.
     * @param bool $nameIsShared True when another player of the same name was in the same event
     * @return int 1 inserted, 2 took over a row stored with no pid, 0 skipped
     */
    public function insertAwardUnlessFamilyExists(int $year, string $award, string $name, string $siblingAward, ?int $pid = null, bool $nameIsShared = false): int;

    /**
     * Upsert an award row into `ibl_awards` from bulk import.
     *
     * @param int $year Season ending year
     * @param string $award Award name (e.g., "Scoring Leader (1st)")
     * @param string $name Player name
     * @param int|null $pid The winner's pid, null to look the name up, or 0 when he is not on
     *     the site (no name lookup)
     * @return int Affected rows (1=inserted, 2=updated, 0=unchanged)
     */
    public function upsertAward(int $year, string $award, string $name, ?int $pid = null): int;

    /**
     * Resolve a team name to a database teamid.
     *
     * @param string $teamName Team name from .car/.his files
     * @return int|null Database teamid, or null if not found
     */
    public function resolveTeamIdByName(string $teamName): ?int;

    /**
     * Replace ALL alltime records with the given set, atomically.
     *
     * @param list<array{scope: string, teamid: int, record_type: string, stat_category: string, ranking: int, player_name: string, car_block_id: int, pid: int|null, stat_value: float, stat_raw: int, team_of_record: int|null, season_year: int|null, career_total: int|null, source_file: string|null}> $records
     * @return int Number of rows inserted
     */
    public function replaceRcbAlltimeRecords(array $records): int;

    /**
     * Replace all season records for a given season_year, atomically.
     *
     * @param list<array{season_year: int, scope: string, teamid: int, context: string, stat_category: string, ranking: int, player_name: string, player_position: string|null, car_block_id: int, pid: int|null, stat_value: int, record_season_year: int, source_file: string|null}> $records
     * @return int Number of rows inserted
     */
    public function replaceRcbSeasonRecords(int $seasonYear, array $records): int;

    /**
     * Get the maximum trade_group_id currently in the database.
     *
     * @return int Maximum trade_group_id, or 0 if no trades exist
     */
    public function fetchMaxTradeGroupId(): int;

    /**
     * Look up a player name by pid.
     *
     * @param int $pid Player ID
     * @return string|null Player name, or null if not found
     */
    public function getPlayerName(int $pid): ?string;

    /**
     * Check if a stat-leader spot already holds a name. One player holds each spot.
     *
     * @param int $year Season ending year
     * @param string $award Spot name, e.g. "Scoring Leader (1st)"
     */
    public function leaderSpotIsFilled(int $year, string $award): bool;

    /**
     * Check if one stat-leader spot already holds a player.
     *
     * With a pid, only a row with that pid counts. Without one, a row under either name counts.
     *
     * @param int $year Season ending year
     * @param string $award Spot name, e.g. "Scoring Leader (1st)"
     * @param string $fullName The player's ibl_plr name
     * @param string $carName The player's .car name
     * @param int|null $pid The player's ibl_plr pid, or null when unknown
     */
    public function leaderSpotHasPlayer(int $year, string $award, string $fullName, string $carName, ?int $pid): bool;

    /**
     * Give a pid to a stat-leader spot's row that has none, stored under either name.
     *
     * The full name is tried first. The stored name stays as it is.
     *
     * @param int $year Season ending year
     * @param string $award Spot name, e.g. "Scoring Leader (1st)"
     * @param string $fullName The player's ibl_plr name
     * @param string $carName The player's .car name
     * @param int $pid The player's ibl_plr pid
     * @return bool True when a row took the pid
     */
    public function claimLeaderSpot(int $year, string $award, string $fullName, string $carName, int $pid): bool;

    /**
     * Upsert a depth chart snapshot from .plb data.
     *
     * @param array{season_year: int, sim_number: int, source_archive: string, teamid: int, slot_index: int, pid: int|null, player_name: string|null, dc_minutes: int, dc_of: int, dc_df: int, dc_oi: int, dc_di: int, dc_bh: int} $record
     * @return int Affected rows (1=inserted, 2=updated, 0=unchanged)
     */
    public function upsertPlbSnapshot(array $record): int;

    /**
     * Upsert a draft result from .dra data.
     *
     * @param array{draft_year: int, round: int, pick: int, team_name: string, pos: string, player_name: string, pid: int|null} $record
     * @return int Affected rows (1=inserted, 2=updated, 0=unchanged)
     */
    public function upsertDraftResult(array $record): int;

    /**
     * Upsert a retired player from .ret data.
     *
     * @param array{jsb_pid: int, retirement_year: int, player_name: string, pid: int|null} $record
     * @return int Affected rows (1=inserted, 2=updated, 0=unchanged)
     */
    public function upsertRetiredPlayer(array $record): int;

    /**
     * Flag a player as retired in `ibl_plr`. Additive only: never writes 0.
     *
     * @return int Affected rows (1 = flag flipped, 0 = already retired)
     */
    public function markPlayerRetired(int $pid): int;

    /**
     * List the retirees stored for one retirement year.
     *
     * @param int $retirementYear Season ending year the retirements belong to (e.g. 2025)
     * @return array<int, string> jsb_pid => player name
     */
    public function getRetiredPlayersForYear(int $retirementYear): array;

    /**
     * Delete one stored retirement and clear the player's retired flag, in one transaction.
     *
     * The flag stays set while the player still has a retirement row for another year.
     * When no row matches, nothing changes.
     *
     * @return int Deleted retirement rows (0 or 1)
     */
    public function removeRetiredPlayer(int $jsbPid, int $retirementYear): int;

    /**
     * Upsert a Hall of Fame inductee from .hof data.
     *
     * @param array{jsb_pid: int, player_name: string, pos: string, induction_year: int, pid: int|null} $record
     * @return int Affected rows (1=inserted, 2=updated, 0=unchanged)
     */
    public function upsertHofInductee(array $record): int;

    /**
     * Check if a champion has been determined for a given season.
     *
     * Queries ibl_jsb_history for won_championship = 1.
     *
     * @param int $seasonYear Season ending year (e.g. 2026)
     */
    public function hasChampionForSeason(int $seasonYear): bool;

    /**
     * Check if the .ret import has already run for a given retirement year.
     *
     * Queries ibl_jsb_retired_players for any row with this retirement_year.
     *
     * @param int $retirementYear Season ending year the retirements belong to (e.g. 2025)
     */
    public function hasRetiredPlayersForYear(int $retirementYear): bool;

    /**
     * Check if any draft pick is stored for a given draft year.
     *
     * Queries ibl_jsb_draft_results for any row with this draft_year.
     *
     * @param int $draftYear Year from the .dra "***** {year} rookie draft *****" header
     */
    public function hasDraftResultsForYear(int $draftYear): bool;

    /**
     * Check if any Hall of Fame inductee is stored for a given induction year.
     *
     * Queries ibl_jsb_hall_of_fame for any row with this induction_year.
     *
     * @param int $inductionYear Induction year as written in the .hof file
     */
    public function hasHofInducteesForYear(int $inductionYear): bool;

    /**
     * Check if the .awa stat-leader awards are stored for a season.
     *
     * Queries ibl_awards for "<Category> Leader (<rank>)" rows in this year.
     * Other award rows for the year do not count.
     *
     * @param int $year Season ending year (e.g. 2025)
     */
    public function hasStatLeaderAwardsForYear(int $year): bool;

    /**
     * Check if any stored "<Category> Leader (<rank>)" row for a season has no pid.
     *
     * @param int $year Season ending year (e.g. 2025)
     */
    public function hasStatLeaderAwardsWithoutPid(int $year): bool;
}
