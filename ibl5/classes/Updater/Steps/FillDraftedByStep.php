<?php

declare(strict_types=1);

namespace Updater\Steps;

use Updater\Contracts\PipelineStepInterface;
use Updater\StepResult;

/**
 * Fill blank ibl_plr.draftedby after the .plr import.
 *
 * The draft flow stamps draftedby on the placeholder row (pid 90000+), but
 * LeagueControlPanelRepository::deleteDraftPlaceholders() deletes that row
 * before the import, and the PlrParser upsert never writes draftedby. This
 * step re-fills it on the surviving row from the ibl_draft slot
 * (year, round, pick) that the draft flow wrote.
 *
 * A row is filled only when exactly one usable ibl_draft row and exactly one
 * blank ibl_plr row hold the slot. Team names longer than the varchar(16)
 * column are skipped. Only blank values are ever written.
 */
class FillDraftedByStep implements PipelineStepInterface
{
    use MysqliExecTrait;

    /**
     * Static SQL: no user input and no bound values.
     *
     * Derived table `s` keeps a source slot held by exactly one usable
     * ibl_draft row. Derived table `u` keeps a target slot held by exactly
     * one blank ibl_plr row; its GROUP BY also forces materialization, which
     * avoids error 1093 (target table read in the same UPDATE).
     */
    private const FILL_FROM_DRAFT_SQL = <<<'SQL'
        UPDATE `ibl_plr` p
        JOIN (
          SELECT `year` AS y, `round` AS r, `pick` AS k, MIN(team) AS team
          FROM `ibl_draft`
          WHERE team <> '' AND CHAR_LENGTH(team) <= 16
          GROUP BY `year`, `round`, `pick`
          HAVING COUNT(*) = 1
        ) s ON s.y = p.draftyear AND s.r = p.draftround AND s.k = p.draftpickno
        JOIN (
          SELECT draftyear, draftround, draftpickno
          FROM `ibl_plr`
          WHERE COALESCE(draftedby, '') = '' AND draftround > 0
          GROUP BY draftyear, draftround, draftpickno
          HAVING COUNT(*) = 1
        ) u ON u.draftyear = p.draftyear AND u.draftround = p.draftround AND u.draftpickno = p.draftpickno
        SET p.draftedby = s.team,
            p.draftedbycurrentname = IF(COALESCE(p.draftedbycurrentname, '') = '', s.team, p.draftedbycurrentname)
        WHERE COALESCE(p.draftedby, '') = '' AND p.draftround > 0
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
        return 'Drafted-by fill';
    }

    public function execute(): StepResult
    {
        try {
            $filled = $this->dbExec(self::FILL_FROM_DRAFT_SQL);
        } catch (\Exception $e) {
            $errorMessage = 'Failed to fill draftedby from the draft table: ' . $e->getMessage();
            $this->logger->error('FillDraftedByStep database error', ['error' => $errorMessage]);
            throw new \RuntimeException($errorMessage, 1002);
        }

        $this->logger->info('FillDraftedByStep filled rows', ['rows' => $filled]);

        return StepResult::success($this->getLabel());
    }
}
