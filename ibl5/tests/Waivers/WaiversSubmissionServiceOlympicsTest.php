<?php

declare(strict_types=1);

namespace Tests\Waivers;

use League\LeagueContext;
use PHPUnit\Framework\TestCase;
use Repositories\Contracts\SalaryCapRepositoryInterface;
use Repositories\Contracts\TeamIdentityRepositoryInterface;
use Season\Season;
use Waivers\Contracts\WaiversProcessorInterface;
use Waivers\Contracts\WaiversRosterSlotCounterInterface;
use Waivers\Contracts\WaiversTeamLockInterface;
use Waivers\WaiversSubmissionService;

/**
 * backlog#2671: add and waive are refused in Olympics context, before any lock, read or write.
 */
class WaiversSubmissionServiceOlympicsTest extends TestCase
{
    private const REFUSAL = 'Waiver moves are not available in the Olympics.';

    public function testSubmitRefusesWaiveInOlympicsContext(): void
    {
        $this->assertRefusedWithoutSideEffects('waive');
    }

    public function testSubmitRefusesAddInOlympicsContext(): void
    {
        $this->assertRefusedWithoutSideEffects('add');
    }

    public function testSubmitTakesTeamLockInIblContext(): void
    {
        $teamIdentityRepo = self::createStub(TeamIdentityRepositoryInterface::class);
        $teamIdentityRepo->method('getTidFromTeamname')->willReturn(7);

        $teamLock = $this->createMock(WaiversTeamLockInterface::class);
        $teamLock->expects($this->once())
            ->method('withTeamLock')
            ->willThrowException(new \RuntimeException('lock reached'));

        $service = new WaiversSubmissionService(
            self::createStub(WaiversProcessorInterface::class),
            self::createStub(SalaryCapRepositoryInterface::class),
            self::createStub(Season::class),
            self::createStub(WaiversRosterSlotCounterInterface::class),
            $teamIdentityRepo,
            $teamLock,
            $this->leagueContext(false)
        );

        try {
            $service->submit(['Action' => 'waive', 'Player_ID' => '42'], 'Metros');
            self::fail('IBL context must reach the team lock');
        } catch (\RuntimeException $e) {
            self::assertSame('lock reached', $e->getMessage());
        }
    }

    private function assertRefusedWithoutSideEffects(string $action): void
    {
        $processor = $this->createMock(WaiversProcessorInterface::class);
        $processor->expects($this->never())->method('processDrop');
        $processor->expects($this->never())->method('processAdd');

        $teamLock = $this->createMock(WaiversTeamLockInterface::class);
        $teamLock->expects($this->never())->method('withTeamLock');

        $salaryCapRepo = $this->createMock(SalaryCapRepositoryInterface::class);
        $salaryCapRepo->expects($this->never())->method(self::anything());

        $slotCounter = $this->createMock(WaiversRosterSlotCounterInterface::class);
        $slotCounter->expects($this->never())->method(self::anything());

        $teamIdentityRepo = $this->createMock(TeamIdentityRepositoryInterface::class);
        $teamIdentityRepo->expects($this->never())->method(self::anything());

        $service = new WaiversSubmissionService(
            $processor,
            $salaryCapRepo,
            self::createStub(Season::class),
            $slotCounter,
            $teamIdentityRepo,
            $teamLock,
            $this->leagueContext(true)
        );

        $result = $service->submit(['Action' => $action, 'Player_ID' => '42'], 'Metros');

        self::assertFalse($result['success']);
        self::assertSame(self::REFUSAL, $result['error'] ?? null);
    }

    private function leagueContext(bool $isOlympics): LeagueContext
    {
        $context = self::createStub(LeagueContext::class);
        $context->method('isOlympics')->willReturn($isOlympics);

        return $context;
    }
}
