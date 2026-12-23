<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration\DraftClassImport;

use DraftClassImport\DraftClassImportRepository;
use PHPUnit\Framework\Attributes\Group;
use Tests\DatabaseIntegration\DatabaseNameResolver;
use Tests\DatabaseIntegration\DatabaseTestCase;

/**
 * Pins the "has this season's draft started?" check that blocks a draft-class re-upload.
 */
#[Group('database')]
final class DraftClassImportRepositoryTest extends DatabaseTestCase
{
    /** No seed row uses these seasons. */
    private const YEAR = 1950;
    private const OTHER_YEAR = 1949;

    public function testDraftHasNotStartedWhenTheSeasonHasNoSlots(): void
    {
        self::assertFalse($this->repository()->hasDraftStarted(self::YEAR));
    }

    public function testDraftHasNotStartedWhileEverySlotIsOpen(): void
    {
        $this->insertDraftRow(self::YEAR, 1, 1, 1, '');
        $this->insertDraftRow(self::YEAR, 1, 2, 2, '');

        self::assertFalse($this->repository()->hasDraftStarted(self::YEAR));
    }

    public function testDraftHasStartedOnceOneSlotNamesAPlayer(): void
    {
        $this->insertDraftRow(self::YEAR, 1, 1, 1, 'Prospect One');
        $this->insertDraftRow(self::YEAR, 1, 2, 2, '');

        self::assertTrue($this->repository()->hasDraftStarted(self::YEAR));
    }

    public function testPicksFromAnotherSeasonDoNotCount(): void
    {
        $this->insertDraftRow(self::OTHER_YEAR, 1, 1, 1, 'Prospect One');
        $this->insertDraftRow(self::YEAR, 1, 1, 1, '');

        self::assertFalse($this->repository()->hasDraftStarted(self::YEAR));
        self::assertTrue($this->repository()->hasDraftStarted(self::OTHER_YEAR));
    }

    public function testLeftoverDraftedProspectsDoNotCount(): void
    {
        $this->insertDraftClassRow('Prospect One', 'PG', ['drafted' => 1]);
        $this->insertDraftRow(self::YEAR, 1, 1, 1, '');

        self::assertFalse($this->repository()->hasDraftStarted(self::YEAR));
    }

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

    private function repository(): DraftClassImportRepository
    {
        return new DraftClassImportRepository($this->db);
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
