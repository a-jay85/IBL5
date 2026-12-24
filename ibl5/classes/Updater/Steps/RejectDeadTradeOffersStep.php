<?php

declare(strict_types=1);

namespace Updater\Steps;

use Repositories\Contracts\TeamIdentityRepositoryInterface;
use Trading\Contracts\TradeAutoRejectServiceInterface;
use Trading\TradeAutoRejectService;
use Updater\Contracts\PipelineStepInterface;
use Updater\StepResult;

/**
 * Call off pending trade offers that hold a player or pick that can no longer be sent.
 */
class RejectDeadTradeOffersStep implements PipelineStepInterface
{
    public function __construct(
        private readonly TradeAutoRejectServiceInterface $autoReject,
    ) {
    }

    public static function fromDb(\mysqli $db, TeamIdentityRepositoryInterface $teamIdentity): self
    {
        return new self(TradeAutoRejectService::fromDb($db, $teamIdentity));
    }

    public function getLabel(): string
    {
        return 'Dead trade offers rejected';
    }

    public function execute(): StepResult
    {
        try {
            $counts = $this->autoReject->sweep();
        } catch (\Throwable $e) {
            return StepResult::failure($this->getLabel(), 'Trade sweep failed: ' . get_class($e));
        }

        $detail = "pending={$counts['pending']} rejected={$counts['rejected']} failed={$counts['failed']}";
        if ($counts['failed'] > 0) {
            return StepResult::failure($this->getLabel(), $detail);
        }

        return StepResult::success($this->getLabel(), $detail);
    }
}
