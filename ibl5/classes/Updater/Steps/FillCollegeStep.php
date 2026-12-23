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
 * A row is filled only when exactly one ibl_draft row and exactly one ibl_plr
 * row hold the slot, and every known college for that name and draft year
 * agrees. Only blank values are ever written.
 *
 * Colleges are known by name, so a name two people share in one draft year fills
 * nobody. The name counts as shared when two ibl_draft slots, two drafted
 * ibl_draft_class rows or two ibl_plr rows of that year hold it, whether or not
 * they have a college. This also keeps CollegeLookupRepository::approve()'s
 * refusal to write to namesakes in force after the import.
 */
class FillCollegeStep implements PipelineStepInterface
{
    use MysqliExecTrait;

    /**
     * Static SQL: no user input and no bound values.
     *
     * Derived table `c` holds the known colleges: approved lookups, plus the
     * drafted rows of the current class. ibl_draft_class has no year, so its
     * rows belong to the newest draft that has a pick. Derived table `u` is
     * grouped, which forces materialization and avoids error 1093 (target
     * table read in the same UPDATE).
     *
     * Derived table `d` holds the shared names. It counts rows before the
     * blank-college filter in `c`, so a namesake with no college still counts.
     * Names are cut to 32 characters, the length ibl_plr.name holds.
     */
    private const FILL_COLLEGE_SQL = <<<'SQL'
        UPDATE `ibl_plr` p
        JOIN (
          SELECT `year` AS y, `round` AS r, `pick` AS k, LEFT(MIN(`player`), 32) AS nm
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
        JOIN (
          SELECT y, nm, MIN(college) AS college
          FROM (
            SELECT `draft_year` AS y, LEFT(`player_name`, 32) AS nm, `approved_college` AS college
            FROM `ibl_college_lookups`
            WHERE `status` = 'approved'
            UNION ALL
            SELECT (SELECT MAX(`year`) FROM `ibl_draft` WHERE `player` <> ''), LEFT(`name`, 32), `college`
            FROM `ibl_draft_class`
            WHERE `drafted` = 1
          ) known
          WHERE college <> ''
          GROUP BY y, nm
          HAVING COUNT(DISTINCT college) = 1
        ) c ON c.y = s.y AND c.nm = s.nm
        LEFT JOIN (
          SELECT y, nm
          FROM (
            SELECT 'slot' AS src, `year` AS y, LEFT(`player`, 32) AS nm
            FROM `ibl_draft`
            WHERE `player` <> ''
            UNION ALL
            SELECT 'class', (SELECT MAX(`year`) FROM `ibl_draft` WHERE `player` <> ''), LEFT(`name`, 32)
            FROM `ibl_draft_class`
            WHERE `drafted` = 1
            UNION ALL
            SELECT 'player', `draftyear`, `name`
            FROM `ibl_plr`
          ) holders
          GROUP BY src, y, nm
          HAVING COUNT(*) > 1
        ) d ON d.y = s.y AND d.nm = s.nm
        SET p.college = c.college
        WHERE COALESCE(p.college, '') = '' AND d.nm IS NULL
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
            $filled = $this->dbExec(self::FILL_COLLEGE_SQL);
        } catch (\Exception $e) {
            $errorMessage = 'Failed to fill college from the draft tables: ' . $e->getMessage();
            $this->logger->error('FillCollegeStep database error', ['error' => $errorMessage]);
            throw new \RuntimeException($errorMessage, 1002);
        }

        $this->logger->info('FillCollegeStep filled rows', ['rows' => $filled]);

        return StepResult::success($this->getLabel());
    }
}
