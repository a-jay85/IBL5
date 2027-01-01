<?php

declare(strict_types=1);

namespace Waivers;

use Database\BaseMysqliRepository;
use League\JsbConstants;
use Season\Season;
use Waivers\Contracts\WaiversRepositoryInterface;

/**
 * @see WaiversRepositoryInterface
 * @phpstan-import-type WaiverTeamRow from \Waivers\Contracts\WaiversRepositoryInterface
 * @phpstan-import-type WaiverContractData from \Waivers\Contracts\WaiversRepositoryInterface
 */
class WaiversRepository extends BaseMysqliRepository implements WaiversRepositoryInterface
{
    protected function rewriteTableNames(string $query): string
    {
        // Waiver moves are IBL-only.
        // Never rewrite these queries to Olympics tables.
        return $query;
    }

    /**
     * Drop-list rule (TeamQueryRepository::getHealthyAndInjuredPlayersOrderedByName()).
     * Constants, not built strings, so PHPStan can prove the WHERE text is fixed.
     */
    private const DROP_RULE = "`teamid` = ? AND `retired` = 0 AND `ordinal` <= " . JsbConstants::WAIVERS_ORDINAL;

    private const DROP_RULE_OFFSEASON = self::DROP_RULE
        . " AND ((`cy` = 0 AND `salary_yr1` > 0) OR (`cy` = 0 AND `salary_yr2` > 0)"
        . " OR (`cy` = 1 AND `salary_yr2` > 0) OR (`cy` = 2 AND `salary_yr3` > 0)"
        . " OR (`cy` = 3 AND `salary_yr4` > 0) OR (`cy` = 4 AND `salary_yr5` > 0)"
        . " OR (`cy` = 5 AND `salary_yr6` > 0))";

    /** In-season add-list rule (League::getWaivedPlayersResult()). */
    private const SIGN_RULE = "`retired` = 0 AND `ordinal` > " . JsbConstants::WAIVERS_ORDINAL
        . " AND `name` != '(no starter)'";

    /**
     * Offseason add-list rule (League::getFreeAgentsResult()): players with no team
     * and no next-season salary, plus waived players even when they still hold
     * next-season salary. A rostered player is refused, whichever team asks.
     */
    private const SIGN_RULE_OFFSEASON = "`retired` = 0 AND (`teamid` = 0 OR `ordinal` > " . JsbConstants::WAIVERS_ORDINAL
        . ") AND ((CASE COALESCE(`cy`, 0) + 1"
        . " WHEN 1 THEN `salary_yr1` WHEN 2 THEN `salary_yr2` WHEN 3 THEN `salary_yr3`"
        . " WHEN 4 THEN `salary_yr4` WHEN 5 THEN `salary_yr5` WHEN 6 THEN `salary_yr6`"
        . " ELSE 0 END = 0)"
        . " OR (`ordinal` > " . JsbConstants::WAIVERS_ORDINAL . " AND `name` != '(no starter)'))";

    /**
     * Optional PSR-3 logger. When null, falls back to LoggerFactory::getChannel('db').
     */
    private \Psr\Log\LoggerInterface $channelLogger;

    /**
     * Constructor
     *
     * @param \mysqli $db Active mysqli connection
     */
    public function __construct(\mysqli $db, ?\Psr\Log\LoggerInterface $logger = null)
    {
        parent::__construct($db);
        $this->channelLogger = $logger ?? \Logging\LoggerFactory::getChannel('db');
    }
    
    /**
     * @see WaiversRepositoryInterface::isPlayerDroppableByTeam()
     */
    public function isPlayerDroppableByTeam(int $playerID, int $teamID, Season $season): bool
    {
        return $this->fetchOne(
            "SELECT 1 FROM `ibl_plr` WHERE `pid` = ? AND " . $this->dropEligibilityPredicate($season) . " LIMIT 1",
            'ii',
            $playerID,
            $teamID
        ) !== null;
    }

