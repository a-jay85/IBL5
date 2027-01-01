<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration;

use JsbParser\AwaFileParser;
use JsbParser\CarFileParser;
use JsbParser\Importers\AwaImporter;
use JsbParser\JsbImportRepository;
use JsbParser\JsbImportResult;
use JsbParser\LeadersHtmParser;
use LeagueControlPanel\LeagueControlPanelAwardGenerationService;
use LeagueControlPanel\LeagueControlPanelRepository;
use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\Attributes\Group;
use Voting\Contracts\VotingResultsServiceInterface;
use Voting\VotingRepository;
use Voting\VotingResultsService;

/**
 * Integration tests for LeagueControlPanelAwardGenerationService::generateSeasonAwards() against real MariaDB.
 *
 * @covers \LeagueControlPanel\LeagueControlPanelAwardGenerationService
 */
#[Group('database')]
class LeagueControlPanelAwardGenerationServiceIntegrationTest extends DatabaseTestCase
{
    private LeagueControlPanelAwardGenerationService $service;

    /** @var VotingResultsServiceInterface&\PHPUnit\Framework\MockObject\Stub */
    private VotingResultsServiceInterface $stubVoting;

    private string $tempDir;

    protected function setUp(): void
    {
        parent::setUp();

        $repository = new LeagueControlPanelRepository($this->db);
        $this->stubVoting = self::createStub(VotingResultsServiceInterface::class);
        $this->service = new LeagueControlPanelAwardGenerationService($repository, $this->stubVoting);

        $this->tempDir = sys_get_temp_dir() . '/award_gen_int_' . uniqid();
        mkdir($this->tempDir);
    }

    protected function tearDown(): void
    {
        $files = glob($this->tempDir . '/*');
        if ($files !== false) {
            foreach ($files as $file) {
                unlink($file);
            }
        }
        if (is_dir($this->tempDir)) {
            rmdir($this->tempDir);
        }

        parent::tearDown();
    }

    public function testInsertsAwardsIntoDatabase(): void
    {
        $this->stubVotingWith5MvpAnd1Gm();
        $leadersPath = $this->writeLeadersHtm();

        $result = $this->service->generateSeasonAwards(8888, $leadersPath);

        $this->assertTrue($result['success']);
        $this->assertGreaterThan(0, $result['inserted']);

        $awardCount = $this->countAwards(8888);
        $gmCount = $this->countGmAwards(8888);
        $this->assertSame(1, $gmCount);
        // GM award is counted in result totals but stored in ibl_gm_awards
        $this->assertSame($result['inserted'] + $result['skipped'], $awardCount + $gmCount);
    }

    public function testWritesMvpAwardFromVotes(): void
    {
        $this->stubVoting->method('getEndOfYearResults')->willReturn([
            [
                'title' => 'Most Valuable Player',
                'rows' => [
                    ['name' => 'Test MVP, Lakers', 'votes' => 20, 'pid' => 1],
                ],
            ],
            ['title' => 'Sixth Man of the Year', 'rows' => []],
            ['title' => 'Rookie of the Year', 'rows' => []],
            ['title' => 'GM of the Year', 'rows' => []],
        ]);

        $leadersPath = $this->writeLeadersHtm();
        $this->service->generateSeasonAwards(8888, $leadersPath);

        $rows = $this->queryAwards(8888, 'Most Valuable Player (1st)');
        $this->assertCount(1, $rows);
        $this->assertSame('Test MVP', $rows[0]['name']);
    }

    public function testWritesGmAwardToGmAwardsTable(): void
    {
        $this->stubVoting->method('getEndOfYearResults')->willReturn([
            ['title' => 'Most Valuable Player', 'rows' => []],
            ['title' => 'Sixth Man of the Year', 'rows' => []],
            ['title' => 'Rookie of the Year', 'rows' => []],
            [
                'title' => 'GM of the Year',
                'rows' => [
                    ['name' => 'TestGM', 'votes' => 10, 'pid' => 0],
                ],
            ],
        ]);

        $leadersPath = $this->writeLeadersHtm();
        $this->service->generateSeasonAwards(8888, $leadersPath);

        $rows = $this->queryGmAwards(8888);
        $this->assertCount(1, $rows);
        $this->assertSame('TestGM', $rows[0]['name']);
    }

    public function testWritesDpoyFromLeadersHtm(): void
    {
        $this->stubVotingEmpty();
        $leadersPath = $this->writeLeadersHtm();

        $this->service->generateSeasonAwards(8888, $leadersPath);

        $rows = $this->queryAwards(8888, 'Defensive Player of the Year (1st)');
        $this->assertCount(1, $rows);
        $this->assertSame('IntDPOY1', $rows[0]['name']);
    }

    public function testWritesStatLeadersFromLeadersHtm(): void
    {
        $this->stubVotingEmpty();
        $leadersPath = $this->writeLeadersHtm();

        $this->service->generateSeasonAwards(8888, $leadersPath);

        $rows = $this->queryAwards(8888, 'Scoring Leader (1st)');
        $this->assertCount(1, $rows);
        $this->assertSame('IntScorer1', $rows[0]['name']);
    }

    public function testIsIdempotentOnSecondRun(): void
    {
        $this->stubVotingEmpty();
        $leadersPath = $this->writeLeadersHtm();

        $first = $this->service->generateSeasonAwards(8888, $leadersPath);
        $this->assertGreaterThan(0, $first['inserted']);
        $this->assertSame(0, $first['skipped']);

        $countAfterFirst = $this->countAwards(8888);

        $second = $this->service->generateSeasonAwards(8888, $leadersPath);
        $this->assertSame(0, $second['inserted']);
        $this->assertGreaterThan(0, $second['skipped']);

        $countAfterSecond = $this->countAwards(8888);
        $this->assertSame($countAfterFirst, $countAfterSecond, 'Row count should not change on second run');
    }

    public function testNoPartialWritesOnMissingLeadersHtm(): void
    {
        $this->stubVotingEmpty();

        $result = $this->service->generateSeasonAwards(8888, '/nonexistent/Leaders.htm');

        $this->assertFalse($result['success']);
        $this->assertStringContainsString('Failed to parse', $result['message']);
        $this->assertSame(0, $this->countAwards(8888));
    }

