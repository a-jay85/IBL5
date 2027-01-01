<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration\DraftClassImport;

use Draft\DraftRepository;
use DraftClassImport\DraftClassImportRepository;
use PHPUnit\Framework\Attributes\Group;
use Repositories\TeamIdentityRepository;
use Tests\DatabaseIntegration\DatabaseNameResolver;
use Tests\DatabaseIntegration\DatabaseTestCase;

/**
 * Pins that the draft-started check holds the season's slots until the import ends.
 * Kept apart from DraftClassImportRepositoryTest because it opens a second connection,
 * which bars a class from per-mutant runs.
 */
#[Group('database')]
#[Group('mutation-unsafe')]
final class DraftClassImportLockTest extends DatabaseTestCase
{
    /** No seed row uses this season. */
    private const YEAR = 1950;

    public function testStartCheckBlocksANewPickUntilTheImportEnds(): void
    {
        $importer = $this->openSecondConnection();
        // Committed, so both connections see the open slot. Removed in `finally`.
        $importer->query(sprintf(
            "INSERT INTO ibl_draft (year, round, pick, teamid, team, player, uuid) VALUES (%d, 1, 1, 1, 'Metros', '', '%s')",
            self::YEAR,
            'draft-lock-' . bin2hex(random_bytes(4))
        ));
        $importer->begin_transaction();

        try {
            self::assertFalse((new DraftClassImportRepository($importer))->hasDraftStarted(self::YEAR));
            $this->db->query('SET SESSION innodb_lock_wait_timeout = 1');

            try {
                // The write a real pick makes: an UPDATE of the open slot.
                (new DraftRepository($this->db, new TeamIdentityRepository($this->db)))->updateDraftTable('Late Pick', '1950-06-01 00:00:00', self::YEAR, 1, 1);
                self::fail('A pick was written while the import held the season.');
            } catch (\mysqli_sql_exception $e) {
                self::assertSame(1205, $e->getCode());
            }
        } finally {
            $importer->rollback();
            // Frees any lock the pick took, so the cleanup delete cannot wait on it.
            $this->db->rollback();
            $this->db->begin_transaction();
            $this->db->query('SET SESSION innodb_lock_wait_timeout = DEFAULT');
            $importer->query(sprintf('DELETE FROM ibl_draft WHERE year = %d', self::YEAR));
            $importer->close();
        }
    }

    private function openSecondConnection(): \mysqli
    {
        $conn = new \mysqli();
        $conn->options(MYSQLI_OPT_INT_AND_FLOAT_NATIVE, 1);
        $conn->real_connect(
            (string) getenv('DB_HOST'),
            (string) getenv('DB_USER'),
            (string) getenv('DB_PASS'),
            DatabaseNameResolver::fromEnvironment((string) getenv('DB_NAME'))
        );

        return $conn;
    }
}
