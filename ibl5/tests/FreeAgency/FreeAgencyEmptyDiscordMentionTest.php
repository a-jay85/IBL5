<?php

declare(strict_types=1);

namespace Tests\FreeAgency;

use FreeAgency\Admin\Contracts\FreeAgencyAdminRepositoryInterface;
use FreeAgency\Admin\FreeAgencyAdminProcessor;
use FreeAgency\FreeAgencyProcessor;
use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\Attributes\PreserveGlobalState;
use PHPUnit\Framework\Attributes\RunTestsInSeparateProcesses;
use PHPUnit\Framework\TestCase;
use Player\Player;
use Repositories\Contracts\TeamIdentityRepositoryInterface;
use Season\Season;
use Tests\Trading\Doubles\DiscordRecorder;
use Tests\WideUnit\Mocks\MockDatabase;

/**
 * Pins the free agency Discord text for GMs with and without a Discord ID.
 *
 * Each test runs in its own process so a recording stand-in can take the place of
 * Discord\Discord before the real class loads. Nothing here reaches Discord.
 *
 * @covers \FreeAgency\FreeAgencyProcessor
 * @covers \FreeAgency\Admin\FreeAgencyAdminProcessor
 */
#[RunTestsInSeparateProcesses]
#[PreserveGlobalState(false)]
class FreeAgencyEmptyDiscordMentionTest extends TestCase
{
    protected function setUp(): void
    {
        // Fail before any send if the real class got there first.
        if (class_exists('Discord\Discord', false) || !class_alias(DiscordRecorder::class, 'Discord\Discord')) {
            throw new \LogicException('The recording stand-in could not take the place of Discord.');
        }
    }

    /** @return array<string, array{string, ?int, string}> */
    public static function offerNotices(): array
    {
        $stay = "Free agent **Player A** has been offered a contract to _stay_ with the **Delta**.\n";
        $leave = "Free agent **Player A** has been offered a contract to _leave_ the **Delta**.\n";
        $suffix = ' could not be reached for comment._';

        return [
            'stay, GM has an ID' => ['Delta', 4444, $stay . '_**Delta** GM <@!4444>' . $suffix],
            'stay, GM has no ID' => ['Delta', null, $stay . '_**Delta** GM' . $suffix],
            'leave, GM has an ID' => ['Alpha', 4444, $leave . '_**Delta** GM <@!4444>' . $suffix],
            'leave, GM has no ID' => ['Alpha', null, $leave . '_**Delta** GM' . $suffix],
        ];
    }

    #[DataProvider('offerNotices')]
    public function testOfferNoticeToChannel(string $offeringTeam, ?int $discordId, string $expected): void
    {
        $teams = self::createStub(TeamIdentityRepositoryInterface::class);
        $teams->method('getTeamDiscordID')->willReturn($discordId);
        $season = self::createStub(Season::class);
        $season->freeAgencyNotificationsState = 'On';
        $player = self::createStub(Player::class);
        $player->method('getName')->willReturn('Player A');
        $player->method('getTeamName')->willReturn('Delta');

        $processor = new FreeAgencyProcessor(
            new MockDatabase(),
            $teams,
            new StubDemandCalculator(),
            new CapturingRepository(),
            season: $season,
        );
        (new \ReflectionMethod($processor, 'postOfferToDiscord'))->invoke($processor, $offeringTeam, $player);

        $this->assertSame([['#free-agency', $expected]], DiscordRecorder::$channelPosts);
    }

    public function testSigningDayTextLeavesOutMentionsForGmsWithoutAnId(): void
    {
        $this->assertSame(
            "**PLAYER A, DELTA CITY DELTA**\n"
            . "Alpha - 500\n"
            . "Bravo - 400\n"
            . "Player A accepts the Alpha offer of a 1-year deal worth a total of 5 million dollars.\n\n",
            $this->signingDayText(null)
        );
    }

