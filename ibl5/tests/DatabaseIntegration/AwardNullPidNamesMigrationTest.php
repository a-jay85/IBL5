<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration;

use PHPUnit\Framework\Attributes\Group;

/**
 * Runs the shipped *_award_null_pid_names.sql migration and its undo script against real MariaDB.
 */
#[Group('database')]
class AwardNullPidNamesMigrationTest extends DatabaseTestCase
{
    /** year, bad award, bad name, right award, pid, ibl_plr name */
    private const BAD_ROWS = [
        [1992, 'All-League Third Team', 'Mke Ngo', 'All-League Third Team', 623, 'Mike Ngo'],
        [1992, 'All-Rookie Team (3rd)', 'Malcom Brogdon', 'All-Rookie Team (3rd)', 1245, 'Malcolm Brogdon'],
        [1992, 'Zeljko Rebraca', 'IBL Champion', 'IBL Champion', 655, 'Zeljko Rebraca'],
        [1994, 'Slam Dunk Competition', 'DJ Mbenga', 'Slam Dunk Competition', 643, 'D.J. Mbenga'],
        [1995, 'Rookie-Sophomore Challenge', 'Earl Eatson', 'Rookie-Sophomore Challenge', 1760, 'Earl Watson'],
        [1996, 'Rookie-Sophomore Challenge', 'Juan San Antonio Epifanio', 'Rookie-Sophomore Challenge', 1998, 'Juan Antonio San Epifanio'],
        [1997, 'Rookie of the Year (5th)', 'Peter Skansi', 'Rookie of the Year (5th)', 2723, 'Petar Skansi'],
        [1998, 'Three-Point Contest', 'Troy Muprhy', 'Three-Point Contest', 1759, 'Troy Murphy'],
        [1999, 'Three-Point Contest', 'Troy Muprhy', 'Three-Point Contest', 1759, 'Troy Murphy'],
        [2000, 'Slam Dunk Competition', 'Britney Griner', 'Slam Dunk Competition', 3553, 'Brittney Griner'],
        [2003, 'Olympic Gold Medalist (Serbia)', 'Mikola Milutinov', 'Olympic Gold Medalist (Serbia)', 4503, 'Nikola Milutinov'],
        [2003, 'Slam Dunk Competition', 'David Diep', 'Slam Dunk Competition', 4506, 'Dave Diep'],
        [2006, '6th Man Award (3rd)', 'Sarunas Marciulonis', '6th Man Award (3rd)', 4838, 'Šarunas Marciulionis'],
        [2006, '6th Man Award (5th)', 'Lou Dort', '6th Man Award (5th)', 2997, 'Lu Dort'],
        [2007, 'All-League Second Team', 'Dev in Booker', 'All-League Second Team', 4494, 'Devin Booker'],
        [2007, 'Three-Point Contest', 'Immanuuel Quickley', 'Three-Point Contest', 4852, 'Immanuel Quickley'],
        [2008, 'IBL Champion', 'Gisuppe Giergia', 'IBL Champion', 4159, 'Gisueppe Giergia'],
    ];

    protected function setUp(): void
    {
        parent::setUp();

        // The test transaction rolls this back.
        self::assertTrue($this->db->query('DELETE FROM ibl_awards'), $this->db->error);

        $players = [];
        foreach (self::BAD_ROWS as [, , , , $pid, $name]) {
            $players[$pid] = $name;
        }
        foreach ($players as $pid => $name) {
            $this->ensurePlayer($pid, $name);
        }
    }

    public function testEveryBadRowIsRepairedInPlaceWithoutTwins(): void
    {
        $this->insertBadRows();

        $this->runMigration();

        $expected = [];
        foreach (self::BAD_ROWS as [$year, , , $award, $pid, $name]) {
            $expected[] = [$year, $award, $name, $pid];
        }
        self::assertSame($this->sorted($expected), $this->sorted($this->snapshot()));
    }

    public function testDuplicateRowsAreDeletedWhenTheTwinExists(): void
    {
        $this->insertProductionShape();
        self::assertCount(19, $this->snapshot());

        $this->runMigration();

        $expected = [];
        foreach (self::BAD_ROWS as [$year, , , $award, $pid, $name]) {
            $expected[] = [$year, $award, $name, $pid];
        }
        // 17 rows of 19: each twin spot is held once.
        self::assertSame($this->sorted($expected), $this->sorted($this->snapshot()));
    }

    public function testTwinOfAnOrdinaryTypoDoesNotAbortTheMigration(): void
    {
        $this->insertAwardRow('Mke Ngo', 'All-League Third Team', 1992);
        $this->insertAwardRow('Mike Ngo', 'All-League Third Team', 1992, 623);

        $this->runMigration();

        self::assertSame([[1992, 'All-League Third Team', 'Mike Ngo', 623]], $this->snapshot());
    }

