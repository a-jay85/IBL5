<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration;

use PHPUnit\Framework\Attributes\Group;

use Player\PlayerRepository;

/**
 * Tests PlayerRepository against real MariaDB — JOINs, PlayerData hydration, native types.
 */
#[Group('database')]
class PlayerRepositoryTest extends DatabaseTestCase
{
    private PlayerRepository $repo;

    protected function setUp(): void
    {
        parent::setUp();
        $this->repo = new PlayerRepository($this->db);
    }

    public function testLoadByIdReturnsPlayerData(): void
    {
        $this->insertTestPlayer(200010002, 'PLR LoadTest', [
            'age' => 25,
            'pos' => 'SF',
            'teamid' => 1,
        ]);

        $player = $this->repo->loadByID(200010002);

        self::assertSame(200010002, $player->playerID);
        self::assertSame('PLR LoadTest', $player->name);
        self::assertSame(1, $player->teamid);
        self::assertSame('Metros', $player->teamName);
        self::assertSame('SF', $player->position);
        self::assertSame(25, $player->age);
    }

    public function testLoadByIdThrowsForUnknownPlayer(): void
    {
        $this->expectException(\RuntimeException::class);
        $this->expectExceptionMessageIsOrContains('Player with ID 99999 not found');

        $this->repo->loadByID(99999);
    }

    public function testLoadByIdThrowsPlayerNotFoundExceptionForUnknownPlayer(): void
    {
        $this->expectException(\Player\PlayerNotFoundException::class);
        $this->expectExceptionMessageIsOrContains('Player with ID 99999 not found');

        $this->repo->loadByID(99999);
    }

    public function testGetFreeAgencyDemandsReturnsZeroesWhenNoDemandRow(): void
    {
        $this->insertTestPlayer(200010004, 'PLR DemandTst');

        $demands = $this->repo->getFreeAgencyDemands(200010004);

        self::assertSame(0, $demands['dem1']);
        self::assertSame(0, $demands['dem2']);
        self::assertSame(0, $demands['dem3']);
        self::assertSame(0, $demands['dem4']);
        self::assertSame(0, $demands['dem5']);
        self::assertSame(0, $demands['dem6']);
    }

    public function testGetAwardsReturnsEmptyWhenNoAwards(): void
    {
        $this->insertTestPlayer(200010005, 'PLR NoAwards');

        $awards = $this->repo->getAwards(200010005);

        self::assertSame([], $awards);
    }

    public function testGetAwardsReturnsRowAfterInsert(): void
    {
        $this->insertRow('ibl_awards', [
            'year' => 2025,
            'award' => 'MVP',
            'name' => 'PLR AwardTest',
            'pid' => 200000302,
        ]);

        $awards = $this->repo->getAwards(200000302);

        self::assertCount(1, $awards);
        self::assertSame('MVP', $awards[0]['award']);
        self::assertSame('PLR AwardTest', $awards[0]['name']);
    }

    // ── All-Star Weekend counts ─────────────────────────────────

    public function testGetAllStarGameCountReturnsZeroForNoAwards(): void
    {
        self::assertSame(0, $this->repo->getAllStarGameCount(200000303));
    }

    public function testGetAllStarGameCountMatchesConferenceAllStar(): void
    {
        $this->insertTestPlayer(200000304, 'PLR AllStarCt');
        $this->insertAwardRow('PLR AllStarCt', 'Eastern Conference All-Star', 2024, 200000304);
        $this->insertAwardRow('PLR AllStarCt', 'Western Conference All-Star', 2025, 200000304);
        $this->insertAwardRow('PLR AllStarCt', 'MVP', 2024, 200000304);

        self::assertSame(2, $this->repo->getAllStarGameCount(200000304));
    }

    public function testGetThreePointContestCountMatches(): void
    {
        $this->insertTestPlayer(200000305, 'PLR 3ptContest');
        $this->insertAwardRow('PLR 3ptContest', 'Three-Point Contest Winner', 2024, 200000305);
        $this->insertAwardRow('PLR 3ptContest', 'Three-Point Contest Runner-Up', 2025, 200000305);

        self::assertSame(2, $this->repo->getThreePointContestCount(200000305));
    }

    public function testGetDunkContestCountMatches(): void
    {
        $this->insertTestPlayer(200000306, 'PLR DunkContest');
        $this->insertAwardRow('PLR DunkContest', 'Slam Dunk Competition Winner', 2024, 200000306);

        self::assertSame(1, $this->repo->getDunkContestCount(200000306));
    }

