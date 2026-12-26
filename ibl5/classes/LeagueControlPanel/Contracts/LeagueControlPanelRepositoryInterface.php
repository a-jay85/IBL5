<?php

declare(strict_types=1);

namespace LeagueControlPanel\Contracts;

interface LeagueControlPanelRepositoryInterface
{
    /**
     * Get a single setting value by name
     *
     * @param string $name Setting name (e.g., 'Current Season Phase')
     * @return string|null Setting value, or null if not found
     */
    public function getSetting(string $name): ?string;

    /**
     * Get multiple settings in a single query
     *
     * @param list<string> $names Setting names to fetch
     * @return array<string, string> Map of setting name => value
     */
    public function getBulkSettings(array $names): array;

    /**
     * Get the sim length in days
     *
     * @return int Sim length in days
     */
    public function getSimLengthInDays(): int;

    /**
     * Update a single setting value
     *
     * @param string $name Setting name
     * @param string $value New value
     * @return bool True on success
     */
    public function updateSetting(string $name, string $value): bool;

    /**
     * Set the current season phase
     *
     * When phase is Preseason or HEAT, also resets draft link to Off
     * and deactivates the Draft module.
     *
     * @param string $phase Phase value (Preseason, HEAT, Regular Season, Playoffs, Draft, Free Agency)
     * @return bool True on success
     */
    public function setSeasonPhase(string $phase): bool;

    /**
     * Write the season's ending year and phase as one unit.
     *
     * Both writes commit together. If either one throws, neither is stored
     * and the exception reaches the caller.
     */
    public function advanceSeason(int $endingYear, string $phase): void;

    /**
     * Run a unit of work in one database transaction on this repository's connection.
     *
     * Writes made on the same connection commit together. If the callback throws,
     * all of them roll back and the exception reaches the caller.
     *
     * @template T
     * @param callable(): T $work
     * @return T
     */
    public function runInTransaction(callable $work): mixed;

    /**
     * Set the sim length in days
     *
     * @param int $days Number of days
     * @return bool True on success
     */
    public function setSimLengthInDays(int $days): bool;

    /**
     * Set the Show Draft Link setting and sync the Draft module active flag
     *
     * @param string $value 'On' or 'Off'
     * @return bool True on success
     */
    public function setShowDraftLink(string $value): bool;

    /**
     * Reset All-Star Game voting
     *
     * Clears all ASG votes, sets ASG Voting to 'Yes', and resets team asg_vote flags.
     *
     * @return bool True on success
     */
    public function resetAllStarVoting(): bool;

    /**
     * Reset End of Year voting
     *
     * Clears all EOY votes, sets EOY Voting to 'Yes', and resets team eoy_vote flags.
     *
     * @return bool True on success
     */
    public function resetEndOfYearVoting(): bool;

    /**
     * Move all waived players to Free Agents and reset their Bird years
     *
     * @return bool True on success
     */
    public function setWaiversToFreeAgents(): bool;

    /**
     * Set free agency factors for Play For Winner from standings
     *
     * @return bool True on success
     */
    public function setFreeAgencyFactorsForPfw(): bool;

    /**
     * Set the Allow Trades setting
     *
     * @param string $value 'Yes' or 'No'
     * @return bool True on success
     */
    public function setAllowTrades(string $value): bool;

    /**
     * Set the Allow Waiver Moves setting
     *
     * @param string $value 'Yes' or 'No'
     * @return bool True on success
     */
    public function setAllowWaivers(string $value): bool;

    /**
     * Set the Free Agency Notifications setting
     *
     * @param string $value 'On' or 'Off'
     * @return bool True on success
     */
    public function setFreeAgencyNotifications(string $value): bool;

    /**
     * Set the Sim Recap Discord Posting setting
     *
     * @param string $value 'On' or 'Off'
     * @return bool True on success
     */
    public function setSimRecapPosting(string $value): bool;

    /**
     * Activate Trivia Mode (hides Player and Season Leaders modules)
     *
     * @return bool True on success
     */
    public function activateTriviaMode(): bool;

    /**
     * Deactivate Trivia Mode (shows Player and Season Leaders modules)
     *
     * @return bool True on success
     */
    public function deactivateTriviaMode(): bool;

    /**
     * Reset all teams' contract extension flags
     *
     * @return bool True on success
     */
    public function resetAllContractExtensions(): bool;

    /**
     * Reset all teams' MLE and LLE flags
     *
     * @return bool True on success
     */
    public function resetAllMlesAndLles(): bool;