    public function testCanonicalSpellingComesFromIblPlr(): void
    {
        $this->insertAwardRow('Sarunas Marciulonis', '6th Man Award (3rd)', 2006);

        $this->runMigration();

        self::assertSame([[2006, '6th Man Award (3rd)', 'Šarunas Marciulionis', 4838]], $this->snapshot());
    }

    public function testRowIsUntouchedWhenThePidHoldsAnotherPlayer(): void
    {
        $this->ensurePlayer(623, 'Zebulon Quartermaine');
        $this->insertAwardRow('Mke Ngo', 'All-League Third Team', 1992);
        $before = $this->snapshot();

        $this->runMigration();

        self::assertSame($before, $this->snapshot());
    }

    public function testRowWithAPidIsUntouched(): void
    {
        $this->insertTestPlayer(990001, 'Zebulon Quartermaine');
        $this->insertAwardRow('Mke Ngo', 'All-League Third Team', 1992, 990001);
        $before = $this->snapshot();

        $this->runMigration();

        self::assertSame($before, $this->snapshot());
    }

    public function testSameBadNameInAnotherYearIsUntouched(): void
    {
        $this->insertAwardRow('Mke Ngo', 'All-League Third Team', 1993);
        $before = $this->snapshot();

        $this->runMigration();

        self::assertSame($before, $this->snapshot());
    }

    public function testSecondRunChangesNothing(): void
    {
        $this->insertProductionShape();

        $this->runMigration();
        $first = $this->snapshot();
        $this->runMigration();

        self::assertSame($first, $this->snapshot());
    }

    public function testUndoRestoresTheOriginalRows(): void
    {
        $this->insertProductionShape();
        $original = $this->snapshot();

        $this->runMigration();
        self::assertNotSame($original, $this->snapshot());
        $this->runUndo();

        self::assertSame($original, $this->snapshot());
    }

    private function ensurePlayer(int $pid, string $name): void
    {
        $stmt = $this->db->prepare('SELECT pid FROM ibl_plr WHERE pid = ?');
        self::assertNotFalse($stmt);
        $stmt->bind_param('i', $pid);
        $stmt->execute();
        $result = $stmt->get_result();
        self::assertNotFalse($result);
        $exists = $result->num_rows > 0;
        $stmt->close();

        if (!$exists) {
            $this->insertTestPlayer($pid, $name);

            return;
        }

        $update = $this->db->prepare('UPDATE ibl_plr SET name = ? WHERE pid = ?');
        self::assertNotFalse($update);
        $update->bind_param('si', $name, $pid);
        self::assertTrue($update->execute(), $update->error);
        $update->close();
    }

    private function insertBadRows(): void
    {
        foreach (self::BAD_ROWS as [$year, $badAward, $badName]) {
            $this->insertAwardRow($badName, $badAward, $year);
        }
    }

    /** The 17 bad rows plus the two correct twins the real data holds. */
    private function insertProductionShape(): void
    {
        $this->insertBadRows();
        $this->insertAwardRow('Zeljko Rebraca', 'IBL Champion', 1992, 655);
        $this->insertAwardRow('D.J. Mbenga', 'Slam Dunk Competition', 1994, 643);
    }

    /** @return list<array{int, string, string, int|null}> */
    private function snapshot(): array
    {
        $result = $this->db->query('SELECT year, award, name, pid FROM ibl_awards ORDER BY year, award, name, pid');
        self::assertInstanceOf(\mysqli_result::class, $result);

        $rows = [];
        foreach ($result->fetch_all(MYSQLI_ASSOC) as $row) {
            self::assertIsInt($row['year']);
            self::assertIsString($row['award']);
            self::assertIsString($row['name']);
            $pid = $row['pid'];
            if ($pid !== null) {
                self::assertIsInt($pid);
            }
            $rows[] = [$row['year'], $row['award'], $row['name'], $pid];
        }

        return $rows;
    }

    /**
     * Sorts in PHP so the expected rows and the database rows share one order, free of collation.
     *
     * @param list<array{int, string, string, int|null}> $rows
     * @return list<array{int, string, string, int|null}>
     */
    private function sorted(array $rows): array
    {
        sort($rows);

        return $rows;
    }

    private function runMigration(): void
    {
        $this->runSqlFile(__DIR__ . '/../../migrations/*_award_null_pid_names.sql');
    }

    private function runUndo(): void
    {
        $this->runSqlFile(__DIR__ . '/../../scripts/undo/*_award_null_pid_names.sql');
    }

    private function runSqlFile(string $pattern): void
    {
        $files = glob($pattern);
        self::assertIsArray($files);
        self::assertCount(1, $files);
        // phpunit-hygiene-allow: runs the shipped SQL file and asserts on the rows it leaves
        $sql = file_get_contents($files[0]);
        self::assertIsString($sql);

        self::assertTrue($this->db->multi_query($sql), $this->db->error);
        do {
            $more = $this->db->more_results();
        } while ($more && $this->db->next_result());
        self::assertSame(0, $this->db->errno, $this->db->error);
    }
}
