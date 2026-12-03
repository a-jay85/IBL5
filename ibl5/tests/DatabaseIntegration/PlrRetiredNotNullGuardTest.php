<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration;

use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\Attributes\Group;

/**
 * Proves the apply-time guard and the resulting column definition for making
 * `retired` NOT NULL DEFAULT 0 on ibl_plr and ibl_olympics_plr (backlog#1647).
 *
 * The guard tests run the migration's OWN guard text against nullable probe tables,
 * so editing a guard in the migration is what fails them.
 *
 * Layout contract on the migration: backticked table names inside each guard,
 * each guard is one `SELECT IF(` statement with no `;` inside, both guards precede
 * either ALTER.
 */
#[Group('database')]
final class PlrRetiredNotNullGuardTest extends DatabaseTestCase
{
    private const MIGRATIONS_DIR = __DIR__ . '/../../migrations';

    protected function setUp(): void
    {
        parent::setUp();
        $this->db->query("SET SESSION sql_mode = ''");
    }

    /**
     * @return array<string, array{string, string}>
     */
    public static function playerTableProvider(): array
    {
        return [
            'ibl_plr' => ['ibl_plr', '_plr_retired_probe'],
            'ibl_olympics_plr' => ['ibl_olympics_plr', '_oly_plr_retired_probe'],
        ];
    }

    #[DataProvider('playerTableProvider')]
    public function testGuardAbortsOnNullRetiredRow(string $table, string $probe): void
    {
        $this->createProbe($probe);
        $this->db->query("INSERT INTO `$probe` (pid, retired) VALUES (1, NULL), (2, 0)");

        try {
            $this->runGuard($this->guardStatementFor($table, $probe));
            self::fail("The $table guard should have raised error 1242 for a NULL retired row");
        } catch (\mysqli_sql_exception $e) {
            self::assertSame(1242, $e->getCode());
        }

        self::assertSame(1, $this->countNullRetired($probe), 'The guard must leave the NULL row unchanged');
    }

    #[DataProvider('playerTableProvider')]
    public function testGuardPassesOnConformingRows(string $table, string $probe): void
    {
        $this->createProbe($probe);
        $this->db->query("INSERT INTO `$probe` (pid, retired) VALUES (1, 0), (2, 1)");

        self::assertSame(
            0,
            $this->runGuard($this->guardStatementFor($table, $probe)),
            'Rows holding only 0 and 1 must take the false branch (no false-abort)'
        );
    }

    public function testMigrationSourceContract(): void
    {
        $ddl = $this->migrationDdl($this->migrationFile());

        self::assertSame(
            2,
            substr_count($ddl, '(SELECT 1 UNION SELECT 2)'),
            'Each table needs its own mode-independent UNION-subquery guard'
        );

        $lastGuardPos = strrpos($ddl, 'UNION SELECT');
        $firstAlterPos = stripos($ddl, 'MODIFY COLUMN');
        self::assertNotFalse($lastGuardPos, 'UNION SELECT not found in migration DDL');
        self::assertNotFalse($firstAlterPos, 'MODIFY COLUMN not found in migration DDL');
        self::assertLessThan($firstAlterPos, $lastGuardPos, 'Both guards must precede the first ALTER');

        self::assertStringContainsStringIgnoringCase('information_schema', $ddl);
        self::assertStringContainsStringIgnoringCase('PREPARE', $ddl);
        self::assertStringNotContainsStringIgnoringCase(
            'STRICT_ALL_TABLES',
            $ddl,
            'Migration must NOT rely on strict mode (does not abort on prod\'s empty sql_mode)'
        );
        self::assertDoesNotMatchRegularExpression(
            '/^\s*(UPDATE|INSERT|DELETE|REPLACE)\b/mi',
            $ddl,
            'Migration must write no row data'
        );
    }

    public function testMigrationReapplyIsNoOp(): void
    {
        $source = $this->migrationSource($this->migrationFile());

        $this->db->multi_query($source);
        do {
            $result = $this->db->store_result();
            if ($result !== false) {
                $result->free();
            }
        } while ($this->db->more_results() && $this->db->next_result());

        $result = $this->db->query('SELECT @plr_retired_needs_alter AS p, @oly_retired_needs_alter AS o');
        self::assertNotFalse($result);
        /** @var array{p: string|int|null, o: string|int|null}|null $row */
        $row = $result->fetch_assoc();
        self::assertIsArray($row);
        self::assertNotNull($row['p'], 'The ibl_plr gate variable must be set by the migration');
        self::assertNotNull($row['o'], 'The ibl_olympics_plr gate variable must be set by the migration');
        self::assertSame(0, (int) $row['p'], 'ibl_plr gate must find nothing to alter on a re-apply');
        self::assertSame(0, (int) $row['o'], 'ibl_olympics_plr gate must find nothing to alter on a re-apply');
    }