    public function testSigningDayTextKeepsMentionsForGmsWithAnId(): void
    {
        $this->assertSame(
            "**PLAYER A, DELTA CITY DELTA** <@!4444>\n"
            . "Alpha - 500 <@!4444>\n"
            . "Bravo - 400 <@!4444>\n"
            . "Player A accepts the Alpha offer of a 1-year deal worth a total of 5 million dollars. <@!4444>\n\n",
            $this->signingDayText(4444)
        );
    }

    /**
     * Two offers for one player: covers the header, the first offer line, a
     * further offer line and the acceptance line.
     */
    private function signingDayText(?int $discordId): string
    {
        $db = new MockDatabase();
        $teamRows = [];
        foreach ([1 => 'Alpha', 2 => 'Bravo', 4 => 'Delta'] as $teamId => $name) {
            $row = $this->teamRow($teamId, $name, $discordId);
            $teamRows[] = $row;
            $db->onQuery("team_name = '" . $name . "'", [$row]);
        }
        $db->setMockTeamData($teamRows);
        $db->onQuery('p\.pid = 101\b', [$this->playerRow()]);

        $repository = self::createStub(FreeAgencyAdminRepositoryInterface::class);
        $repository->method('getAllOffersWithBirdYears')->willReturn([
            $this->offer('Alpha', 500, 200.0),
            $this->offer('Bravo', 400, 150.0),
        ]);
        $repository->method('getPlayerDemandsBatch')->willReturn([
            101 => ['dem1' => 100, 'dem2' => 0, 'dem3' => 0, 'dem4' => 0, 'dem5' => 0, 'dem6' => 0],
        ]);

        return (new FreeAgencyAdminProcessor($repository, $db))->processDay(1)['discordText'];
    }

    /** @return array<string, mixed> */
    private function playerRow(): array
    {
        $unused = [
            'ordinal', 'age', 'exp', 'bird', 'cy', 'cyt', 'draftyear', 'draftround', 'draftpickno',
            'salary_yr1', 'salary_yr2', 'salary_yr3', 'salary_yr4', 'salary_yr5', 'salary_yr6',
            'htft', 'htin', 'wt', 'injured', 'retired', 'droptime',
            'r_fga', 'r_fgp', 'r_fta', 'r_ftp', 'r_3ga', 'r_3gp', 'r_orb', 'r_drb', 'r_ast', 'r_stl',
            'r_tvr', 'r_blk', 'r_foul', 'oo', 'od', 'r_drive_off', 'dd', 'po', 'pd', 'r_trans_off', 'td',
            'clutch', 'consistency', 'talent', 'skill', 'intangibles',
            'loyalty', 'playing_time', 'winner', 'tradition', 'security',
        ];

        return ['pid' => 101, 'name' => 'Player A', 'teamid' => 4, 'teamname' => 'Delta']
            + array_fill_keys($unused, 0);
    }

    /** @return array<string, mixed> */
    private function offer(string $team, int $amount, float $perceivedValue): array
    {
        return [
            'name' => 'Player A', 'pid' => 101, 'team' => $team,
            'offer1' => $amount, 'offer2' => 0, 'offer3' => 0, 'offer4' => 0, 'offer5' => 0, 'offer6' => 0,
            'bird' => 0, 'mle' => 0, 'lle' => 0, 'random' => 0, 'perceivedvalue' => $perceivedValue,
        ];
    }

    /** @return array<string, mixed> */
    private function teamRow(int $teamId, string $name, ?int $discordId): array
    {
        return [
            'teamid' => $teamId, 'team_city' => $name . ' City', 'team_name' => $name,
            'color1' => '#000000', 'color2' => '#FFFFFF', 'arena' => 'Test Arena', 'capacity' => 20000,
            'owner_name' => 'Owner', 'owner_email' => 'owner@test.com', 'discord_id' => $discordId,
        ];
    }
}
