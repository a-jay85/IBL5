<?php

declare(strict_types=1);

namespace Tests\ComparePlayers;

use PHPUnit\Framework\Attributes\AllowMockObjectsWithoutExpectations;
use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\TestCase;
use ComparePlayers\ComparePlayersService;
use ComparePlayers\Contracts\ComparePlayersRepositoryInterface;

#[AllowMockObjectsWithoutExpectations]
class ComparePlayersServiceTest extends TestCase
{
    private ComparePlayersRepositoryInterface $mockRepository;
    private ComparePlayersService $service;

    protected function setUp(): void
    {
        $this->mockRepository = $this->createMockRepository();
        $this->service = new ComparePlayersService($this->mockRepository);
    }

    public function testComparePlayersReturnsNullForEmptyPlayer1(): void
    {
        $result = $this->service->comparePlayers('', 'Kobe Bryant');

        $this->assertNull($result);
    }

    public function testComparePlayersReturnsNullForEmptyPlayer2(): void
    {
        $result = $this->service->comparePlayers('Michael Jordan', '');

        $this->assertNull($result);
    }

    public function testComparePlayersReturnsNullForBothEmpty(): void
    {
        $result = $this->service->comparePlayers('', '');

        $this->assertNull($result);
    }

    public function testComparePlayersTrimsWhitespace(): void
    {
        $mockRepo = $this->createMock(ComparePlayersRepositoryInterface::class);
        $mockRepo->expects($this->exactly(2))
            ->method('getPlayerByName')
            ->willReturnCallback(function ($name) {
                if ($name === 'Jordan') {
                    return ['pid' => 1, 'name' => 'Jordan'];
                }
                if ($name === 'Bryant') {
                    return ['pid' => 2, 'name' => 'Bryant'];
                }
                return null;
            });

        $service = new ComparePlayersService($mockRepo);
        $result = $service->comparePlayers('  Jordan  ', '  Bryant  ');

        $this->assertNotNull($result);
        $this->assertIsArray($result);
    }

    public function testComparePlayersReturnsNullWhenPlayer1NotFound(): void
    {
        $mockRepo = $this->createMock(ComparePlayersRepositoryInterface::class);
        $mockRepo->method('getPlayerByName')
            ->willReturnCallback(function ($name) {
                if ($name === 'Kobe Bryant') {
                    return ['pid' => 2, 'name' => 'Kobe Bryant'];
                }
                return null;
            });

        $service = new ComparePlayersService($mockRepo);
        $result = $service->comparePlayers('NonExistent Player', 'Kobe Bryant');

        $this->assertNull($result);
    }

    public function testComparePlayersReturnsNullWhenPlayer2NotFound(): void
    {
        $mockRepo = $this->createMock(ComparePlayersRepositoryInterface::class);
        $mockRepo->method('getPlayerByName')
            ->willReturnCallback(function ($name) {
                if ($name === 'Michael Jordan') {
                    return ['pid' => 1, 'name' => 'Michael Jordan'];
                }
                return null;
            });

        $service = new ComparePlayersService($mockRepo);
        $result = $service->comparePlayers('Michael Jordan', 'NonExistent Player');

        $this->assertNull($result);
    }

    public function testComparePlayersReturnsNullWhenBothNotFound(): void
    {
        $mockRepo = $this->createMock(ComparePlayersRepositoryInterface::class);
        $mockRepo->method('getPlayerByName')
            ->willReturn(null);

        $service = new ComparePlayersService($mockRepo);
        $result = $service->comparePlayers('Player A', 'Player B');

        $this->assertNull($result);
    }

