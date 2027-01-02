<?php

declare(strict_types=1);

namespace Trading;

use Database\BaseMysqliRepository;
use Trading\Contracts\TradeFormRepositoryInterface;

/**
 * TradeFormRepository - Trade form UI data database operations
 *
 * Handles queries needed by the trade offer and review forms:
 * team rosters, draft picks, team lists, and roster counts.
 * Extracted from TradingRepository to follow single-responsibility principle.
 *
 * @see TradeFormRepositoryInterface For method contracts
 * @see BaseMysqliRepository For base class documentation and error codes
 *
 * @phpstan-import-type TradingPlayerRow from \Trading\Contracts\TradeFormRepositoryInterface
 * @phpstan-import-type TradingDraftPickRow from \Trading\Contracts\TradeFormRepositoryInterface
 * @phpstan-import-type TeamWithCityRow from \Trading\Contracts\TradeFormRepositoryInterface
 */
class TradeFormRepository extends BaseMysqliRepository implements TradeFormRepositoryInterface
{
    /**
     * Constructor
     *
     * @param \mysqli $db Active mysqli connection
     * @throws \RuntimeException If connection is invalid (error code 1002)
     */
    public function __construct(\mysqli $db)
    {
        parent::__construct($db);
    }

    protected function rewriteTableNames(string $query): string
    {
        // Trades exist only in the IBL. An Olympics page or cookie must not send
        // these reads to the Olympics tables.
        return $query;
    }

    /**
     * @see TradeFormRepositoryInterface::getTeamPlayersForTrading()
     */
    public function getTeamPlayersForTrading(int $teamId): array
    {
        /** @var list<TradingPlayerRow> */
        return $this->fetchAll(
            "SELECT pos, name, pid, ordinal, cy, salary_yr1, salary_yr2, salary_yr3, salary_yr4, salary_yr5, salary_yr6
             FROM `ibl_plr`
             WHERE teamid = ? AND retired = 0
             ORDER BY ordinal ASC, pid ASC",
            "i",
            $teamId
        );
    }

    /**
     * @see TradeFormRepositoryInterface::getTeamDraftPicksForTrading()
     */
    public function getTeamDraftPicksForTrading(int $teamId): array
    {
        /** @var list<TradingDraftPickRow> */
        return $this->fetchAll(
            "SELECT dp.*, dp.teampick_teamid AS teampick_id
             FROM `ibl_draft_picks` dp
             WHERE dp.owner_teamid = ?
             ORDER BY dp.year, dp.round ASC, dp.pickid ASC",
            "i",
            $teamId
        );
    }

    /**
     * @see TradeFormRepositoryInterface::getAllTeamsWithCity()
     */
    public function getAllTeamsWithCity(): array
    {
        /** @var list<TeamWithCityRow> */
        return $this->fetchAllRealTeams(\TeamOrderBy::TeamCity);
    }

    /**
     * @see TradeFormRepositoryInterface::getTeamPlayerCount()
     */
    public function getTeamPlayerCount(int $teamId, bool $isOffseason = false): int
    {
        $sql = "SELECT COUNT(*) AS cnt FROM `ibl_plr` WHERE teamid = ? AND retired = 0 AND (ordinal IS NULL OR ordinal <= 960)";

        if ($isOffseason) {
            // During offseason, exclude players whose contracts have expired.
            // The effective contract year is cy + 1; if that year's salary is $0,
            // the player is effectively a free agent.
            $sql .= " AND CASE COALESCE(cy, 0) + 1"
                . " WHEN 1 THEN salary_yr1"
                . " WHEN 2 THEN salary_yr2"
                . " WHEN 3 THEN salary_yr3"
                . " WHEN 4 THEN salary_yr4"
                . " WHEN 5 THEN salary_yr5"
                . " WHEN 6 THEN salary_yr6"
                . " ELSE 0"
                . " END != 0";
        }

        /** @var array{cnt: int}|null $result */
        $result = $this->fetchOne($sql, "i", $teamId);
        if ($result === null) {
            return 0;
        }
        return $result['cnt'];
    }
}
