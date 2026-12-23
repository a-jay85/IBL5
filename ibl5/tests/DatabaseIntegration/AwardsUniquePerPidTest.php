<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration;

use JsbParser\AswFileParser;
use JsbParser\Importers\AswImporter;
use JsbParser\JsbImportRepository;
use JsbParser\Repositories\AwaRepository;
use OffseasonChecklist\OffseasonRepository;
use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\Attributes\Group;
use Tests\JsbParser\Importers\BuildsAswFixtures;

require_once __DIR__ . '/../JsbParser/Importers/BuildsAswFixtures.php';

/**
 * Two players who share a name can both hold one award in one season, and no writer of
 * ibl_awards adds a second row for a player on a re-run.
 */
#[Group('database')]
class AwardsUniquePerPidTest extends DatabaseTestCase
{
    use BuildsAswFixtures;

    private const YEAR = 2090;
    private const NAME = 'Award Twin';
    private const FIRST = 200060101;
    private const SECOND = 200060102;
    private const TITLE = 'IBL Champion';
    private const EAST = 'Eastern Conference All-Star';
    private const WEST = 'Western Conference All-Star';

    private JsbImportRepository $jsb;

    protected function setUp(): void
    {
        parent::setUp();
        $this->jsb = new JsbImportRepository($this->db);
        $this->insertTestPlayer(self::FIRST, self::NAME, ['teamid' => 1]);
        $this->insertTestPlayer(self::SECOND, self::NAME, ['teamid' => 1]);
    }

    // ── The key ────────────────────────────────────────────────────────────────

    public function testTwoRowsWithNoPidAreRefused(): void
    {
        $this->insertAwardRow('Award Nobody', self::TITLE, self::YEAR);

        $this->expectException(\mysqli_sql_exception::class);
        $this->expectExceptionCode(1062);
        $this->insertAwardRow('Award Nobody', self::TITLE, self::YEAR);
    }

    public function testTwoRowsWithOnePidAreRefused(): void
    {
        $this->insertAwardRow(self::NAME, self::TITLE, self::YEAR, self::FIRST);

        $this->expectException(\mysqli_sql_exception::class);
        $this->expectExceptionCode(1062);
        $this->insertAwardRow(self::NAME, self::TITLE, self::YEAR, self::FIRST);
    }

    /** @return array<string, array{string}> */
    public static function nameOnlyWrites(): array
    {
        return [
            'upsert' => ["INSERT INTO ibl_awards (year, award, name) VALUES (2090, 'IBL Champion', 'Award Twin') ON DUPLICATE KEY UPDATE name = VALUES(name)"],
            'insert ignore' => ["INSERT IGNORE INTO ibl_awards (year, award, name) VALUES (2090, 'IBL Champion', 'Award Twin')"],
        ];
    }

    /** PHP from before the pid column writes only the name. */
    #[DataProvider('nameOnlyWrites')]
    public function testNameOnlyWriteAddsNoCopyBesideKnownPids(string $sql): void
    {
        $this->insertAwardRow(self::NAME, self::TITLE, self::YEAR, self::FIRST);
        $this->insertAwardRow(self::NAME, self::TITLE, self::YEAR, self::SECOND);

        $this->db->query($sql);

        self::assertSame([[self::TITLE, self::FIRST], [self::TITLE, self::SECOND]], $this->awards());
    }

    #[DataProvider('nameOnlyWrites')]
    public function testNameOnlyWriteStillInsertsANewAwardOnce(string $sql): void
    {
        $this->db->query($sql);
        $this->db->query($sql);

        self::assertSame([[self::TITLE, null]], $this->awards());
    }

    // ── Titles ─────────────────────────────────────────────────────────────────

    public function testBothTwinsGetATitleAndARerunAddsNone(): void
    {
        $repo = $this->offseasonWithTwinsOnTitleRoster();

        self::assertSame(2, $repo->insertChampionAwards(self::YEAR, 1, self::TITLE));
        self::assertSame(0, $repo->insertChampionAwards(self::YEAR, 1, self::TITLE));

        self::assertSame([[self::TITLE, self::FIRST], [self::TITLE, self::SECOND]], $this->awards());
    }