    public function testComparePlayersReturnsValidComparisonData(): void
    {
        $player1Data = [
            'pid' => 1,
            'name' => 'Michael Jordan',
            'pos' => 'SG',
            'age' => 28,
            'r_fga' => 85,
            'stats_gm' => 82,
            'car_pts' => 15000
        ];

        $player2Data = [
            'pid' => 2,
            'name' => 'Kobe Bryant',
            'pos' => 'SG',
            'age' => 26,
            'r_fga' => 83,
            'stats_gm' => 80,
            'car_pts' => 12000
        ];

        $mockRepo = $this->createMock(ComparePlayersRepositoryInterface::class);
        $mockRepo->method('getPlayerByName')
            ->willReturnCallback(function ($name) use ($player1Data, $player2Data) {
                if ($name === 'Michael Jordan') {
                    return $player1Data;
                }
                if ($name === 'Kobe Bryant') {
                    return $player2Data;
                }
                return null;
            });

        $service = new ComparePlayersService($mockRepo);
        $result = $service->comparePlayers('Michael Jordan', 'Kobe Bryant');

        $this->assertNotNull($result);
        $this->assertIsArray($result);
        $this->assertArrayHasKey('player1', $result);
        $this->assertArrayHasKey('player2', $result);
        $this->assertEquals($player1Data, $result['player1']);
        $this->assertEquals($player2Data, $result['player2']);
    }

    public function testComparePlayersHandlesApostrophes(): void
    {
        $playerData = [
            'pid' => 3,
            'name' => "Shaquille O'Neal",
            'pos' => 'C',
        ];

        $mockRepo = $this->createMock(ComparePlayersRepositoryInterface::class);
        $mockRepo->method('getPlayerByName')
            ->willReturnCallback(function ($name) use ($playerData) {
                if ($name === "Shaquille O'Neal" || $name === "Tim Duncan") {
                    return $playerData;
                }
                return null;
            });

        $service = new ComparePlayersService($mockRepo);
        $result = $service->comparePlayers("Shaquille O'Neal", "Tim Duncan");

        // Should handle apostrophes without errors; both players found so result is an array
        $this->assertIsArray($result);
    }

    public function testComparePlayersRejectsSpacesOnlyForPlayer1(): void
    {
        $result = $this->service->comparePlayers('   ', 'Kobe Bryant');
        $this->assertNull($result);
    }

    public function testComparePlayersRejectsTabsOnlyForPlayer1(): void
    {
        $result = $this->service->comparePlayers("\t\t", 'Kobe Bryant');
        $this->assertNull($result);
    }

    public function testComparePlayersRejectsNewlinesOnlyForPlayer1(): void
    {
        $result = $this->service->comparePlayers("\n\n", 'Kobe Bryant');
        $this->assertNull($result);
    }

    public function testComparePlayersRejectsMixedWhitespaceForPlayer1(): void
    {
        $result = $this->service->comparePlayers(" \t\n ", 'Kobe Bryant');
        $this->assertNull($result);
    }

    public function testComparePlayersRejectsBothEmpty(): void
    {
        $result = $this->service->comparePlayers('  ', '  ');
        $this->assertNull($result);
    }

    public function testComparePlayersPreservesAllPlayerData(): void
    {
        $player1Data = [
            'pid' => 1,
            'name' => 'Player 1',
            'pos' => 'PG',
            'age' => 25,
            'r_fga' => 80,
            'r_fgp' => 85,
            'r_fta' => 75,
            'r_ftp' => 90,
            'oo' => 88,
            'r_drive_off' => 82,
            'stats_gm' => 70,
            'stats_min' => 2500,
            'car_pts' => 8000,
        ];

        $player2Data = [
            'pid' => 2,
            'name' => 'Player 2',
            'pos' => 'SG',
            'age' => 27,
            'r_fga' => 82,
            'r_fgp' => 87,
            'r_fta' => 78,
            'r_ftp' => 88,
            'oo' => 90,
            'r_drive_off' => 84,
            'stats_gm' => 75,
            'stats_min' => 2700,
            'car_pts' => 9000,
        ];

        $mockRepo = $this->createMock(ComparePlayersRepositoryInterface::class);
        $mockRepo->method('getPlayerByName')
            ->willReturnOnConsecutiveCalls($player1Data, $player2Data);

        $service = new ComparePlayersService($mockRepo);
        $result = $service->comparePlayers('Player 1', 'Player 2');

        // Verify all data is preserved
        $this->assertEquals($player1Data['pid'], $result['player1']['pid']);
        $this->assertEquals($player1Data['r_fga'], $result['player1']['r_fga']);
        $this->assertEquals($player1Data['car_pts'], $result['player1']['car_pts']);
        $this->assertEquals($player2Data['pid'], $result['player2']['pid']);
        $this->assertEquals($player2Data['r_fga'], $result['player2']['r_fga']);
        $this->assertEquals($player2Data['car_pts'], $result['player2']['car_pts']);
    }

