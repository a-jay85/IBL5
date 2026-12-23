<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration;

use JsbParser\Repositories\AwaRepository;
use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\Attributes\Group;

/**
 * Runs the shipped *_awards_pid_backfill.sql migration against real MariaDB, and holds it and
 * the live writer (AwaRepository) to one set of name-matching cases.
 */
#[Group('database')]
class AwardsPidBackfillMigrationTest extends DatabaseTestCase
{
    private const AWARD = 'Backfill Test Award';

    public function testBackfillPicksSeasonMatchingPidForSharedName(): void
    {
        $this->insertTestPlayer(990101, 'Backfill Twin');
        $this->insertTestPlayer(990102, 'Backfill Twin');
        $this->insertHistRow(990101, 'Backfill Twin', 2091);
        $this->insertHistRow(990102, 'Backfill Twin', 2095);
        $this->insertAwardRow('Backfill Twin', self::AWARD, 2091);
        $this->insertAwardRow('Backfill Twin', self::AWARD, 2095);

        $this->runMigration();

        self::assertSame(990101, $this->pidAt(2091, 'Backfill Twin'));
        self::assertSame(990102, $this->pidAt(2095, 'Backfill Twin'));
    }

    public function testBackfillRerunKeepsExistingPid(): void
    {
        $this->insertTestPlayer(990110, 'Backfill Rerun');
        $this->insertTestPlayer(990111, 'Backfill Rerun');
        $this->insertHistRow(990110, 'Backfill Rerun', 2091);
        $this->insertHistRow(990110, 'Backfill Rerun', 2092);
        // The stored pid disagrees with ibl_hist, so an overwrite would show.
        $this->insertAwardRow('Backfill Rerun', self::AWARD, 2091, 990111);
        $this->insertAwardRow('Backfill Rerun', self::AWARD, 2092);

        $this->runMigration();
        self::assertSame(0, $this->runMigration());

        self::assertSame(990111, $this->pidAt(2091, 'Backfill Rerun'));
        self::assertSame(990110, $this->pidAt(2092, 'Backfill Rerun'));
    }

    /**
     * @return array<string, array{string, array<int, string>, array<int, string>, array<int, string>, ?int}>
     *     name in the award source, then pid => name in ibl_plr, ibl_hist and ibl_plr_snapshots, then the pid
     */
    public static function nameCases(): array
    {
        $a = 990201;
        $b = 990202;
        $long = 'Zed Abcdefghijklmnopqrstuvwxyz Longname';
        $one = static fn (string $source, string $plr): array => [$source, [$a => $plr], [], [], $a];
        $twins = [$a => 'Zed Twin', $b => 'Zed Twin'];
        $spellings = [$a => "Zed O'Neal", $b => 'Zed ONeal'];

        return [
            'apostrophe dropped by the source' => $one('Zed ONeal', "Zed O'Neal"),
            'apostrophe dropped by ibl_plr' => $one("Zed O'Neal", 'Zed ONeal'),
            'double quote' => $one('Zed O"Neal', "Zed O'Neal"),
            'curly quote' => $one('Zed O’Neal', "Zed O'Neal"),
            'opening curly quote' => $one('Zed O‘Neal', "Zed O'Neal"),
            'backtick' => $one('Zed O`Neal', "Zed O'Neal"),
            'accent' => $one('Zed Jose', 'Zed José'),
            'case' => $one("zed o'neal", "Zed O'Neal"),
            'trailing space' => $one('Zed Neal ', 'Zed Neal'),
            '32-character cut' => $one($long, mb_substr($long, 0, 32)),
            'twin with games and twin with a snapshot' => ['Zed Twin', $twins, [$a => 'Zed Twin'], [$b => 'Zed Twin'], null],
            'one twin with games, none elsewhere' => ['Zed Twin', $twins, [$a => 'Zed Twin'], [], $a],
            'two spellings of two players' => ['Zed ONeal', $spellings, $spellings, [], null],
            'snapshot only' => ['Zed Twin', $twins, [], [$b => 'Zed Twin'], $b],
            'two in ibl_plr' => ['Zed Twin', $twins, [], [], null],
            'nobody' => ['Zed Nobody', [], [], [], null],
            'two with games, one renamed since' => ['Zed Twin', [$a => 'Zed Twin', $b => 'Zed New'], $twins, [], null],
        ];
    }

    /**
     * @param array<int, string> $plr
     * @param array<int, string> $hist
     * @param array<int, string> $snapshots
     */
    #[DataProvider('nameCases')]
    public function testBackfillAndWriterGiveTheSamePid(string $source, array $plr, array $hist, array $snapshots, ?int $expected): void
    {
        foreach ($plr as $pid => $name) {
            $this->insertTestPlayer($pid, $name);
        }
        foreach ($hist as $pid => $name) {
            $this->insertHistRow($pid, $name, 2091);
        }
        foreach ($snapshots as $pid => $name) {
            $this->insertRow('ibl_plr_snapshots', [
                'pid' => $pid,
                'name' => $name,
                'season_year' => 2091,
                'snapshot_phase' => 'end-of-season',
                'source_archive' => 'test',
            ]);
        }
        // The column holds 32 characters.
        $this->insertAwardRow(mb_substr($source, 0, 32), self::AWARD, 2091);

        $this->runMigration();
        self::assertSame([$expected], $this->awardPidColumn(), 'backfill');

        self::assertNotFalse($this->db->query("DELETE FROM ibl_awards WHERE year = 2091 AND award = '" . self::AWARD . "'"));
        $writer = new AwaRepository($this->db);
        $pids = $writer->findAwardPids(2091, $source, '');
        self::assertSame($expected, count($pids) === 1 ? $pids[0] : null, 'findAwardPids');
        $writer->upsertAward(2091, self::AWARD, $source);
        self::assertSame([$expected], $this->awardPidColumn(), 'upsertAward');
    }

    /** @return list<mixed> */
    private function awardPidColumn(): array
    {
        $result = $this->db->query("SELECT pid FROM ibl_awards WHERE year = 2091 AND award = '" . self::AWARD . "'");
        self::assertInstanceOf(\mysqli_result::class, $result);

        return array_column($result->fetch_all(MYSQLI_ASSOC), 'pid');
    }

    private function runMigration(): int
    {
        $files = glob(__DIR__ . '/../../migrations/*_awards_pid_backfill.sql');
        self::assertIsArray($files);
        self::assertCount(1, $files);
        // phpunit-hygiene-allow: runs the shipped migration and asserts on the rows it leaves
        $sql = file_get_contents($files[0]);
        self::assertIsString($sql);

        self::assertTrue($this->db->multi_query($sql), $this->db->error);
        $affected = 0;
        do {
            $affected += (int) $this->db->affected_rows;
        } while ($this->db->more_results() && $this->db->next_result());
        self::assertSame(0, $this->db->errno, $this->db->error);

        return $affected;
    }

    private function pidAt(int $year, string $name): ?int
    {
        $award = self::AWARD;
        $stmt = $this->db->prepare('SELECT pid FROM ibl_awards WHERE year = ? AND award = ? AND name = ?');
        self::assertNotFalse($stmt);
        $stmt->bind_param('iss', $year, $award, $name);
        $stmt->execute();
        $result = $stmt->get_result();
        self::assertNotFalse($result);
        $rows = $result->fetch_all(MYSQLI_ASSOC);
        $stmt->close();
        self::assertCount(1, $rows);
        $pid = $rows[0]['pid'];
        self::assertTrue($pid === null || is_int($pid));

        return $pid;
    }
}
