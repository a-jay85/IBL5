<?php

declare(strict_types=1);

namespace Updater\Steps;

use League\LeagueContext;
use LeagueConfig\Contracts\LeagueConfigRepositoryInterface;
use LeagueConfig\LeagueConfigService;
use LeagueConfig\LeagueConfigView;
use Updater\Contracts\JsbSourceResolverInterface;
use Updater\Contracts\PipelineStepInterface;
use Updater\StepResult;

/**
 * Step 1: Import league config from .lge data.
 *
 * Reads .lge contents via JsbSourceResolver (archive-first, disk-fallback).
 * Skips if already imported for the current season or if the data is unavailable.
 */
class ImportLeagueConfigStep implements PipelineStepInterface
{
    public function __construct(
        private readonly LeagueConfigRepositoryInterface $repository,
        private readonly LeagueConfigService $service,
        private readonly LeagueConfigView $view,
        private readonly int $seasonEndingYear,
        private readonly JsbSourceResolverInterface $sourceResolver,
        private readonly ?LeagueContext $leagueContext = null,
    ) {
    }

    public function getLabel(): string
    {
        return 'League config';
    }

    public function execute(): StepResult
    {
        if ($this->repository->hasConfigForSeason($this->seasonEndingYear)) {
            return StepResult::skipped($this->getLabel(), 'Already imported for ' . $this->seasonEndingYear);
        }

        $lgeData = $this->sourceResolver->getContents('lge');
        if ($lgeData === null) {
            return StepResult::skipped($this->getLabel(), 'No IBL5.lge file found (skipped)');
        }

        $lgeResult = $this->service->processLgeData($lgeData);
        $inlineHtml = $this->view->renderParseResult($lgeResult);

        if (!$lgeResult['success']) {
            $error = is_string($lgeResult['error'] ?? null) ? $lgeResult['error'] : 'Unknown error';
            return StepResult::failure($this->getLabel() . ' import failed', $error);
        }

        if ($this->leagueContext === null || !$this->leagueContext->isOlympics()) {
            $discrepancies = $this->service->crossCheckWithFranchiseSeasons(
                $lgeResult['season_ending_year'],
            );
            if ($discrepancies !== []) {
                $inlineHtml .= $this->view->renderCrossCheckResults($discrepancies);
            }
        }

        return StepResult::success($this->getLabel() . ' imported', inlineHtml: $inlineHtml);
    }
}