    public function testWritesAllTeamAwards(): void
    {
        $this->stubVotingWith5MvpAnd1Gm();
        $leadersPath = $this->writeLeadersHtm();

        $this->service->generateSeasonAwards(8888, $leadersPath);

        $allLeague = $this->queryAwardsLike(8888, 'All-League%');
        $this->assertCount(15, $allLeague, 'Expected 15 All-League awards (3 teams × 5)');
    }

    public function testStatLeaderWithoutApostropheIsStoredUnderPlayerTableName(): void
    {
        $this->insertTestPlayer(9002, "Zeb O'Quarter");
        $this->stubVotingEmpty();

        $this->service->generateSeasonAwards(2091, $this->writeLeadersHtm(['IntScorer1' => 'Zeb OQuarter']));

        $this->assertSame(["Zeb O'Quarter"], $this->scoringLeaderNames());
    }

    public function testSecondAwaImportCountsTheUnchangedLeaderAsSkipped(): void
    {
        $this->insertTestPlayer(9002, "Zeb O'Quarter");
        $first = $this->importScoringLeader(9002, 'Zeb OQuarter');
        $second = $this->importScoringLeader(9002, 'Zeb OQuarter');

        $this->assertSame([1, 0, 0], [$first->inserted, $first->updated, $first->skipped]);
        $this->assertSame([0, 0, 1], [$second->inserted, $second->updated, $second->skipped]);
    }

    public function testGenerationAddsNoSecondNameAfterImporter(): void
    {
        $this->insertTestPlayer(9002, "Zeb O'Quarter");
        $this->importScoringLeader(9002, 'Zeb OQuarter');
        $this->assertSame(["Zeb O'Quarter"], $this->scoringLeaderNames());
        $this->stubVotingEmpty();

        $this->service->generateSeasonAwards(2091, $this->writeLeadersHtm(['IntScorer1' => 'Zeb OQuarter']));

        $this->assertSame(["Zeb O'Quarter"], $this->scoringLeaderNames());
    }

    public function testImporterAddsNoSecondNameAfterGeneration(): void
    {
        $this->insertTestPlayer(9002, "Zeb O'Quarter");
        $this->stubVotingEmpty();
        $this->service->generateSeasonAwards(2091, $this->writeLeadersHtm(['IntScorer1' => 'Zeb OQuarter']));

        $result = $this->importScoringLeader(9002, 'Zeb OQuarter');

        $this->assertSame(0, $result->errors);
        $this->assertSame(["Zeb O'Quarter"], $this->scoringLeaderNames());
    }

    public function testImporterAddsNoSecondNameWhenGenerationWroteRawName(): void
    {
        $this->stubVotingEmpty();
        $this->service->generateSeasonAwards(2091, $this->writeLeadersHtm(['IntScorer1' => 'Zeb OQuarter']));
        $this->insertTestPlayer(9002, "Zeb O'Quarter");

        $result = $this->importScoringLeader(9002, 'Zeb OQuarter');

        $this->assertSame(0, $result->errors);
        $this->assertSame(['Zeb OQuarter'], $this->scoringLeaderNames());
    }

    /** @return array<string, array{string, string}> Leaders.htm fixture name, award it wins */
    public static function nameOnlyAwards(): array
    {
        return [
            'defensive player' => ['IntDPOY1', 'Defensive Player of the Year (1st)'],
            'all-defensive' => ['All DefenseP1', 'All-Defensive Team (1st)'],
            'all-league fill' => ['All LeagueP1', 'All-League First Team'],
            'all-rookie fill' => ['All RookieP1', 'All-Rookie Team (1st)'],
            'stat leader' => ['IntScorer1', 'Scoring Leader (1st)'],
        ];
    }

    #[\PHPUnit\Framework\Attributes\DataProvider('nameOnlyAwards')]
    public function testLeadersHtmNameWithoutApostropheIsLinkedAndRestored(string $fixtureName, string $award): void
    {
        $this->insertTestPlayer(9002, "Zeb O'Quarter");
        $this->stubVotingEmpty();

        $this->service->generateSeasonAwards(2091, $this->writeLeadersHtm([$fixtureName => 'Zeb OQuarter']));

        $this->assertSame([9002], $this->queryAwardPids(2091, $award, "Zeb O'Quarter"));
        $names = array_column($this->queryAwards(2091, $award), 'name');
        $this->assertContains("Zeb O'Quarter", $names);
        $this->assertNotContains('Zeb OQuarter', $names);
    }

    public function testNameNobodyHasIsStoredWithoutAPidAndNamedInTheMessage(): void
    {
        $this->stubVotingEmpty();

        $result = $this->service->generateSeasonAwards(2091, $this->writeLeadersHtm(['IntDPOY1' => 'Zeb Nobody']));

        $this->assertSame([null], $this->queryAwardPids(2091, 'Defensive Player of the Year (1st)', 'Zeb Nobody'));
        $this->assertStringContainsString(
            'Defensive Player of the Year (1st) for Zeb Nobody is not linked to a player because no player has that name.',
            $result['message']
        );
    }

    public function testRerunRenamesRawRowsAndAddsNone(): void
    {
        $this->stubVotingEmpty();
        $teamName = LeadersHtmParser::parseFile($this->writeLeadersHtm())['teams']['All-League Second Team'][0]['name'];
        $path = $this->writeLeadersHtm([
            'IntDPOY1' => 'Zeb OQuarter',
            'IntScorer1' => 'Zeb OQuarter',
            $teamName => 'Zeb OQuarter',
        ]);
        // No player row exists yet, so this run saves the Leaders.htm spelling, as the old code did.
        $this->service->generateSeasonAwards(2091, $path);
        $countAfterFirst = $this->countAwards(2091);
        $this->insertTestPlayer(9002, "Zeb O'Quarter");

        $second = $this->service->generateSeasonAwards(2091, $path);

        $this->assertSame(0, $second['inserted']);
        $this->assertSame($countAfterFirst, $this->countAwards(2091));
        foreach (['Defensive Player of the Year (1st)', 'All-League Second Team'] as $award) {
            $names = array_column($this->queryAwards(2091, $award), 'name');
            $this->assertContains("Zeb O'Quarter", $names);
            $this->assertNotContains('Zeb OQuarter', $names);
        }
        $this->assertSame(['Zeb OQuarter'], $this->scoringLeaderNames());
    }