    public function testGetPlayerLabelsKeepsUniqueNamePlain(): void
    {
        $service = $this->serviceListing([self::listed(228, 'Clyde Drexler', 1, 36, 1)]);

        self::assertSame(['Clyde Drexler'], $service->getPlayerLabels());
    }

    public function testGetPlayerLabelsMarksSharedNamesWithStatusAndAge(): void
    {
        $service = $this->serviceListing([
            self::listed(228, 'Clyde Drexler', 1, 36, 2),
            self::listed(6321, 'Clyde Drexler', 0, 24, 2),
        ]);

        self::assertSame(
            ['Clyde Drexler (retired, age 36)', 'Clyde Drexler (active, age 24)'],
            $service->getPlayerLabels()
        );
    }

    public function testGetPlayerLabelsLeavesOutUnknownAge(): void
    {
        $service = $this->serviceListing([self::listed(10, 'Twin Name', 1, null, 2)]);

        self::assertSame(['Twin Name (retired)'], $service->getPlayerLabels());
    }

    public function testGetPlayerLabelsAddDraftYearWhenStatusAndAgeMatch(): void
    {
        $rows = [
            self::listed(10, 'Twin Name', 1, 40, 4, 1983),
            self::listed(11, 'Twin Name', 1, 40, 4, 1985),
            self::listed(12, 'Twin Name', 0, 40, 4, 1987),
            self::listed(13, 'Twin Name', 1, 41, 4, 1982),
        ];

        self::assertSame([
            'Twin Name (retired, age 40, drafted 1983)',
            'Twin Name (retired, age 40, drafted 1985)',
            'Twin Name (active, age 40)',
            'Twin Name (retired, age 41)',
        ], $this->serviceListing($rows)->getPlayerLabels());
        self::assertSame(10, $this->pickedPid($rows, 'Twin Name (retired, age 40, drafted 1983)'));
        self::assertSame(11, $this->pickedPid($rows, 'Twin Name (retired, age 40, drafted 1985)'));
        self::assertNull($this->pickedPid($rows, 'Twin Name (retired, age 40)'));
    }

    #[DataProvider('unknownDraftYears')]
    public function testGetPlayerLabelsLeaveOutUnknownDraftYear(?int $unknown): void
    {
        $rows = [
            self::listed(10, 'Twin Name', 1, 40, 2, $unknown),
            self::listed(11, 'Twin Name', 1, 40, 2, 1985),
        ];

        self::assertSame(
            ['Twin Name (retired, age 40)', 'Twin Name (retired, age 40, drafted 1985)'],
            $this->serviceListing($rows)->getPlayerLabels()
        );
        self::assertSame(10, $this->pickedPid($rows, 'Twin Name (retired, age 40)'));
    }

    /**
     * @return array<string, array{int|null}>
     */
    public static function unknownDraftYears(): array
    {
        return ['null' => [null], 'zero' => [0]];
    }

    /**
     * @param list<int> $pids
     */
    #[DataProvider('pidOrders')]
    public function testFullTieIsListedOnceAndPicksHighestPid(array $pids): void
    {
        $rows = array_map(
            static fn (int $pid): array => self::listed($pid, 'Twin Name', 1, 40, 2, 1983),
            $pids
        );

        self::assertSame(
            ['Twin Name (retired, age 40, drafted 1983)'],
            $this->serviceListing($rows)->getPlayerLabels()
        );
        self::assertSame(11, $this->pickedPid($rows, 'Twin Name (retired, age 40, drafted 1983)'));
    }