    public function testTitleStepTakesOverARowWithNoPid(): void
    {
        $repo = $this->offseasonWithTwinsOnTitleRoster();
        $this->insertAwardRow(self::NAME, self::TITLE, self::YEAR);
        // Rows of another season and another award must stay as they are.
        $this->insertAwardRow(self::NAME, self::TITLE, self::YEAR - 1);
        $this->insertAwardRow(self::NAME, 'Other Award', self::YEAR);

        self::assertSame(1, $repo->insertChampionAwards(self::YEAR, 1, self::TITLE));
        self::assertSame(0, $repo->insertChampionAwards(self::YEAR, 1, self::TITLE));

        self::assertSame(
            [[self::TITLE, self::FIRST], [self::TITLE, self::SECOND], ['Other Award', null]],
            $this->awards()
        );
        self::assertSame([[self::TITLE, null]], $this->awards(self::YEAR - 1));
    }

    public function testTitleStepGivesTheNoPidRowToTheTwinWithoutOne(): void
    {
        $repo = $this->offseasonWithTwinsOnTitleRoster();
        $this->insertAwardRow(self::NAME, self::TITLE, self::YEAR);
        $this->insertAwardRow(self::NAME, self::TITLE, self::YEAR, self::FIRST);

        self::assertSame(0, $repo->insertChampionAwards(self::YEAR, 1, self::TITLE));

        self::assertSame([[self::TITLE, self::FIRST], [self::TITLE, self::SECOND]], $this->awards());
    }

    // ── All-Star awards ────────────────────────────────────────────────────────

    public function testImportGivesBothTwinsAnAllStarAwardAndARerunAddsNone(): void
    {
        $this->seedConference();
        $bytes = $this->buildAswFile(allstar1: [self::FIRST, self::SECOND]);
        self::assertSame([self::FIRST, self::SECOND], AswFileParser::parse($bytes)['rosters']['allstar_1']);
        $importer = new AswImporter($this->jsb);

        $importer->import($bytes, self::YEAR);
        $importer->import($bytes, self::YEAR);

        self::assertSame([[self::EAST, self::FIRST], [self::EAST, self::SECOND]], $this->awards());
    }

    public function testImportTakesOverAnAllStarRowWithNoPid(): void
    {
        $this->seedConference();
        $this->insertAwardRow(self::NAME, self::EAST, self::YEAR);
        $bytes = $this->buildAswFile(allstar1: [self::FIRST], allstar2: [self::SECOND]);
        $importer = new AswImporter($this->jsb);

        $importer->import($bytes, self::YEAR);
        $importer->import($bytes, self::YEAR);

        self::assertSame([[self::EAST, self::FIRST], [self::EAST, self::SECOND]], $this->awards());
    }

    public function testLoneAllStarTakesOverTheSiblingRowWithNoPid(): void
    {
        $this->insertAwardRow(self::NAME, self::WEST, self::YEAR);

        self::assertSame(2, $this->jsb->insertAwardUnlessFamilyExists(self::YEAR, self::EAST, self::NAME, self::WEST, self::FIRST));
        self::assertSame(0, $this->jsb->insertAwardUnlessFamilyExists(self::YEAR, self::EAST, self::NAME, self::WEST, self::FIRST));

        self::assertSame([[self::WEST, self::FIRST]], $this->awards());
    }

    public function testExactRowWithNoPidIsTakenOverBeforeTheSibling(): void
    {
        $this->insertAwardRow(self::NAME, self::WEST, self::YEAR);
        $this->insertAwardRow(self::NAME, self::EAST, self::YEAR);

        $this->jsb->insertAwardUnlessFamilyExists(self::YEAR, self::EAST, self::NAME, self::WEST, self::FIRST);

        self::assertSame([[self::EAST, self::FIRST], [self::WEST, null]], $this->awards());
    }

    public function testSharedNameLeavesTheSiblingRowForTheOtherTwin(): void
    {
        $this->insertAwardRow(self::NAME, self::WEST, self::YEAR);

        self::assertSame(1, $this->jsb->insertAwardUnlessFamilyExists(self::YEAR, self::EAST, self::NAME, self::WEST, self::FIRST, true));
        self::assertSame(2, $this->jsb->insertAwardUnlessFamilyExists(self::YEAR, self::WEST, self::NAME, self::EAST, self::SECOND, true));

        self::assertSame([[self::EAST, self::FIRST], [self::WEST, self::SECOND]], $this->awards());
    }

    // ── Shared award writer ────────────────────────────────────────────────────

    public function testUpsertAwardKeepsBothTwinsAndARerunAddsNone(): void
    {
        foreach ([1, 2] as $_run) {
            $this->jsb->upsertAward(self::YEAR, self::TITLE, self::NAME, self::FIRST);
            $this->jsb->upsertAward(self::YEAR, self::TITLE, self::NAME, self::SECOND);
        }

        self::assertSame([[self::TITLE, self::FIRST], [self::TITLE, self::SECOND]], $this->awards());
    }

