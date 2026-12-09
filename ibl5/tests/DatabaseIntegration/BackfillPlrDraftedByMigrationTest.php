<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration;

use PHPUnit\Framework\Attributes\Group;

/**
 * Runs the draftedby backfill migration against real MariaDB.
 *
 * ibl_draft.year and ibl_plr.draftyear hold the season's ending year;
 * ibl_jsb_draft_results.draft_year holds the beginning year, one less.
 * So a jsb row at draft_year Y fills an ibl_plr row at draftyear Y + 1.
 *
 * Fixtures use synthetic draft years 2091 and 2092 so they never touch real rows.
 */
#[Group('database')]
class BackfillPlrDraftedByMigrationTest extends DatabaseTestCase
{
    private const YEAR_A = 2091;
    private const YEAR_B = 2092;

    public function testMigrationFillsFromBothSourcesBySlot(): void
    {
        $this->insertDraftRow(self::YEAR_A, 1, 1, 1, 'Mig Slot A', ['team' => 'Heat']);
        $this->insertPlrAt(89911, 'Mig Slot A', self::YEAR_A, 1, 1);
        $this->insertJsbRow(self::YEAR_A, 1, 1, 'Braves', 'Mig Slot B');
        $this->insertPlrAt(89912, 'Mig Slot B', self::YEAR_B, 1, 1);

        $this->runMigration();

        self::assertSame(['Heat', 'Heat'], $this->readDraftedBy(89911));
        self::assertSame(['Braves', 'Braves'], $this->readDraftedBy(89912));
    }

    public function testMigrationIgnoresJsbRowAtTheSameYear(): void
    {
        $this->insertJsbRow(self::YEAR_B, 1, 2, 'Braves', 'Mig Same Year');
        $this->insertPlrAt(89913, 'Mig Same Year', self::YEAR_B, 1, 2);

        $this->runMigration();

        self::assertSame(['', ''], $this->readDraftedBy(89913));
    }

    public function testMigrationSkipsJsbSlotHoldingAnotherPlayer(): void
    {
        $this->insertJsbRow(self::YEAR_A, 1, 3, 'Braves', 'Someone Else');
        $this->insertPlrAt(89914, 'Mig Other Guy', self::YEAR_B, 1, 3);

        $this->runMigration();

        self::assertSame(['', ''], $this->readDraftedBy(89914));
    }

    public function testMigrationMatchesJsbNameCutToSixteenCharacters(): void
    {
        $cutName = 'Mig Very Long Na';
        self::assertSame(16, strlen($cutName));
        $this->insertJsbRow(self::YEAR_A, 1, 4, 'Kings', $cutName);
        $this->insertPlrAt(89915, 'Mig Very Long Name', self::YEAR_B, 1, 4);

        $this->runMigration();

        self::assertSame(['Kings', 'Kings'], $this->readDraftedBy(89915));
    }

    public function testMigrationNameFallbackFillsUniqueSameYearName(): void
    {
        $this->insertDraftRow(self::YEAR_A, 2, 3, 1, 'Mig Fallback', ['team' => 'Heat']);
        $this->insertPlrAt(89916, 'Mig Fallback', self::YEAR_A, 2, 9);
        $this->insertJsbRow(self::YEAR_A, 2, 5, 'Kings', 'Mig Jsb Fallback');
        $this->insertPlrAt(89917, 'Mig Jsb Fallback', self::YEAR_B, 2, 11);

        $this->runMigration();

        self::assertSame(['Heat', 'Heat'], $this->readDraftedBy(89916));
        self::assertSame(['Kings', 'Kings'], $this->readDraftedBy(89917));
    }

    public function testMigrationNameFallbackSkipsDuplicateName(): void
    {
        $this->insertDraftRow(self::YEAR_A, 2, 4, 1, 'Mig Twin', ['team' => 'Heat']);
        $this->insertPlrAt(89918, 'Mig Twin', self::YEAR_A, 2, 12);
        $this->insertPlrAt(89919, 'Mig Twin', self::YEAR_A, 2, 13);

        $this->runMigration();

        self::assertSame(['', ''], $this->readDraftedBy(89918));
        self::assertSame(['', ''], $this->readDraftedBy(89919));
    }