    public function testVotedPlayerTakesOneAllLeagueSpot(): void
    {
        $this->insertTestPlayer(9002, "Zeb O'Quarter");
        $votes = [];
        foreach (["Zeb O'Quarter", 'Vote Two', 'Vote Three', 'Vote Four', 'Vote Five'] as $i => $name) {
            $votes[] = ['name' => $name . ', Team', 'votes' => 10 - $i, 'pid' => 0];
        }
        $this->stubVoting->method('getEndOfYearResults')->willReturn([
            ['title' => 'Most Valuable Player', 'rows' => $votes],
        ]);
        $teamName = LeadersHtmParser::parseFile($this->writeLeadersHtm())['teams']['All-League Second Team'][0]['name'];

        $this->service->generateSeasonAwards(2091, $this->writeLeadersHtm([$teamName => 'Zeb OQuarter']));

        $names = [];
        foreach (['All-League First Team', 'All-League Second Team', 'All-League Third Team'] as $award) {
            $names = array_merge($names, array_column($this->queryAwards(2091, $award), 'name'));
        }
        $this->assertCount(1, array_keys($names, "Zeb O'Quarter", true));
        $this->assertNotContains('Zeb OQuarter', $names);
    }

    public function testFindPlayerNamePrefersExactName(): void
    {
        $this->insertTestPlayer(9002, 'Zeb OQuarter');
        $this->insertTestPlayer(9003, "Zeb O'Quarter");
        $repository = new LeagueControlPanelRepository($this->db);

        $this->assertSame('Zeb OQuarter', $repository->findPlayerName('Zeb OQuarter'));
        $this->assertSame("Zeb O'Quarter", $repository->findPlayerName("Zeb O'Quarter"));
    }

    public function testFindPlayerNameReturnsNullWhenTwoVariantsMatch(): void
    {
        $this->insertTestPlayer(9002, "Zeb O'Quarter");
        $this->insertTestPlayer(9003, "Ze'b OQuarter");

        $this->assertNull((new LeagueControlPanelRepository($this->db))->findPlayerName('Zeb OQuarter'));
    }

    public function testFindPlayerNameRejectsNearMisses(): void
    {
        $this->insertTestPlayer(9002, 'Zeb Quarter (I)');
        $repository = new LeagueControlPanelRepository($this->db);

        $this->assertNull($repository->findPlayerName('Zeb Quarter'));
        $this->assertNull($repository->findPlayerName('Zeb Quarte'));
        $this->assertNull($repository->findPlayerName("' OR '1'='1"));
    }

    public function testFindPlayerNameReadsDoubleQuoteAsApostrophe(): void
    {
        $this->insertTestPlayer(9002, "Zeb O'Quarter");

        $this->assertSame(
            "Zeb O'Quarter",
            (new LeagueControlPanelRepository($this->db))->findPlayerName('Zeb O"Quarter')
        );
    }

    public function testRenameAwardChangesOnlyTheGivenAwardAndYear(): void
    {
        $repository = new LeagueControlPanelRepository($this->db);
        $repository->upsertAward(2091, 'Defensive Player of the Year (1st)', 'Zeb OQuarter');
        $repository->upsertAward(2091, 'Defensive Player of the Year (2nd)', 'Zeb OQuarter');
        $repository->upsertAward(2090, 'Defensive Player of the Year (1st)', 'Zeb OQuarter');
        $repository->upsertAward(2091, 'Defensive Player of the Year (1st)', 'Zeb OQuarters');

        $changed = $repository->renameAward(2091, 'Defensive Player of the Year (1st)', 'Zeb OQuarter', "Zeb O'Quarter");

        $this->assertSame(1, $changed);
        $this->assertEqualsCanonicalizing(
            ["Zeb O'Quarter", 'Zeb OQuarters'],
            array_column($this->queryAwards(2091, 'Defensive Player of the Year (1st)'), 'name')
        );
        $this->assertSame(['Zeb OQuarter'], array_column($this->queryAwards(2091, 'Defensive Player of the Year (2nd)'), 'name'));
        $this->assertSame(['Zeb OQuarter'], array_column($this->queryAwards(2090, 'Defensive Player of the Year (1st)'), 'name'));
    }

    public function testRenameAwardKeepsBothRowsWhenBothSpellingsAreStored(): void
    {
        $repository = new LeagueControlPanelRepository($this->db);
        $this->saveNames(2091, 'All-League First Team', ['Zeb OQuarter', "Zeb O'Quarter"]);

        $this->assertSame(0, $repository->renameAward(2091, 'All-League First Team', 'Zeb OQuarter', "Zeb O'Quarter"));
        $this->assertCount(2, $this->queryAwards(2091, 'All-League First Team'));
    }

    public function testRenameAwardTreatsTheOldNameAsData(): void
    {
        $repository = new LeagueControlPanelRepository($this->db);
        $repository->upsertAward(2091, 'All-League First Team', 'Zeb OQuarter');

        $this->assertSame(0, $repository->renameAward(2091, 'All-League First Team', "' OR '1'='1", 'Changed'));
        $this->assertSame(['Zeb OQuarter'], array_column($this->queryAwards(2091, 'All-League First Team'), 'name'));
    }

    public function testPidScopeLeavesANamesakesRowAlone(): void
    {
        $repository = new LeagueControlPanelRepository($this->db);
        $award = 'All-League First Team';
        $this->insertAwardRow('Zeb OQuarter', $award, 2091, 9002);

        $this->assertSame([], $repository->findHeldAwards(2091, [$award], 'Zeb OQuarter', 9003));
        $this->assertSame([], $repository->findHeldAwards(2091, [$award], 'Zeb OQuarter', 0));
        $this->assertSame(0, $repository->deleteAward(2091, $award, 'Zeb OQuarter', 9003));
        $this->assertSame(0, $repository->renameAward(2091, $award, 'Zeb OQuarter', "Zeb O'Quarter", 0));
        $this->assertSame([$award], $repository->findHeldAwards(2091, [$award], 'Zeb OQuarter', 9002));
        $this->assertSame(1, $repository->renameAward(2091, $award, 'Zeb OQuarter', "Zeb O'Quarter", 9002));
        $this->assertSame(1, $repository->deleteAward(2091, $award, "Zeb O'Quarter", 9002));
    }

