<?php

declare(strict_types=1);

namespace PlrParser;

use PlrParser\Contracts\PlrNewRowRepositoryInterface;

/**
 * Reads the data the offseason export needs to write new rookie rows.
 *
 * @phpstan-import-type RookieCandidate from PlrNewRowRepositoryInterface
 */
class PlrNewRowRepository extends \Database\BaseMysqliRepository implements PlrNewRowRepositoryInterface
{
    private const DRAFT_CLASS_RATING_COLUMNS = [
        'fga', 'fgp', 'fta', 'ftp', 'r_3ga', 'r_3gp', 'orb', 'drb', 'ast', 'stl', 'tvr', 'blk',
    ];

    private const DRAFT_CLASS_OPTIONAL_COLUMNS = [
        'height_in', 'weight_lb', 'peak_age', 'clutch', 'consistency', 'games', 'avg_min', 'pf',
    ];

    /**
     * @see PlrNewRowRepositoryInterface::getRookieCandidates()
     */
    public function getRookieCandidates(): array
    {
        $rows = $this->fetchAll(
            'SELECT p.pid, p.teamid, p.name, p.age, p.pos,
                    p.oo, p.od, p.r_drive_off, p.dd, p.po, p.pd, p.r_trans_off, p.td,
                    p.talent, p.skill, p.intangibles, p.draftround, p.draftpickno,
                    dc.name AS dc_name,
                    dc.fga, dc.fgp, dc.fta, dc.ftp, dc.r_3ga, dc.r_3gp,
                    dc.orb, dc.drb, dc.ast, dc.stl, dc.tvr, dc.blk,
                    dc.height_in, dc.weight_lb, dc.peak_age, dc.clutch,
                    dc.consistency, dc.games, dc.avg_min, dc.pf
             FROM `ibl_plr` p
             LEFT JOIN `ibl_draft_class` dc ON dc.name = p.name
             WHERE p.exp = 0 AND p.retired = 0 AND p.pid <> 0
             ORDER BY p.pid',
        );

        $candidates = [];
        foreach ($rows as $row) {
            $candidate = [
                'pid' => self::scalarToInt($row['pid']),
                'teamid' => self::scalarToInt($row['teamid']),
                'name' => self::scalarToString($row['name']),
                'age' => self::scalarToInt($row['age']),
                'pos' => self::scalarToString($row['pos']),
                'oo' => self::scalarToInt($row['oo']),
                'od' => self::scalarToInt($row['od']),
                'r_drive_off' => self::scalarToInt($row['r_drive_off']),
                'dd' => self::scalarToInt($row['dd']),
                'po' => self::scalarToInt($row['po']),
                'pd' => self::scalarToInt($row['pd']),
                'r_trans_off' => self::scalarToInt($row['r_trans_off']),
                'td' => self::scalarToInt($row['td']),
                'talent' => self::scalarToInt($row['talent']),
                'skill' => self::scalarToInt($row['skill']),
                'intangibles' => self::scalarToInt($row['intangibles']),
                'draftround' => self::scalarToInt($row['draftround']),
                'draftpickno' => self::scalarToInt($row['draftpickno']),
                'dc_name' => $row['dc_name'] === null ? null : self::scalarToString($row['dc_name']),
            ];
            foreach (self::DRAFT_CLASS_RATING_COLUMNS as $column) {
                $candidate[$column] = $row[$column] === null ? null : self::scalarToInt($row[$column]);
            }
            foreach (self::DRAFT_CLASS_OPTIONAL_COLUMNS as $column) {
                $candidate[$column] = $row[$column] === null ? null : self::scalarToInt($row[$column]);
            }
            /** @var RookieCandidate $candidate */
            $candidates[] = $candidate;
        }

        return $candidates;
    }

    /**
     * @see PlrNewRowRepositoryInterface::getPositionBodyAverages()
     */
    public function getPositionBodyAverages(): array
    {
        $averages = [];

        $byPosition = $this->fetchAll(
            'SELECT pos, ROUND(AVG(htft * 12 + htin)) AS height_in, ROUND(AVG(wt)) AS weight_lb
             FROM `ibl_plr`
             WHERE retired = 0 AND (htft * 12 + htin) > 0
             GROUP BY pos',
        );
        foreach ($byPosition as $row) {
            $averages[self::scalarToString($row['pos'])] = [
                'height_in' => self::scalarToInt($row['height_in']),
                'weight_lb' => self::scalarToInt($row['weight_lb']),
            ];
        }

        // HAVING drops the all-NULL row AVG returns when no player qualifies.
        $overallRows = $this->fetchAll(
            'SELECT ROUND(AVG(htft * 12 + htin)) AS height_in, ROUND(AVG(wt)) AS weight_lb
             FROM `ibl_plr`
             WHERE retired = 0 AND (htft * 12 + htin) > 0
             HAVING height_in IS NOT NULL AND weight_lb IS NOT NULL',
        );
        foreach ($overallRows as $overall) {
            $averages['ALL'] = [
                'height_in' => self::scalarToInt($overall['height_in']),
                'weight_lb' => self::scalarToInt($overall['weight_lb']),
            ];
        }

        return $averages;
    }
}
