<?php

declare(strict_types=1);

namespace Updater\Steps;

use Updater\Contracts\PipelineStepInterface;
use Updater\StepResult;

/**
 * Fill blank ibl_plr.college after the .plr import.
 *
 * The draft flow and CollegeLookupRepository::approve() write college on the
 * placeholder row (pid 90000+), but
 * LeagueControlPanelRepository::deleteDraftPlaceholders() deletes that row
 * before the import, and the PlrParser upsert never writes college. This step
 * finds the drafted name in ibl_draft by slot (year, round, pick) and copies
 * that prospect's college onto the surviving row.
 *
 * A row is filled only when one ibl_draft row and one ibl_plr row hold the slot.
 * When one prospect holds the name, every known college for that name and draft
 * year must agree. When several do, the player takes the college of the one
 * drafted class row that equals him on position, age and ratings, and stays
 * blank without such a row. Only blank values are ever written.
 */
class FillCollegeStep implements PipelineStepInterface
{
    use MysqliExecTrait;

    /**
     * Shared joins. `s` resolves a draft slot to the drafted name. `u` keeps slots that one
     * ibl_plr row holds; its GROUP BY forces materialization and avoids error 1093 (target
     * table read in the same UPDATE).
     */
    private const SLOT_JOINS = <<<'SQL'
        JOIN (
          SELECT `year` AS y, `round` AS r, `pick` AS k, MIN(`player`) AS nm
          FROM `ibl_draft`
          WHERE `player` <> ''
          GROUP BY `year`, `round`, `pick`
          HAVING COUNT(*) = 1
        ) s ON s.y = p.draftyear AND s.r = p.draftround AND s.k = p.draftpickno
        JOIN (
          SELECT draftyear, draftround, draftpickno
          FROM `ibl_plr`
          WHERE draftround > 0
          GROUP BY draftyear, draftround, draftpickno
          HAVING COUNT(*) = 1
        ) u ON u.draftyear = p.draftyear AND u.draftround = p.draftround AND u.draftpickno = p.draftpickno

        SQL;

    /**
     * Names that do not identify one prospect: drafted twice in a year, or on two drafted rows
     * of the current class. ibl_draft_class has no year, so its rows belong to the newest draft
     * that has a pick.
     */
    private const SHARED_NAMES = <<<'SQL'
        (
          SELECT `year` AS y, `player` AS nm
          FROM `ibl_draft`
          WHERE `player` <> ''
          GROUP BY `year`, `player`
          HAVING COUNT(*) > 1
          UNION
          SELECT (SELECT MAX(`year`) FROM `ibl_draft` WHERE `player` <> ''), `name`
          FROM `ibl_draft_class`
          WHERE `drafted` = 1
          GROUP BY `name`
          HAVING COUNT(*) > 1
        ) n ON n.y = s.y AND n.nm = s.nm

        SQL;

    /**
     * One prospect holds the name. Static SQL: no user input and no bound values.
     * `c` holds the known colleges: approved lookups plus the drafted class rows.
     */
    private const FILL_BY_NAME_SQL = 'UPDATE `ibl_plr` p ' . self::SLOT_JOINS . <<<'SQL'
        JOIN (
          SELECT y, nm, MIN(college) AS college
          FROM (
            SELECT `draft_year` AS y, `player_name` AS nm, `approved_college` AS college
            FROM `ibl_college_lookups`
            WHERE `status` = 'approved'
            UNION ALL
            SELECT (SELECT MAX(`year`) FROM `ibl_draft` WHERE `player` <> ''), `name`, `college`
            FROM `ibl_draft_class`
            WHERE `drafted` = 1
          ) known
          WHERE college <> ''
          GROUP BY y, nm
          HAVING COUNT(DISTINCT college) = 1
        ) c ON c.y = s.y AND c.nm = s.nm
        LEFT JOIN
        SQL . ' ' . self::SHARED_NAMES . <<<'SQL'
        SET p.college = c.college
        WHERE COALESCE(p.college, '') = '' AND n.nm IS NULL
        SQL;

    /**
     * Several prospects hold the name. Only a class row can tell them apart, so the player must
     * equal exactly one drafted class row on every column the draft copied. Approved lookups
     * are keyed by name and are ignored here. Static SQL: no user input and no bound values.
     */
    private const FILL_NAMESAKES_SQL = 'UPDATE `ibl_plr` p ' . self::SLOT_JOINS . 'JOIN ' . self::SHARED_NAMES . <<<'SQL'
        JOIN (
          SELECT `name`, pos, age, oo, od, r_drive_off, dd, po, pd, r_trans_off, td,
                 talent, skill, intangibles, MIN(college) AS college
          FROM `ibl_draft_class`
          WHERE `drafted` = 1
          GROUP BY `name`, pos, age, oo, od, r_drive_off, dd, po, pd, r_trans_off, td,
                   talent, skill, intangibles
          HAVING COUNT(*) = 1 AND MIN(college) <> ''
        ) c ON c.`name` = s.nm
          AND s.y = (SELECT MAX(`year`) FROM `ibl_draft` WHERE `player` <> '')
          AND c.pos = p.pos AND c.age = p.age AND c.oo = p.oo AND c.od = p.od
          AND c.r_drive_off = p.r_drive_off AND c.dd = p.dd AND c.po = p.po AND c.pd = p.pd
          AND c.r_trans_off = p.r_trans_off AND c.td = p.td AND c.talent = p.talent
          AND c.skill = p.skill AND c.intangibles = p.intangibles
        SET p.college = c.college
        WHERE COALESCE(p.college, '') = ''
        SQL;

    /**
     * Optional PSR-3 logger. When null, falls back to LoggerFactory::getChannel('db').
     */
    private \Psr\Log\LoggerInterface $logger;

    public function __construct(
        private readonly \mysqli $db,
        ?\Psr\Log\LoggerInterface $logger = null,
    ) {
        $this->logger = $logger ?? \Logging\LoggerFactory::getChannel('db');
    }

    public function getLabel(): string
    {
        return 'College fill';
    }

    public function execute(): StepResult
    {
        try {
            $filled = $this->dbExec(self::FILL_BY_NAME_SQL) + $this->dbExec(self::FILL_NAMESAKES_SQL);
        } catch (\Exception $e) {
            $errorMessage = 'Failed to fill college from the draft tables: ' . $e->getMessage();
            $this->logger->error('FillCollegeStep database error', ['error' => $errorMessage]);
            throw new \RuntimeException($errorMessage, 1002);
        }

        $this->logger->info('FillCollegeStep filled rows', ['rows' => $filled]);

        return StepResult::success($this->getLabel());
    }
}
