<?php

declare(strict_types=1);

namespace Waivers\Contracts;

use Season\Season;
use Waivers\WaiverSignOutcome;

/**
 * WaiversRepositoryInterface - Contract for waiver wire database operations
 *
 * Defines the data access layer for waiver wire transactions. Handles all
 * database operations related to dropping players to waivers and signing
 * players from the waiver pool.
 *
 * @package Waivers\Contracts
 *
 * @phpstan-type WaiverTeamRow array{team_name: string, teamid: int, ...<string, mixed>}
 * @phpstan-type WaiverContractData array{hasExistingContract: bool, salary: int}
 */
interface WaiversRepositoryInterface
{
    /**
     * Checks whether the player is on the acting team's waive list
     *
     * Read-only. Uses the same rule dropPlayerToWaivers() enforces in its WHERE clause.
     *
     * @param int $playerID Player ID to check
     * @param int $teamID Acting team ID
     * @param Season $season Current season (the offseason adds a next-year salary condition)
     * @return bool True if the team may waive the player
     */
    public function isPlayerDroppableByTeam(int $playerID, int $teamID, Season $season): bool;

    /**
     * Checks whether the player is on the waiver add list
     *
     * Read-only. Uses the same rule signPlayerFromWaivers() enforces in its WHERE clause.
     * The offseason rule is the free-agent list; otherwise it is the waived-player list.
     *
     * @param int $playerID Player ID to check
     * @param Season $season Current season
     * @return bool True if the player may be signed
     */
    public function isPlayerSignable(int $playerID, Season $season): bool;

    /**
     * Drops a player to waivers
     * 
     * Updates the player's record to place them on waivers. Sets ordinal to 1000
     * (waiver pool indicator) and records the drop timestamp for waiver claim
     * waiting period calculation. Refuses, returning false, when the row no longer
     * matches the waive list rule.
     *
     * @param int $playerID Player ID to drop (must be positive integer)
     * @param int $teamID Acting team ID; only its own players may be waived
     * @param Season $season Current season
     * @param int $timestamp Current Unix timestamp for drop time tracking
     * @return bool True if update succeeded, false if refused or on database error
     *
     * **Database Changes:**
     * - Sets `ordinal` = 1000 (waiver pool status)
     * - Sets `droptime` = provided timestamp
     * - Sets `dc_teamid` = NULL (the dropping team's depth chart no longer applies)
     * - Sets `fa_signing_flag` = 0 (a waived player is no longer a fresh FA signing)
     * - Updates ibl_plr table
     * 
     * **Behaviors:**
     * - Uses LIMIT 1 for safety
     * - Enforces player ownership in the UPDATE WHERE clause
     * - Does not send notifications (caller responsibility)
     */
    public function dropPlayerToWaivers(int $playerID, int $teamID, Season $season, int $timestamp): bool;

    /**
     * Signs a player from waivers
     * 
     * Updates the player's record to assign them to a team. Handles both players
     * with existing contracts and free agents who need veteran minimum contracts.
     * Refuses, returning false, when the row no longer matches the add list rule.
     * 
     * @param int $playerID Player ID to sign (must be positive integer)
     * @param WaiverTeamRow $team Team data array with keys:
     *   - 'team_name': string - Full team name
     *   - 'teamid': int - Team ID for foreign key relationship
     * @param WaiverContractData $contractData Contract information with keys:
     *   - 'hasExistingContract': bool - Whether player has existing contract
     *   - 'salary': int - Salary amount (used only if no existing contract)
     * @param Season $season Current season
     * @return WaiverSignOutcome Signed when the row changed; NotEligible when the eligibility WHERE matched no row (lost race or stale precheck); DatabaseError when the UPDATE threw (logged)
     *
     * **Database Changes:**
     * - Sets `ordinal` = 800 (bench player status)
     * - Sets `teamid` to new team
     * - Sets `droptime` = 0 (clears waiver status)
     * - Sets `dc_teamid` = NULL (the claiming team has not submitted a chart for this player)
     * - If no existing contract: sets `bird` = 0, cy=0, cyt=1, salary_yr1=salary, salary_yr2-6=0
     * - If existing contract: leaves `bird` and the contract fields unchanged
     * 
     * **Behaviors:**
     * - Escapes team name for SQL safety
     * - Uses LIMIT 1 for safety
     * - Does not validate roster space (caller responsibility)
     */
    public function signPlayerFromWaivers(int $playerID, array $team, array $contractData, Season $season): WaiverSignOutcome;
}
