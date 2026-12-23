<?php

declare(strict_types=1);

namespace Player\Contracts;

use Season\Season;

/**
 * PlayerInterface - Contract for the Player facade
 *
 * Defines the public interface for player-related operations.
 * This facade delegates to specialized calculator and validator classes.
 */
interface PlayerInterface
{
    // --- Typed getters for deprecated public properties ---

    /** @see Player::getPlayerID() */
    public function getPlayerID(): ?int;

    /** @return array<string, mixed>|null */
    public function getPlrRow(): ?array;

    public function getOrdinal(): ?int;

    public function getName(): ?string;

    public function getNickname(): ?string;

    public function getAge(): ?int;

    public function getHistoricalYear(): ?int;

    public function getTeamid(): ?int;

    public function getTeamName(): ?string;

    /** True when a waiver drop raised the player's ordinal above WAIVERS_ORDINAL. */
    public function isOnWaivers(): bool;

    public function getTeamColor1(): ?string;

    public function getTeamColor2(): ?string;

    public function getPosition(): ?string;

    public function getRatingFieldGoalAttempts(): ?int;

    public function getRatingFieldGoalPercentage(): ?int;

    public function getRatingFreeThrowAttempts(): ?int;

    public function getRatingFreeThrowPercentage(): ?int;

    public function getRatingThreePointAttempts(): ?int;

    public function getRatingThreePointPercentage(): ?int;

    public function getRatingOffensiveRebounds(): ?int;

    public function getRatingDefensiveRebounds(): ?int;

    public function getRatingAssists(): ?int;

    public function getRatingSteals(): ?int;

    public function getRatingTurnovers(): ?int;

    public function getRatingBlocks(): ?int;

    public function getRatingFouls(): ?int;

    public function getRatingOutsideOffense(): ?int;

    public function getRatingOutsideDefense(): ?int;

    public function getRatingDriveOffense(): ?int;

    public function getRatingDriveDefense(): ?int;

    public function getRatingPostOffense(): ?int;

    public function getRatingPostDefense(): ?int;

    public function getRatingTransitionOffense(): ?int;

    public function getRatingTransitionDefense(): ?int;

    public function getRatingClutch(): ?int;

    public function getRatingConsistency(): ?int;

    public function getRatingTalent(): ?int;

    public function getRatingSkill(): ?int;

    public function getRatingIntangibles(): ?int;

    public function getFreeAgencyLoyalty(): ?int;

    public function getFreeAgencyPlayingTime(): ?int;

    public function getFreeAgencyPlayForWinner(): ?int;

    public function getFreeAgencyTradition(): ?int;

    public function getFreeAgencySecurity(): ?int;

    public function getYearsOfExperience(): ?int;

    public function getBirdYears(): ?int;

    public function getContractCurrentYear(): ?int;

    public function getContractTotalYears(): ?int;

    public function getContractYear1Salary(): ?int;

    public function getContractYear2Salary(): ?int;

    public function getContractYear3Salary(): ?int;

    public function getContractYear4Salary(): ?int;

    public function getContractYear5Salary(): ?int;

    public function getContractYear6Salary(): ?int;

    public function getSalaryJSB(): ?int;

    public function getDraftYear(): ?int;

    public function getDraftRound(): ?int;

    public function getDraftPickNumber(): ?int;

    public function getDraftTeamOriginalName(): ?string;

    public function getDraftTeamCurrentName(): ?string;

    public function getCollegeName(): ?string;

    public function getDaysRemainingForInjury(): ?int;

    public function getHeightFeet(): ?int;

    public function getHeightInches(): ?int;

    public function getWeightPounds(): ?int;

    public function getIsRetired(): ?int;

    public function getTimeDroppedOnWaivers(): ?int;

    public function getDecoratedName(): ?string;

    public function getNameStatusClass(): string;

    // --- Existing interface methods ---

    /**
     * Decorate player name with status indicators
     *
     * Applies visual indicators to the player name:
     * - "(name)*" for players on waivers
     * - "name^" for players eligible for free agency at end of season
     * - "name" for all others
     *
     * @return string Decorated player name with indicators
     */
    public function decoratePlayerName(): string;

    /**
     * Get the current season salary
     *
     * Returns the salary for the player's current contract year.
     * Returns 0 if the player has no salary in the current year.
     *
     * @return int Current season salary in dollars
     */
    public function getCurrentSeasonSalary(): int;

    /**
     * Get the player's free agency demands
     *
     * Returns an array of base salary demands for each contract year (1-6).
     * These values are before any team/player modifiers are applied.
     *
     * @return array{dem1: int, dem2: int, dem3: int, dem4: int, dem5: int, dem6: int} Base demands by year
     */
    public function getFreeAgencyDemands(): array;