    /**
     * @see WaiversRepositoryInterface::isPlayerSignable()
     */
    public function isPlayerSignable(int $playerID, Season $season): bool
    {
        return $this->fetchOne(
            "SELECT 1 FROM `ibl_plr` WHERE `pid` = ? AND " . $this->signEligibilityPredicate($season) . " LIMIT 1",
            'i',
            $playerID
        ) !== null;
    }

    /**
     * @see WaiversRepositoryInterface::dropPlayerToWaivers()
     */
    public function dropPlayerToWaivers(int $playerID, int $teamID, Season $season, int $timestamp): bool
    {
        $query = "UPDATE `ibl_plr`
                  SET `ordinal` = '1000',
                      `droptime` = ?,
                      `dc_teamid` = NULL,
                      `fa_signing_flag` = 0
                  WHERE `pid` = ? AND " . $this->dropEligibilityPredicate($season) . "
                  LIMIT 1";
        
        try {
            $affectedRows = $this->execute($query, 'iii', $timestamp, $playerID, $teamID);
            return $affectedRows > 0;
        } catch (\RuntimeException $e) {
            $this->channelLogger->error('Failed to drop player to waivers', ['error' => $e->getMessage()]);
            return false;
        }
    }
    
    /**
     * @see WaiversRepositoryInterface::signPlayerFromWaivers()
     *
     * @param WaiverTeamRow $team
     * @param WaiverContractData $contractData
     */
    public function signPlayerFromWaivers(int $playerID, array $team, array $contractData, Season $season): WaiverSignOutcome
    {
        $teamid = $team['teamid'];

        try {
            if (!$contractData['hasExistingContract']) {
                // Need to set contract fields when no existing contract
                $salary = $contractData['salary'];
                $query = "UPDATE `ibl_plr`
                          SET `ordinal` = '800', `bird` = 0, `cy` = 0, `cyt` = 1,
                              `salary_yr1` = ?, `salary_yr2` = 0, `salary_yr3` = 0, `salary_yr4` = 0, `salary_yr5` = 0,
                              `salary_yr6` = 0, `teamid` = ?, `droptime` = 0, `dc_teamid` = NULL
                          WHERE `pid` = ? AND " . $this->signEligibilityPredicate($season) . " LIMIT 1";
                $affectedRows = $this->execute($query, 'iii', $salary, $teamid, $playerID);
            } else {
                // Keep existing contract and Bird years (like a trade)
                $query = "UPDATE `ibl_plr`
                          SET `ordinal` = '800', `teamid` = ?,
                              `droptime` = 0, `dc_teamid` = NULL
                          WHERE `pid` = ? AND " . $this->signEligibilityPredicate($season) . " LIMIT 1";
                $affectedRows = $this->execute($query, 'ii', $teamid, $playerID);
            }

            return $affectedRows > 0 ? WaiverSignOutcome::Signed : WaiverSignOutcome::NotEligible;
        } catch (\RuntimeException $e) {
            $this->channelLogger->error('Failed to sign player from waivers', ['error' => $e->getMessage()]);
            return WaiverSignOutcome::DatabaseError;
        }
    }

    /**
     * Drop-list rule for the current phase. Binds one int: the acting teamid.
     *
     * @return self::DROP_RULE|self::DROP_RULE_OFFSEASON
     */
    private function dropEligibilityPredicate(Season $season): string
    {
        return $season->isOffseasonPhase() ? self::DROP_RULE_OFFSEASON : self::DROP_RULE;
    }

    /**
     * Add-list rule for the current phase. Binds nothing.
     *
     * @return self::SIGN_RULE|self::SIGN_RULE_OFFSEASON
     */
    private function signEligibilityPredicate(Season $season): string
    {
        return $season->isOffseasonPhase() ? self::SIGN_RULE_OFFSEASON : self::SIGN_RULE;
    }
}
