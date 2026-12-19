<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration;

use League\League;
use Migration\MigrationRepository;
use PHPUnit\Framework\Attributes\Group;

/**
 * Runs the draft pick team id backfill migration against real MariaDB.
 *
 * Fixtures use synthetic pick year 2091 so they never collide with seeded picks.
 * The up file's CREATE TABLE is skipped because DDL commits the open transaction;
 * bin/db-test-up and CI apply pending migrations, so the backup table already exists.
 */
#[Group('database')]
class BackfillDraftPickTeamIdsMigrationTest extends DatabaseTestCase
{
    private const SYNTHETIC_YEAR = 2091;

    protected function setUp(): void
    {
        parent::setUp();

        $table = $this->backupTable();
        $stmt = $this->db->prepare(
            'SELECT COUNT(*) AS c FROM information_schema.TABLES WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = ?',
        );
        self::assertNotFalse($stmt);
        $stmt->bind_param('s', $table);
        $stmt->execute();
        $result = $stmt->get_result();
        self::assertInstanceOf(\mysqli_result::class, $result);
        $row = $result->fetch_assoc();
        $stmt->close();

        self::assertIsArray($row);
        self::assertSame(1, $row['c'], 'backup table missing: apply migrations with bin/db-test-up first');
    }

    public function testMigrationRepairsZeroIdsFromNames(): void
    {
        [[$idA, $nameA], [$idB, $nameB]] = $this->twoRealTeams();
        $pickid = $this->insertPick($nameB, $nameA, 0, 0, 1);

        $this->runUp();

        self::assertSame([$idA, $idB], $this->readIds('ibl_draft_picks', $pickid));
    }

    public function testMigrationRepairsMismatchedOwnerId(): void
    {
        [[$idA, $nameA], [$idB, $nameB]] = $this->twoRealTeams();
        $pickid = $this->insertPick($nameB, $nameA, $idA, $idA, 1);

        $this->runUp();

        self::assertSame([$idA, $idB], $this->readIds('ibl_draft_picks', $pickid));
    }

    public function testMigrationLeavesMatchingRowOutOfBackup(): void
    {
        [[$idA, $nameA], [$idB, $nameB]] = $this->twoRealTeams();
        $pickid = $this->insertPick($nameB, $nameA, $idB, $idA, 1);

        $this->runUp();

        self::assertSame([$idA, $idB], $this->readIds('ibl_draft_picks', $pickid));
        self::assertNull($this->readIds($this->backupTable(), $pickid));
    }

    public function testMigrationBacksUpOldIdsBeforeRewrite(): void
    {
        [[, $nameA], [, $nameB]] = $this->twoRealTeams();
        $pickid = $this->insertPick($nameB, $nameA, 0, 0, 2);

        $this->runUp();

        self::assertSame([0, 0], $this->readIds($this->backupTable(), $pickid));
    }

    public function testGuardAbortsOnUnmatchedTeamName(): void
    {
        [, [, $nameB]] = $this->twoRealTeams();
        $this->insertPick($nameB, 'Mig Nowhere', 0, 0, 1);

        $this->expectException(\RuntimeException::class);
        $this->runGuardThroughRunner();
    }

    public function testGuardAbortsOnNonFranchiseOwner(): void
    {
        [[$idA, $nameA]] = $this->twoRealTeams();
        $this->insertPick($this->freeAgentsName(), $nameA, 0, $idA, 1);

        $this->expectException(\RuntimeException::class);
        $this->runGuardThroughRunner();
    }

    public function testGuardPassesOnCleanData(): void
    {
        [[, $nameA], [, $nameB]] = $this->twoRealTeams();
        $pickid = $this->insertPick($nameB, $nameA, 0, 0, 1);

        $this->runGuardThroughRunner();

        self::assertSame([0, 0], $this->readIds('ibl_draft_picks', $pickid));
    }

    public function testDownFileRestoresBackedUpIds(): void
    {
        [[, $nameA], [, $nameB]] = $this->twoRealTeams();
        $pickid = $this->insertPick($nameB, $nameA, 0, 0, 1);

        $this->runUp();
        $this->runDown();

        self::assertSame([0, 0], $this->readIds('ibl_draft_picks', $pickid));
    }

    private function migrationFile(string $suffix): string
    {
        $matches = glob(dirname(__DIR__, 2) . '/migrations/*_backfill_draft_pick_team_ids' . $suffix);
        self::assertIsArray($matches);
        self::assertCount(1, $matches, 'exactly one backfill migration file should exist');

        return $matches[0];
    }