    public function testDeleteAwardRemovesOnlyTheExactRow(): void
    {
        $repository = new LeagueControlPanelRepository($this->db);
        $this->saveNames(2091, 'All-League First Team', ['Zeb OQuarter', "Zeb O'Quarter", 'DeShawn Quarter']);
        $this->saveNames(2091, 'All-League Second Team', ['Zeb OQuarter']);
        $this->saveNames(2090, 'All-League First Team', ['Zeb OQuarter']);

        $this->assertSame(0, $repository->deleteAward(2091, 'All-League First Team', "' OR '1'='1"));
        $this->assertSame(0, $repository->deleteAward(2091, 'All-League First Team', 'Deshawn Quarter'));
        $this->assertSame(1, $repository->deleteAward(2091, 'All-League First Team', 'Zeb OQuarter'));

        $this->assertNames(["Zeb O'Quarter", 'DeShawn Quarter'], 2091, 'All-League First Team');
        $this->assertNames(['Zeb OQuarter'], 2091, 'All-League Second Team');
        $this->assertNames(['Zeb OQuarter'], 2090, 'All-League First Team');
    }

    public function testFindHeldAwardsMatchesYearAwardAndExactName(): void
    {
        $repository = new LeagueControlPanelRepository($this->db);
        $this->saveNames(2091, 'All-League Third Team', ['DeShawn Quarter']);
        $this->saveNames(2091, 'All-League First Team', ['DeShawn Quarter']);
        $this->saveNames(2091, 'Scoring Leader (1st)', ['DeShawn Quarter']);
        $this->saveNames(2090, 'All-League Second Team', ['DeShawn Quarter']);
        $group = ['All-League First Team', 'All-League Second Team', 'All-League Third Team'];

        $this->assertSame(
            ['All-League First Team', 'All-League Third Team'],
            $repository->findHeldAwards(2091, $group, 'DeShawn Quarter')
        );
        $this->assertSame([], $repository->findHeldAwards(2091, $group, 'Deshawn Quarter'));
        $this->assertSame([], $repository->findHeldAwards(2091, $group, "' OR '1'='1"));
    }

    /**
     * @param list<string> $teams
     */
    #[DataProvider('votedTeamGroups')]
    public function testRerunDeletesMisspelledRowOnAnotherTeam(string $voteTitle, string $htmPrefix, array $teams): void
    {
        $path = $this->arrangePairAcrossTeams($voteTitle, $htmPrefix, $teams);

        $this->service->generateSeasonAwards(2091, $path);

        $this->assertNames(["Zeb O'Quarter", 'Vote Two', 'Vote Three', 'Vote Four', 'Vote Five'], 2091, $teams[0]);
        // The first Leaders.htm name that votes left without a team takes the open spot.
        $this->assertNames(
            [$htmPrefix . 'P7', $htmPrefix . 'P8', $htmPrefix . 'P9', $htmPrefix . 'P10', $htmPrefix . 'P1'],
            2091,
            $teams[1]
        );
        $this->assertCount(5, $this->queryAwards(2091, $teams[2]));

        $saved = $this->queryAwardsLike(2091, '%');
        $third = $this->service->generateSeasonAwards(2091, $path);
        $this->assertSame(0, $third['inserted']);
        $this->assertSame($saved, $this->queryAwardsLike(2091, '%'));
    }

    /**
     * P15's votes move them from the third team to the first, so an earlier run gave P1 the open third team spot.
     *
     * @param list<string> $teams
     */
    #[DataProvider('votedTeamGroups')]
    public function testSpotOpenedByTheDeleteSkipsPlayersOnAnotherTeam(string $voteTitle, string $htmPrefix, array $teams): void
    {
        $this->insertTestPlayer(9002, "Zeb O'Quarter");
        $voted = ["Zeb O'Quarter", 'Vote Two', 'Vote Three', 'Vote Four', $htmPrefix . 'P15'];
        $this->stubVotes($voteTitle, $voted);
        $path = $this->writeLeadersHtm([$htmPrefix . 'P6' => 'Zeb OQuarter']);
        $second = [$htmPrefix . 'P7', $htmPrefix . 'P8', $htmPrefix . 'P9', $htmPrefix . 'P10'];
        $third = [$htmPrefix . 'P11', $htmPrefix . 'P12', $htmPrefix . 'P13', $htmPrefix . 'P14', $htmPrefix . 'P1'];
        $this->saveNames(2091, $teams[0], $voted);
        $this->saveNames(2091, $teams[1], ['Zeb OQuarter', ...$second]);
        $this->saveNames(2091, $teams[2], $third);

        $this->service->generateSeasonAwards(2091, $path);

        $this->assertNames($voted, 2091, $teams[0]);
        $this->assertNames([...$second, $htmPrefix . 'P2'], 2091, $teams[1]);
        $this->assertNames($third, 2091, $teams[2]);
    }

    /** @return array<string, array{string, string, list<string>}> */
    public static function votedTeamGroups(): array
    {
        return [
            'All-League' => [
                'Most Valuable Player',
                'All League',
                ['All-League First Team', 'All-League Second Team', 'All-League Third Team'],
            ],
            'All-Rookie' => [
                'Rookie of the Year',
                'All Rookie',
                ['All-Rookie Team (1st)', 'All-Rookie Team (2nd)', 'All-Rookie Team (3rd)'],
            ],
        ];
    }

    public function testRerunDeletesMisspelledRowUnderTheSameAward(): void
    {
        $this->insertTestPlayer(9002, "Zeb O'Quarter");
        $this->stubVotes('Most Valuable Player', ["Zeb O'Quarter"]);
        $path = $this->writeLeadersHtm(['All LeagueP2<' => 'Zeb OQuarter<']);
        $this->saveNames(
            2091,
            'All-League First Team',
            ["Zeb O'Quarter", 'All LeagueP1', 'Zeb OQuarter', 'All LeagueP3', 'All LeagueP4']
        );

        $this->service->generateSeasonAwards(2091, $path);

        $this->assertNames(
            ["Zeb O'Quarter", 'All LeagueP1', 'All LeagueP3', 'All LeagueP4', 'All LeagueP5'],
            2091,
            'All-League First Team'
        );
    }

