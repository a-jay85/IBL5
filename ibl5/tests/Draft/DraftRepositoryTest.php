<?php

declare(strict_types=1);

namespace Tests\Draft;

use PHPUnit\Framework\TestCase;
use Draft\DraftRepository;
use Repositories\Contracts\TeamIdentityRepositoryInterface;
use Tests\WideUnit\Mocks\MockDatabase;

class DraftRepositoryTest extends TestCase
{
    private DraftRepository $repository;
    private MockDatabase $mockDb;
    private TeamIdentityRepositoryInterface $mockCommonRepository;

    protected function setUp(): void
    {
        $this->mockDb = new MockDatabase();
        $this->mockCommonRepository = self::createStub(TeamIdentityRepositoryInterface::class);
        $this->mockCommonRepository->method('getTidFromTeamname')->willReturn(1);
        $this->repository = new DraftRepository($this->mockDb, $this->mockCommonRepository);
    }

    public function testGetCurrentDraftSelectionReturnsPlayerName(): void
    {
        $this->mockDb->setMockData([
            ['player' => 'John Doe']
        ]);

        $result = $this->repository->getCurrentDraftSelection(2025, 1, 5);

        $this->assertSame('John Doe', $result);
    }

    public function testGetCurrentDraftSelectionReturnsNullWhenNoResults(): void
    {
        $this->mockDb->setMockData([]);
        $this->mockDb->setNumRows(0);

        $result = $this->repository->getCurrentDraftSelection(2025, 1, 5);

        $this->assertNull($result);
    }

    /** DraftRepository::updateDraftTable() writes only an empty slot, so a second write to a filled slot affects no rows. */
    public function testUpdateDraftTableExecutesCorrectQuery(): void
    {
        $this->mockDb->setReturnTrue(true);

        $result = $this->repository->updateDraftTable(
            'John Doe',
            '2024-01-15 10:30:00',
            2025,
            1,
            5
        );

        $this->assertTrue($result);
        $queries = $this->mockDb->getExecutedQueries();
        $this->assertCount(1, $queries);
        $this->assertStringContainsString('UPDATE ibl_draft', $queries[0]);
        $this->assertStringContainsString("AND player = ''", $queries[0]);
        $this->assertStringContainsString('John Doe', $queries[0]);
        $this->assertStringContainsString('2024-01-15 10:30:00', $queries[0]);
    }

    public function testUpdateDraftTableHandlesApostrophes(): void
    {
        $this->mockDb->setReturnTrue(true);

        $result = $this->repository->updateDraftTable(
            "D'Angelo Russell",
            '2024-01-15 10:30:00',
            2025,
            1,
            5
        );

        $this->assertTrue($result);
        $queries = $this->mockDb->getExecutedQueries();
        $this->assertStringContainsString("D\\'Angelo Russell", $queries[0]);
    }

    public function testUpdateRookieTableExecutesCorrectQuery(): void
    {
        $this->mockDb->setReturnTrue(true);

        $result = $this->repository->updateRookieTable(
            'John Doe',
            'Chicago Bulls'
        );

        $this->assertTrue($result);
        $queries = $this->mockDb->getExecutedQueries();
        $this->assertCount(1, $queries);
        $this->assertStringContainsString('UPDATE ibl_draft_class', $queries[0]);
        $this->assertStringContainsString('John Doe', $queries[0]);
        $this->assertStringContainsString('Chicago Bulls', $queries[0]);
        $this->assertStringContainsString('drafted', $queries[0]);
    }

    // Tests for getTeamDiscordID have been moved to CommonRepositoryTest
    // as this method now delegates to CommonRepository

    public function testIsPlayerAlreadyDraftedReturnsTrueWhenDrafted(): void
    {
        // ibl_draft_class.drafted is INT(11); native types return PHP int.
        $this->mockDb->setMockData([
            ['drafted' => 1]
        ]);

        $result = $this->repository->isPlayerAlreadyDrafted('John Doe');

        $this->assertTrue($result);
    }

    public function testIsPlayerAlreadyDraftedReturnsFalseWhenNotDrafted(): void
    {
        $this->mockDb->setMockData([
            ['drafted' => '0']
        ]);

        $result = $this->repository->isPlayerAlreadyDrafted('John Doe');

        $this->assertFalse($result);
    }

    public function testIsPlayerAlreadyDraftedReturnsFalseWhenPlayerNotFound(): void
    {
        $this->mockDb->setMockData([]);
        $this->mockDb->setNumRows(0);

        $result = $this->repository->isPlayerAlreadyDrafted('Unknown Player');

        $this->assertFalse($result);
    }

    public function testIsPlayerAlreadyDraftedEscapesPlayerName(): void
    {
        $this->mockDb->setMockData([
            ['drafted' => '0']
        ]);

        $this->repository->isPlayerAlreadyDrafted("D'Angelo Russell");

        $queries = $this->mockDb->getExecutedQueries();
        $this->assertStringContainsString("D\\'Angelo Russell", $queries[0]);
        $this->assertStringContainsString('ibl_draft_class', $queries[0]);
    }