    /**
     * @return list<string>
     */
    private function statements(string $file): array
    {
        $sql = file_get_contents($file);
        self::assertIsString($sql);

        $lines = array_filter(
            explode("\n", $sql),
            static fn (string $line): bool => !str_starts_with(ltrim($line), '--'),
        );
        $statements = preg_split('/;\s*$/m', implode("\n", $lines));
        self::assertIsArray($statements);

        return array_values(array_filter(
            array_map(trim(...), $statements),
            static fn (string $statement): bool => $statement !== '',
        ));
    }

    private function runUp(): void
    {
        self::assertSame(3, $this->runStatements($this->migrationFile('.sql')));
    }

    private function runDown(): void
    {
        self::assertSame(1, $this->runStatements($this->migrationFile('.down.sql')));
    }

    private function runStatements(string $file): int
    {
        $ran = 0;
        foreach ($this->statements($file) as $statement) {
            if (preg_match('/^\s*CREATE\s/i', $statement) === 1) {
                continue;
            }
            $stmt = $this->db->prepare($statement);
            self::assertNotFalse($stmt);
            self::assertTrue($stmt->execute());
            $stmt->close();
            $ran++;
        }

        return $ran;
    }

    private function backupTable(): string
    {
        $prefix = strstr(basename($this->migrationFile('.sql')), '_', true);
        self::assertIsString($prefix);

        return 'ibl_draft_picks_backup_' . $prefix;
    }

    private function runGuardThroughRunner(): void
    {
        $guard = $this->statements($this->migrationFile('.sql'))[0] ?? '';
        self::assertStringStartsWith('SELECT', $guard);

        (new MigrationRepository($this->db))->executeRawSql($guard);
    }

    /**
     * @return array{array{int, string}, array{int, string}}
     */
    private function twoRealTeams(): array
    {
        $maxTeamId = League::MAX_REAL_TEAMID;
        $stmt = $this->db->prepare(
            'SELECT teamid, team_name FROM ibl_team_info WHERE teamid BETWEEN 1 AND ? ORDER BY teamid LIMIT 2',
        );
        self::assertNotFalse($stmt);
        $stmt->bind_param('i', $maxTeamId);
        $stmt->execute();
        $result = $stmt->get_result();
        self::assertInstanceOf(\mysqli_result::class, $result);
        $rows = $result->fetch_all(MYSQLI_ASSOC);
        $stmt->close();

        self::assertCount(2, $rows);

        return [$this->teamPair($rows[0]), $this->teamPair($rows[1])];
    }

    /**
     * @param array<string, mixed> $row
     * @return array{int, string}
     */
    private function teamPair(array $row): array
    {
        $teamid = $row['teamid'] ?? null;
        $name = $row['team_name'] ?? null;
        self::assertIsInt($teamid);
        self::assertIsString($name);

        return [$teamid, $name];
    }

    private function freeAgentsName(): string
    {
        $teamid = League::FREE_AGENTS_TEAMID;
        $stmt = $this->db->prepare('SELECT team_name FROM ibl_team_info WHERE teamid = ?');
        self::assertNotFalse($stmt);
        $stmt->bind_param('i', $teamid);
        $stmt->execute();
        $result = $stmt->get_result();
        self::assertInstanceOf(\mysqli_result::class, $result);
        $row = $result->fetch_assoc();
        $stmt->close();

        self::assertIsArray($row);
        $name = $row['team_name'] ?? null;
        self::assertIsString($name);

        return $name;
    }

    private function insertPick(string $owner, string $team, int $ownerId, int $teamId, int $round): int
    {
        $this->insertRow('ibl_draft_picks', [
            'ownerofpick' => $owner,
            'teampick' => $team,
            'year' => self::SYNTHETIC_YEAR,
            'round' => $round,
            'teampick_teamid' => $teamId,
            'owner_teamid' => $ownerId,
        ]);
        $pickid = $this->db->insert_id;
        self::assertIsInt($pickid);

        return $pickid;
    }

    /**
     * @return array{int, int}|null [teampick_teamid, owner_teamid]
     */
    private function readIds(string $table, int $pickid): ?array
    {
        $stmt = $this->db->prepare("SELECT teampick_teamid, owner_teamid FROM `$table` WHERE pickid = ?");
        self::assertNotFalse($stmt);
        $stmt->bind_param('i', $pickid);
        $stmt->execute();
        $result = $stmt->get_result();
        self::assertInstanceOf(\mysqli_result::class, $result);
        $row = $result->fetch_assoc();
        $stmt->close();

        if ($row === null) {
            return null;
        }
        self::assertIsArray($row);
        $teamId = $row['teampick_teamid'] ?? null;
        $ownerId = $row['owner_teamid'] ?? null;
        self::assertIsInt($teamId);
        self::assertIsInt($ownerId);

        return [$teamId, $ownerId];
    }
}