    public function testRerunDeletesMisspelledDpoyRank(): void
    {
        $this->insertTestPlayer(9002, "Zeb O'Quarter");
        $this->stubVotingEmpty();
        $this->saveNames(2091, 'Defensive Player of the Year (1st)', ["Zeb O'Quarter"]);
        $this->saveNames(2091, 'Defensive Player of the Year (2nd)', ['Zeb OQuarter']);

        $this->service->generateSeasonAwards(2091, $this->writeLeadersHtm(['IntDPOY1' => 'Zeb OQuarter']));

        $this->assertNames(["Zeb O'Quarter"], 2091, 'Defensive Player of the Year (1st)');
        $this->assertNames(['IntDPOY2'], 2091, 'Defensive Player of the Year (2nd)');
        $this->assertCount(5, $this->queryAwardsLike(2091, 'Defensive Player of the Year (%'));
    }

    public function testRerunKeepsAwardsInOtherGroups(): void
    {
        $this->insertTestPlayer(9002, "Zeb O'Quarter");
        $this->stubVotes('Most Valuable Player', ["Zeb O'Quarter"]);
        $this->saveNames(2091, 'All-League First Team', ["Zeb O'Quarter"]);
        $this->saveNames(2091, 'All-Defensive Team (2nd)', ['Zeb OQuarter']);

        $this->service->generateSeasonAwards(2091, $this->writeLeadersHtm(['All DefenseP6' => 'Zeb OQuarter']));

        $this->assertContains("Zeb O'Quarter", $this->names(2091, 'All-League First Team'));
        $this->assertNames(
            ["Zeb O'Quarter", 'All DefenseP7', 'All DefenseP8', 'All DefenseP9', 'All DefenseP10'],
            2091,
            'All-Defensive Team (2nd)'
        );
    }

    public function testRerunLeavesOtherSeasonsAndOtherAwardsAlone(): void
    {
        $teams = ['All-League First Team', 'All-League Second Team', 'All-League Third Team'];
        $path = $this->arrangePairAcrossTeams('Most Valuable Player', 'All League', $teams);
        $this->saveNames(2090, $teams[0], ["Zeb O'Quarter"]);
        $this->saveNames(2090, $teams[1], ['Zeb OQuarter']);
        $otherAwards = ['Scoring Leader (1st)', 'Eastern Conference All-Star'];
        foreach ($otherAwards as $award) {
            $this->saveNames(2091, $award, ["Zeb O'Quarter", 'Zeb OQuarter']);
        }
        (new LeagueControlPanelRepository($this->db))->upsertGmAward(2091, 'Zeb OQuarter');

        $this->service->generateSeasonAwards(2091, $path);

        $this->assertNames(["Zeb O'Quarter"], 2090, $teams[0]);
        $this->assertNames(['Zeb OQuarter'], 2090, $teams[1]);
        foreach ($otherAwards as $award) {
            $this->assertNames(["Zeb O'Quarter", 'Zeb OQuarter'], 2091, $award);
        }
        $this->assertSame(['Zeb OQuarter'], array_column($this->queryGmAwards(2091), 'name'));
    }

    /**
     * @param array<string, string> $renames Leaders.htm names to replace
     * @param list<string> $savedUnder
     */
    #[DataProvider('twiceMisspelledRows')]
    public function testTwoMisspelledRowsInOneGroupBecomeOne(array $renames, array $savedUnder, string $expected): void
    {
        $this->insertTestPlayer(9002, "Zeb O'Quarter");
        $this->stubVotingEmpty();
        foreach ($savedUnder as $award) {
            $this->saveNames(2091, $award, ['Zeb OQuarter']);
        }

        $this->service->generateSeasonAwards(2091, $this->writeLeadersHtm($renames));

        $held = [];
        foreach ($this->queryAwardsLike(2091, 'All-Defensive Team (%') as $row) {
            $this->assertNotSame('Zeb OQuarter', $row['name']);
            if ($row['name'] === "Zeb O'Quarter") {
                $held[] = $row['Award'];
            }
        }
        $this->assertSame([$expected], $held);
    }

    /** @return array<string, array{array<string, string>, list<string>, string}> */
    public static function twiceMisspelledRows(): array
    {
        $first = 'All-Defensive Team (1st)';
        $second = 'All-Defensive Team (2nd)';
        $third = 'All-Defensive Team (3rd)';
        return [
            'this run gives the lower team' => [['All DefenseP6' => 'Zeb OQuarter'], [$first, $second], $second],
            'this run gives no team' => [['All LeagueP6' => 'Zeb OQuarter'], [$third, $second], $second],
            'this run gives a third team' => [['All DefenseP11' => 'Zeb OQuarter'], [$first, $second], $third],
        ];
    }

    /**
     * The only saved row is misspelled, and this run gives the player another place in the group.
     *
     * @param list<string> $voted
     * @param array<string, string> $renames Leaders.htm names to replace
     * @param array<string, string> $saved Award => misspelled name an earlier run saved
     */
    #[DataProvider('loneMisspelledRows')]
    public function testLoneMisspelledRowMovesToThePlaceThisRunGives(
        string $voteTitle,
        array $voted,
        array $renames,
        array $saved,
        string $group,
        string $expected,
    ): void {
        $this->insertTestPlayer(9002, "Zeb O'Quarter");
        $this->stubVotes($voteTitle, $voted);
        foreach ($saved as $award => $name) {
            $this->saveNames(2091, $award, [$name]);
        }
        $path = $this->writeLeadersHtm($renames);

        $this->service->generateSeasonAwards(2091, $path);

        $held = [];
        foreach ($this->queryAwardsLike(2091, $group) as $row) {
            $this->assertNotContains($row['name'], $saved);
            if ($row['name'] === "Zeb O'Quarter") {
                $held[] = $row['Award'];
            }
        }
        $this->assertSame([$expected], $held);
        $this->assertSame(0, $this->service->generateSeasonAwards(2091, $path)['inserted']);
    }