    /**
     * @return array<string, array{list<int>}>
     */
    public static function pidOrders(): array
    {
        return ['lowest first' => [[10, 11]], 'highest first' => [[11, 10]]];
    }

    public function testNamesThatReadTheSameOnceSlashesAreStrippedCountAsATie(): void
    {
        $rows = [
            self::listed(10, "O'Twin", 1, 40, 2, 1983),
            self::listed(11, "O\\'Twin", 1, 40, 2, 1985),
        ];

        self::assertSame(10, $this->pickedPid($rows, "O'Twin (retired, age 40, drafted 1983)"));
        self::assertSame(11, $this->pickedPid($rows, "O'Twin (retired, age 40, drafted 1985)"));
    }

    public function testFullTieAcrossSlashedNamesPicksHighestPid(): void
    {
        $rows = [
            self::listed(11, "O'Twin", 1, 40, 2, 1983),
            self::listed(10, "O\\'Twin", 1, 40, 2, 1983),
        ];

        self::assertCount(1, $this->serviceListing($rows)->getPlayerLabels());
        self::assertSame(11, $this->pickedPid($rows, "O'Twin (retired, age 40, drafted 1983)"));
    }

    public function testNoLabelShowsThePid(): void
    {
        $labels = $this->serviceListing([
            self::listed(7001, 'Solo Name', 0, 25, 1, 2005),
            self::listed(7002, 'Twin Name', 1, 38, 5, 1983),
            self::listed(7003, 'Twin Name', 0, 22, 5, 2007),
            self::listed(7004, 'Twin Name', 1, 40, 5, 1981),
            self::listed(7005, 'Twin Name', 1, 40, 5, 1981),
            self::listed(7006, 'Twin Name', 1, null, 5, null),
        ])->getPlayerLabels();

        self::assertCount(5, $labels);
        foreach ($labels as $label) {
            self::assertStringNotContainsString('#', $label);
            self::assertStringNotContainsString('700', $label);
        }
    }

    public function testComparePlayersResolvesLabelToPid(): void
    {
        $retired = ['pid' => 228, 'name' => 'Clyde Drexler'];
        $other = ['pid' => 2, 'name' => 'Other Player'];

        $mockRepo = $this->createMock(ComparePlayersRepositoryInterface::class);
        $mockRepo->method('getPlayerByName')
            ->willReturnCallback(static fn (string $name): ?array => $name === 'Other Player' ? $other : null);
        $mockRepo->method('getListedPlayers')
            ->willReturn([self::listed(228, 'Clyde Drexler', 1, 36, 2)]);
        $mockRepo->expects($this->once())
            ->method('getPlayerByPid')
            ->with(228)
            ->willReturn($retired);

        $result = (new ComparePlayersService($mockRepo))
            ->comparePlayers('Clyde Drexler (retired, age 36)', 'Other Player');

        self::assertNotNull($result);
        self::assertSame($retired, $result['player1']);
        self::assertSame($other, $result['player2']);
    }

    public function testComparePlayersKeepsNameLookupForPlainSharedName(): void
    {
        $mockRepo = $this->createMock(ComparePlayersRepositoryInterface::class);
        $mockRepo->method('getPlayerByName')
            ->willReturn(['pid' => 6321, 'name' => 'Clyde Drexler']);
        $mockRepo->expects($this->never())->method('getListedPlayers');
        $mockRepo->expects($this->never())->method('getPlayerByPid');

        $result = (new ComparePlayersService($mockRepo))->comparePlayers('Clyde Drexler', 'Clyde Drexler');

        self::assertNotNull($result);
        self::assertSame(6321, $result['player1']['pid']);
    }

