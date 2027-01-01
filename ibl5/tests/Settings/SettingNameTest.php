<?php

declare(strict_types=1);

namespace Tests\Settings;

use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\TestCase;
use Settings\SettingName;

class SettingNameTest extends TestCase
{
    public function testYesNoSettings(): void
    {
        $this->assertTrue(SettingName::AllowTrades->usesYesNo());
        $this->assertTrue(SettingName::AllowWaiverMoves->usesYesNo());
        $this->assertTrue(SettingName::ASGVoting->usesYesNo());
        $this->assertTrue(SettingName::EOYVoting->usesYesNo());
        $this->assertTrue(SettingName::DraftOrderFinalized->usesYesNo());
    }

    public function testOnOffSettings(): void
    {
        $this->assertFalse(SettingName::ShowDraftLink->usesYesNo());
        $this->assertFalse(SettingName::TriviaMode->usesYesNo());
        $this->assertFalse(SettingName::FreeAgencyNotifications->usesYesNo());
    }

    public function testEnabledValues(): void
    {
        $this->assertSame('Yes', SettingName::AllowTrades->enabledValue());
        $this->assertSame('On', SettingName::ShowDraftLink->enabledValue());
        $this->assertSame('On', SettingName::TriviaMode->enabledValue());
    }

    public function testDisabledValues(): void
    {
        $this->assertSame('No', SettingName::AllowTrades->disabledValue());
        $this->assertSame('Off', SettingName::ShowDraftLink->disabledValue());
        $this->assertSame('Off', SettingName::FreeAgencyNotifications->disabledValue());
    }

    #[DataProvider('databaseValueProvider')]
    public function testSettingNameMatchesDatabaseValue(string $expected, SettingName $setting): void
    {
        $this->assertSame($expected, $setting->value);
    }

    /**
     * @return array<string, array{string, SettingName}>
     */
    public static function databaseValueProvider(): array
    {
        return [
            'allow trades' => ['Allow Trades', SettingName::AllowTrades],
            'allow waiver moves' => ['Allow Waiver Moves', SettingName::AllowWaiverMoves],
            'show draft link' => ['Show Draft Link', SettingName::ShowDraftLink],
            'trivia mode' => ['Trivia Mode', SettingName::TriviaMode],
            'free agency notifications' => ['Free Agency Notifications', SettingName::FreeAgencyNotifications],
            'sim length in days' => ['Sim Length in Days', SettingName::SimLengthInDays],
        ];
    }
}
