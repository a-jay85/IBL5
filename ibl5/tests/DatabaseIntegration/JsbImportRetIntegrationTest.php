<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration;

use JsbParser\JsbImportRepository;
use JsbParser\JsbImportService;
use JsbParser\PlayerIdResolver;
use JsbParser\Repositories\RetRepository;
use PHPUnit\Framework\Attributes\Group;

#[Group('database')]
class JsbImportRetIntegrationTest extends DatabaseTestCase
{
    private JsbImportService $service;

    protected function setUp(): void
    {
        parent::setUp();

        $repository = new JsbImportRepository($this->db);
        $resolver = new PlayerIdResolver($this->db);
        $this->service = new JsbImportService($repository, $resolver);
    }

    public function testRetImportSetsRetiredFlagOnMatchedPlayer(): void
    {
        $this->insertTestPlayer(200000201, 'Ret Wired');

        $stmt = $this->db->prepare('SELECT retired FROM ibl_plr WHERE pid = ?');
        self::assertNotFalse($stmt);
        $pid = 200000201;
        $stmt->bind_param('i', $pid);
        $stmt->execute();
        $result = $stmt->get_result();
        self::assertNotFalse($result);
        $row = $result->fetch_assoc();
        $stmt->close();
        self::assertSame(0, $row['retired']);

        $importResult = $this->service->processRetData("Ret Wired 200000201\n", 2026);

        self::assertSame(0, $importResult->errors);

        $stmt2 = $this->db->prepare('SELECT retired FROM ibl_plr WHERE pid = ?');
        self::assertNotFalse($stmt2);
        $stmt2->bind_param('i', $pid);
        $stmt2->execute();
        $result2 = $stmt2->get_result();
        self::assertNotFalse($result2);
        $row2 = $result2->fetch_assoc();
        $stmt2->close();
        self::assertSame(1, $row2['retired']);

        $stmt3 = $this->db->prepare(
            'SELECT jsb_pid, retirement_year, pid FROM ibl_jsb_retired_players WHERE jsb_pid = ?'
        );
        self::assertNotFalse($stmt3);
        $stmt3->bind_param('i', $pid);
        $stmt3->execute();
        $result3 = $stmt3->get_result();
        self::assertNotFalse($result3);
        $auditRow = $result3->fetch_assoc();
        $stmt3->close();
        self::assertNotNull($auditRow);
        self::assertSame(200000201, $auditRow['jsb_pid']);
        self::assertSame(2026, $auditRow['retirement_year']);
        self::assertSame(200000201, $auditRow['pid']);
    }

    public function testRetImportIsIdempotentAcrossRepeatedImports(): void
    {
        $this->insertTestPlayer(200000201, 'Ret Wired');
        $pid = 200000201;

        $result1 = $this->service->processRetData("Ret Wired 200000201\n", 2026);
        self::assertSame(0, $result1->errors);

        $result2 = $this->service->processRetData("Ret Wired 200000201\n", 2026);
        self::assertSame(0, $result2->errors);

        $stmt = $this->db->prepare('SELECT retired FROM ibl_plr WHERE pid = ?');
        self::assertNotFalse($stmt);
        $stmt->bind_param('i', $pid);
        $stmt->execute();
        $result = $stmt->get_result();
        self::assertNotFalse($result);
        $row = $result->fetch_assoc();
        $stmt->close();
        self::assertSame(1, $row['retired']);

        $stmt2 = $this->db->prepare(
            'SELECT COUNT(*) AS cnt FROM ibl_jsb_retired_players WHERE jsb_pid = ?'
        );
        self::assertNotFalse($stmt2);
        $stmt2->bind_param('i', $pid);
        $stmt2->execute();
        $result2 = $stmt2->get_result();
        self::assertNotFalse($result2);
        $countRow = $result2->fetch_assoc();
        $stmt2->close();
        self::assertSame(1, (int) $countRow['cnt']);
    }

    public function testRetImportSkipsFalseGranger2007AndKeepsLaterRetirement(): void
    {
        // A one-line file is refused when the database already stores 2007 retirees.
        $this->db->query('DELETE FROM ibl_jsb_retired_players WHERE retirement_year = 2007');

        $pid = 5645;
        if ($this->fetchRetiredFlag($pid) === null) {
            $this->insertTestPlayer($pid, 'Danny Granger');
        }
        self::assertSame(0, $this->fetchRetiredFlag($pid));

        $skipped = $this->service->processRetData("Danny Granger 5645\n", 2007);

        self::assertSame(0, $skipped->errors);
        self::assertSame(1, $skipped->skipped);
        self::assertSame(0, $this->countRetirements($pid, 2007));
        self::assertSame(0, $this->fetchRetiredFlag($pid));

        $imported = $this->service->processRetData("Danny Granger 5645\n", 2030);

        self::assertSame(0, $imported->errors);
        self::assertSame(1, $this->countRetirements($pid, 2030));
        self::assertSame(1, $this->fetchRetiredFlag($pid));
    }

