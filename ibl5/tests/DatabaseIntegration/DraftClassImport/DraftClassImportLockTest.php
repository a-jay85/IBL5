<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration\DraftClassImport;

use DraftClassImport\DraftClassImportRepository;
use PHPUnit\Framework\Attributes\Group;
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
        $importer->begin_transaction();

        try {
            self::assertFalse((new DraftClassImportRepository($importer))->hasDraftStarted(self::YEAR));
            $this->db->query('SET SESSION innodb_lock_wait_timeout = 1');

            try {
                $this->insertDraftRow(self::YEAR, 1, 1, 1, 'Late Pick');
                self::fail('A pick was written while the import held the season.');
            } catch (\mysqli_sql_exception $e) {
                self::assertSame(1205, $e->getCode());
            }
        } finally {
            $importer->rollback();
            $importer->close();
            $this->db->query('SET SESSION innodb_lock_wait_timeout = DEFAULT');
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
