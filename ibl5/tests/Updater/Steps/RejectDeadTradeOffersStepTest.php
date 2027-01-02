<?php

declare(strict_types=1);

namespace Tests\Updater\Steps;

use PHPUnit\Framework\TestCase;
use Trading\Contracts\TradeAutoRejectServiceInterface;
use Updater\Steps\RejectDeadTradeOffersStep;

/**
 * @covers \Updater\Steps\RejectDeadTradeOffersStep
 */
class RejectDeadTradeOffersStepTest extends TestCase
{
    public function testStepReportsSweepCounts(): void
    {
        $autoReject = self::createStub(TradeAutoRejectServiceInterface::class);
        $autoReject->method('sweep')->willReturn(['pending' => 4, 'rejected' => 2, 'failed' => 0]);

        $result = (new RejectDeadTradeOffersStep($autoReject))->execute();

        self::assertTrue($result->success);
        self::assertSame('pending=4 rejected=2 failed=0', $result->detail);
    }

    public function testStepFailsWhenAnOfferFails(): void
    {
        $autoReject = self::createStub(TradeAutoRejectServiceInterface::class);
        $autoReject->method('sweep')->willReturn(['pending' => 4, 'rejected' => 1, 'failed' => 1]);

        $result = (new RejectDeadTradeOffersStep($autoReject))->execute();

        self::assertFalse($result->success);
        self::assertSame('pending=4 rejected=1 failed=1', $result->errorMessage);
    }

    public function testStepFailsWhenTheSweepThrows(): void
    {
        $autoReject = self::createStub(TradeAutoRejectServiceInterface::class);
        $autoReject->method('sweep')->willThrowException(new \RuntimeException('secret detail'));

        $result = (new RejectDeadTradeOffersStep($autoReject))->execute();

        self::assertFalse($result->success);
        self::assertSame('Trade sweep failed: RuntimeException', $result->errorMessage);
    }
}
