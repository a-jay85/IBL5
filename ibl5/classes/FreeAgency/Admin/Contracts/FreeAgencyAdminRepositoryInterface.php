<?php

declare(strict_types=1);

namespace FreeAgency\Admin\Contracts;

/**
 * Interface for FreeAgency admin repository database operations
 *
 * Defines contracts for all database operations used by the admin
 * free agency processor. All methods use prepared statements via BaseMysqliRepository.
 *
 * @phpstan-type OfferRow array{
 *     name: string,
 *     pid: int,
 *     team: string,
 *     teamid: int,
 *     offer1: int,
 *     offer2: int,
 *     offer3: int,
 *     offer4: int,
 *     offer5: int,
 *     offer6: int,
 *     bird: int,
 *     mle: int,
 *     lle: int,
 *     random: int,
 *     perceivedvalue: float
 * }
 *
 * @phpstan-type DemandRow array{
 *     dem1: int,
 *     dem2: int,
 *     dem3: int,
 *     dem4: int,
 *     dem5: int,
 *     dem6: int
 * }
 */
interface FreeAgencyAdminRepositoryInterface
{
    /**
     * Get all offers joined with player bird years, ordered by player then perceived value
     *
     * @return list<OfferRow>
     */
    public function getAllOffersWithBirdYears(): array;

    /**
     * Update a player's contract after signing
     *
     * Sets cy=0, assigns contract year salaries, contract years total, and team ID.
     * A player who joins a new team starts at bird=0. One who re-signs with his own team keeps his Bird years.
     *
     * @param int $pid Player ID
     * @param int $teamid Team ID to assign
     * @param int $offerYears Total contract years
     * @param int $offer1 Year 1 salary
     * @param int $offer2 Year 2 salary
     * @param int $offer3 Year 3 salary
     * @param int $offer4 Year 4 salary
     * @param int $offer5 Year 5 salary
     * @param int $offer6 Year 6 salary
     * @return int Number of affected rows
     */
    public function updatePlayerContract(
        int $pid,
        int $teamid,
        int $offerYears,
        int $offer1,
        int $offer2,
        int $offer3,
        int $offer4,
        int $offer5,
        int $offer6
    ): int;

    /**
     * Mark a team's Mid-Level Exception as used
     *
     * @param string $teamName Team name
     */
    public function markMleUsed(string $teamName): void;

    /**
     * Mark a team's Low-Level Exception as used
     *
     * @param string $teamName Team name
     */
    public function markLleUsed(string $teamName): void;

    /**
     * Insert a news story for free agency signings
     *
     * @param string $title News article title
     * @param string $homeText News article home/summary text
     * @param string $bodyText News article full body text
     * @return int The inserted nuke_stories sid, or 0 if the insert affected no rows
     */
    public function insertNewsStory(string $title, string $homeText, string $bodyText): int;

    /**
     * Get demand values for multiple players in a single query
     *
     * @param list<int> $playerIds Player IDs to look up
     * @return array<int, DemandRow> Demand rows keyed by player ID
     */
    public function getPlayerDemandsBatch(array $playerIds): array;

    /**
     * Clear all offers from the free agency offers table
     */
    public function clearAllOffers(): void;

    /**
     * When this (league, season, day) was executed, or null if it has not been.
     */
    public function getDayProcessedMarker(int $day): ?string;

    /**
     * Execute signings atomically within a transaction
     *
     * Updates player contracts, marks MLE/LLE as used, and inserts news stories
     * within a single transaction using SAVEPOINT support.
     *
     * @param int $day Free agency day number (1-10)
     * @param list<array{playerId: int, teamId: int, teamName: string, offers: array{offer1: int, offer2: int, offer3: int, offer4: int, offer5: int, offer6: int}, offerYears: int, offerTotal?: float, usedMle: bool, usedLle: bool}> $signings
     * @param string $newsTitle News article title
     * @param string $newsHomeText News article summary text
     * @param string $newsBodyText News article full body text
     * @return array{successCount: int, errorCount: int, newsSid: int}
     * @throws \FreeAgency\DayAlreadyProcessedException
     */
    public function executeSigningsTransactionally(
        int $day,
        array $signings,
        string $newsTitle,
        string $newsHomeText,
        string $newsBodyText
    ): array;
}
