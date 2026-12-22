<?php

declare(strict_types=1);

namespace ComparePlayers;

use ComparePlayers\Contracts\ComparePlayersRepositoryInterface;
use Repositories\PlayerTeamJoinQuery;
use Settings\SettingName;

/**
 * @phpstan-import-type PlayerRow from \Repositories\Contracts\PlayerLookupRepositoryInterface
 * @phpstan-type CareerTotalsRow array{car_gm: int, car_min: int, car_fgm: int, car_fga: int, car_ftm: int, car_fta: int, car_3gm: int, car_3ga: int, car_orb: int, car_drb: int, car_reb: int, car_ast: int, car_stl: int, car_tvr: int, car_blk: int, car_pf: int, car_pts: int}
 *
 * @see ComparePlayersRepositoryInterface
 */
class ComparePlayersRepository extends \Database\BaseMysqliRepository implements ComparePlayersRepositoryInterface
{
    use PlayerTeamJoinQuery;

    public function __construct(\mysqli $db)
    {
        parent::__construct($db);
    }

    /**
     * @see ComparePlayersRepositoryInterface::getAllPlayerNames()
     */
    public function getAllPlayerNames(): array
    {
        $rows = $this->fetchAll(
            "SELECT name FROM `ibl_plr` WHERE ordinal != 0 AND name != '(no starter)' ORDER BY name ASC, pid ASC"
        );

        $names = [];
        foreach ($rows as $row) {
            /** @var array{name: string} $row */
            $names[] = $row['name'];
        }

        return $names;
    }

    /**
     * @see ComparePlayersRepositoryInterface::getPlayerByName()
     *
     * @return PlayerRow|null
     */
    public function getPlayerByName(string $playerName): ?array
    {
        /** @var PlayerRow|null $player */
        $player = $this->fetchOne(
            "SELECT p.*, t.team_city, t.color1, t.color2
            FROM `ibl_plr` p
            " . $this->playerTeamLeftJoin() . "
            WHERE p.name = ? LIMIT 1",
            "s",
            $playerName
        );

        if ($player === null) {
            return null;
        }

        return [...$player, ...$this->fetchCareerTotals($player['pid'])];
    }

    /**
     * Career totals from finished seasons in `ibl_hist`.
     *
     * The stored `ibl_plr.car_*` columns are corrupt for some players, so they are never shown.
     * The season in progress is left out, which matches what `car_*` means.
     *
     * @return CareerTotalsRow
     */
    private function fetchCareerTotals(int $pid): array
    {
        /** @var CareerTotalsRow|null $totals */
        $totals = $this->fetchOne(
            "SELECT
                CAST(COALESCE(SUM(h.games), 0) AS SIGNED) AS car_gm,
                CAST(COALESCE(SUM(h.minutes), 0) AS SIGNED) AS car_min,
                CAST(COALESCE(SUM(h.fgm), 0) AS SIGNED) AS car_fgm,
                CAST(COALESCE(SUM(h.fga), 0) AS SIGNED) AS car_fga,
                CAST(COALESCE(SUM(h.ftm), 0) AS SIGNED) AS car_ftm,
                CAST(COALESCE(SUM(h.fta), 0) AS SIGNED) AS car_fta,
                CAST(COALESCE(SUM(h.tgm), 0) AS SIGNED) AS car_3gm,
                CAST(COALESCE(SUM(h.tga), 0) AS SIGNED) AS car_3ga,
                CAST(COALESCE(SUM(h.orb), 0) AS SIGNED) AS car_orb,
                CAST(COALESCE(SUM(h.reb - h.orb), 0) AS SIGNED) AS car_drb,
                CAST(COALESCE(SUM(h.reb), 0) AS SIGNED) AS car_reb,
                CAST(COALESCE(SUM(h.ast), 0) AS SIGNED) AS car_ast,
                CAST(COALESCE(SUM(h.stl), 0) AS SIGNED) AS car_stl,
                CAST(COALESCE(SUM(h.tvr), 0) AS SIGNED) AS car_tvr,
                CAST(COALESCE(SUM(h.blk), 0) AS SIGNED) AS car_blk,
                CAST(COALESCE(SUM(h.pf), 0) AS SIGNED) AS car_pf,
                CAST(COALESCE(SUM(h.pts), 0) AS SIGNED) AS car_pts
            FROM `ibl_settings` s
            LEFT JOIN `ibl_hist` h
                ON h.pid = ? AND h.year < CAST(s.setting_value AS SIGNED)
            WHERE s.setting_key = ? AND s.league = 'ibl'
            GROUP BY s.setting_key, s.league",
            "is",
            $pid,
            SettingName::CurrentSeasonEndingYear->value
        );

        if ($totals === null) {
            throw new \RuntimeException('Current Season Ending Year setting not found; career totals not computed');
        }

        return $totals;
    }
}
