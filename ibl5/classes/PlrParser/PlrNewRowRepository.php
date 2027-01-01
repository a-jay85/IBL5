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
     * @see PlrNewRowRepositoryInterface::hasOpenDraftPicks()
     */
    public function hasOpenDraftPicks(): bool
    {
        return $this->fetchOne(
            'SELECT 1 AS open_pick FROM `ibl_draft` d
             WHERE d.`player` = \'\'
               AND d.`year` = (SELECT MAX(`year`) FROM `ibl_draft` WHERE `player` <> \'\')
             LIMIT 1',
        ) !== null;
    }

    /**
     * @see PlrNewRowRepositoryInterface::hasDraftedClassPlayer()
     */
    public function hasDraftedClassPlayer(): bool
    {
        return $this->fetchOne('SELECT 1 AS picked FROM `ibl_draft_class` WHERE `drafted` = 1 LIMIT 1') !== null;
    }

    /**
     * @see PlrNewRowRepositoryInterface::getMaxPid()
     */
    public function getMaxPid(): int
    {
        $row = $this->fetchOne(
            'SELECT COALESCE(MAX(`pid`), 0) AS max_pid FROM `ibl_plr` WHERE `pid` <= ?',
            'i',
            10 ** PlrFileWriter::WIDTH_PID - 1,
        );

        if ($row === null) {
            return 0;
        }

        return self::scalarToInt($row['max_pid']);
    }

    /**
     * @see PlrNewRowRepositoryInterface::getUndraftedCandidates()
     */
    public function getUndraftedCandidates(int $firstPid): array
    {
        // LEFT(..., 32) cuts the name the way DraftRepository::createPlayerFromDraftClass does,
        // so a drafted player's row always matches and is never written twice.
        // A same-name row is somebody else when it holds a draft round and either comes from an
        // earlier draft year or is explained by a drafted class row. Every other one blocks.
        $rows = $this->fetchAll(
            'SELECT LEFT(dc.name, 32) AS name, dc.name AS dc_name,
                    COALESCE(dc.age, 0) AS age, COALESCE(dc.pos, \'\') AS pos,
                    COALESCE(dc.oo, 0) AS oo, COALESCE(dc.od, 0) AS od, COALESCE(dc.r_drive_off, 0) AS r_drive_off,
                    COALESCE(dc.dd, 0) AS dd, COALESCE(dc.po, 0) AS po, COALESCE(dc.pd, 0) AS pd,
                    COALESCE(dc.r_trans_off, 0) AS r_trans_off, COALESCE(dc.td, 0) AS td,
                    COALESCE(dc.talent, 0) AS talent, COALESCE(dc.skill, 0) AS skill,
                    COALESCE(dc.intangibles, 0) AS intangibles,
                    dc.fga, dc.fgp, dc.fta, dc.ftp, dc.r_3ga, dc.r_3gp,
                    dc.orb, dc.drb, dc.ast, dc.stl, dc.tvr, dc.blk,
                    dc.height_in, dc.weight_lb, dc.peak_age, dc.clutch,
                    dc.consistency, dc.games, dc.avg_min, dc.pf
             FROM `ibl_draft_class` dc
             WHERE (dc.drafted IS NULL OR dc.drafted = 0)
               AND NOT EXISTS (
                 SELECT 1 FROM `ibl_plr` p
                 WHERE p.name = LEFT(dc.name, 32)
                   AND NOT (
                     COALESCE(p.draftround, 0) > 0
                     AND (
                       COALESCE(p.draftyear > 0 AND p.draftyear < (
                         SELECT MAX(d.`year`) FROM `ibl_draft` d WHERE d.`player` <> \'\'
                       ), 0)
                       OR EXISTS (
                         SELECT 1 FROM `ibl_draft_class` mate
                         WHERE mate.drafted = 1 AND LEFT(mate.name, 32) = p.name
                       )
                     )
                   )
               )
             ORDER BY dc.id',
        );

        $candidates = [];
        foreach ($rows as $position => $row) {
            $row['pid'] = $firstPid + $position;
            $row['teamid'] = 0;
            $row['draftround'] = 0;
            $row['draftpickno'] = 0;
            $candidates[] = self::toCandidate($row);
        }

        return $candidates;
    }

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
                    dc.consistency, dc.games, dc.avg_min, dc.pf,
                    (dc.pos = p.pos AND dc.age = p.age AND dc.oo = p.oo AND dc.od = p.od
                     AND dc.r_drive_off = p.r_drive_off AND dc.dd = p.dd AND dc.po = p.po AND dc.pd = p.pd
                     AND dc.r_trans_off = p.r_trans_off AND dc.td = p.td AND dc.talent = p.talent
                     AND dc.skill = p.skill AND dc.intangibles = p.intangibles) AS profile_match
             FROM `ibl_plr` p
             LEFT JOIN `ibl_draft_class` dc ON dc.name = p.name
             WHERE p.exp = 0 AND p.retired = 0 AND p.pid <> 0
             ORDER BY p.pid, dc.id',
        );

        $rowsByPid = [];
        foreach ($rows as $row) {
            $rowsByPid[self::scalarToInt($row['pid'])][] = $row;
        }

        $candidates = [];
        foreach ($rowsByPid as $rowsForPid) {
            $candidates[] = self::toCandidate(self::pickClassRow($rowsForPid));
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

    /**
     * One player joins to every draft-class row with his name. Keep the row whose copied
     * columns equal his. When several rows share the name and none, or more than one, matches,
     * blank the class columns so the export warns and writes nothing for him.
     *
     * @param non-empty-list<array<string, mixed>> $rows
     * @return array<string, mixed>
     */
    private static function pickClassRow(array $rows): array
    {
        if (count($rows) === 1) {
            return $rows[0];
        }

        $matches = array_values(array_filter(
            $rows,
            static fn (array $row): bool => $row['profile_match'] !== null && self::scalarToInt($row['profile_match']) === 1,
        ));
        if (count($matches) === 1) {
            return $matches[0];
        }

        // Every row carries the same player columns, so any one of them will do.
        $unmatched = reset($rows);
        foreach (['dc_name', ...self::DRAFT_CLASS_RATING_COLUMNS, ...self::DRAFT_CLASS_OPTIONAL_COLUMNS] as $column) {
            $unmatched[$column] = null;
        }

        return $unmatched;
    }

    /**
     * @param array<string, mixed> $row
     * @return RookieCandidate
     */
    private static function toCandidate(array $row): array
    {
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
        return $candidate;
    }
}