    /**
     * Calculate when an injured player will return
     *
     * If daysRemainingForInjury is 0 or negative, returns empty string.
     * Otherwise adds the days to the last simulation end date and returns the date.
     *
     * @param string $rawLastSimEndDate The date from the last simulation (Y-m-d format)
     * @return string Return date in Y-m-d format, or empty string if not injured
     */
    public function getInjuryReturnDate(string $rawLastSimEndDate): string;

    /**
     * Get the next season's salary
     *
     * Returns the salary for the player's next contract year.
     * Returns 0 if the player has no salary in the next year.
     *
     * @return int Next season salary in dollars
     */
    public function getNextSeasonSalary(): int;

    /**
     * Get long buyout terms (6 years)
     *
     * Calculates the remaining contract salary spread evenly over 6 years.
     * Used when a team buys out a player for long-term cap relief.
     *
     * @return array<int, int> Buyout amounts for each year (indices 1-6)
     */
    public function getLongBuyoutArray(): array;

    /**
     * Get short buyout terms (2 years)
     *
     * Calculates the remaining contract salary spread evenly over 2 years.
     * Used when a team buys out a player for immediate cap relief.
     *
     * @return array<int, int> Buyout amounts for each year (indices 1-2)
     */
    public function getShortBuyoutArray(): array;

    /**
     * Check if this record is a salary placeholder (buyout or cash transaction)
     *
     * These records exist on team rosters for cap accounting but are not real players.
     * Buyouts have names containing "Buyout"; cash transactions have names starting with "|".
     */
    public function isSalaryPlaceholder(): bool;

    /**
     * Get remaining contract years and salaries
     *
     * Returns an array keyed by remaining contract year number (1, 2, 3, etc.)
     * with salary values. Only includes years with non-zero salaries.
     * Always includes year 1 even if salary is 0.
     *
     * @return array<int, int> Remaining years with salaries
     */
    public function getRemainingContractArray(): array;

    /**
     * Get total remaining salary on the contract
     *
     * Sums all remaining contract salary from the current year through contract end.
     * Used for cap management and buyout calculations.
     *
     * @return int Total remaining salary in dollars
     */
    public function getTotalRemainingSalary(): int;

    /**
     * Get future salaries for the next 6 contract years
     *
     * Returns an array of 6 elements representing the salary for each contract year.
     * Starts from the current contract year and pads with zeros if needed.
     * This ensures a consistent 6-element array regardless of years remaining.
     *
     * @return array<int> Future salaries for years 1-6
     */
    public function getFutureSalaries(): array;

    /**
     * Check if player can renegotiate contract
     *
     * A player can renegotiate if:
     * - They're in their final contract year, OR
     * - The next year has no salary (gap year), AND
     * - They were NOT rookie optioned in the current year
     *
     * When `$season` is provided and the season is in an offseason phase
     * (Draft or Free Agency), eligibility is evaluated from the incoming
     * season's perspective so the UI can preview next season's state.
     *
     * @param Season|null $season Optional season context
     * @return bool True if player can renegotiate
     */
    public function canRenegotiateContract(?Season $season = null): bool;

    /**
     * Check if player is eligible for rookie option
     *
     * Only first and second round picks with ≤3 years experience are eligible.
     * Eligibility varies by season phase and years of experience:
     * - Round 1 FA: 2 years experience, salary_yr4 empty
     * - Round 1 Preseason/HEAT: 3 years experience, salary_yr4 empty
     * - Round 2 FA: 1 year experience, salary_yr3 empty
     * - Round 2 Preseason/HEAT: 2 years experience, salary_yr3 empty
     *
     * @param string $seasonPhase Current season phase ("Free Agency", "Preseason", "HEAT", etc.)
     * @return bool True if player is eligible for rookie option
     */
    public function canRookieOption(string $seasonPhase): bool;

    /**
     * Get the final year rookie contract salary
     *
     * For first round picks, returns salary_yr3 (final year of 3-year rookie contract).
     * For second round picks, returns salary_yr2 (final year of 2-year rookie contract).
     * For non-draft picks, returns 0.
     *
     * @return int Final year rookie contract salary, or 0 if not a draft pick
     */
    public function getFinalYearRookieContractSalary(): int;

    /**
     * Check if player becomes a free agent in the specified season
     *
     * A player is a free agent when their next contract year salary is zero.
     *
     * @param Season $season Season object
     * @return bool True if player becomes free agent in this season
     */
    public function isPlayerFreeAgent(Season $season): bool;

    /**
     * Check if a player's rookie option was previously exercised
     *
     * First round: Check if salary_yr4 is double salary_yr3.
     * Second round: Check if salary_yr3 is double salary_yr2.
     * Only returns true when in the year AFTER the rookie option year.
     *
     * @return bool True if rookie option was exercised
     */
    public function wasRookieOptioned(): bool;
}
