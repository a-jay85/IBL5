<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration\Migrations;

use PHPUnit\Framework\Attributes\Group;
use Tests\DatabaseIntegration\DatabaseTestCase;

/**
 * Coverage for the migration that moves every retiree set from 1990 through 2007
 * back to the season it closed and deletes the seven mislinked 1989 rows.
 */
#[Group('database')]
class RepairShiftedRetirementYearsMigrationTest extends DatabaseTestCase
{
    /** The 132 rows the migration expects to find, as stored before the repair. */
    private const BEFORE = [
        1989 => [59, 129, 136, 208, 247, 284, 300],
        1990 => [89, 162, 239, 250, 340, 472],
        1992 => [72, 98, 101, 184, 206, 300],
        1994 => [129, 133, 169, 191, 211, 1296],
        1995 => [23, 59, 87, 156, 158, 172, 318, 323, 665, 1803],
        1996 => [99, 108, 168, 188, 221, 251, 266, 338, 1294],
        1997 => [49, 86, 183, 306, 310, 330, 331, 1787],
        1998 => [145, 226],
        1999 => [6, 8, 19, 43, 46, 50, 80, 109, 131, 137, 160, 170, 216, 283, 293, 676],
        2000 => [1, 56, 127, 164, 208, 228, 246, 277],
        2001 => [60, 138, 1798, 1801],
        2002 => [939, 968],
        2003 => [31, 143, 304, 621, 2759, 4179, 4187, 4200],
        2004 => [614, 663, 1797, 1999, 2446, 2754],
        2005 => [618, 619, 623, 632, 1235, 1505, 1534, 1997, 2028, 2054, 2057],
        2006 => [614, 622, 632, 928, 5292],
        2007 => [
            327, 627, 643, 947, 1250, 1498, 1762, 2000, 2728, 2736, 2749, 2750,
            3299, 3300, 3301, 3307, 3328, 5318,
        ],
    ];

    private const NAMES_1989 = [
        59 => 'Andre Turner',
        129 => 'Vinnie Johnson',
        136 => 'Steve Harris',
        208 => 'Rolando Ferreira',
        247 => 'Mike Champion',
        284 => 'Jerome Whitehead',
        300 => 'Pace Mannion',
    ];

    /** The 125 rows expected after the repair, one list per closed season. */
    private const AFTER = [
        1989 => [89, 162, 239, 250, 340, 472],
        1991 => [72, 98, 101, 184, 206, 300],
        1993 => [129, 133, 169, 191, 211, 1296],
        1994 => [23, 59, 87, 156, 158, 172, 318, 323, 665, 1803],
        1995 => [99, 108, 168, 188, 221, 251, 266, 338, 1294],
        1996 => [49, 86, 183, 306, 310, 330, 331, 1787],
        1997 => [145, 226],
        1998 => [6, 8, 19, 43, 46, 50, 80, 109, 131, 137, 160, 170, 216, 283, 293, 676],
        1999 => [1, 56, 127, 164, 208, 228, 246, 277],
        2000 => [60, 138, 1798, 1801],
        2001 => [939, 968],
        2002 => [31, 143, 304, 621, 2759, 4179, 4187, 4200],
        2003 => [614, 663, 1797, 1999, 2446, 2754],
        2004 => [618, 619, 623, 632, 1235, 1505, 1534, 1997, 2028, 2054, 2057],
        2005 => [614, 622, 632, 928, 5292],
        2006 => [627, 643, 947, 1498, 1762, 2728, 2736, 2749, 3299, 3300, 3328],
        2007 => [327, 1250, 2000, 2750, 3301, 3307, 5318],
    ];

    private const ROWS_2008 = [327, 1250, 2000, 2750, 3301, 3307, 5318];

    public function testRepairMovesEveryShiftedYearBackOneSeason(): void
    {
        $this->seedBeforeState();

        $this->runMigration();

        $expected = self::AFTER;
        $expected[2008] = self::ROWS_2008;
        self::assertSame($expected, $this->yearSets());
        foreach ($this->snapshot() as $row) {
            if ($row['retirement_year'] === 1989) {
                self::assertNotContains($row['player_name'], self::NAMES_1989);
            }
        }
    }

    public function testOverlapPidsKeepOneRowPerSeason(): void
    {
        $this->seedBeforeState();

        $this->runMigration();

        self::assertSame([2004, 2005], $this->yearsFor(632));
        self::assertSame([2003, 2005], $this->yearsFor(614));
        self::assertSame([1994], $this->yearsFor(59));
        self::assertSame([1991], $this->yearsFor(300));
        self::assertSame([2007, 2008], $this->yearsFor(327));
    }