    /**
     * Upsert an award row into `ibl_awards`.
     *
     * A repeat adds nothing. Two winners who share a name each keep a row when their pids are
     * passed. Without a pid the writer looks the name up, and stores no pid when it cannot tell.
     *
     * @param int $year Season ending year
     * @param string $award Award name (e.g., "Most Valuable Player (1st)")
     * @param string $name Player name
     * @param int|null $pid The winner's pid, null when unknown, or 0 when he is not on the site
     *     (no name lookup)
     * @return int Affected rows (1=inserted, 2=updated, 0=unchanged)
     */
    public function upsertAward(int $year, string $award, string $name, ?int $pid = null): int;

    /**
     * Find every pid a winner's name can mean for a season.
     *
     * Reads ibl_hist and ibl_plr_snapshots for the year, and ibl_plr only when neither has the
     * name. When several players
     * share the name and exactly one of them is on the team, only his pid is returned.
     *
     * @param int $year Season ending year
     * @param string $name Player name
     * @param string $team Team name, or '' when unknown
     * @return list<int> Empty when unknown, one entry when clear, several when shared
     */
    public function findAwardPids(int $year, string $name, string $team = ''): array;

    /**
     * Check if a row for this season, award and name has no pid.
     *
     * @param int $year Season ending year
     * @param string $award Award name
     * @param string $name Player name
     */
    public function awardHasNoPid(int $year, string $award, string $name): bool;

    /**
     * Check if a stat-leader spot already holds a name. One player holds each spot.
     */
    public function leaderSpotIsFilled(int $year, string $award): bool;

    /**
     * Find the ibl_plr spelling of a name that JSB may have written without its apostrophe.
     *
     * @param string $jsbName Name as Leaders.htm spells it, e.g. "Jermaine ONeal"
     * @param int|null $pid The player the name was resolved to; his ibl_plr name wins
     * @return string|null The ibl_plr name, or null when no name or several different names match
     */
    public function findPlayerName(string $jsbName, ?int $pid = null): ?string;

    /**
     * Rename one saved award row, so a corrected spelling does not become a second row.
     *
     * Does nothing when no row has the old name, or when the new name is already saved for this award with the
     * same player ID. It does not see a new-name row with a different player ID, so check findHeldAwards() first.
     *
     * @param int|null $pid Only rows with this player ID or none; 0 means only rows with none; null means any
     * @return int Rows changed
     */
    public function renameAward(int $year, string $award, string $oldName, string $newName, ?int $pid = null): int;

    /**
     * List which of the given awards one player holds in one season.
     *
     * The name must match exactly, including letter case.
     *
     * @param list<string> $awards
     * @param int|null $pid Only rows with this player ID or none; 0 means only rows with none; null means any
     * @return list<string> The held awards, in the order given
     */
    public function findHeldAwards(int $year, array $awards, string $name, ?int $pid = null): array;

    /**
     * Delete one saved award row. The name must match exactly, including letter case.
     *
     * @param int|null $pid Only rows with this player ID or none; 0 means only rows with none; null means any
     * @return int Rows deleted
     */
    public function deleteAward(int $year, string $award, string $name, ?int $pid = null): int;

    /**
     * Upsert a GM award row into `ibl_gm_awards`.
     *
     * @param int $year Season ending year
     * @param string $name GM username
     * @return int Affected rows (1=inserted, 2=updated, 0=unchanged)
     */
    public function upsertGmAward(int $year, string $name): int;

    /**
     * Check if a Finals MVP award exists for the given year.
     *
     * @param int $year Season ending year
     * @return bool True if a Finals MVP exists
     */
    public function hasFinalsMvp(int $year): bool;

    /**
     * Delete temporary draft player placeholders from `ibl_plr`.
     *
     * These are rows with pid >= 90000, created during the draft when a player
     * is selected but before plrParser assigns permanent PIDs.
     *
     * @return int Number of deleted rows
     */
    public function deleteDraftPlaceholders(): int;

    /**
     * Delete buyouts and cash considerations whose remaining contract year salaries are all zero.
     *
     * A record is "outdated" when every salary field for future contract years (after the current
     * year) is 0, meaning no money is owed or received in any upcoming season.
     *
     * @return int Number of deleted rows
     */
    public function deleteOutdatedBuyoutsAndCash(): int;

    /**
     * Check if season awards have been generated for the given year.
     *
     * Uses "Most Valuable Player (1st)" as the sentinel award.
     *
     * @param int $year Season ending year
     * @return bool True if awards exist
     */
    public function hasGeneratedAwardsForYear(int $year): bool;

    /**
     * Count how many teams have cast their EOY vote.
     *
     * @return int Number of votes cast (eoy_vote != 'No Vote')
     */
    public function getEoyVotesCastCount(): int;

    /**
     * Get the names of all non-retired players, sorted A to Z.
     *
     * @return list<string>
     */
    public function getActivePlayerNames(): array;
}
