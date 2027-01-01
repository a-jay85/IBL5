<?php

declare(strict_types=1);

namespace Tests\Extension;

use Extension\Contracts\ExtensionRepositoryInterface;
use Extension\ExtensionService;
use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\Attributes\PreserveGlobalState;
use PHPUnit\Framework\Attributes\RunTestsInSeparateProcesses;
use PHPUnit\Framework\TestCase;
use Player\Player;
use Psr\Log\LoggerInterface;
use Team\Team;
use Tests\Trading\Doubles\DiscordRecorder;
use Tests\WideUnit\Mocks\MockDatabase;

/**
 * Pins which channels hear about an accepted extension on the live site and off it.
 *
 * Each test runs in its own process so a recording stand-in can take the place of
 * Discord\Discord before the real class loads. Nothing here reaches Discord.
 *
 * @covers \Extension\ExtensionService
 */
#[RunTestsInSeparateProcesses]
#[PreserveGlobalState(false)]
class ExtensionGeneralChatPostTest extends TestCase
{
    protected function setUp(): void
    {
        // Fail before any send if the real class got there first.
        if (class_exists('Discord\Discord', false) || !class_alias(DiscordRecorder::class, 'Discord\Discord')) {
            throw new \LogicException('The recording stand-in could not take the place of Discord.');
        }
    }

    /** @return array<string, array{bool, list<string>}> */
    public static function channelsBySite(): array
    {
        return [
            'live site' => [true, ['#extensions', '#general-chat']],
            'any other site' => [false, ['#extensions']],
        ];
    }

    /** @param list<string> $expectedChannels */
    #[DataProvider('channelsBySite')]
    public function testGeneralChatHearsOnlyFromTheLiveSite(bool $isProduction, array $expectedChannels): void
    {
        DiscordRecorder::init($isProduction);
        $player = self::createStub(Player::class);
        $player->method('getName')->willReturn('Player A');
        $team = self::createStub(Team::class);
        $team->name = 'Metros';

        $service = new ExtensionService(
            new MockDatabase(),
            self::createStub(ExtensionRepositoryInterface::class),
            auditLogger: self::createStub(LoggerInterface::class),
            dbLogger: self::createStub(LoggerInterface::class),
        );
        (new \ReflectionMethod($service, 'handleAcceptedExtension'))->invoke(
            $service,
            7,
            $player,
            $team,
            ['year1' => 1000, 'year2' => 1100, 'year3' => 1200, 'year4' => 0, 'year5' => 0],
            ['accepted' => true, 'offerValue' => 1100.0, 'demandValue' => 900.0, 'modifier' => 1.0, 'offerYears' => 3],
            3300,
            33.0,
            3,
            '1000 1100 1200 0 0',
        );

        $text = 'Player A today accepted a contract extension offer from the Metros'
            . ' worth 33 million dollars over 3 years:<br>1000 1100 1200 0 0';
        self::assertSame(
            array_map(static fn (string $channel): array => [$channel, $text], $expectedChannels),
            DiscordRecorder::$channelPosts
        );
    }
}
