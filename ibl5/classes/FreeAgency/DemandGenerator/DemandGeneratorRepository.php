<?php

declare(strict_types=1);

namespace FreeAgency\DemandGenerator;

use FreeAgency\DemandGenerator\Contracts\DemandGeneratorRepositoryInterface;
use Repositories\PlayerTeamJoinQuery;

/**
 * DemandGeneratorRepository - Database access for the FA demands generator.
 *
 * @see DemandGeneratorRepositoryInterface For method contracts
 * @see \Database\BaseMysqliRepository For base class documentation and error codes
 *
 * @phpstan-import-type RatingRow from \FreeAgency\DemandGenerator\Contracts\DemandFormulaCalculatorInterface
 * @phpstan-import-type YearDemands from \FreeAgency\DemandGenerator\Contracts\DemandFormulaCalculatorInterface
 */
class DemandGeneratorRepository extends \Database\BaseMysqliRepository implements DemandGeneratorRepositoryInterface
{
    use PlayerTeamJoinQuery;

    /**
     * @see DemandGeneratorRepositoryInterface::getPoolRatings()
     */
    public function getPoolRatings(): array
    {
        $rows = $this->fetchAll(
            'SELECT p.pid, p.name, t.team_name AS teamname, p.exp, p.stamina,
                    p.r_fga, p.r_fgp, p.r_fta, p.r_ftp, p.r_3ga, p.r_3gp, p.r_orb, p.r_drb, p.r_ast, p.r_stl,
                    p.r_tvr, p.r_blk, p.oo, p.r_drive_off, p.po, p.r_trans_off, p.od, p.dd, p.pd, p.td
             FROM `ibl_plr` p
             ' . $this->playerTeamLeftJoin() . '
             WHERE p.retired = 0
             ORDER BY p.ordinal ASC, p.pid ASC'
        );

        $pool = [];
        foreach ($rows as $row) {
            $teamname = $row['teamname'] ?? null;
            $pool[] = [
                'pid' => self::toInt($row['pid'] ?? null),
                'name' => is_string($row['name'] ?? null) ? $row['name'] : '',
                'teamname' => is_string($teamname) ? $teamname : 'Free Agent',
                'exp' => self::toInt($row['exp'] ?? null),
                'stamina' => self::toInt($row['stamina'] ?? null),
                'ratings' => [
                    'r_fga' => self::toInt($row['r_fga'] ?? null),
                    'r_fgp' => self::toInt($row['r_fgp'] ?? null),
                    'r_fta' => self::toInt($row['r_fta'] ?? null),
                    'r_ftp' => self::toInt($row['r_ftp'] ?? null),
                    'r_3ga' => self::toInt($row['r_3ga'] ?? null),
                    'r_3gp' => self::toInt($row['r_3gp'] ?? null),
                    'r_orb' => self::toInt($row['r_orb'] ?? null),
                    'r_drb' => self::toInt($row['r_drb'] ?? null),
                    'r_ast' => self::toInt($row['r_ast'] ?? null),
                    'r_stl' => self::toInt($row['r_stl'] ?? null),
                    'r_tvr' => self::toInt($row['r_tvr'] ?? null),
                    'r_blk' => self::toInt($row['r_blk'] ?? null),
                    'oo' => self::toInt($row['oo'] ?? null),
                    'r_drive_off' => self::toInt($row['r_drive_off'] ?? null),
                    'po' => self::toInt($row['po'] ?? null),
                    'r_trans_off' => self::toInt($row['r_trans_off'] ?? null),
                    'od' => self::toInt($row['od'] ?? null),
                    'dd' => self::toInt($row['dd'] ?? null),
                    'pd' => self::toInt($row['pd'] ?? null),
                    'td' => self::toInt($row['td'] ?? null),
                ],
            ];
        }

        return $pool;
    }

    /**
     * @see DemandGeneratorRepositoryInterface::getCurrentDemands()
     */
    public function getCurrentDemands(): array
    {
        $rows = $this->fetchAll('SELECT pid, dem1, dem2, dem3, dem4, dem5, dem6 FROM `ibl_demands`');

        $demands = [];
        foreach ($rows as $row) {
            $demands[self::toInt($row['pid'] ?? null)] = [
                'dem1' => self::toInt($row['dem1'] ?? null),
                'dem2' => self::toInt($row['dem2'] ?? null),
                'dem3' => self::toInt($row['dem3'] ?? null),
                'dem4' => self::toInt($row['dem4'] ?? null),
                'dem5' => self::toInt($row['dem5'] ?? null),
                'dem6' => self::toInt($row['dem6'] ?? null),
            ];
        }

        return $demands;
    }

    /**
     * @see DemandGeneratorRepositoryInterface::replaceAllDemands()
     */
    public function replaceAllDemands(array $rows): int
    {
        return $this->transactional(function () use ($rows): int {
            $this->execute('DELETE FROM `ibl_demands`');
            foreach ($rows as $row) {
                $this->execute(
                    'INSERT INTO `ibl_demands` (name, pid, dem1, dem2, dem3, dem4, dem5, dem6) VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                    'siiiiiii',
                    $row['name'],
                    $row['pid'],
                    $row['dem1'],
                    $row['dem2'],
                    $row['dem3'],
                    $row['dem4'],
                    $row['dem5'],
                    $row['dem6']
                );
            }

            return count($rows);
        });
    }

    /**
     * Cast a nullable numeric column to int; NULL (or any non-numeric value) becomes 0.
     */
    private static function toInt(mixed $value): int
    {
        return is_int($value) ? $value : (is_numeric($value) ? (int) $value : 0);
    }
}