    public function testSecondRunChangesNothing(): void
    {
        $this->seedBeforeState();
        $this->runMigration();
        $afterFirst = $this->snapshot();

        $this->runMigration();

        self::assertSame($afterFirst, $this->snapshot());
    }

    public function testMislinkedNameAtYear1989ChangesNothing(): void
    {
        $this->seedBeforeState();
        self::assertTrue($this->db->query(
            "UPDATE ibl_jsb_retired_players SET player_name = 'Joe Barry Carroll' WHERE jsb_pid = 59 AND retirement_year = 1989"
        ));
        $seeded = $this->snapshot();

        $this->runMigration();

        self::assertSame($seeded, $this->snapshot());
    }

    public function testExtraRowInRangeChangesNothing(): void
    {
        $this->seedBeforeState();
        $this->insertRows(2001, [9999]);
        $seeded = $this->snapshot();

        $this->runMigration();

        self::assertSame($seeded, $this->snapshot());
    }

    private function runMigration(): void
    {
        $files = glob(__DIR__ . '/../../../migrations/*_repair_shifted_retirement_years.sql');
        self::assertIsArray($files);
        self::assertCount(1, $files);
        $sql = file_get_contents($files[0]); // phpunit-hygiene-allow: the test executes the migration SQL against the database
        self::assertIsString($sql);

        self::assertTrue($this->db->multi_query($sql));
        do {
            $result = $this->db->store_result();
            if ($result !== false) {
                $result->free();
            }
        } while ($this->db->more_results() && $this->db->next_result());
        self::assertSame(0, $this->db->errno, $this->db->error);
    }

    private function seedBeforeState(): void
    {
        self::assertTrue($this->db->query('DELETE FROM ibl_jsb_retired_players'));

        foreach (self::BEFORE as $year => $jsbPids) {
            $this->insertRows($year, $jsbPids, $year === 1989 ? self::NAMES_1989 : []);
        }
        $this->insertRows(2008, self::ROWS_2008);
    }

    /**
     * @param list<int> $jsbPids
     * @param array<int, string> $names player_name keyed by jsb_pid
     */
    private function insertRows(int $year, array $jsbPids, array $names = []): void
    {
        $stmt = $this->db->prepare(
            'INSERT INTO ibl_jsb_retired_players (jsb_pid, player_name, retirement_year, pid) VALUES (?, ?, ?, ?)'
        );
        self::assertNotFalse($stmt);
        foreach ($jsbPids as $jsbPid) {
            $name = $names[$jsbPid] ?? 'Retiree ' . $jsbPid;
            $stmt->bind_param('isii', $jsbPid, $name, $year, $jsbPid);
            self::assertTrue($stmt->execute());
        }
        $stmt->close();
    }

    /**
     * @return list<array{jsb_pid: int, retirement_year: int, player_name: string}>
     */
    private function snapshot(): array
    {
        $result = $this->db->query(
            'SELECT jsb_pid, retirement_year, player_name FROM ibl_jsb_retired_players ORDER BY retirement_year, jsb_pid'
        );
        self::assertInstanceOf(\mysqli_result::class, $result);

        $rows = [];
        while (is_array($row = $result->fetch_assoc())) {
            self::assertIsInt($row['jsb_pid']);
            self::assertIsInt($row['retirement_year']);
            self::assertIsString($row['player_name']);
            $rows[] = [
                'jsb_pid' => $row['jsb_pid'],
                'retirement_year' => $row['retirement_year'],
                'player_name' => $row['player_name'],
            ];
        }
        $result->free();

        return $rows;
    }

    /**
     * @return array<int, list<int>> sorted jsb_pids keyed by retirement_year, 1989..2008
     */
    private function yearSets(): array
    {
        $sets = [];
        foreach ($this->snapshot() as $row) {
            if ($row['retirement_year'] >= 1989 && $row['retirement_year'] <= 2008) {
                $sets[$row['retirement_year']][] = $row['jsb_pid'];
            }
        }

        return $sets;
    }

    /**
     * @return list<int> the years one jsb_pid sits under, oldest first
     */
    private function yearsFor(int $jsbPid): array
    {
        $years = [];
        foreach ($this->snapshot() as $row) {
            if ($row['jsb_pid'] === $jsbPid) {
                $years[] = $row['retirement_year'];
            }
        }

        return $years;
    }
}