    public function testGetRookieSophChallengeCountMatches(): void
    {
        $this->insertTestPlayer(200000307, 'PLR RookSoph');
        $this->insertAwardRow('PLR RookSoph', 'Rookie-Sophomore Challenge', 2024, 200000307);
        $this->insertAwardRow('PLR RookSoph', 'Rookie-Sophomore Challenge', 2025, 200000307);

        self::assertSame(2, $this->repo->getRookieSophChallengeCount(200000307));
    }

    public function testAllStarWeekendCountsCachedAcrossCalls(): void
    {
        $this->insertTestPlayer(200000308, 'PLR CacheTest');
        $this->insertAwardRow('PLR CacheTest', 'Eastern Conference All-Star', 2024, 200000308);
        $this->insertAwardRow('PLR CacheTest', 'Three-Point Contest Winner', 2024, 200000308);

        self::assertSame(1, $this->repo->getAllStarGameCount(200000308));
        self::assertSame(1, $this->repo->getThreePointContestCount(200000308));

        // A row added after the first read stays out of the count: later calls reuse the first query.
        $this->insertAwardRow('PLR CacheTest', 'Western Conference All-Star', 2025, 200000308);
        self::assertSame(1, $this->repo->getAllStarGameCount(200000308));
    }

    public function testGetAwardsExcludesNamesakeAwards(): void
    {
        $this->insertTestPlayer(200000310, 'PLR Twin');
        $this->insertTestPlayer(200000311, 'PLR Twin');
        $this->insertAwardRow('PLR Twin', 'MVP', 2024, 200000310);
        $this->insertAwardRow('PLR Twin', 'Sixth Man of the Year', 2025, 200000311);

        self::assertSame(['MVP'], array_column($this->repo->getAwards(200000310), 'award'));
        self::assertSame(['Sixth Man of the Year'], array_column($this->repo->getAwards(200000311), 'award'));
    }

    public function testGetAwardsReturnsEmptyForPidZero(): void
    {
        $this->insertAwardRow('PLR Unresolved', 'MVP', 2024);
        $this->insertAwardRow('PLR Zero', 'MVP', 2024, 0);

        self::assertSame([], $this->repo->getAwards(0));
    }

    public function testAllStarCountsExcludeNamesakeAwards(): void
    {
        $this->insertTestPlayer(200000312, 'PLR StarTwin');
        $this->insertTestPlayer(200000313, 'PLR StarTwin');
        $this->insertAwardRow('PLR StarTwin', 'Eastern Conference All-Star', 2024, 200000312);
        $this->insertAwardRow('PLR StarTwin', 'Eastern Conference All-Star', 2025, 200000313);
        $this->insertAwardRow('PLR StarTwin', 'Three-Point Contest Winner', 2025, 200000313);

        self::assertSame(1, $this->repo->getAllStarGameCount(200000312));
        self::assertSame(0, $this->repo->getThreePointContestCount(200000312));
    }

    public function testAllStarCountCacheRefreshesForAnotherPid(): void
    {
        $this->insertTestPlayer(200000314, 'PLR CacheOne');
        $this->insertTestPlayer(200000315, 'PLR CacheTwo');
        $this->insertAwardRow('PLR CacheOne', 'Eastern Conference All-Star', 2024, 200000314);
        $this->insertAwardRow('PLR CacheTwo', 'Eastern Conference All-Star', 2024, 200000315);
        $this->insertAwardRow('PLR CacheTwo', 'Eastern Conference All-Star', 2025, 200000315);

        self::assertSame(1, $this->repo->getAllStarGameCount(200000314));
        self::assertSame(2, $this->repo->getAllStarGameCount(200000315));
    }

    // ── One-on-One wins/losses ──────────────────────────────────

    public function testGetOneOnOneWinsReturnsWinsWithLoserPid(): void
    {
        $this->insertTestPlayer(200010011, 'PLR WinTest', ['teamid' => 1]);
        $this->insertTestPlayer(200010012, 'PLR LoseTest', ['teamid' => 2]);

        $this->insertRow('ibl_one_on_one', [
            'gameid' => 900001,
            'playbyplay' => 'test',
            'winner' => 'PLR WinTest',
            'loser' => 'PLR LoseTest',
            'winscore' => 21,
            'lossscore' => 15,
            'owner' => 'testgm',
        ]);

        $wins = $this->repo->getOneOnOneWins('PLR WinTest');

        self::assertCount(1, $wins);
        self::assertSame('PLR WinTest', $wins[0]['winner']);
        self::assertSame('PLR LoseTest', $wins[0]['loser']);
        self::assertSame(21, $wins[0]['winscore']);
        self::assertSame(200010012, $wins[0]['loser_pid']);
    }

