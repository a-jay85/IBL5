<?php

declare(strict_types=1);

namespace Tests\Discord;

use Discord\Discord;
use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\TestCase;
use Trading\UnsendableTradeOfferSweeper;

/** The --live refusal must open exactly where Discord itself sends DMs. */
class DiscordServerNameGateTest extends TestCase
{
    protected function tearDown(): void
    {
        Discord::init('');
        parent::tearDown();
    }

    /**
     * @return array<string, array{string, bool}>
     */
    public static function hosts(): array
    {
        return [
            'apex' => ['iblhoops.net', true],
            'www' => ['www.iblhoops.net', true],
            'localhost' => ['localhost', false],
            'empty' => ['', false],
        ];
    }

    #[DataProvider('hosts')]
    public function testLiveHostRuleMatchesDiscordGate(string $host, bool $delivers): void
    {
        Discord::init($host);
        $isProduction = new \ReflectionMethod(Discord::class, 'isProduction');

        self::assertSame($delivers, UnsendableTradeOfferSweeper::isDeliveryHost($host));
        self::assertSame(UnsendableTradeOfferSweeper::isDeliveryHost($host), $isProduction->invoke(null));
    }
}
