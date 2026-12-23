<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration;

use JsbParser\AwaFileParser;
use JsbParser\CarFileParser;
use JsbParser\Importers\AwaImporter;
use JsbParser\JsbImportRepository;
use JsbParser\JsbImportResult;
use LeagueControlPanel\LeagueControlPanelAwardGenerationService;
use LeagueControlPanel\LeagueControlPanelRepository;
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
