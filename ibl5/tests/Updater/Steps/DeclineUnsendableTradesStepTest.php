<?php

declare(strict_types=1);

namespace Tests\Updater\Steps;

use PHPUnit\Framework\TestCase;
use Trading\UnsendableTradeOfferSweeper;
use Updater\Steps\DeclineUnsendableTradesStep;

class DeclineUnsendableTradesStepTest extends TestCase
{
    public function testStepRunsLiveSweepAndLogsLines(): void
    {
        $sweeper = $this->createMock(UnsendableTradeOfferSweeper::class);
        $sweeper->expects(self::once())->method('sweep')->willReturnCallback(
            static function (bool $dryRun, \Closure $out): array {
                self::assertFalse($dryRun);
                $out('offer 7: gone');
                $out('pending=1 dead=1 declined=1 failed=0');

                return ['pending' => 1, 'dead' => 1, 'declined' => 1, 'failed' => 0];
            }
        );

        $result = (new DeclineUnsendableTradesStep($sweeper))->execute();

        self::assertTrue($result->success);
        self::assertSame("offer 7: gone\npending=1 dead=1 declined=1 failed=0", $result->capturedLog);
        self::assertTrue($result->collapsibleLog);
    }

    public function testStepReportsFailedSweep(): void
    {
        $partly = self::createStub(UnsendableTradeOfferSweeper::class);
        $partly->method('sweep')->willReturn(['pending' => 2, 'dead' => 2, 'declined' => 1, 'failed' => 1]);
        $broken = self::createStub(UnsendableTradeOfferSweeper::class);
        $broken->method('sweep')->willThrowException(new \RuntimeException('db gone'));

        self::assertSame(
            'Trade offer sweep failed on 1 offer(s); the cron worker retries them.',
            (new DeclineUnsendableTradesStep($partly))->execute()->detail
        );
        self::assertSame(
            'Trade offer sweep unavailable: RuntimeException',
            (new DeclineUnsendableTradesStep($broken))->execute()->detail
        );
    }
}
