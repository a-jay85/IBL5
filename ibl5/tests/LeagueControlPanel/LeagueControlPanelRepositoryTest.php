<?php

declare(strict_types=1);

namespace Tests\LeagueControlPanel;

use LeagueControlPanel\LeagueControlPanelRepository;
use PHPUnit\Framework\TestCase;

/**
 * Note: Write methods (updateSetting, setSeasonPhase, etc.) cannot be unit-tested
 * with mocked mysqli because $stmt->affected_rows is a virtual property inaccessible
 * on PHPUnit mocks. Write behavior is tested through LeagueControlPanelProcessorTest
 * via the interface mock.
 *
 * @covers \LeagueControlPanel\LeagueControlPanelRepository
 */
class LeagueControlPanelRepositoryTest extends TestCase
{

    public function testGetSettingReturnsValue(): void
    {
        $mockDb = $this->createMockDatabaseWithPreparedStatement(['setting_value' => 'Regular Season']);
        $repository = new LeagueControlPanelRepository($mockDb);

        $result = $repository->getSetting('Current Season Phase');

        $this->assertSame('Regular Season', $result);
    }

    public function testGetSettingReturnsNullForMissing(): void
    {
        $mockDb = $this->createMockDatabaseWithPreparedStatement(null);
        $repository = new LeagueControlPanelRepository($mockDb);

        $result = $repository->getSetting('Nonexistent Setting');

        $this->assertNull($result);
    }

    public function testGetBulkSettingsReturnsMappedArray(): void
    {
        $rows = [
            ['setting_key' => 'Current Season Phase', 'setting_value' => 'Playoffs'],
            ['setting_key' => 'Allow Trades', 'setting_value' => 'Yes'],
        ];

        $mockDb = $this->createMockDatabaseWithPreparedStatement($rows);
        $repository = new LeagueControlPanelRepository($mockDb);

        $result = $repository->getBulkSettings(['Current Season Phase', 'Allow Trades']);

        $this->assertSame([
            'Current Season Phase' => 'Playoffs',
            'Allow Trades' => 'Yes',
        ], $result);
    }

    public function testGetBulkSettingsReturnsEmptyForEmptyInput(): void
    {
        $mockDb = $this->createMockDatabase();
        $repository = new LeagueControlPanelRepository($mockDb);

        $result = $repository->getBulkSettings([]);

        $this->assertSame([], $result);
    }

    public function testGetSimLengthInDaysCastsToInt(): void
    {
        $mockDb = $this->createMockDatabaseWithPreparedStatement(['setting_value' => '5']);
        $repository = new LeagueControlPanelRepository($mockDb);

        $result = $repository->getSimLengthInDays();

        $this->assertSame(5, $result);
    }

    public function testGetSimLengthInDaysDefaultsToThree(): void
    {
        $mockDb = $this->createMockDatabaseWithPreparedStatement(null);
        $repository = new LeagueControlPanelRepository($mockDb);

        $result = $repository->getSimLengthInDays();

        $this->assertSame(3, $result);
    }

    public function testSetSimRecapPostingUpdatesSetting(): void
    {
        $stubStmt = $this->createMock(\mysqli_stmt::class);
        $stubStmt->expects($this->once())
            ->method('bind_param')
            ->with('sss', 'On', 'Sim Recap Discord Posting', 'ibl')
            ->willReturn(true);
        $stubStmt->method('execute')->willReturn(true);
        $stubStmt->method('close')->willReturn(true);

        $mockDb = $this->createMock(\mysqli::class);
        $mockDb->expects($this->once())
            ->method('prepare')
            ->with(self::stringContains('UPDATE `ibl_settings` SET setting_value = ? WHERE setting_key = ?'))
            ->willReturn($stubStmt);

        // mysqli_stmt::$affected_rows is virtual and cannot be mocked; override the seam.
        $repository = new class ($mockDb) extends LeagueControlPanelRepository {
            // @phpstan-ignore ibl.bareObjectType (override must accept the parent's object parameter; narrowing a parameter is a PHP fatal)
            protected function getAffectedRows(object $stmt): int
            {
                return 1;
            }
        };

        $this->assertTrue($repository->setSimRecapPosting('On'));
    }

    public function testFindPlayerNameReturnsTheSavedSpellingForAKnownPid(): void
    {
        $repository = $this->repositoryWithPlayers([9002 => "Zeb O'Quarter"], []);

        $this->assertSame("Zeb O'Quarter", $repository->findPlayerName('Zeb OQuarter', 9002));
    }

    public function testFindPlayerNameFallsBackToTheNameWhenThePidIsUnknown(): void
    {
        $repository = $this->repositoryWithPlayers([], ["Zeb O'Quarter"]);

        $this->assertSame("Zeb O'Quarter", $repository->findPlayerName('Zeb OQuarter', 9002));
    }

    /**
     * @param array<int, string> $byPid names the pid lookup finds
     * @param list<string> $byName names the spelling lookup finds
     */
    private function repositoryWithPlayers(array $byPid, array $byName): LeagueControlPanelRepository
    {
        $db = self::createStub(\mysqli::class);
        $db->method('prepare')->willReturnCallback(function (string $query) use ($byPid, $byName): \mysqli_stmt {
            $stmt = self::createStub(\mysqli_stmt::class);
            $names = $byName;
            $stmt->method('bind_param')->willReturnCallback(
                static function (string $types, mixed $value) use ($query, $byPid, &$names): bool {
                    if (str_contains($query, 'WHERE pid = ?')) {
                        $names = isset($byPid[$value]) ? [$byPid[$value]] : [];
                    }
                    return true;
                }
            );
            $stmt->method('execute')->willReturn(true);
            $result = self::createStub(\mysqli_result::class);
            $result->method('fetch_assoc')->willReturnCallback(static function () use (&$names): ?array {
                $name = array_shift($names);
                return $name === null ? null : ['name' => $name];
            });
            $stmt->method('get_result')->willReturn($result);
            return $stmt;
        });

        return new LeagueControlPanelRepository($db);
    }

    private function createMockDatabase(): \mysqli
    {
        return self::createStub(\mysqli::class);
    }

    /**
     * @param array<string, mixed>|list<array<string, mixed>>|null $returnData
     */
    private function createMockDatabaseWithPreparedStatement(array|null $returnData): \mysqli
    {
        $mockResult = self::createStub(\mysqli_result::class);

        if ($returnData === null) {
            $mockResult->method('fetch_assoc')->willReturn(null);
        } elseif ($returnData !== [] && !array_is_list($returnData)) {
            // Single row result
            $mockResult->method('fetch_assoc')->willReturnOnConsecutiveCalls($returnData, null);
        } else {
            // Multiple rows result
            $mockResult->method('fetch_assoc')->willReturnOnConsecutiveCalls(...array_merge($returnData, [null]));
        }

        $stubStmt = self::createStub(\mysqli_stmt::class);
        $stubStmt->method('bind_param')->willReturn(true);
        $stubStmt->method('execute')->willReturn(true);
        $stubStmt->method('get_result')->willReturn($mockResult);
        $stubStmt->method('close')->willReturn(true);

        $stubDb = self::createStub(\mysqli::class);
        $stubDb->method('prepare')->willReturn($stubStmt);

        return $stubDb;
    }
}