    /** @return array<string, array{string, list<string>, array<string, string>, array<string, string>, string, string}> */
    public static function loneMisspelledRows(): array
    {
        $mvp = 'Most Valuable Player';
        return [
            'voted onto a higher All-League team' => [
                $mvp,
                ["Zeb O'Quarter"],
                ['All LeagueP6' => 'Zeb OQuarter'],
                ['All-League Second Team' => 'Zeb OQuarter'],
                'All-League %',
                'All-League First Team',
            ],
            'voted onto a higher All-Rookie team' => [
                'Rookie of the Year',
                ["Zeb O'Quarter"],
                ['All RookieP6' => 'Zeb OQuarter'],
                ['All-Rookie Team (2nd)' => 'Zeb OQuarter'],
                'All-Rookie Team (%',
                'All-Rookie Team (1st)',
            ],
            'voted onto a lower team' => [
                $mvp,
                ['Vote One', 'Vote Two', 'Vote Three', 'Vote Four', 'Vote Five', "Zeb O'Quarter"],
                ['All LeagueP1<' => 'Zeb OQuarter<'],
                ['All-League First Team' => 'Zeb OQuarter'],
                'All-League %',
                'All-League Second Team',
            ],
            'ranked higher for DPOY' => [
                $mvp,
                [],
                ['IntDPOY1' => 'Zeb OQuarter'],
                ['Defensive Player of the Year (2nd)' => 'Zeb OQuarter'],
                'Defensive Player of the Year (%',
                'Defensive Player of the Year (1st)',
            ],
            'listed on another All-Defensive team' => [
                $mvp,
                [],
                ['All DefenseP6' => 'Zeb OQuarter'],
                ['All-Defensive Team (1st)' => 'Zeb OQuarter'],
                'All-Defensive Team (%',
                'All-Defensive Team (2nd)',
            ],
            'one row under each of two misspellings' => [
                $mvp,
                ["Zeb O'Quarter"],
                ['All LeagueP6' => 'Zeb OQuarter', 'All LeagueP11' => 'Zeb Oquarter'],
                ['All-League Second Team' => 'Zeb OQuarter', 'All-League Third Team' => 'Zeb Oquarter'],
                'All-League %',
                'All-League First Team',
            ],
        ];
    }

    /**
     * Votes push the player off the first team, and a voted second team player leaves a spot open there.
     *
     * @param list<string> $votedLeaders
     * @param list<string> $savedUnder
     */
    #[DataProvider('misspelledFillPlayers')]
    public function testFillKeepsMisspelledPlayerOnOneTeam(array $votedLeaders, array $savedUnder, string $expected): void
    {
        $this->insertTestPlayer(9002, "Zeb O'Quarter");
        $this->stubVotes('Most Valuable Player', [...array_slice(['Vote One', 'Vote Two', 'Vote Three', 'Vote Four'], count($votedLeaders) - 1), ...$votedLeaders]);
        foreach ($savedUnder as $award) {
            $this->saveNames(2091, $award, ['Zeb OQuarter']);
        }

        $this->service->generateSeasonAwards(2091, $this->writeLeadersHtm(['All LeagueP1<' => 'Zeb OQuarter<']));

        $held = [];
        foreach ($this->queryAwardsLike(2091, 'All-League %') as $row) {
            $this->assertNotSame('Zeb OQuarter', $row['name']);
            if ($row['name'] === "Zeb O'Quarter") {
                $held[] = $row['Award'];
            }
        }
        $this->assertSame([$expected], $held);
    }

    /** @return array<string, array{list<string>, list<string>, string}> */
    public static function misspelledFillPlayers(): array
    {
        return [
            'one row on a lower team stays there' => [
                ['All LeagueP10', 'All LeagueP15'],
                ['All-League Third Team'],
                'All-League Third Team',
            ],
            'two rows become the open spot' => [
                ['All LeagueP10'],
                ['All-League First Team', 'All-League Third Team'],
                'All-League Second Team',
            ],
        ];
    }

    public function testFailedSaveBringsDeletedRowsBack(): void
    {
        $teams = ['All-League First Team', 'All-League Second Team', 'All-League Third Team'];
        $path = $this->arrangePairAcrossTeams('Most Valuable Player', 'All League', $teams);
        $before = $this->queryAwardsLike(2091, '%');
        $repository = new class ($this->db) extends LeagueControlPanelRepository {
            public int $deleted = 0;

            public function deleteAward(int $year, string $award, string $name, ?int $pid = null): int
            {
                $rows = parent::deleteAward($year, $award, $name, $pid);
                $this->deleted += $rows;
                return $rows;
            }

            public function upsertAward(int $year, string $award, string $name, ?int $pid = null): int
            {
                if ($award === 'All-Defensive Team (3rd)') {
                    throw new \RuntimeException('save failed');
                }
                return parent::upsertAward($year, $award, $name, $pid);
            }
        };

        try {
            (new LeagueControlPanelAwardGenerationService($repository, $this->stubVoting))->generateSeasonAwards(2091, $path);
            self::fail('The failed save must reach the caller');
        } catch (\RuntimeException $e) {
            $this->assertSame('save failed', $e->getMessage());
        }

        $this->assertSame(1, $repository->deleted);
        $this->assertSame($before, $this->queryAwardsLike(2091, '%'));
    }

    // --- Double-spelling helpers ---

    /**
     * Save what the old code saved: the voted spelling on the first team and the Leaders.htm spelling on the second.
     *
     * @param list<string> $teams
     * @return string Leaders.htm path
     */
    private function arrangePairAcrossTeams(string $voteTitle, string $htmPrefix, array $teams): string
    {
        $this->insertTestPlayer(9002, "Zeb O'Quarter");
        $voted = ["Zeb O'Quarter", 'Vote Two', 'Vote Three', 'Vote Four', 'Vote Five'];
        $this->stubVotes($voteTitle, $voted);
        $this->saveNames(2091, $teams[0], $voted);
        $this->saveNames(2091, $teams[1], ['Zeb OQuarter', $htmPrefix . 'P7', $htmPrefix . 'P8', $htmPrefix . 'P9', $htmPrefix . 'P10']);
        $this->saveNames(2091, $teams[2], [$htmPrefix . 'P11', $htmPrefix . 'P12', $htmPrefix . 'P13', $htmPrefix . 'P14', $htmPrefix . 'P15']);

        return $this->writeLeadersHtm([$htmPrefix . 'P6' => 'Zeb OQuarter']);
    }