    public function testMigrationRerunChangesNothing(): void
    {
        $this->insertDraftRow(self::YEAR_A, 1, 5, 1, 'Mig Kept', ['team' => 'Heat']);
        $this->insertPlrAt(89920, 'Mig Kept', self::YEAR_A, 1, 5, 'Bulls', 'Bulls');
        $this->insertDraftRow(self::YEAR_A, 1, 6, 1, 'Mig Rerun', ['team' => 'Heat']);
        $this->insertPlrAt(89921, 'Mig Rerun', self::YEAR_A, 1, 6);

        $this->runMigration();
        $countAfterFirst = $this->countPlrRows();
        $this->runMigration();

        self::assertSame($countAfterFirst, $this->countPlrRows());
        self::assertSame(['Bulls', 'Bulls'], $this->readDraftedBy(89920));
        self::assertSame(['Heat', 'Heat'], $this->readDraftedBy(89921));
    }

    private function runMigration(): void
    {
        $matches = glob(dirname(__DIR__, 2) . '/migrations/*_backfill_plr_draftedby.sql');
        self::assertIsArray($matches);
        self::assertCount(1, $matches, 'exactly one backfill migration file should exist');

        $sql = file_get_contents($matches[0]);
        self::assertIsString($sql);

        $lines = array_filter(
            explode("\n", $sql),
            static fn (string $line): bool => !str_starts_with(ltrim($line), '--'),
        );
        $statements = preg_split('/;\s*$/m', implode("\n", $lines));
        self::assertIsArray($statements);

        $ran = 0;
        foreach ($statements as $statement) {
            if (trim($statement) === '') {
                continue;
            }
            $stmt = $this->db->prepare($statement);
            self::assertNotFalse($stmt);
            self::assertTrue($stmt->execute());
            $stmt->close();
            $ran++;
        }
        self::assertSame(4, $ran);
    }

    private function insertJsbRow(int $draftYear, int $round, int $pick, string $team, string $player): void
    {
        $this->insertRow('ibl_jsb_draft_results', [
            'draft_year' => $draftYear,
            'round' => $round,
            'pick' => $pick,
            'team_name' => $team,
            'pos' => 'PG',
            'player_name' => $player,
        ]);
    }

    private function insertPlrAt(
        int $pid,
        string $name,
        int $year,
        int $round,
        int $pick,
        string $draftedBy = '',
        string $draftedByCurrentName = '',
    ): void {
        $this->insertTestPlayer($pid, $name, [
            'draftyear' => $year,
            'draftround' => $round,
            'draftpickno' => $pick,
            'draftedby' => $draftedBy,
            'draftedbycurrentname' => $draftedByCurrentName,
        ]);
    }

    /**
     * @return array{0: string, 1: string} [draftedby, draftedbycurrentname]
     */
    private function readDraftedBy(int $pid): array
    {
        $stmt = $this->db->prepare('SELECT draftedby, draftedbycurrentname FROM ibl_plr WHERE pid = ?');
        self::assertNotFalse($stmt);
        $stmt->bind_param('i', $pid);
        $stmt->execute();
        $row = $stmt->get_result()->fetch_assoc();
        $stmt->close();

        self::assertIsArray($row, "ibl_plr row $pid should exist");
        $draftedBy = $row['draftedby'] ?? '';
        $currentName = $row['draftedbycurrentname'] ?? '';
        self::assertIsString($draftedBy);
        self::assertIsString($currentName);

        return [$draftedBy, $currentName];
    }

    private function countPlrRows(): int
    {
        $result = $this->db->query('SELECT COUNT(*) AS c FROM ibl_plr');
        self::assertInstanceOf(\mysqli_result::class, $result);
        $row = $result->fetch_assoc();
        $result->free();
        self::assertIsArray($row);
        self::assertIsInt($row['c']);

        return $row['c'];
    }
}