    #[DataProvider('nearMissLabels')]
    public function testComparePlayersReturnsNullForNearMissLabel(string $text): void
    {
        $mockRepo = $this->createMock(ComparePlayersRepositoryInterface::class);
        $mockRepo->method('getPlayerByName')->willReturn(null);
        $mockRepo->method('getListedPlayers')
            ->willReturn([self::listed(228, 'Clyde Drexler', 1, 36, 2, 1983)]);
        $mockRepo->expects($this->never())->method('getPlayerByPid');

        self::assertNull((new ComparePlayersService($mockRepo))->comparePlayers($text, $text));
    }

    /**
     * @return array<string, array{string}>
     */
    public static function nearMissLabels(): array
    {
        return [
            'age missing' => ['Clyde Drexler (retired)'],
            'old label with pid' => ['Clyde Drexler (retired, age 36, #228)'],
            'draft year without a tie' => ['Clyde Drexler (retired, age 36, drafted 1983)'],
            'wrong age' => ['Clyde Drexler (retired, age 37)'],
            'wrong status' => ['Clyde Drexler (active, age 36)'],
            'name and pid' => ['Clyde Drexler #228'],
            'bare number' => ['#228'],
        ];
    }

    public function testComparePlayersResolvesLabelOfNameWithBackslash(): void
    {
        $mockRepo = $this->createMock(ComparePlayersRepositoryInterface::class);
        $mockRepo->method('getPlayerByName')->willReturn(null);
        $mockRepo->method('getListedPlayers')->willReturn([
            self::listed(10, "O\\'Twin", 1, 36, 2),
            self::listed(11, "O\\'Twin", 0, 24, 2),
        ]);
        $mockRepo->expects($this->exactly(2))
            ->method('getPlayerByPid')
            ->with(10)
            ->willReturn(['pid' => 10]);

        $text = "O'Twin (retired, age 36)";

        self::assertNotNull((new ComparePlayersService($mockRepo))->comparePlayers($text, $text));
    }

    /**
     * @return array{pid: int, name: string, retired: int, age: int|null, draftyear: int|null, name_count: int}
     */
    private static function listed(int $pid, string $name, int $retired, ?int $age, int $nameCount, ?int $draftYear = null): array
    {
        return [
            'pid' => $pid,
            'name' => $name,
            'retired' => $retired,
            'age' => $age,
            'draftyear' => $draftYear,
            'name_count' => $nameCount,
        ];
    }

    /**
     * @param list<array{pid: int, name: string, retired: int, age: int|null, draftyear: int|null, name_count: int}> $rows
     */
    private function serviceListing(array $rows): ComparePlayersService
    {
        $repo = self::createStub(ComparePlayersRepositoryInterface::class);
        $repo->method('getListedPlayers')->willReturn($rows);

        return new ComparePlayersService($repo);
    }

    /**
     * The pid Compare picks for a typed label, or null when it picks nobody.
     *
     * @param list<array{pid: int, name: string, retired: int, age: int|null, draftyear: int|null, name_count: int}> $rows
     */
    private function pickedPid(array $rows, string $label): ?int
    {
        $repo = self::createStub(ComparePlayersRepositoryInterface::class);
        $repo->method('getPlayerByName')->willReturn(null);
        $repo->method('getListedPlayers')->willReturn($rows);
        $repo->method('getPlayerByPid')->willReturnCallback(static fn (int $pid): array => ['pid' => $pid]);

        $result = (new ComparePlayersService($repo))->comparePlayers($label, $label);
        if ($result === null) {
            return null;
        }

        self::assertIsInt($result['player1']['pid']);

        return $result['player1']['pid'];
    }

    private function createMockRepository(): ComparePlayersRepositoryInterface
    {
        $mock = $this->createMock(ComparePlayersRepositoryInterface::class);
        $mock->method('getListedPlayers')
            ->willReturn([]);
        $mock->method('getPlayerByName')
            ->willReturn(null);

        return $mock;
    }
}
