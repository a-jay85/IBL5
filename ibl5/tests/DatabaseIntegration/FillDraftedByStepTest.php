<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration;

use PHPUnit\Framework\Attributes\Group;

use Updater\Steps\FillDraftedByStep;

/**
 * Tests FillDraftedByStep against real MariaDB: the post-import fill of
 * blank ibl_plr.draftedby from the ibl_draft slot.
 *
 * Fixtures use synthetic draft year 2090 so they never touch real rows.
 */
#[Group('database')]
class FillDraftedByStepTest extends DatabaseTestCase
{
    private const YEAR = 2090;

    private FillDraftedByStep $step;

    protected function setUp(): void
    {
        parent::setUp();
        $this->step = new FillDraftedByStep($this->db);
    }

    public function testFillsBlankDraftedByFromUniqueDraftSlot(): void
    {
        $this->insertDraftRow(self::YEAR, 1, 7, 1, 'Fill Prospect A', ['team' => 'Heat']);
        $this->insertPlrAtSlot(89901, 'Fill Prospect A', 1, 7);

        $this->step->execute();

        self::assertSame(['Heat', 'Heat'], $this->readDraftedBy(89901));
    }

    public function testLogsFilledRowCountToInjectedLogger(): void
    {
        $this->insertDraftRow(self::YEAR, 1, 7, 1, 'Fill Prospect A', ['team' => 'Heat']);
        $this->insertPlrAtSlot(89901, 'Fill Prospect A', 1, 7);

        $logger = $this->createMock(\Psr\Log\LoggerInterface::class);
        $logger->expects($this->once())
            ->method('info')
            ->with('FillDraftedByStep filled rows', ['rows' => 1]);

        (new FillDraftedByStep($this->db, $logger))->execute();
    }

    public function testNeverOverwritesExistingDraftedBy(): void
    {
        $this->insertDraftRow(self::YEAR, 1, 7, 1, 'Fill Prospect A', ['team' => 'Heat']);
        $this->insertPlrAtSlot(89901, 'Fill Prospect A', 1, 7, 'Bulls', 'Bulls');

        $this->step->execute();

        self::assertSame(['Bulls', 'Bulls'], $this->readDraftedBy(89901));
    }

    public function testSkipsSlotSharedByTwoBlankRows(): void
    {
        $this->insertDraftRow(self::YEAR, 1, 8, 1, 'Fill Prospect B', ['team' => 'Heat']);
        $this->insertPlrAtSlot(89902, 'Fill Prospect B', 1, 8);
        $this->insertPlrAtSlot(89903, 'Fill Prospect C', 1, 8);

        $this->step->execute();

        self::assertSame(['', ''], $this->readDraftedBy(89902));
        self::assertSame(['', ''], $this->readDraftedBy(89903));
    }

    public function testSkipsTeamNameLongerThanColumn(): void
    {
        $longTeam = 'Seventeen Charsss';
        self::assertSame(17, strlen($longTeam));
        $this->insertDraftRow(self::YEAR, 1, 9, 1, 'Fill Prospect D', ['team' => $longTeam]);
        $this->insertPlrAtSlot(89904, 'Fill Prospect D', 1, 9);

        $result = $this->step->execute();

        self::assertTrue($result->success);
        self::assertSame(['', ''], $this->readDraftedBy(89904));
    }

    public function testRerunChangesNothing(): void
    {
        $this->insertDraftRow(self::YEAR, 1, 7, 1, 'Fill Prospect A', ['team' => 'Heat']);
        $this->insertPlrAtSlot(89901, 'Fill Prospect A', 1, 7);
        $this->insertDraftRow(self::YEAR, 1, 10, 1, 'Fill Prospect E', ['team' => 'Heat']);
        $this->insertPlrAtSlot(89905, 'Fill Prospect E', 1, 10, '', 'Bullets');

        $this->step->execute();
        $countAfterFirst = $this->countPlrRows();
        $this->step->execute();

        self::assertSame($countAfterFirst, $this->countPlrRows());
        self::assertSame(['Heat', 'Heat'], $this->readDraftedBy(89901));
        self::assertSame(['Heat', 'Bullets'], $this->readDraftedBy(89905));
    }

    private function insertPlrAtSlot(
        int $pid,
        string $name,
        int $round,
        int $pick,
        string $draftedBy = '',
        string $draftedByCurrentName = '',
    ): void {
        $this->insertTestPlayer($pid, $name, [
            'draftyear' => self::YEAR,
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