    private function fetchRetiredFlag(int $pid): ?int
    {
        $stmt = $this->db->prepare('SELECT retired FROM ibl_plr WHERE pid = ?');
        self::assertNotFalse($stmt);
        $stmt->bind_param('i', $pid);
        $stmt->execute();
        $result = $stmt->get_result();
        self::assertNotFalse($result);
        $row = $result->fetch_assoc();
        $stmt->close();

        return is_array($row) ? (int) $row['retired'] : null;
    }

    private function countRetirements(int $pid, int $year): int
    {
        $stmt = $this->db->prepare(
            'SELECT COUNT(*) AS cnt FROM ibl_jsb_retired_players WHERE jsb_pid = ? AND retirement_year = ?'
        );
        self::assertNotFalse($stmt);
        $stmt->bind_param('ii', $pid, $year);
        $stmt->execute();
        $result = $stmt->get_result();
        self::assertNotFalse($result);
        $row = $result->fetch_assoc();
        $stmt->close();
        self::assertIsArray($row);

        return (int) $row['cnt'];
    }

    public function testRetImportSkipsUnmatchedJsbPid(): void
    {
        $this->insertTestPlayer(200000202, 'Present Player');
        $pid202 = 200000202;

        $result = $this->service->processRetData("Ghost Player 200000999\n", 2026);

        self::assertSame(0, $result->errors);

        $stmt = $this->db->prepare('SELECT COUNT(*) AS cnt FROM ibl_plr WHERE pid = ?');
        self::assertNotFalse($stmt);
        $ghost = 200000999;
        $stmt->bind_param('i', $ghost);
        $stmt->execute();
        $r = $stmt->get_result();
        self::assertNotFalse($r);
        $countRow = $r->fetch_assoc();
        $stmt->close();
        self::assertSame(0, (int) $countRow['cnt']);

        $stmt2 = $this->db->prepare('SELECT retired FROM ibl_plr WHERE pid = ?');
        self::assertNotFalse($stmt2);
        $stmt2->bind_param('i', $pid202);
        $stmt2->execute();
        $r2 = $stmt2->get_result();
        self::assertNotFalse($r2);
        $row = $r2->fetch_assoc();
        $stmt2->close();
        self::assertSame(0, $row['retired']);

        $stmt3 = $this->db->prepare(
            'SELECT pid FROM ibl_jsb_retired_players WHERE jsb_pid = ?'
        );
        self::assertNotFalse($stmt3);
        $stmt3->bind_param('i', $ghost);
        $stmt3->execute();
        $r3 = $stmt3->get_result();
        self::assertNotFalse($r3);
        $auditRow = $r3->fetch_assoc();
        $stmt3->close();
        self::assertNotNull($auditRow);
        self::assertNull($auditRow['pid']);
    }

    public function testRetImportLeavesUnrelatedPlayersUntouched(): void
    {
        $this->insertTestPlayer(200000203, 'First Player');
        $this->insertTestPlayer(200000204, 'Second Player');
        $pid204 = 200000204;

        $result = $this->service->processRetData("First Player 200000203\n", 2026);
        self::assertSame(0, $result->errors);

        $stmt = $this->db->prepare('SELECT retired, teamid, age FROM ibl_plr WHERE pid = ?');
        self::assertNotFalse($stmt);
        $stmt->bind_param('i', $pid204);
        $stmt->execute();
        $r = $stmt->get_result();
        self::assertNotFalse($r);
        $row = $r->fetch_assoc();
        $stmt->close();
        self::assertSame(0, $row['retired']);
        self::assertSame(1, $row['teamid']);
        self::assertSame(27, $row['age']);
    }

