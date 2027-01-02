<?php

declare(strict_types=1);

namespace Tests\Trading;

use Tests\WideUnit\WideUnitTestCase;
use Trading\TradeFormRepository;

class TradeFormRepositoryTest extends WideUnitTestCase
{
    private TradeFormRepository $repository;

    protected function setUp(): void
    {
        parent::setUp();
        $this->repository = new TradeFormRepository($this->mockDb);
    }

    public function testGetTeamPlayersForTradingReturnsPlayers(): void
    {
        $this->mockDb->setMockData([
            ['pid' => 1, 'name' => 'Player A', 'pos' => 'PG', 'ordinal' => 1],
            ['pid' => 2, 'name' => 'Player B', 'pos' => 'SG', 'ordinal' => 2],
        ]);

        $result = $this->repository->getTeamPlayersForTrading(3);

        $this->assertCount(2, $result);
    }

    public function testGetTeamPlayersForTradingReturnsEmptyWhenNoPlayers(): void
    {
        $this->mockDb->setMockData([]);

        $result = $this->repository->getTeamPlayersForTrading(3);

        $this->assertSame([], $result);
    }

    public function testGetTeamDraftPicksForTradingReturnsPicks(): void
    {
        $this->mockDb->setMockData([
            ['pickid' => 1, 'owner_teamid' => 5, 'year' => 2027, 'round' => 1],
            ['pickid' => 2, 'owner_teamid' => 5, 'year' => 2027, 'round' => 2],
        ]);

        $result = $this->repository->getTeamDraftPicksForTrading(5);

        $this->assertCount(2, $result);
    }

    public function testGetTeamDraftPicksForTradingReturnsEmptyWhenNoPicks(): void
    {
        $this->mockDb->setMockData([]);

        $result = $this->repository->getTeamDraftPicksForTrading(5);

        $this->assertSame([], $result);
    }

    public function testGetAllTeamsWithCityReturnsTeams(): void
    {
        $this->mockDb->setMockData([
            ['teamid' => 1, 'team_name' => 'Metros', 'team_city' => 'Boston', 'color1' => '#008348', 'color2' => '#ffffff'],
            ['teamid' => 2, 'team_name' => 'Stars', 'team_city' => 'Miami', 'color1' => '#98002e', 'color2' => '#f9a01b'],
        ]);

        $result = $this->repository->getAllTeamsWithCity();

        $this->assertCount(2, $result);
        $this->assertSame('Boston', $result[0]['team_city']);
        $this->assertSame('Stars', $result[1]['team_name']);
    }

    public function testGetTeamPlayerCountReturnsCount(): void
    {
        $this->mockDb->setMockData([['cnt' => 5]]);

        $result = $this->repository->getTeamPlayerCount(2);

        $this->assertSame(5, $result);
        $this->assertIsInt($result);
    }

    public function testGetTeamPlayerCountReturnsZeroWhenNoResult(): void
    {
        $this->mockDb->setMockData([]);

        $result = $this->repository->getTeamPlayerCount(2);

        $this->assertSame(0, $result);
    }

    public function testGetTeamPlayerCountOffseasonExcludesExpiredContracts(): void
    {
        $this->mockDb->onQuery('salary', [['cnt' => 3]]);

        $result = $this->repository->getTeamPlayerCount(2, true);

        $this->assertSame(3, $result);
        $this->assertQueryExecuted('salary');
    }

    public function testGetTeamPlayerCountOffseasonTestsTheSalaryOfTheNextContractYear(): void
    {
        $this->repository->getTeamPlayerCount(2, true);

        $this->assertStringEndsWith(
            ' AND CASE COALESCE(cy, 0) + 1'
            . ' WHEN 1 THEN salary_yr1'
            . ' WHEN 2 THEN salary_yr2'
            . ' WHEN 3 THEN salary_yr3'
            . ' WHEN 4 THEN salary_yr4'
            . ' WHEN 5 THEN salary_yr5'
            . ' WHEN 6 THEN salary_yr6'
            . ' ELSE 0'
            . ' END != 0',
            $this->getExecutedQueries()[0]
        );
    }

    public function testGetTeamPlayerCountDefaultsToCountingEveryActivePlayer(): void
    {
        $this->repository->getTeamPlayerCount(2);

        $this->assertStringEndsWith('AND (ordinal IS NULL OR ordinal <= 960)', $this->getExecutedQueries()[0]);
    }
}
