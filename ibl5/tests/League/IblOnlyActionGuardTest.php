<?php

declare(strict_types=1);

namespace Tests\League;

use League\IblOnlyActionGuard;
use League\LeagueContext;
use PHPUnit\Framework\TestCase;

class IblOnlyActionGuardTest extends TestCase
{
    public function testRefusesInOlympicsContext(): void
    {
        $this->assertTrue($this->guardFor(true)->isRefused());
    }

    public function testAllowsIblContext(): void
    {
        $this->assertFalse($this->guardFor(false)->isRefused());
    }

    public function testRefusalHtmlTellsTheUserNothingChanged(): void
    {
        $html = $this->guardFor(true)->refusalHtml();

        $this->assertStringContainsString('nothing was changed', $html);
        $this->assertStringContainsString('Switch to the IBL', $html);
    }

    public function testRefusalHtmlPutsTheMessageInsideTheAlertBox(): void
    {
        $this->assertSame(
            '<div role="status" class="d-alert d-alert-warning mb-4">' . IblOnlyActionGuard::REFUSAL_TEXT . '</div>',
            $this->guardFor(true)->refusalHtml(),
        );
    }

    private function guardFor(bool $isOlympics): IblOnlyActionGuard
    {
        $leagueContext = self::createStub(LeagueContext::class);
        $leagueContext->method('isOlympics')->willReturn($isOlympics);

        return new IblOnlyActionGuard($leagueContext);
    }
}