    /** @param list<string> $names Ranked by votes, most first */
    private function stubVotes(string $title, array $names): void
    {
        $rows = [];
        foreach ($names as $i => $name) {
            $rows[] = ['name' => $name . ', Team', 'votes' => 20 - $i, 'pid' => 0];
        }
        $this->stubVoting->method('getEndOfYearResults')->willReturn([['title' => $title, 'rows' => $rows]]);
    }

    /** @param list<string> $names */
    private function saveNames(int $year, string $award, array $names): void
    {
        // Raw rows: upsertAward() now refuses a second spelling, but older data holds both.
        foreach ($names as $name) {
            $this->insertAwardRow($name, $award, $year);
        }
    }

    /** @return list<string> */
    private function names(int $year, string $award): array
    {
        return array_column($this->queryAwards($year, $award), 'name');
    }

    /** @param list<string> $expected */
    private function assertNames(array $expected, int $year, string $award): void
    {
        $this->assertEqualsCanonicalizing($expected, $this->names($year, $award), "{$year} {$award}");
    }

    // --- Importer helpers ---

    /** Run the real .awa importer for one player at 1st in scoring for season 2091. */
    private function importScoringLeader(int $pid, string $carName): JsbImportResult
    {
        $awa = str_repeat(' ', AwaFileParser::BLOCK_SIZE * 2);
        $awa = substr_replace($awa, '2090', 0, 4);
        $awa = substr_replace($awa, (string) $pid, AwaFileParser::BLOCK_SIZE + 32, 4);
        $car = substr_replace(str_repeat(' ', CarFileParser::BLOCK_SIZE), '   1', 0, 4)
            . str_repeat(' ', CarFileParser::BLOCK_SIZE * ($pid - 1))
            . str_pad('  1' . sprintf('%5d', $pid) . str_pad($carName, 16) . '2090', CarFileParser::BLOCK_SIZE);

        return (new AwaImporter(new JsbImportRepository($this->db)))->import($awa, $car, 2091);
    }

    /** @return list<string> */
    private function scoringLeaderNames(): array
    {
        return array_column($this->queryAwards(2091, 'Scoring Leader (1st)'), 'name');
    }

    public function testVoteWinnerWithASharedNameGetsThePidOfTheVotedTeam(): void
    {
        $this->insertTestPlayer(200000401, 'Vote Twin', ['teamid' => 1]);
        $this->insertTestPlayer(200000402, 'Vote Twin', ['teamid' => 2]);
        $this->castMvpBallot('Vote Twin, Stars');

        $this->serviceWithRealVoting()->generateSeasonAwards(8888, $this->writeLeadersHtm());

        $this->assertSame([200000402], $this->queryAwardPids(8888, 'Most Valuable Player (1st)', 'Vote Twin'));
    }

    public function testLeadersHtmTwinIsPickedByTheSeasonTeam(): void
    {
        $this->insertTestPlayer(200000403, 'Htm Twin', ['teamid' => 1]);
        $this->insertTestPlayer(200000404, 'Htm Twin', ['teamid' => 2]);
        $this->insertHistRow(200000403, 'Htm Twin', 8888, ['teamid' => 1, 'team' => 'Metros']);
        $this->insertHistRow(200000404, 'Htm Twin', 8888, ['teamid' => 2, 'team' => 'Stars']);
        $this->stubVotingEmpty();

        $this->service->generateSeasonAwards(8888, $this->writeLeadersHtm(['IntDPOY1</td><td>Team1' => 'Htm Twin</td><td>Stars']));

        $this->assertSame([200000404], $this->queryAwardPids(8888, 'Defensive Player of the Year (1st)', 'Htm Twin'));
    }

    public function testUnclearWinnerIsStoredWithoutAPidAndNamedInTheMessage(): void
    {
        $this->insertTestPlayer(200000405, 'Same Twin', ['teamid' => 2]);
        $this->insertTestPlayer(200000406, 'Same Twin', ['teamid' => 2]);
        $this->castMvpBallot('Same Twin, Stars');
        $service = $this->serviceWithRealVoting();
        $leadersPath = $this->writeLeadersHtm();

        $first = $service->generateSeasonAwards(8888, $leadersPath);
        $countAfterFirst = $this->countAwards(8888);
        $second = $service->generateSeasonAwards(8888, $leadersPath);

        $note = 'Most Valuable Player (1st) for Same Twin is not linked to a player';
        $this->assertStringContainsString($note, $first['message']);
        $this->assertStringContainsString($note, $second['message']);
        $this->assertSame([null], $this->queryAwardPids(8888, 'Most Valuable Player (1st)', 'Same Twin'));
        $this->assertSame(0, $second['inserted']);
        $this->assertSame($countAfterFirst, $this->countAwards(8888));
    }

    private function serviceWithRealVoting(): LeagueControlPanelAwardGenerationService
    {
        return new LeagueControlPanelAwardGenerationService(
            new LeagueControlPanelRepository($this->db),
            new VotingResultsService(new VotingRepository($this->db)),
        );
    }

    private function castMvpBallot(string $voteName): void
    {
        self::assertNotFalse($this->db->query('DELETE FROM ibl_votes_EOY'));
        $this->insertRow('ibl_votes_EOY', ['teamid' => 1, 'mvp_1' => $voteName]);
    }

    /**
     * @return list<?int>
     */
    private function queryAwardPids(int $year, string $award, string $name): array
    {
        $stmt = $this->db->prepare('SELECT pid FROM ibl_awards WHERE year = ? AND award = ? AND name = ?');
        self::assertNotFalse($stmt);
        $stmt->bind_param('iss', $year, $award, $name);
        $stmt->execute();
        $result = $stmt->get_result();
        self::assertNotFalse($result);

        $pids = [];
        while ($row = $result->fetch_assoc()) {
            $pids[] = $row['pid'] === null ? null : (int) $row['pid'];
        }
        $stmt->close();
        return $pids;
    }

    // --- Voting stubs ---

    private function stubVotingEmpty(): void
    {
        $this->stubVoting->method('getEndOfYearResults')->willReturn([
            ['title' => 'Most Valuable Player', 'rows' => []],
            ['title' => 'Sixth Man of the Year', 'rows' => []],
            ['title' => 'Rookie of the Year', 'rows' => []],
            ['title' => 'GM of the Year', 'rows' => []],
        ]);
    }