    public function testRemoveRetiredPlayerDeletesRowAndClearsFlag(): void
    {
        $this->insertTestPlayer(200000301, 'Ret Removed');
        $this->service->processRetData("Ret Removed 200000301\n", 2031);
        self::assertSame(1, $this->fetchRetiredFlag(200000301));

        $deleted = (new JsbImportRepository($this->db))->removeRetiredPlayer(200000301, 2031);

        self::assertSame(1, $deleted);
        self::assertSame(0, $this->countRetirements(200000301, 2031));
        self::assertSame(0, $this->fetchRetiredFlag(200000301));
    }

    public function testRemoveRetiredPlayerKeepsFlagWhenAnotherYearRemains(): void
    {
        $this->insertTestPlayer(200000302, 'Ret Twice');
        $this->service->processRetData("Ret Twice 200000302\n", 2031);
        $this->service->processRetData("Ret Twice 200000302\n", 2032);

        $deleted = (new JsbImportRepository($this->db))->removeRetiredPlayer(200000302, 2031);

        self::assertSame(1, $deleted);
        self::assertSame(1, $this->countRetirements(200000302, 2032));
        self::assertSame(1, $this->fetchRetiredFlag(200000302));
    }

    public function testRemoveRetiredPlayerWithNoStoredRowLeavesFlagSet(): void
    {
        $this->insertTestPlayer(200000303, 'Ret Backfill');
        $repository = new JsbImportRepository($this->db);
        $repository->markPlayerRetired(200000303);

        $deleted = $repository->removeRetiredPlayer(200000303, 2031);

        self::assertSame(0, $deleted);
        self::assertSame(1, $this->fetchRetiredFlag(200000303));
    }

    public function testFailedFlagUpdateRestoresDeletedRow(): void
    {
        $this->insertTestPlayer(200000304, 'Ret Rollback');
        $this->service->processRetData("Ret Rollback 200000304\n", 2031);

        $repository = new class ($this->db) extends RetRepository {
            protected function execute(string $query, string $types = '', mixed ...$params): int
            {
                if (str_starts_with($query, 'UPDATE')) {
                    throw new \RuntimeException('flag boom');
                }

                return parent::execute($query, $types, ...$params);
            }
        };

        $message = null;
        try {
            $repository->removeRetiredPlayer(200000304, 2031);
        } catch (\RuntimeException $e) {
            $message = $e->getMessage();
        }

        self::assertSame('flag boom', $message);
        self::assertSame(1, $this->countRetirements(200000304, 2031));
        self::assertSame(1, $this->fetchRetiredFlag(200000304));
    }

    public function testStoredRetireeListSkipsRowsWithWrongColumnTypes(): void
    {
        $repository = new class ($this->db) extends RetRepository {
            protected function fetchAll(string $query, string $types = '', mixed ...$params): array
            {
                return [
                    ['jsb_pid' => 101, 'player_name' => 'Good Row'],
                    ['jsb_pid' => 102, 'player_name' => null],
                    ['jsb_pid' => '103', 'player_name' => 'Text Pid'],
                ];
            }
        };

        self::assertSame([101 => 'Good Row'], $repository->getRetiredPlayersForYear(2031));
    }

    public function testLaterSaveThatDropsRetireeRemovesRowAndFlag(): void
    {
        $this->insertThreeRetireesAt2031();

        $result = $this->service->processRetData("Ret One 200000311\nRet Two 200000312\n", 2031);

        self::assertSame(0, $result->errors);
        self::assertSame(1, $result->removed);
        self::assertSame(0, $this->countRetirements(200000313, 2031));
        self::assertSame(0, $this->fetchRetiredFlag(200000313));
        foreach ([200000311, 200000312] as $kept) {
            self::assertSame(1, $this->countRetirements($kept, 2031));
            self::assertSame(1, $this->fetchRetiredFlag($kept));
        }
    }

    public function testRefusedFileLeavesStoredRetireesUnchanged(): void
    {
        $this->insertThreeRetireesAt2031();

        foreach ([1, 2] as $run) {
            $result = $this->service->processRetData('', 2031);
            self::assertSame(1, $result->errors, 'run ' . $run);
        }

        foreach ([200000311, 200000312, 200000313] as $pid) {
            self::assertSame(1, $this->countRetirements($pid, 2031));
            self::assertSame(1, $this->fetchRetiredFlag($pid));
        }
    }

    private function insertThreeRetireesAt2031(): void
    {
        $this->insertTestPlayer(200000311, 'Ret One');
        $this->insertTestPlayer(200000312, 'Ret Two');
        $this->insertTestPlayer(200000313, 'Ret Three');
        $this->service->processRetData("Ret One 200000311\nRet Two 200000312\nRet Three 200000313\n", 2031);
    }
}
