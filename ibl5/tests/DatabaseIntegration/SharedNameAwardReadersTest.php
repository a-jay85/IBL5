<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration;

use AllStarAppearances\AllStarAppearancesRepository;
use AwardHistory\AwardHistoryRepository;
use PHPUnit\Framework\Attributes\Group;
use Player\CareerArc\CareerArcRepository;
use Player\PlayerRepository;
use RecordHolders\PlayerRecordRepository;
use SeasonArchive\SeasonArchiveRepository;

/**
 * Two players of one name can hold the same award in the same year, as two rows. Every page
 * must give each player only his own rows.
 */
#[Group('database')]
final class SharedNameAwardReadersTest extends DatabaseTestCase
{
    private const NAME = 'SNR Twin';
    private const AWARD = 'Eastern Conference All-Star';
    private const FIRST_PID = 200140001;
    private const SECOND_PID = 200140002;
    /** Enough seasons to put the pair in the top 5 of any seed. */
    private const SEASONS = 30;
    private const FIRST_YEAR = 2060;

    protected function setUp(): void
    {
        parent::setUp();
        foreach ([self::FIRST_PID, self::SECOND_PID] as $pid) {
            $this->insertTestPlayer($pid, self::NAME);
            $this->insertHistRow($pid, self::NAME, self::FIRST_YEAR);
            for ($i = 0; $i < self::SEASONS; $i++) {
                $this->insertAwardRow(self::NAME, self::AWARD, self::FIRST_YEAR + $i, $pid);
            }
        }
    }

    public function testPlayerPageListsOnlyThePlayersOwnAwards(): void
    {
        $repository = new PlayerRepository($this->db);

        foreach ([self::FIRST_PID, self::SECOND_PID] as $pid) {
            $awards = $repository->getAwards($pid);

            self::assertCount(self::SEASONS, $awards);
            self::assertSame([$pid], array_values(array_unique(array_column($awards, 'pid'))));
            self::assertSame(self::SEASONS, $repository->getAllStarGameCount($pid));
        }
    }

    public function testAwardHistoryListsEachRowWithItsOwnPid(): void
    {
        $result = (new AwardHistoryRepository($this->db))->searchAwards([
            'name' => self::NAME,
            'award' => null,
            'year' => self::FIRST_YEAR,
            'sortby' => 3,
        ]);

        $this->assertBothPids(array_column($result['results'], 'pid'));
    }

    public function testAllStarAppearancesCountsEachPlayerSeparately(): void
    {
        $this->assertOwnAppearances((new AllStarAppearancesRepository($this->db))->getAllStarAppearances());
    }

    public function testRecordHoldersCountsEachPlayerSeparately(): void
    {
        $this->assertOwnAppearances((new PlayerRecordRepository($this->db))->getMostAllStarAppearances());
    }

    public function testSeasonArchiveReturnsEachRowWithItsOwnPid(): void
    {
        $rows = (new SeasonArchiveRepository($this->db))->getAwardsByYear(self::FIRST_YEAR);

        $this->assertBothPids(array_column($rows, 'pid'));
    }

    public function testCareerArcListsOnlyThePlayersOwnAwards(): void
    {
        // A second award for one player must not reach the other.
        $this->insertAwardRow(self::NAME, 'Rookie of the Year (1st)', self::FIRST_YEAR, self::FIRST_PID);
        $repository = new CareerArcRepository($this->db);

        self::assertCount(self::SEASONS + 1, $repository->getAwards(self::FIRST_PID));
        self::assertCount(self::SEASONS, $repository->getAwards(self::SECOND_PID));
    }

    /** @param array<int, mixed> $pids */
    private function assertBothPids(array $pids): void
    {
        sort($pids);
        self::assertSame([self::FIRST_PID, self::SECOND_PID], $pids);
    }

    /** @param array<int, array{name: string, pid: int|null, appearances: int}> $rows */
    private function assertOwnAppearances(array $rows): void
    {
        $counts = [];
        foreach ($rows as $row) {
            if ($row['name'] === self::NAME) {
                $counts[] = [$row['pid'], $row['appearances']];
            }
        }
        sort($counts);

        self::assertSame([[self::FIRST_PID, self::SEASONS], [self::SECOND_PID, self::SEASONS]], $counts);
    }
}
