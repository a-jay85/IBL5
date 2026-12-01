<?php

declare(strict_types=1);

namespace Waivers;

use Database\BaseMysqliRepository;
use Season\Season;
use Waivers\Contracts\WaiversRepositoryInterface;

/**
 * @see WaiversRepositoryInterface
 * @phpstan-import-type WaiverTeamRow from \Waivers\Contracts\WaiversRepositoryInterface
 * @phpstan-import-type WaiverContractData from \Waivers\Contracts\WaiversRepositoryInterface
 */
class WaiversRepository extends BaseMysqliRepository implements WaiversRepositoryInterface
{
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
     * @see WaiversRepositoryInterface::dropPlayerToWaivers()
     */
    public function dropPlayerToWaivers(int $playerID, int $timestamp): bool
    {
        $query = "UPDATE `ibl_plr`
                  SET `ordinal` = '1000',
                      `droptime` = ?,
                      `dc_teamid` = NULL
                  WHERE `pid` = ?
                  LIMIT 1";
        
        try {
            $affectedRows = $this->execute($query, 'ii', $timestamp, $playerID);
            return $affectedRows > 0;
        } catch (\RuntimeException $e) {
            return false;
        }
    }
    
    /**
     * @see WaiversRepositoryInterface::signPlayerFromWaivers()
     *
     * @param WaiverTeamRow $team
     * @param WaiverContractData $contractData
     */
    public function signPlayerFromWaivers(int $playerID, array $team, array $contractData): bool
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
                          WHERE `pid` = ? LIMIT 1";
                $affectedRows = $this->execute($query, 'iii', $salary, $teamid, $playerID);
            } else {
                // Keep existing contract
                $query = "UPDATE `ibl_plr`
                          SET `ordinal` = '800', `bird` = 0, `teamid` = ?,
                              `droptime` = 0, `dc_teamid` = NULL
                          WHERE `pid` = ? LIMIT 1";
                $affectedRows = $this->execute($query, 'ii', $teamid, $playerID);
            }

            return $affectedRows > 0;
        } catch (\RuntimeException $e) {
            $this->channelLogger->error('Failed to sign player from waivers', ['error' => $e->getMessage()]);
            return false;
        }
    }
}
