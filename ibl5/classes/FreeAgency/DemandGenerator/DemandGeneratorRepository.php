<?php

declare(strict_types=1);

namespace FreeAgency\DemandGenerator;

use BasketballStats\StatsSanitizer;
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
                'pid' => StatsSanitizer::toInt($row['pid'] ?? null),
                'name' => is_string($row['name'] ?? null) ? $row['name'] : '',
                'teamname' => is_string($teamname) ? $teamname : 'Free Agent',
                'exp' => StatsSanitizer::toInt($row['exp'] ?? null),
                'stamina' => StatsSanitizer::toInt($row['stamina'] ?? null),
                'ratings' => [
                    'r_fga' => StatsSanitizer::toInt($row['r_fga'] ?? null),
                    'r_fgp' => StatsSanitizer::toInt($row['r_fgp'] ?? null),
                    'r_fta' => StatsSanitizer::toInt($row['r_fta'] ?? null),
                    'r_ftp' => StatsSanitizer::toInt($row['r_ftp'] ?? null),
                    'r_3ga' => StatsSanitizer::toInt($row['r_3ga'] ?? null),
                    'r_3gp' => StatsSanitizer::toInt($row['r_3gp'] ?? null),
                    'r_orb' => StatsSanitizer::toInt($row['r_orb'] ?? null),
                    'r_drb' => StatsSanitizer::toInt($row['r_drb'] ?? null),
                    'r_ast' => StatsSanitizer::toInt($row['r_ast'] ?? null),
                    'r_stl' => StatsSanitizer::toInt($row['r_stl'] ?? null),
                    'r_tvr' => StatsSanitizer::toInt($row['r_tvr'] ?? null),
                    'r_blk' => StatsSanitizer::toInt($row['r_blk'] ?? null),
                    'oo' => StatsSanitizer::toInt($row['oo'] ?? null),
                    'r_drive_off' => StatsSanitizer::toInt($row['r_drive_off'] ?? null),
                    'po' => StatsSanitizer::toInt($row['po'] ?? null),
                    'r_trans_off' => StatsSanitizer::toInt($row['r_trans_off'] ?? null),
                    'od' => StatsSanitizer::toInt($row['od'] ?? null),
                    'dd' => StatsSanitizer::toInt($row['dd'] ?? null),
                    'pd' => StatsSanitizer::toInt($row['pd'] ?? null),
                    'td' => StatsSanitizer::toInt($row['td'] ?? null),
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
            $demands[StatsSanitizer::toInt($row['pid'] ?? null)] = [
                'dem1' => StatsSanitizer::toInt($row['dem1'] ?? null),
                'dem2' => StatsSanitizer::toInt($row['dem2'] ?? null),
                'dem3' => StatsSanitizer::toInt($row['dem3'] ?? null),
                'dem4' => StatsSanitizer::toInt($row['dem4'] ?? null),
                'dem5' => StatsSanitizer::toInt($row['dem5'] ?? null),
                'dem6' => StatsSanitizer::toInt($row['dem6'] ?? null),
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
}
