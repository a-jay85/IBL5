<?php

declare(strict_types=1);

namespace Tests\Voting;

use PHPUnit\Framework\Attributes\DataProvider;
use Tests\WideUnit\WideUnitTestCase;
use Voting\VotingRepository;

class VotingRepositoryTest extends WideUnitTestCase
{
    private VotingRepository $repository;

    protected function setUp(): void
    {
        parent::setUp();
        $this->repository = new VotingRepository($this->mockDb);
    }

    public function testFetchAllStarTotalsAggregatesAndResolvesPid(): void
    {
        $this->mockDb->setVotingResultsQueue([[['name' => 'LeBron James, Sting', 'votes' => 5]]]);
        $this->mockDb->setMockData([['pid' => 99, 'name' => 'LeBron James']]);

        $result = $this->repository->fetchAllStarTotals(['east_f1']);

        $this->assertCount(1, $result);
        $this->assertSame('LeBron James, Sting', $result[0]['name']);
        $this->assertSame(5, $result[0]['votes']);
        $this->assertSame(99, $result[0]['pid']);
    }

    public function testFetchAllStarTotalsResolvesPidUsingLastCommaSplit(): void
    {
        // Pins VotingRepository::resolvePlayerIds: lookup name is the last-comma split ('Smith, Jr.').
        $this->mockDb->setVotingResultsQueue([[['name' => 'Smith, Jr., Sting', 'votes' => 3]]]);
        $this->mockDb->setMockData([['pid' => 77, 'name' => 'Smith, Jr.']]);

        $result = $this->repository->fetchAllStarTotals(['east_f1']);

        $this->assertSame(77, $result[0]['pid']);
        $this->assertSame('Smith, Jr., Sting', $result[0]['name']);
    }

    public function testFetchAllStarTotalsBlankNameUsesPlaceholder(): void
    {
        $this->mockDb->setVotingResultsQueue([[['name' => '  ', 'votes' => 3]]]);

        $result = $this->repository->fetchAllStarTotals(['east_f1']);

        $this->assertCount(1, $result);
        $this->assertSame(VotingRepository::BLANK_BALLOT_LABEL, $result[0]['name']);
        $this->assertSame(0, $result[0]['pid']);
    }

    public function testVoteForAnUnknownPlayerKeepsPidZero(): void
    {
        $this->mockDb->setVotingResultsQueue([[['name' => 'Nobody, Sting', 'votes' => 3]]]);
        $this->mockDb->setMockData([]);

        $result = $this->repository->fetchAllStarTotals(['east_f1']);

        $this->assertSame([['name' => 'Nobody, Sting', 'votes' => 3, 'pid' => 0]], $result);
    }

    public function testFetchEndOfYearTotalsAppliesWeights(): void
    {
        $this->mockDb->setVotingResultsQueue([[['name' => 'MVP Guy, Team', 'votes' => 9]]]);
        $this->mockDb->setMockData([['pid' => 7, 'name' => 'MVP Guy']]);

        $result = $this->repository->fetchEndOfYearTotals(['mvp_1' => 3]);

        $this->assertCount(1, $result);
        $this->assertSame(9, $result[0]['votes']);
        $this->assertSame(7, $result[0]['pid']);
    }

    public function testFetchAllStarTotalsRejectsNonAllowlistedColumn(): void
    {
        $this->expectException(\InvalidArgumentException::class);
        $this->expectExceptionMessageIsOrContains('Invalid vote column');

        $this->repository->fetchAllStarTotals(['east_f1; DROP TABLE']);
    }

    /**
     * Literal copy of the ASG vote-column allowlist (independent oracle).
     *
     * @return array<string, array{string}>
     */
    public static function allowlistedAsgColumnProvider(): array
    {
        return [
            'east_f1' => ['east_f1'],
            'east_f2' => ['east_f2'],
            'east_f3' => ['east_f3'],
            'east_f4' => ['east_f4'],
            'east_b1' => ['east_b1'],
            'east_b2' => ['east_b2'],
            'east_b3' => ['east_b3'],
            'east_b4' => ['east_b4'],
            'west_f1' => ['west_f1'],
            'west_f2' => ['west_f2'],
            'west_f3' => ['west_f3'],
            'west_f4' => ['west_f4'],
            'west_b1' => ['west_b1'],
            'west_b2' => ['west_b2'],
            'west_b3' => ['west_b3'],
            'west_b4' => ['west_b4'],
        ];
    }

