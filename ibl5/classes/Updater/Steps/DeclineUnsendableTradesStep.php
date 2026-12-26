<?php

declare(strict_types=1);

namespace Updater\Steps;

use Psr\Log\LoggerInterface;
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
    /**
     * Optional PSR-3 logger. When null, falls back to LoggerFactory::getChannel('trade').
     */
    private readonly LoggerInterface $logger;

    public function __construct(
        private readonly UnsendableTradeOfferSweeper $sweeper,
        ?LoggerInterface $logger = null,
    ) {
        $this->logger = $logger ?? \Logging\LoggerFactory::getChannel('trade');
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
            $this->logger->error('unsendable_trade_offer_sweep_failed', [
                'exception' => get_class($e),
                'error' => $e->getMessage(),
                'file' => $e->getFile(),
                'line' => $e->getLine(),
            ]);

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
