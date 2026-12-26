<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration\DraftClassImport;

use DraftClassImport\DraftClassImportRepository;
use PHPUnit\Framework\Attributes\Group;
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

    private function repository(): DraftClassImportRepository
    {
        return new DraftClassImportRepository($this->db);
    }
}
