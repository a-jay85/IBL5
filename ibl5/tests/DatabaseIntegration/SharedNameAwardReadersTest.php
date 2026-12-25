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
 * Two players of one name can hold the same award in the same year, as two rows. Pages that
 * read awards by name must still count that award once.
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

    public function testPlayerPageListsTheAwardOncePerYear(): void
    {
        $awards = (new PlayerRepository($this->db))->getAwards(self::NAME);

        self::assertSame(range(self::FIRST_YEAR, self::FIRST_YEAR + self::SEASONS - 1), array_column($awards, 'year'));
    }

    public function testPlayerPageCountsTheAllStarGameOncePerYear(): void
    {
        self::assertSame(self::SEASONS, (new PlayerRepository($this->db))->getAllStarGameCount(self::NAME));
    }

    public function testAwardHistoryListsEachPlayerOfTheNameOnce(): void
    {
        $result = (new AwardHistoryRepository($this->db))->searchAwards([
            'name' => self::NAME,
            'award' => null,
            'year' => self::FIRST_YEAR,
            'sortby' => 3,
        ]);

        $pids = array_column($result['results'], 'pid');
        sort($pids);
        self::assertSame([self::FIRST_PID, self::SECOND_PID], $pids);
    }

    public function testAllStarAppearancesCountsTheGameOncePerYear(): void
    {
        self::assertSame(
            [self::SEASONS, self::SEASONS],
            $this->appearances((new AllStarAppearancesRepository($this->db))->getAllStarAppearances())
        );
    }

    public function testRecordHoldersCountsTheGameOncePerYear(): void
    {
        self::assertSame(
            [self::SEASONS, self::SEASONS],
            $this->appearances((new PlayerRecordRepository($this->db))->getMostAllStarAppearances())
        );
    }

    public function testSeasonArchiveListsTheNameOnce(): void
    {
        $rows = (new SeasonArchiveRepository($this->db))->getAwardsByYear(self::FIRST_YEAR);

        self::assertSame([self::NAME], array_column($rows, 'name'));
    }

    public function testCareerArcListsTheAwardOncePerYear(): void
    {
        // One of the two is renamed later, so his old award rows keep the shared name.
        $this->db->query("UPDATE `ibl_plr` SET name = 'SNR Renamed' WHERE pid = " . self::SECOND_PID);

        $awards = (new CareerArcRepository($this->db))->getAwardsForUniqueName(self::NAME);

        self::assertCount(self::SEASONS, $awards ?? []);
    }

    /**
     * @param array<int, array{name: string, pid: int|null, appearances: int}> $rows
     * @return list<int>
     */
    private function appearances(array $rows): array
    {
        $counts = [];
        foreach ($rows as $row) {
            if ($row['name'] === self::NAME) {
                $counts[] = $row['appearances'];
            }
        }

        return $counts;
    }
}