    public function testGetOneOnOneLossesReturnsLossesWithWinnerPid(): void
    {
        $this->insertTestPlayer(200010013, 'PLR Winner2', ['teamid' => 1]);
        $this->insertTestPlayer(200010014, 'PLR Loser2', ['teamid' => 2]);

        $this->insertRow('ibl_one_on_one', [
            'gameid' => 900002,
            'playbyplay' => 'test',
            'winner' => 'PLR Winner2',
            'loser' => 'PLR Loser2',
            'winscore' => 21,
            'lossscore' => 18,
            'owner' => 'testgm',
        ]);

        $losses = $this->repo->getOneOnOneLosses('PLR Loser2');

        self::assertCount(1, $losses);
        self::assertSame('PLR Winner2', $losses[0]['winner']);
        self::assertSame(200010013, $losses[0]['winner_pid']);
    }

    public function testGetOneOnOneWinsReturnsEmptyForNoWins(): void
    {
        self::assertSame([], $this->repo->getOneOnOneWins('PLR NoWins'));
    }

    public function testGetOneOnOneWinsBreaksSameNameLoserFanOutByPidAscending(): void
    {
        $this->insertTestPlayer(200010020, 'PLR DupWinner', ['teamid' => 1]);
        // Higher pid inserted first so insertion order disagrees with pid ASC
        $this->insertTestPlayer(200010022, 'PLR DupLoser', ['teamid' => 2]);
        $this->insertTestPlayer(200010021, 'PLR DupLoser', ['teamid' => 3]);

        foreach ([900006, 900003] as $gameid) {
            $this->insertRow('ibl_one_on_one', [
                'gameid' => $gameid,
                'playbyplay' => 'test',
                'winner' => 'PLR DupWinner',
                'loser' => 'PLR DupLoser',
                'winscore' => 21,
                'lossscore' => 15,
                'owner' => 'testgm',
            ]);
        }

        $wins = $this->repo->getOneOnOneWins('PLR DupWinner');

        self::assertCount(4, $wins);
        // gameid stays the primary key; pid only orders the name fan-out within a game
        self::assertSame([900003, 900003, 900006, 900006], array_column($wins, 'gameid'));
        self::assertSame(
            [200010021, 200010022, 200010021, 200010022],
            array_column($wins, 'loser_pid'),
        );
    }

    public function testGetOneOnOneLossesBreaksSameNameWinnerFanOutByPidAscending(): void
    {
        $this->insertTestPlayer(200010023, 'PLR DupLoser2', ['teamid' => 1]);
        // Higher pid inserted first so insertion order disagrees with pid ASC
        $this->insertTestPlayer(200010025, 'PLR DupWin2', ['teamid' => 2]);
        $this->insertTestPlayer(200010024, 'PLR DupWin2', ['teamid' => 3]);

        $this->insertRow('ibl_one_on_one', [
            'gameid' => 900004,
            'playbyplay' => 'test',
            'winner' => 'PLR DupWin2',
            'loser' => 'PLR DupLoser2',
            'winscore' => 21,
            'lossscore' => 12,
            'owner' => 'testgm',
        ]);

        $losses = $this->repo->getOneOnOneLosses('PLR DupLoser2');

        self::assertCount(2, $losses);
        self::assertSame([200010024, 200010025], array_column($losses, 'winner_pid'));
    }

    // ── getPlayerIdByUuid ───────────────────────────────────────

    public function testGetPlayerIdByUuidReturnsPid(): void
    {
        $this->insertTestPlayer(200010015, 'PLR UuidTest', [
            'uuid' => 'b8-plr-uuid-test-015',
        ]);

        self::assertSame(200010015, $this->repo->getPlayerIdByUuid('b8-plr-uuid-test-015'));
    }

    public function testGetPlayerIdByUuidReturnsNullForUnknown(): void
    {
        self::assertNull($this->repo->getPlayerIdByUuid('nonexistent-uuid'));
    }

    // ── getPlayerNews ───────────────────────────────────────────

    public function testGetPlayerNewsReturnsEmptyForNoMentions(): void
    {
        self::assertSame([], $this->repo->getPlayerNews('PLR NoNewsAtAll'));
    }