    private function stubVotingWith5MvpAnd1Gm(): void
    {
        $this->stubVoting->method('getEndOfYearResults')->willReturn([
            [
                'title' => 'Most Valuable Player',
                'rows' => [
                    ['name' => 'IntMVP1, Team1', 'votes' => 20, 'pid' => 1],
                    ['name' => 'IntMVP2, Team2', 'votes' => 18, 'pid' => 2],
                    ['name' => 'IntMVP3, Team3', 'votes' => 15, 'pid' => 3],
                    ['name' => 'IntMVP4, Team4', 'votes' => 12, 'pid' => 4],
                    ['name' => 'IntMVP5, Team5', 'votes' => 10, 'pid' => 5],
                ],
            ],
            ['title' => 'Sixth Man of the Year', 'rows' => []],
            ['title' => 'Rookie of the Year', 'rows' => []],
            [
                'title' => 'GM of the Year',
                'rows' => [
                    ['name' => 'IntTestGM', 'votes' => 8, 'pid' => 0],
                ],
            ],
        ]);
    }

    // --- Leaders.htm fixture ---

    /** @param array<string, string> $renames */
    private function writeLeadersHtm(array $renames = []): string
    {
        $html = '<html><body><pre><table>';

        // DPOY
        $html .= '<tr><th>po</th><th>defensive player</th><th>team</th></tr>';
        for ($i = 1; $i <= 5; $i++) {
            $html .= '<tr><td CLASS=tdp>PG</td><td CLASS=tdp>IntDPOY' . $i . '</td><td>Team' . $i . '</td></tr>';
        }

        // Stat leaders
        $statPrefixes = [
            'scoring leader' => 'IntScorer',
            'rebound leader' => 'IntRebounder',
            'assists leader' => 'IntAssister',
            'steals leader' => 'IntStealer',
            'blocks leader' => 'IntBlocker',
        ];
        foreach ($statPrefixes as $stat => $prefix) {
            $html .= '<tr><th>po</th><th>' . $stat . '</th><th>team</th><th>ppg</th></tr>';
            for ($i = 1; $i <= 5; $i++) {
                $html .= '<tr><td CLASS=tdp>PG</td><td CLASS=tdp>' . $prefix . $i . '</td><td>Team' . $i . '</td><td>10.0</td></tr>';
            }
        }

        // Teams (All League, All Defense, All Rookie)
        foreach (['All League', 'All Defense', 'All Rookie'] as $prefix) {
            $html .= '<tr><th></th><th>' . $prefix . ' 1st</th><th></th><th></th><th>' . $prefix . ' 2nd</th><th></th><th></th><th>' . $prefix . ' 3rd</th><th></th></tr>';
            $html .= '<tr><th>po</th><th>player</th><th>team</th><th>po</th><th>player</th><th>team</th><th>po</th><th>player</th><th>team</th></tr>';
            for ($i = 1; $i <= 5; $i++) {
                $html .= '<tr>';
                for ($t = 0; $t < 3; $t++) {
                    $num = $t * 5 + $i;
                    $html .= '<td CLASS=tdp>PG</td><td CLASS=tdp>' . $prefix . 'P' . $num . '</td><td>T' . $num . '</td>';
                }
                $html .= '</tr>';
            }
        }

        $html .= '</table></pre></body></html>';
        $path = $this->tempDir . '/Leaders.htm';
        $html = strtr($html, $renames);
        file_put_contents($path, $html);
        return $path;
    }

    // --- DB query helpers ---

    /**
     * @return list<array{year: int, Award: string, name: string}>
     */
    private function queryAwards(int $year, string $award): array
    {
        $stmt = $this->db->prepare("SELECT year, Award, name FROM ibl_awards WHERE year = ? AND Award = ?");
        self::assertNotFalse($stmt);
        $stmt->bind_param('is', $year, $award);
        $stmt->execute();
        $result = $stmt->get_result();
        self::assertNotFalse($result);

        $rows = [];
        while ($row = $result->fetch_assoc()) {
            /** @var array{year: int, Award: string, name: string} $row */
            $rows[] = $row;
        }
        $stmt->close();
        return $rows;
    }

    /**
     * @return list<array{year: int, Award: string, name: string}>
     */
    private function queryAwardsLike(int $year, string $awardPattern): array
    {
        $stmt = $this->db->prepare("SELECT year, Award, name FROM ibl_awards WHERE year = ? AND Award LIKE ?");
        self::assertNotFalse($stmt);
        $stmt->bind_param('is', $year, $awardPattern);
        $stmt->execute();
        $result = $stmt->get_result();
        self::assertNotFalse($result);

        $rows = [];
        while ($row = $result->fetch_assoc()) {
            /** @var array{year: int, Award: string, name: string} $row */
            $rows[] = $row;
        }
        $stmt->close();
        return $rows;
    }

    /**
     * @return list<array{year: int, Award: string, name: string}>
     */
    private function queryGmAwards(int $year): array
    {
        $stmt = $this->db->prepare("SELECT year, Award, name FROM ibl_gm_awards WHERE year = ?");
        self::assertNotFalse($stmt);
        $stmt->bind_param('i', $year);
        $stmt->execute();
        $result = $stmt->get_result();
        self::assertNotFalse($result);

        $rows = [];
        while ($row = $result->fetch_assoc()) {
            /** @var array{year: int, Award: string, name: string} $row */
            $rows[] = $row;
        }
        $stmt->close();
        return $rows;
    }

    private function countAwards(int $year): int
    {
        $stmt = $this->db->prepare("SELECT COUNT(*) AS cnt FROM ibl_awards WHERE year = ?");
        self::assertNotFalse($stmt);
        $stmt->bind_param('i', $year);
        $stmt->execute();
        $result = $stmt->get_result();
        self::assertNotFalse($result);
        $row = $result->fetch_assoc();
        self::assertNotNull($row);
        $stmt->close();
        return (int) $row['cnt'];
    }

    private function countGmAwards(int $year): int
    {
        $stmt = $this->db->prepare("SELECT COUNT(*) AS cnt FROM ibl_gm_awards WHERE year = ?");
        self::assertNotFalse($stmt);
        $stmt->bind_param('i', $year);
        $stmt->execute();
        $result = $stmt->get_result();
        self::assertNotFalse($result);
        $row = $result->fetch_assoc();
        self::assertNotNull($row);
        $stmt->close();
        return (int) $row['cnt'];
    }
}
