<?php

declare(strict_types=1);

namespace Updater\Steps;

use Repositories\Contracts\TeamIdentityRepositoryInterface;
use Trading\UnsendableTradeOfferSweeper;
use Updater\Contracts\PipelineStepInterface;
use Updater\StepResult;

/**
 * Decline pending trade offers a team can no longer send, after the .plr import.
 *
 * The import can move players between teams. The same sweep also runs from
 * scripts/declineUnsendableTrades.php on a cron, so a failure here never breaks
 * the sim pipeline.
 */
class DeclineUnsendableTradesStep implements PipelineStepInterface
{
    public function __construct(
        private readonly UnsendableTradeOfferSweeper $sweeper,
    ) {
    }

    public static function fromDb(\mysqli $db, TeamIdentityRepositoryInterface $teamRepository): self
    {
        return new self(UnsendableTradeOfferSweeper::fromDb($db, $teamRepository));
    }

    public function getLabel(): string
    {
        return 'Unsendable trade offers declined';
    }

    public function execute(): StepResult
    {
        $lines = [];

        try {
            $result = $this->sweeper->sweep(false, static function (string $line) use (&$lines): void {
                $lines[] = $line;
            });
        } catch (\Throwable $e) {
            return StepResult::skipped($this->getLabel(), 'Trade offer sweep unavailable: ' . get_class($e), $lines);
        }

        // messages, not capturedLog: the lines hold names from the database, so the page must escape them.
        // A partly failed sweep still shows them, because the offers it did decline are gone for good.
        if ($result['failed'] > 0) {
            return StepResult::skipped(
                $this->getLabel(),
                "Trade offer sweep failed on {$result['failed']} offer(s); the cron worker retries them.",
                $lines
            );
        }

        return StepResult::success($this->getLabel(), messages: $lines);
    }
}