    public function testGetPlayerNewsReturnsRowsMentioningPlayer(): void
    {
        // hometext match — newer datetime, must come first in DESC order
        $this->insertRow('nuke_stories', [
            'sid' => 9001, 'catid' => 1, 'aid' => 'admin',
            'title' => 'Player Spotlight', 'time' => '2023-11-14 22:36:40',
            'hometext' => 'Article about PLR DataTest in the starting lineup.',
            'bodytext' => '',
            'comments' => 0, 'counter' => 0, 'topic' => 1,
            'informant' => '', 'ihome' => 0, 'acomm' => 0,
            'haspoll' => 0, 'poll_id' => 0, 'score' => 0, 'ratings' => 0,
        ]);
        // bodytext match — older datetime, must come second
        $this->insertRow('nuke_stories', [
            'sid' => 9002, 'catid' => 1, 'aid' => 'admin',
            'title' => 'Trade Rumours', 'time' => '2023-11-14 22:35:00',
            'hometext' => 'Unrelated intro text.',
            'bodytext' => 'Further detail mentioning PLR DataTest in trade talks.',
            'comments' => 0, 'counter' => 0, 'topic' => 1,
            'informant' => '', 'ihome' => 0, 'acomm' => 0,
            'haspoll' => 0, 'poll_id' => 0, 'score' => 0, 'ratings' => 0,
        ]);

        $news = $this->repo->getPlayerNews('PLR DataTest');

        self::assertCount(2, $news);
        // DESC order: sid 9001 (newer time) before sid 9002 (older time)
        self::assertSame(9001, $news[0]['sid']);
        self::assertSame('Player Spotlight', $news[0]['title']);
        self::assertSame('2023-11-14 22:36:40', $news[0]['time']);
        self::assertSame(9002, $news[1]['sid']);
    }

    public function testGetPlayerNewsBreaksSameTimeTiesBySidDescending(): void
    {
        $rows = [
            [9011, '2023-11-14 22:30:00'],
            [9012, '2023-11-14 22:40:00'],
            [9013, '2023-11-14 22:30:00'],
        ];
        foreach ($rows as [$sid, $time]) {
            $this->insertRow('nuke_stories', [
                'sid' => $sid, 'catid' => 1, 'aid' => 'admin',
                'title' => 'Tie Story ' . $sid, 'time' => $time,
                'hometext' => 'Article about PLR NewsTie in the lineup.',
                'bodytext' => '',
                'comments' => 0, 'counter' => 0, 'topic' => 1,
                'informant' => '', 'ihome' => 0, 'acomm' => 0,
                'haspoll' => 0, 'poll_id' => 0, 'score' => 0, 'ratings' => 0,
            ]);
        }

        $news = $this->repo->getPlayerNews('PLR NewsTie');

        // 9012 leads on newer time; 9013 beats 9011 on sid DESC at the same time
        self::assertSame([9012, 9013, 9011], array_column($news, 'sid'));
    }

    public function testGetAwardsBreaksSameYearTiesByAwardAscending(): void
    {
        $this->insertTestPlayer(200000309, 'PLR AwardTie');
        $this->insertAwardRow('PLR AwardTie', 'Sixth Man of the Year', 2024, 200000309);
        $this->insertAwardRow('PLR AwardTie', 'MVP', 2024, 200000309);
        $this->insertAwardRow('PLR AwardTie', 'Defensive Player of the Year', 2023, 200000309);

        $awards = $this->repo->getAwards(200000309);

        // year stays primary; award ASC orders the 2024 pair against insertion order
        self::assertSame(
            ['Defensive Player of the Year', 'MVP', 'Sixth Man of the Year'],
            array_column($awards, 'award'),
        );
    }

    public function testGetPlayerNewsExcludesUnrelatedRows(): void
    {
        $this->insertRow('nuke_stories', [
            'sid' => 9003, 'catid' => 1, 'aid' => 'admin',
            'title' => 'Other Player News', 'time' => '2023-11-14 22:38:20',
            'hometext' => 'Story about PLR OtherPlayer only — not the search target.',
            'bodytext' => '',
            'comments' => 0, 'counter' => 0, 'topic' => 1,
            'informant' => '', 'ihome' => 0, 'acomm' => 0,
            'haspoll' => 0, 'poll_id' => 0, 'score' => 0, 'ratings' => 0,
        ]);

        self::assertSame([], $this->repo->getPlayerNews('PLR DataTest'));
    }

    // ── getFreeAgencyDemands with data ──────────────────────────

    public function testGetFreeAgencyDemandsReturnsDemandValues(): void
    {
        $this->insertTestPlayer(200010016, 'PLR DemandVal');
        $this->insertDemandRow('PLR DemandVal', 200010016, [
            'dem1' => 2000,
            'dem2' => 2200,
            'dem3' => 0,
        ]);

        $demands = $this->repo->getFreeAgencyDemands(200010016);

        self::assertSame(2000, $demands['dem1']);
        self::assertSame(2200, $demands['dem2']);
        self::assertSame(0, $demands['dem3']);
    }
}