    /**
     * Literal copy of the EOY vote-column allowlist (independent oracle).
     *
     * @return array<string, array{string}>
     */
    public static function allowlistedEoyColumnProvider(): array
    {
        return [
            'mvp_1' => ['mvp_1'],
            'mvp_2' => ['mvp_2'],
            'mvp_3' => ['mvp_3'],
            'six_1' => ['six_1'],
            'six_2' => ['six_2'],
            'six_3' => ['six_3'],
            'roy_1' => ['roy_1'],
            'roy_2' => ['roy_2'],
            'roy_3' => ['roy_3'],
            'gm_1' => ['gm_1'],
            'gm_2' => ['gm_2'],
            'gm_3' => ['gm_3'],
        ];
    }

    #[DataProvider('allowlistedAsgColumnProvider')]
    public function testFetchAllStarTotalsSplicesEachAllowlistedColumn(string $column): void
    {
        $this->mockDb->setVotingResultsQueue([[]]);

        $this->repository->fetchAllStarTotals([$column]);

        $this->assertQueryExecuted('SELECT ' . $column . ' AS name FROM ibl_votes_ASG WHERE 1 = 1');
    }

    #[DataProvider('allowlistedEoyColumnProvider')]
    public function testFetchEndOfYearTotalsSplicesEachAllowlistedColumn(string $column): void
    {
        $this->mockDb->setVotingResultsQueue([[]]);

        $this->repository->fetchEndOfYearTotals([$column => 3]);

        $this->assertQueryExecuted('SELECT ' . $column . ' AS name, CAST(3 AS SIGNED) AS score FROM ibl_votes_EOY WHERE 1 = 1');
    }

    public function testAllStarTotalsRejectEndOfYearColumn(): void
    {
        try {
            $this->repository->fetchAllStarTotals(['mvp_1']);
            self::fail('expected InvalidArgumentException');
        } catch (\InvalidArgumentException $e) {
            self::assertStringContainsString('Invalid vote column', $e->getMessage());
            self::assertSame([], $this->mockDb->getExecutedQueries());
        }
    }

    public function testEndOfYearTotalsRejectAllStarColumn(): void
    {
        try {
            $this->repository->fetchEndOfYearTotals(['east_f1' => 3]);
            self::fail('expected InvalidArgumentException');
        } catch (\InvalidArgumentException $e) {
            self::assertStringContainsString('Invalid vote column', $e->getMessage());
            self::assertSame([], $this->mockDb->getExecutedQueries());
        }
    }

    public function testAllStarTotalsRejectDuplicateColumn(): void
    {
        try {
            $this->repository->fetchAllStarTotals(['east_f1', 'east_f1']);
            self::fail('expected InvalidArgumentException');
        } catch (\InvalidArgumentException $e) {
            self::assertStringContainsString('Duplicate vote column', $e->getMessage());
            self::assertSame([], $this->mockDb->getExecutedQueries());
        }
    }

    public function testAllStarTotalsBindOneFlagPerColumnInTableOrder(): void
    {
        $this->mockDb->setVotingResultsQueue([[]]);

        $this->repository->fetchAllStarTotals(['east_f1', 'west_b4']);

        $expected = array_fill(0, 16, 0);
        $expected[0] = 1;
        $expected[15] = 1;
        self::assertSame($expected, $this->mockDb->getLastBoundParams());
    }

    public function testEndOfYearTotalsBindZeroFlagForUnselectedColumns(): void
    {
        $this->mockDb->setVotingResultsQueue([[]]);

        $this->repository->fetchEndOfYearTotals(['mvp_1' => 3, 'gm_3' => 1]);

        // Bound as (weight, selected flag) per column in EOY_COLUMNS order: mvp_1 is
        // the first pair, gm_3 the last; every other pair is (0, 0).
        $expected = array_fill(0, 24, 0);
        $expected[0] = 3;
        $expected[1] = 1;
        $expected[22] = 1;
        $expected[23] = 1;
        self::assertSame($expected, $this->mockDb->getLastBoundParams());
    }

    public function testFetchEndOfYearTotalsRejectsNonAllowlistedColumn(): void
    {
        try {
            $this->repository->fetchEndOfYearTotals(['mvp_1; DROP TABLE x' => 3]);
            self::fail('expected InvalidArgumentException');
        } catch (\InvalidArgumentException $e) {
            self::assertStringContainsString('Invalid vote column', $e->getMessage());
            self::assertSame([], $this->mockDb->getExecutedQueries());
        }
    }

