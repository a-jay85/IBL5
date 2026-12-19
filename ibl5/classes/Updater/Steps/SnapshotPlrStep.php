<?php

declare(strict_types=1);

namespace Updater\Steps;

use JsbParser\Contracts\JsbImportRepositoryInterface;
use PlrParser\Contracts\PlrParserServiceInterface;
use PlrParser\PlrImportMode;
use Updater\Contracts\JsbSourceResolverInterface;
use Updater\Contracts\PipelineStepInterface;
use Updater\StepResult;

/**
 * Snapshot current-season player stats into `ibl_plr_snapshots`.
 *
 * The season phase picks the snapshot rows:
 * - Preseason: 'preseason' only. Each Preseason run upserts it, so the row holds the
 *   last Preseason .plr state. PreseasonContinuityCheckStep compares it against the
 *   HEAT and Regular Season .plr to flag manual Preseason edits that were lost.
 * - HEAT: no row. The step returns skipped.
 * - Every other phase: 'end-of-season' when a champion has been determined,
 *   'mid-season' otherwise. Playoffs runs also write 'playoffs'. Offseason runs keep
 *   overwriting the season's 'mid-season' row, so 'playoffs' is the last snapshot of
 *   the season that nothing overwrites later.
 *
 * Preseason and HEAT .plr stats are exhibition games. RefreshIblHistStep ranks a
 * 'mid-season' or 'end-of-season' row as a normal season line, so neither phase may
 * write one.
 *
 * IBL-only — Olympics league does not use this step.
 */
final class SnapshotPlrStep implements PipelineStepInterface
{
    public function __construct(
        private readonly PlrParserServiceInterface $plrService,
        private readonly JsbImportRepositoryInterface $jsbRepo,
        private readonly int $seasonEndingYear,
        private readonly JsbSourceResolverInterface $sourceResolver,
        private readonly string $seasonPhase,
    ) {
    }

    public function getLabel(): string
    {
        return 'Player snapshot';
    }

    public function execute(): StepResult
    {
        if ($this->seasonPhase === 'HEAT') {
            return StepResult::skipped($this->getLabel(), 'HEAT games are not season stats');
        }

        $data = $this->sourceResolver->getContents('plr');
        if ($data === null) {
            return StepResult::skipped($this->getLabel(), 'PLR file not found');
        }

        if ($this->seasonPhase === 'Preseason') {
            $phases = ['preseason'];
        } else {
            $phases = [
                $this->jsbRepo->hasChampionForSeason($this->seasonEndingYear)
                    ? 'end-of-season'
                    : 'mid-season',
            ];
            if ($this->seasonPhase === 'Playoffs') {
                $phases[] = 'playoffs';
            }
        }

        $details = [];
        foreach ($phases as $phase) {
            $result = $this->plrService->processPlrDataForYear(
                $data,
                $this->seasonEndingYear,
                PlrImportMode::Snapshot,
                $phase,
                'current-season',
            );
            if ($result->errors !== []) {
                return StepResult::failure($this->getLabel(), implode(' ', $result->errors));
            }
            $details[] = $phase . ': ' . $result->summary();
        }

        return StepResult::success(
            $this->getLabel(),
            implode('; ', $details),
        );
    }
}