    #[DataProvider('playerTableProvider')]
    public function testLiveRetiredColumnIsNotNullDefaultZero(string $table, string $probe): void
    {
        $stmt = $this->db->prepare(
            "SELECT IS_NULLABLE, COLUMN_DEFAULT, COLUMN_COMMENT FROM information_schema.COLUMNS
             WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = ? AND COLUMN_NAME = 'retired'"
        );
        self::assertNotFalse($stmt);
        $stmt->bind_param('s', $table);
        $stmt->execute();
        $result = $stmt->get_result();
        self::assertNotFalse($result);
        /** @var array{IS_NULLABLE: string, COLUMN_DEFAULT: string|null, COLUMN_COMMENT: string}|null $row */
        $row = $result->fetch_assoc();
        $stmt->close();

        self::assertIsArray($row, "Column $table.retired not found");
        self::assertSame('NO', $row['IS_NULLABLE'], "$table.retired must be NOT NULL");
        self::assertSame('0', $row['COLUMN_DEFAULT'], "$table.retired must DEFAULT 0");
        self::assertSame('1=retired from league', $row['COLUMN_COMMENT'], "$table.retired must keep its comment");
    }

    public function testOlympicsInsertOmittingRetiredStoresZero(): void
    {
        $pid = 200000401;
        $name = 'Retired Default Probe';
        $teamid = 1;
        $pos = 'SG';

        $stmt = $this->db->prepare('INSERT INTO ibl_olympics_plr (pid, name, teamid, pos) VALUES (?, ?, ?, ?)');
        self::assertNotFalse($stmt);
        $stmt->bind_param('isis', $pid, $name, $teamid, $pos);
        $stmt->execute();
        $stmt->close();

        $select = $this->db->prepare('SELECT retired FROM ibl_olympics_plr WHERE pid = ?');
        self::assertNotFalse($select);
        $select->bind_param('i', $pid);
        $select->execute();
        $result = $select->get_result();
        self::assertNotFalse($result);
        /** @var array{retired: int|null}|null $row */
        $row = $result->fetch_assoc();
        $select->close();

        self::assertIsArray($row);
        self::assertSame(0, $row['retired'], 'An insert that omits retired must store 0');
    }

    public function testExplicitNullRetiredInsertIsRejected(): void
    {
        $pid = 200000402;
        $name = 'Retired Null Probe';
        $teamid = 1;
        $pos = 'SG';

        $this->expectException(\mysqli_sql_exception::class);
        $this->expectExceptionMessageIsOrContains('cannot be null');

        // Single-row on purpose: under empty sql_mode a multi-row insert would store the default.
        $stmt = $this->db->prepare(
            'INSERT INTO ibl_olympics_plr (pid, name, teamid, pos, retired) VALUES (?, ?, ?, ?, NULL)'
        );
        self::assertNotFalse($stmt);
        $stmt->bind_param('isis', $pid, $name, $teamid, $pos);
        $stmt->execute();
    }

    private function createProbe(string $name): void
    {
        // Nullable probe, never LIKE the real table: after the migration LIKE copies NOT NULL
        // and a NULL row could not be seeded for the guard to find.
        $this->db->query(
            "CREATE TEMPORARY TABLE `$name` (pid int(11) NOT NULL DEFAULT 0, retired tinyint(1) DEFAULT NULL)"
        );
    }

    private function countNullRetired(string $probe): int
    {
        $result = $this->db->query("SELECT COUNT(*) FROM `$probe` WHERE retired IS NULL");
        self::assertNotFalse($result);
        $row = $result->fetch_row();
        self::assertIsArray($row);

        return (int) $row[0];
    }

    private function runGuard(string $sql): int
    {
        $result = $this->db->query($sql);
        self::assertNotFalse($result);
        $row = $result->fetch_row();
        self::assertIsArray($row);

        return (int) $row[0];
    }

    /**
     * Extracts the migration's own guard for $table and points it at the probe table.
     */
    private function guardStatementFor(string $table, string $probe): string
    {
        $chunks = explode(';', $this->migrationDdl($this->migrationFile()));
        $matches = [];
        foreach ($chunks as $chunk) {
            $trimmed = ltrim($chunk);
            if (stripos($trimmed, 'SELECT IF(') === 0 && str_contains($trimmed, "`$table`")) {
                $matches[] = $trimmed;
            }
        }
        self::assertCount(1, $matches, "Expected exactly one SELECT IF( guard for `$table`");

        $count = 0;
        $rewritten = str_replace("`$table`", "`$probe`", $matches[0], $count);
        self::assertGreaterThanOrEqual(1, $count, 'Guard must reference the table in backticks');

        return $rewritten;
    }

    private function migrationFile(): string
    {
        $found = glob(self::MIGRATIONS_DIR . '/*_plr_retired_not_null.sql');
        self::assertIsArray($found);
        self::assertCount(1, $found, 'Expected exactly one *_plr_retired_not_null.sql migration');

        return basename($found[0]);
    }

    private function migrationSource(string $file): string
    {
        $path = self::MIGRATIONS_DIR . '/' . $file;
        self::assertFileExists($path);

        return (string) file_get_contents($path);
    }

    private function migrationDdl(string $file): string
    {
        $split = preg_split('/\R/', $this->migrationSource($file));
        $lines = $split === false ? [] : $split;
        $ddl = array_filter(
            $lines,
            static fn (string $line): bool => !str_starts_with(ltrim($line), '--')
        );

        return implode("\n", $ddl);
    }
}