    public function testUpsertAwardTakesOverARowWithNoPid(): void
    {
        $this->insertAwardRow(self::NAME, self::TITLE, self::YEAR);

        self::assertSame(2, $this->jsb->upsertAward(self::YEAR, self::TITLE, self::NAME, self::SECOND));
        self::assertSame(0, $this->jsb->upsertAward(self::YEAR, self::TITLE, self::NAME, self::SECOND));

        self::assertSame([[self::TITLE, self::SECOND]], $this->awards());
    }

    public function testNameOnlyUpsertAddsNoRowForADifferentGuessedPid(): void
    {
        $this->insertAwardRow(self::NAME, self::TITLE, self::YEAR, self::SECOND);
        // By name alone, this season now points at the first twin.
        $this->insertHistRow(self::FIRST, self::NAME, self::YEAR);

        self::assertSame(0, $this->jsb->upsertAward(self::YEAR, self::TITLE, self::NAME));

        self::assertSame([[self::TITLE, self::SECOND]], $this->awards());
    }

    // ── Which twin a team means ────────────────────────────────────────────────

    /** @return array<string, array{string, string, string, list<int>}> */
    public static function teamPicks(): array
    {
        $both = [self::FIRST, self::SECOND];
        return [
            'one twin on the team, any case or padding' => [' Sharks', 'Jets', ' sharks ', [self::FIRST]],
            'neither on the team' => ['Sharks', 'Jets', 'Bulls', $both],
            'both on the team' => ['Jets', 'Jets', 'Jets', $both],
            'no team never matches a blank team' => ['', 'Jets', '', $both],
        ];
    }

    /** @param list<int> $expected */
    #[DataProvider('teamPicks')]
    public function testTeamPicksATwinOnlyWhenExactlyOneIsOnIt(string $first, string $second, string $team, array $expected): void
    {
        $this->insertHistRow(self::FIRST, self::NAME, self::YEAR, ['team' => $first]);
        $this->insertHistRow(self::SECOND, self::NAME, self::YEAR, ['team' => $second]);

        $pids = (new AwaRepository($this->db))->findAwardPids(self::YEAR, self::NAME, $team);
        $keys = array_keys($pids);
        sort($pids);

        self::assertSame($expected, $pids);
        self::assertSame(array_keys($expected), $keys, 'The pids come back as a plain list');
    }

    // ── Helpers ────────────────────────────────────────────────────────────────

    private function offseasonWithTwinsOnTitleRoster(): OffseasonRepository
    {
        foreach ([self::FIRST, self::SECOND] as $pid) {
            $this->insertRow('ibl_plr_snapshots', [
                'pid' => $pid,
                'name' => self::NAME,
                'season_year' => self::YEAR,
                'snapshot_phase' => 'playoffs',
                'source_archive' => 'test',
                'teamid' => 1,
                'ordinal' => 1,
            ]);
        }

        return new OffseasonRepository($this->db);
    }

    private function seedConference(): void
    {
        $this->insertRow('ibl_league_config', [
            'season_ending_year' => self::YEAR,
            'team_slot' => 1,
            'team_name' => 'Award Twin Team',
            'teamid' => 1,
            'conference' => 'Eastern',
            'division' => 'Atlantic',
            'playoff_qualifiers_per_conf' => 4,
            'playoff_round1_format' => 'bo7',
            'playoff_round2_format' => 'bo7',
            'playoff_round3_format' => 'bo7',
            'playoff_round4_format' => 'bo7',
            'team_count' => 1,
        ]);
    }

    /** @return list<array{string, int|null}> award and pid of every row under the shared name */
    private function awards(int $year = self::YEAR): array
    {
        $name = self::NAME;
        $stmt = $this->db->prepare('SELECT award, pid FROM ibl_awards WHERE year = ? AND name = ? ORDER BY award, pid');
        self::assertNotFalse($stmt);
        $stmt->bind_param('is', $year, $name);
        $stmt->execute();
        $result = $stmt->get_result();
        self::assertNotFalse($result);
        $rows = [];
        while (($row = $result->fetch_row()) !== null) {
            self::assertIsString($row[0]);
            self::assertTrue($row[1] === null || is_int($row[1]));
            $rows[] = [$row[0], $row[1]];
        }
        $stmt->close();

        return $rows;
    }
}