    public function testCreatePlayerFromDraftClassSucceeds(): void
    {
        // Set up mock to return different data for different queries
        // First call: team ID lookup returns teamid
        // Second call: draft class query returns player data
        $draftClassData = [
            'name' => 'John Doe',
            'pos' => 'PG',
            'age' => 22,
            'stamina' => 85,
            'oo' => 75,
            'r_drive_off' => 70,
            'po' => 65,
            'r_trans_off' => 60,
            'od' => 80,
            'dd' => 75,
            'pd' => 70,
            'td' => 65,
            'talent' => 80,
            'skill' => 75,
            'intangibles' => 70
        ];
        
        // The mock will return the draft class data for SELECT queries
        $this->mockDb->setMockData([$draftClassData]);
        $this->mockDb->setReturnTrue(true);
        
        $result = $this->repository->createPlayerFromDraftClass('John Doe', 'Chicago Bulls', 2008, 1, 5);
        
        $this->assertTrue($result);
        $queries = $this->mockDb->getExecutedQueries();
        
        // Should have team lookup, draft class query, max PID query, and INSERT
        $this->assertGreaterThanOrEqual(2, count($queries));
        
        // Check for INSERT query
        $hasInsertQuery = false;
        foreach ($queries as $query) {
            if (stripos($query, 'INSERT INTO ibl_plr') !== false) {
                $hasInsertQuery = true;
                $this->assertStringContainsString('John Doe', $query);
                $this->assertStringContainsString('PG', $query);
                break;
            }
        }
        $this->assertTrue($hasInsertQuery);
    }

    public function testCreatePlayerFromDraftClassInsertsTheCollege(): void
    {
        $this->mockDb->setMockData([[
            'name' => 'Jane Roe', 'pos' => 'SF', 'age' => 21, 'stamina' => 80,
            'oo' => 70, 'r_drive_off' => 70, 'po' => 70, 'r_trans_off' => 70,
            'od' => 70, 'dd' => 70, 'pd' => 70, 'td' => 70,
            'talent' => 70, 'skill' => 70, 'intangibles' => 70,
            'college' => 'Gonzaga',
        ]]);
        $this->mockDb->setReturnTrue(true);

        $this->assertTrue($this->repository->createPlayerFromDraftClass('Jane Roe', 'Chicago Bulls', 2008, 1, 5));

        $inserts = array_values(array_filter(
            $this->mockDb->getExecutedQueries(),
            static fn (string $query): bool => stripos($query, 'INSERT INTO ibl_plr') !== false
        ));
        $this->assertCount(1, $inserts);
        $this->assertStringContainsString("'Gonzaga'", $inserts[0]);
    }

    public function testCreatePlayerFromDraftClassReturnsFalseWhenTeamNotFound(): void
    {
        $stubNoTeam = self::createStub(TeamIdentityRepositoryInterface::class);
        $stubNoTeam->method('getTidFromTeamname')->willReturn(null);
        $repository = new DraftRepository($this->mockDb, $stubNoTeam);

        $result = $repository->createPlayerFromDraftClass('John Doe', 'Nonexistent Team', 2008, 1, 5);

        $this->assertFalse($result);
    }

    public function testCreatePlayerFromDraftClassHandlesApostrophes(): void
    {
        $draftClassData = [
            'name' => "D'Angelo Russell",
            'pos' => 'PG',
            'age' => 21,
            'stamina' => 80,
            'oo' => 70,
            'r_drive_off' => 65,
            'po' => 60,
            'r_trans_off' => 55,
            'od' => 75,
            'dd' => 70,
            'pd' => 65,
            'td' => 60,
            'talent' => 75,
            'skill' => 70,
            'intangibles' => 65
        ];
        
        $this->mockDb->setMockData([$draftClassData]);
        $this->mockDb->setReturnTrue(true);

        $result = $this->repository->createPlayerFromDraftClass("D'Angelo Russell", 'LA Lakers', 2008, 1, 5);

        $this->assertTrue($result);
        $queries = $this->mockDb->getExecutedQueries();
        
        // Check that there's an INSERT query with escaped apostrophe
        $insertQuery = null;
        foreach ($queries as $query) {
            if (stripos($query, 'INSERT INTO ibl_plr') !== false) {
                $insertQuery = $query;
                break;
            }
        }
        
        $this->assertNotNull($insertQuery);
        $this->assertStringContainsString("D\\'Angelo Russell", $insertQuery);
    }

    public function testCreatePlayerFromDraftClassTruncatesLongNames(): void
    {
        $longName = 'Christopher Emmanuel Paul Jr. III';
        $draftClassData = [
            'name' => $longName,
            'pos' => 'PG',
            'age' => 23,
            'stamina' => 90,
            'oo' => 80,
            'r_drive_off' => 75,
            'po' => 70,
            'r_trans_off' => 65,
            'od' => 85,
            'dd' => 80,
            'pd' => 75,
            'td' => 70,
            'talent' => 85,
            'skill' => 80,
            'intangibles' => 75
        ];
        
        $this->mockDb->setMockData([$draftClassData]);
        $this->mockDb->setReturnTrue(true);
        
        $result = $this->repository->createPlayerFromDraftClass($longName, 'Chicago Bulls', 2008, 1, 5);

        $this->assertTrue($result);
        
        $queries = $this->mockDb->getExecutedQueries();
        
        // Find the INSERT query
        $insertQuery = null;
        foreach ($queries as $query) {
            if (stripos($query, 'INSERT INTO ibl_plr') !== false) {
                $insertQuery = $query;
                break;
            }
        }
        
        $this->assertNotNull($insertQuery);
        // The name in the query should be truncated to 32 chars
        $truncatedName = substr($longName, 0, 32);
        $this->assertStringContainsString($truncatedName, $insertQuery);
    }

    public function testCreatePlayerFromDraftClassReturnsFalseWhenPlayerNotInDraftClass(): void
    {
        // Mock CommonRepository getTidFromTeamname to return valid team ID
        // But then mock the draft class query to return no results
        $this->mockDb->setMockData([]);
        $this->mockDb->setNumRows(0);

        $result = $this->repository->createPlayerFromDraftClass('Unknown Player', 'Chicago Bulls', 2008, 1, 5);

        // Should return false when player not found in draft class
        $this->assertFalse($result);
    }
}
