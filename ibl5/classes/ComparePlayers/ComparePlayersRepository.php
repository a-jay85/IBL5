<?php

declare(strict_types=1);

namespace ComparePlayers;

use ComparePlayers\Contracts\ComparePlayersRepositoryInterface;
use Repositories\CareerTotalsQuery;
use Repositories\PlayerTeamJoinQuery;

/**
 * @phpstan-import-type PlayerRow from \Repositories\Contracts\PlayerLookupRepositoryInterface
 * @phpstan-import-type ListedPlayerRow from ComparePlayersRepositoryInterface
 *
 * @see ComparePlayersRepositoryInterface
 */
class ComparePlayersRepository extends \Database\BaseMysqliRepository implements ComparePlayersRepositoryInterface
{
    use CareerTotalsQuery;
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
     * @see ComparePlayersRepositoryInterface::getListedPlayers()
     */
    public function getListedPlayers(): array
    {
        /** @var list<ListedPlayerRow> $rows */
        $rows = $this->fetchAll(
            "SELECT pid, name, retired, age, name_count
            FROM (
                SELECT pid, name, retired, age, ordinal, COUNT(*) OVER (PARTITION BY name) AS name_count
                FROM `ibl_plr`
            ) named
            WHERE ordinal != 0 AND name != '(no starter)'
            ORDER BY name ASC, pid ASC"
        );

        return $rows;
    }

    /**
     * @see ComparePlayersRepositoryInterface::getPlayerByPid()
     *
     * @return PlayerRow|null
     */
    public function getPlayerByPid(int $pid): ?array
    {
        /** @var PlayerRow|null $player */
        $player = $this->fetchOne(
            "SELECT p.*, t.team_name AS teamname, t.team_city, t.color1, t.color2
            FROM `ibl_plr` p
            " . $this->playerTeamLeftJoin() . "
            WHERE p.pid = ?",
            "i",
            $pid
        );

        return $player === null ? null : $this->withCareerTotals($player);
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
            "SELECT p.*, t.team_name AS teamname, t.team_city, t.color1, t.color2
            FROM `ibl_plr` p
            " . $this->playerTeamLeftJoin() . "
            WHERE p.name = ?
            ORDER BY p.retired ASC, p.pid DESC
            LIMIT 1",
            "s",
            $playerName
        );

        if ($player === null) {
            return null;
        }

        return $this->withCareerTotals($player);
    }

    /**
     * @param PlayerRow $player
     * @return PlayerRow
     */
    private function withCareerTotals(array $player): array
    {
        // Nothing fills ibl_olympics_hist, so the Olympics page keeps the stored car_* values.
        if ($this->isOlympicsContext()) {
            return $player;
        }

        return [...$player, ...$this->fetchCareerTotals($player['pid'])];
    }
}
