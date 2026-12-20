<?php

declare(strict_types=1);

namespace OffseasonChecklist;

/**
 * Joins the step registry to live DB status and the step log, and runs the action steps.
 */
final class OffseasonChecklistService
{
    private \Psr\Log\LoggerInterface $logger;

    public function __construct(
        private readonly OffseasonRepository $repository,
        private readonly DraftPickRolloverService $rolloverService,
        private readonly ChampionAwardService $championAwardService,
        ?\Psr\Log\LoggerInterface $logger = null,
    ) {
        $this->logger = $logger ?? \Logging\LoggerFactory::getChannel('admin');
    }

    /**
     * One entry per registry step, in registry order.
     *
     * @return list<array{step: OffseasonStep, status: ?bool, lastRun: ?array{ran_at: string, season_year: int, actor: ?string, summary: string}}>
     */
    public function rows(int $seasonYear): array
    {
        $lastRuns = $this->repository->lastStepRuns();

        $rows = [];
        foreach (OffseasonStepRegistry::steps() as $step) {
            $rows[] = [
                'step' => $step,
                'status' => $step->status === null ? null : ($step->status)($this->repository, $seasonYear),
                'lastRun' => $lastRuns[$step->key] ?? null,
            ];
        }

        return $rows;
    }

    /**
     * @return array{success: bool, message: string}
     */
    public function runAction(string $stepKey, int $seasonYear, string $phase, ?string $actor): array
    {
        $result = match ($stepKey) {
            'champion_award' => $this->championAwardService->run($seasonYear),
            'draft_pick_rollover' => $this->rolloverService->run($seasonYear, $phase),
            default => ['success' => false, 'message' => 'Unknown offseason action.'],
        };

        if ($result['success']) {
            $this->repository->recordStepRun($stepKey, $seasonYear, $actor, $result['message']);
        }

        $this->logger->info('admin_action', [
            'action' => $stepKey,
            'success' => $result['success'],
            'message' => $result['message'],
        ]);

        return $result;
    }
}
