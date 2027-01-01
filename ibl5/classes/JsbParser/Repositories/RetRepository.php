<?php

declare(strict_types=1);

namespace JsbParser\Repositories;

use League\LeagueContext;

class RetRepository extends \Database\BaseMysqliRepository
{
    public function __construct(\mysqli $db, ?LeagueContext $leagueContext = null)
    {
        parent::__construct($db, $leagueContext);
    }

    /**
     * @param array{jsb_pid: int, retirement_year: int, player_name: string, pid: int|null} $record
     */
    public function upsertRetiredPlayer(array $record): int
    {
        return $this->execute(
            "INSERT INTO `ibl_jsb_retired_players`
                (jsb_pid, retirement_year, player_name, pid)
            VALUES (?, ?, ?, ?)
            ON DUPLICATE KEY UPDATE
                player_name = VALUES(player_name),
                pid = VALUES(pid)",
            'iisi',
            $record['jsb_pid'],
            $record['retirement_year'],
            $record['player_name'],
            $record['pid']
        );
    }

    /**
     * Flag a player as retired in `ibl_plr`. Additive only: never writes 0.
     *
     * @return int Affected rows (1 = flag flipped, 0 = already retired)
     */
    public function markPlayerRetired(int $pid): int
    {
        return $this->execute(
            "UPDATE `ibl_plr` SET `retired` = 1 WHERE `pid` = ? AND (`retired` IS NULL OR `retired` = 0)",
            'i',
            $pid
        );
    }

    /**
     * @return array<int, string> jsb_pid => player name
     */
    public function getRetiredPlayersForYear(int $retirementYear): array
    {
        $rows = $this->fetchAll(
            "SELECT jsb_pid, player_name FROM `ibl_jsb_retired_players`
             WHERE retirement_year = ?
             ORDER BY jsb_pid",
            'i',
            $retirementYear,
        );

        $players = [];
        foreach ($rows as $row) {
            $jsbPid = $row['jsb_pid'];
            $playerName = $row['player_name'];
            if (is_int($jsbPid) && is_string($playerName)) {
                $players[$jsbPid] = $playerName;
            }
        }

        return $players;
    }

    /**
     * Delete one stored retirement and clear the retired flag when no other year's row remains.
     *
     * @return int Deleted retirement rows (0 or 1)
     */
    public function removeRetiredPlayer(int $jsbPid, int $retirementYear): int
    {
        return $this->transactional(function () use ($jsbPid, $retirementYear): int {
            $deleted = $this->execute(
                "DELETE FROM `ibl_jsb_retired_players` WHERE `jsb_pid` = ? AND `retirement_year` = ?",
                'ii',
                $jsbPid,
                $retirementYear,
            );

            if ($deleted === 0) {
                return 0;
            }

            $this->execute(
                "UPDATE `ibl_plr` SET `retired` = 0
                 WHERE `pid` = ?
                   AND NOT EXISTS (SELECT 1 FROM `ibl_jsb_retired_players` WHERE `jsb_pid` = ?)",
                'ii',
                $jsbPid,
                $jsbPid,
            );

            return $deleted;
        });
    }

    /**
     * Check if the .ret import has already run for a given retirement year.
     */
    public function hasRetiredPlayersForYear(int $retirementYear): bool
    {
        $row = $this->fetchOne(
            "SELECT COUNT(*) AS cnt FROM `ibl_jsb_retired_players`
             WHERE retirement_year = ?",
            'i',
            $retirementYear,
        );

        if ($row === null) {
            return false;
        }

        $cnt = $row['cnt'];

        return is_int($cnt) && $cnt > 0;
    }
}