    public function testSaveEoyVoteAndMarkCooldownTargetCorrectTables(): void
    {
        $ballot = [
            'mvp_1' => 'x', 'mvp_2' => 'x', 'mvp_3' => 'x',
            'six_1' => 'x', 'six_2' => 'x', 'six_3' => 'x',
            'roy_1' => 'x', 'roy_2' => 'x', 'roy_3' => 'x',
            'gm_1' => 'x', 'gm_2' => 'x', 'gm_3' => 'x',
        ];

        $this->repository->saveEoyVote('Team', $ballot);
        $this->assertQueryExecuted('UPDATE ibl_votes_EOY');

        $this->repository->markEoyVoteCast('Team');
        $this->assertQueryExecuted('eoy_vote = NOW()');
    }

    public function testSaveAsgVoteAndMarkCooldownTargetCorrectTables(): void
    {
        $ballot = [
            'east_f1' => 'x', 'east_f2' => 'x', 'east_f3' => 'x', 'east_f4' => 'x',
            'east_b1' => 'x', 'east_b2' => 'x', 'east_b3' => 'x', 'east_b4' => 'x',
            'west_f1' => 'x', 'west_f2' => 'x', 'west_f3' => 'x', 'west_f4' => 'x',
            'west_b1' => 'x', 'west_b2' => 'x', 'west_b3' => 'x', 'west_b4' => 'x',
        ];

        $this->repository->saveAsgVote('Team', $ballot);
        $this->assertQueryExecuted('UPDATE ibl_votes_ASG');

        $this->repository->markAsgVoteCast('Team');
        $this->assertQueryExecuted('asg_vote = NOW()');
    }

    public function testFetchPlayerIdsByNamesMapsAndShortCircuits(): void
    {
        $this->mockDb->setMockData([['pid' => 1, 'name' => 'A'], ['pid' => 2, 'name' => 'B']]);

        $result = $this->repository->fetchPlayerIdsByNames(['A', 'B']);

        $this->assertSame(['A' => 1, 'B' => 2], $result);

        $this->mockDb->clearQueries();

        $empty = $this->repository->fetchPlayerIdsByNames([]);
        $this->assertSame([], $empty);
        $this->assertQueryNotExecuted('ibl_plr');
    }

    /**
     * @return array<string, array{list<array<string, int|string|null>>, string, array<string, int>}>
     */
    public static function sharedNameVoteProvider(): array
    {
        $twins = [
            ['pid' => 200000001, 'name' => 'Twin', 'team_name' => 'Sharks'],
            ['pid' => 200000002, 'name' => 'Twin', 'team_name' => 'Jets'],
        ];
        return [
            'one player needs no team match' => [
                [['pid' => 200000001, 'name' => 'Twin', 'team_name' => 'Sharks']],
                'Twin, Jets',
                ['Twin, Jets' => 200000001],
            ],
            'twins on two teams, label picks one' => [$twins, 'Twin, jets', ['Twin, jets' => 200000002]],
            'twins, neither on the label team' => [$twins, 'Twin, Bulls', []],
            'twins, both on the label team' => [
                [
                    ['pid' => 200000001, 'name' => 'Twin', 'team_name' => 'Jets'],
                    ['pid' => 200000002, 'name' => 'Twin', 'team_name' => 'Jets'],
                ],
                'Twin, Jets',
                [],
            ],
            'no team in the label never matches a teamless twin' => [
                [
                    ['pid' => 200000001, 'name' => 'Twin', 'team_name' => null],
                    ['pid' => 200000002, 'name' => 'Twin', 'team_name' => 'Jets'],
                ],
                'Twin',
                [],
            ],
            'unknown name' => [[], 'Twin, Jets', []],
        ];
    }

    /**
     * @param list<array<string, int|string|null>> $rows
     * @param array<string, int> $expected
     */
    #[\PHPUnit\Framework\Attributes\DataProvider('sharedNameVoteProvider')]
    public function testFetchPlayerIdsByNamesUsesTheLabelTeamForSharedNames(array $rows, string $vote, array $expected): void
    {
        $this->mockDb->setMockData($rows);

        $this->assertSame($expected, $this->repository->fetchPlayerIdsByNames([$vote]));
    }
}
