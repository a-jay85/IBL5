<?php

declare(strict_types=1);

namespace Tests\Updater\Steps;

use PHPUnit\Framework\TestCase;
use Psr\Log\LoggerInterface;
use Trading\UnsendableTradeOfferSweeper;
use Updater\Steps\DeclineUnsendableTradesStep;
use Updater\UpdaterController;
use Updater\UpdaterService;
use Updater\UpdaterView;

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
        self::assertFalse($result->skipped);
        self::assertSame(['offer 7: gone', 'pending=1 dead=1 declined=1 failed=0'], $result->messages);
        // capturedLog is printed as raw HTML, and these lines hold names from the database.
        self::assertSame('', $result->capturedLog);
    }

    public function testUpdaterPageEscapesNamesFromTheSweep(): void
    {
        $html = $this->renderOnUpdaterPage(['offer 7: The league has no team named <script>alert(1)</script>.']);

        self::assertStringNotContainsString('<script>', $html);
        self::assertStringContainsString('&lt;script&gt;alert(1)&lt;/script&gt;', $html);
    }

    public function testUpdaterPagePutsEachSweepLineOnItsOwnLine(): void
    {
        $html = $this->renderOnUpdaterPage(['offer 7: gone', 'offer 8: gone']);

        self::assertStringContainsString('<p>offer 7: gone</p><p>offer 8: gone</p>', $html);
    }

    public function testUpdaterPageStillShowsSweepLinesWhenAnOfferFails(): void
    {
        $html = $this->renderOnUpdaterPage(
            ['offer 7: gone <b>', 'offer 8: gone', 'ERROR: offer 8 could not be declined.'],
            failed: 1
        );

        self::assertStringContainsString('Trade offer sweep failed on 1 offer(s)', $html);
        self::assertStringContainsString('<p>offer 7: gone &lt;b&gt;</p>', $html);
        self::assertStringContainsString('<p class="text-error">ERROR: offer 8 could not be declined.</p>', $html);
    }

    public function testStepKeepsLinesFromASweepThatThrows(): void
    {
        $sweeper = self::createStub(UnsendableTradeOfferSweeper::class);
        $sweeper->method('sweep')->willReturnCallback(
            static function (bool $dryRun, \Closure $out): never {
                $out('offer 7: gone');

                throw new \RuntimeException('db gone');
            }
        );

        $result = (new DeclineUnsendableTradesStep($sweeper))->execute();

        self::assertTrue($result->skipped);
        self::assertSame(['offer 7: gone'], $result->messages);
    }

    public function testStepLogsASweepThatThrows(): void
    {
        $exception = new \RuntimeException('finder broke');
        $sweeper = self::createStub(UnsendableTradeOfferSweeper::class);
        $sweeper->method('sweep')->willThrowException($exception);
        $logger = $this->createMock(LoggerInterface::class);
        $logger->expects(self::once())->method('error')->with('unsendable_trade_offer_sweep_failed', [
            'exception' => 'RuntimeException',
            'error' => 'finder broke',
            'file' => $exception->getFile(),
            'line' => $exception->getLine(),
        ]);

        (new DeclineUnsendableTradesStep($sweeper, $logger))->execute();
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

    /**
     * Run the step through the real updater controller and view, and return the page HTML.
     *
     * @param list<string> $lines
     */
    private function renderOnUpdaterPage(array $lines, int $failed = 0): string
    {
        $sweeper = self::createStub(UnsendableTradeOfferSweeper::class);
        $sweeper->method('sweep')->willReturnCallback(
            static function (bool $dryRun, \Closure $out) use ($lines, $failed): array {
                foreach ($lines as $line) {
                    $out($line);
                }

                return ['pending' => 2, 'dead' => 2, 'declined' => 2 - $failed, 'failed' => $failed];
            }
        );
        $result = (new DeclineUnsendableTradesStep($sweeper))->execute();

        $service = self::createStub(UpdaterService::class);
        $service->method('run')->willReturnCallback(
            static function (callable $onStart, callable $onComplete) use ($result): array {
                $onComplete($result);

                return [$result];
            }
        );

        ob_start();
        (new UpdaterController($service, new UpdaterView()))->run();

        return (string) ob_get_clean();
    }
}
