<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration\UpdateAllTheThings;

use BulkImport\Contracts\ArchiveExtractorInterface;
use BulkImport\Contracts\BackupArchiveLocatorInterface;
use JsbParser\AwaFileParser;
use JsbParser\CarFileParser;
use JsbParser\JsbImportRepository;
use JsbParser\JsbImportService;
use JsbParser\PlayerIdResolver;
use JsbParser\RetFileParser;
use PHPUnit\Framework\Attributes\Group;
use Tests\DatabaseIntegration\DatabaseTestCase;
use Updater\Contracts\JsbSourceResolverInterface;
use Updater\JsbSourceResolver;
use Updater\SourceProvenance;
use Updater\Steps\PriorSeasonEndOfSeasonImportStep;

/**
 * Database coverage for PriorSeasonEndOfSeasonImportStep against the real
 * repository, service and tables.
 */
#[Group('database')]
class PriorSeasonEndOfSeasonImportTest extends DatabaseTestCase
{
    private const HIS_LINE = 'Celtics (24-58) (%d)';
    private const PRIOR_YEAR = 2095;
    private const EMPTY_RET_DATA = "0\r\n\r\n0\r\n";
    private const JSB_PID = 200000301;
    private const RET_DATA = "Prior Ret 200000301\n";

    private JsbImportRepository $repo;
    private JsbImportService $service;
    private string $tempDir = '';

    protected function setUp(): void
    {
        parent::setUp();

        $this->repo = new JsbImportRepository($this->db);
        $resolver = new PlayerIdResolver($this->db);
        $this->service = new JsbImportService($this->repo, $resolver);
    }

    protected function tearDown(): void
    {
        if ($this->tempDir !== '' && is_dir($this->tempDir)) {
            $files = glob($this->tempDir . '/*');
            foreach ($files === false ? [] : $files as $file) {
                unlink($file);
            }
            rmdir($this->tempDir);
        }

        parent::tearDown();
    }

    public function testPriorSeasonImportWritesRetireesForPriorYearAndFlagsPlayer(): void
    {
        $this->insertTestPlayer(self::JSB_PID, 'Prior Ret');
        $this->insertChampion(self::PRIOR_YEAR);

        $result = $this->buildStep($this->archiveResolver())->execute();

        self::assertTrue($result->success);
        self::assertSame(1, $this->countRetiredRows(self::JSB_PID, self::PRIOR_YEAR));
        self::assertSame(1, $this->fetchRetiredFlag(self::JSB_PID));
    }

    /**
     * A save made before the prior season closed lists the season before's
     * retirees, so nothing is written.
     */
    public function testPreCloseArchiveWritesNoRetireesForPriorYear(): void
    {
        $this->insertTestPlayer(self::JSB_PID, 'Prior Ret');
        $this->insertChampion(self::PRIOR_YEAR);

        $result = $this->buildStep($this->archiveResolver([
            'ret' => self::RET_DATA,
            'his' => self::hisEndingAt(self::PRIOR_YEAR - 1),
        ]))->execute();

        self::assertTrue($result->success);
        self::assertSame(0, $this->countRetiredRows(self::JSB_PID, self::PRIOR_YEAR));
        self::assertSame(0, $this->fetchRetiredFlag(self::JSB_PID));
    }

    /**
     * The archive only holds .ret, so later runs keep retrying the other files
     * but never re-import the retirees.
     */
    public function testSecondRunDoesNotReimportRetireesButRetriesMissingFiles(): void
    {
        $this->insertTestPlayer(self::JSB_PID, 'Prior Ret');
        $this->insertChampion(self::PRIOR_YEAR);

        $first = $this->buildStep($this->archiveResolver())->execute();
        self::assertCount(1, self::retMessages($first->messages));

        $second = $this->buildStep($this->archiveResolver())->execute();

        self::assertFalse($second->skipped);
        self::assertSame([], self::retMessages($second->messages));
        self::assertContains('AWA: not found in the 2095 archive, will retry next run', $second->messages);
        self::assertSame(1, $this->countRetiredRows(self::JSB_PID, self::PRIOR_YEAR));
    }

    /**
     * The draft, Hall of Fame and award rows are already stored, so the first
     * run imports only the retirees. The second run finds all four files done
     * through the real per-table checks and skips.
     */
    public function testSecondRunSkipsOnceRetireesExistForPriorYear(): void
    {
        $this->insertTestPlayer(self::JSB_PID, 'Prior Ret');
        $this->insertChampion(self::PRIOR_YEAR);
        $this->repo->upsertDraftResult([
            'draft_year' => 2094,
            'round' => 1,
            'pick' => 1,
            'team_name' => 'Prior Team',
            'pos' => 'PG',
            'player_name' => 'Prior Pick',
            'pid' => null,
        ]);
        $this->repo->upsertHofInductee([
            'jsb_pid' => 200000302,
            'player_name' => 'Prior Inductee',
            'pos' => 'C',
            'induction_year' => 2094,
            'pid' => null,
        ]);
        $this->repo->upsertAward(self::PRIOR_YEAR, 'Scoring Leader (1st)', 'Prior Scorer');

        $resolver = $this->archiveResolver([
            'ret' => self::RET_DATA,
            'dra' => "***** 2094 rookie draft *****\nRound 1 Pick 1\nPrior Team: PG Prior Pick\n",
            'hof' => str_pad(" C Prior Inductee 327 2094 \r\n", 7000),
        ]);

        $first = $this->buildStep($resolver)->execute();
        self::assertFalse($first->skipped);
        self::assertCount(1, self::retMessages($first->messages));

        $second = $this->buildStep($resolver)->execute();

        self::assertTrue($second->skipped);
        self::assertSame('Prior-season imports already ran for 2095', $second->detail);
        self::assertSame(1, $this->countRetiredRows(self::JSB_PID, self::PRIOR_YEAR));
    }

    /**
     * A season with no retirees leaves ibl_jsb_retired_players empty, so the
     * table check never passes. The empty .ret must still count as done and the
     * second run must skip.
     */
    public function testZeroRetireeSeasonIsSkippedOnSecondRun(): void
    {
        $this->insertTestPlayer(self::JSB_PID, 'Prior Ret');
        $this->insertChampion(self::PRIOR_YEAR);
        $this->repo->upsertDraftResult([
            'draft_year' => 2094,
            'round' => 1,
            'pick' => 1,
            'team_name' => 'Prior Team',
            'pos' => 'PG',
            'player_name' => 'Prior Pick',
            'pid' => null,
        ]);
        $this->repo->upsertHofInductee([
            'jsb_pid' => 200000302,
            'player_name' => 'Prior Inductee',
            'pos' => 'C',
            'induction_year' => 2094,
            'pid' => null,
        ]);
        $this->repo->upsertAward(self::PRIOR_YEAR, 'Scoring Leader (1st)', 'Prior Scorer');

        $resolver = $this->archiveResolver([
            'ret' => self::EMPTY_RET_DATA,
            'dra' => "***** 2094 rookie draft *****\nRound 1 Pick 1\nPrior Team: PG Prior Pick\n",
            'hof' => str_pad(" C Prior Inductee 327 2094 \r\n", 7000),
        ]);

        self::assertSame([], RetFileParser::parse(self::EMPTY_RET_DATA));

        $first = $this->buildStep($resolver)->execute();
        $second = $this->buildStep($resolver)->execute();

        self::assertSame([], self::retMessages($first->messages));
        self::assertTrue($second->skipped);
        self::assertSame('Prior-season imports already ran for 2095', $second->detail);
        self::assertSame(0, $this->countRetiredRows(self::JSB_PID, self::PRIOR_YEAR));
    }

    public function testRealResolverDiskFallbackWritesNothing(): void
    {
        $this->insertTestPlayer(self::JSB_PID, 'Prior Ret');
        $this->insertChampion(self::PRIOR_YEAR);

        $this->tempDir = sys_get_temp_dir() . '/prior-season-eos-' . bin2hex(random_bytes(6));
        self::assertTrue(mkdir($this->tempDir));
        self::assertNotFalse(file_put_contents($this->tempDir . '/IBL5.ret', self::RET_DATA));

        $locator = self::createStub(BackupArchiveLocatorInterface::class);
        $locator->method('describeSelection')->willReturn(null);
        $extractor = self::createStub(ArchiveExtractorInterface::class);

        $resolver = new JsbSourceResolver($locator, $extractor, 'no-such-backup-dir', $this->tempDir, 'IBL5');

        $this->buildStep($resolver)->execute();

        self::assertSame(0, $this->countRetiredRows(self::JSB_PID, self::PRIOR_YEAR));
        self::assertSame(0, $this->fetchRetiredFlag(self::JSB_PID));
    }

    public function testStoredStatLeadersGetTheirPidAndNoRowIsAdded(): void
    {
        $this->insertTestPlayer(self::JSB_PID, 'Prior Ret');
        // .awa PID fields are four characters wide, so this pid stays small.
        $this->insertTestPlayer(901, 'Longname Awardwinner');
        $this->insertChampion(self::PRIOR_YEAR);
        $this->storeDraftAndHallOfFame();
        $this->insertAwardRow('Longname Awardwinner', 'Scoring Leader (1st)', self::PRIOR_YEAR);
        $this->insertAwardRow('Longname Awardwi', 'Rebounding Leader (1st)', self::PRIOR_YEAR);
        // The .awa also lists this player as assists leader, a spot with no stored row.
        $resolver = $this->archiveResolver([
            'ret' => self::RET_DATA,
            'dra' => "***** 2094 rookie draft *****\nRound 1 Pick 1\nPrior Team: PG Prior Pick\n",
            'hof' => str_pad(" C Prior Inductee 327 2094 \r\n", 7000),
            'awa' => self::awaLeaders(901, 901, 901),
            'car' => self::carWith(901, 'Longname Awardwi'),
        ]);

        $first = $this->buildStep($resolver)->execute();
        $second = $this->buildStep($resolver)->execute();

        self::assertTrue($first->success);
        self::assertSame([901, 901], $this->fetchAwardPids(self::PRIOR_YEAR));
        self::assertTrue($second->skipped);
    }

    public function testRowNobodyCanClaimIsSkippedWithoutErrorOrNewRow(): void
    {
        $this->insertTestPlayer(self::JSB_PID, 'Prior Ret');
        $this->insertTestPlayer(901, 'Longname Awardwinner');
        $this->insertChampion(self::PRIOR_YEAR);
        $this->storeDraftAndHallOfFame();
        $this->insertAwardRow('Nobody Matches', 'Scoring Leader (1st)', self::PRIOR_YEAR);
        $resolver = $this->archiveResolver([
            'ret' => self::RET_DATA,
            'dra' => "***** 2094 rookie draft *****\nRound 1 Pick 1\nPrior Team: PG Prior Pick\n",
            'hof' => str_pad(" C Prior Inductee 327 2094 \r\n", 7000),
            'awa' => self::awaLeaders(901, 0, 0),
            'car' => self::carWith(901, 'Longname Awardwi'),
        ]);

        $first = $this->buildStep($resolver)->execute();
        $second = $this->buildStep($resolver)->execute();

        self::assertTrue($first->success);
        self::assertTrue($second->success);
        self::assertTrue($second->skipped);
        self::assertSame([null], $this->fetchAwardPids(self::PRIOR_YEAR));
    }

    private function storeDraftAndHallOfFame(): void
    {
        $this->repo->upsertDraftResult([
            'draft_year' => 2094,
            'round' => 1,
            'pick' => 1,
            'team_name' => 'Prior Team',
            'pos' => 'PG',
            'player_name' => 'Prior Pick',
            'pid' => null,
        ]);
        $this->repo->upsertHofInductee([
            'jsb_pid' => 200000302,
            'player_name' => 'Prior Inductee',
            'pos' => 'C',
            'induction_year' => 2094,
            'pid' => null,
        ]);
    }

    /**
     * @return list<?int>
     */
    private function fetchAwardPids(int $year): array
    {
        $stmt = $this->db->prepare('SELECT pid FROM ibl_awards WHERE year = ?');
        self::assertNotFalse($stmt);
        $stmt->bind_param('i', $year);
        $stmt->execute();
        $result = $stmt->get_result();
        self::assertNotFalse($result);

        $pids = [];
        while ($row = $result->fetch_assoc()) {
            $pids[] = $row['pid'] === null ? null : (int) $row['pid'];
        }
        $stmt->close();

        return $pids;
    }

    /** One .awa season block for the prior year with rank-1 leaders. */
    private static function awaLeaders(int $scorePid, int $reboundPid, int $assistPid): string
    {
        $data = str_repeat(' ', 2 * AwaFileParser::BLOCK_SIZE);
        $data = substr_replace($data, (string) (self::PRIOR_YEAR - 1), 0, 4);
        foreach ([32 => $scorePid, 44 => $reboundPid, 56 => $assistPid] as $offset => $pid) {
            $data = substr_replace($data, sprintf('%4d', $pid), AwaFileParser::BLOCK_SIZE + $offset, 4);
        }

        return $data;
    }

    /** A .car file holding one player in the block that matches the pid. */
    private static function carWith(int $pid, string $name): string
    {
        $data = str_repeat(' ', ($pid + 1) * CarFileParser::BLOCK_SIZE);
        $data = substr_replace($data, sprintf('%4d', 1), 0, CarFileParser::PLAYER_COUNT_WIDTH);
        $record = sprintf('%3d%5d%-16s', 1, $pid, $name) . str_pad('2000', CarFileParser::SEASON_RECORD_SIZE);

        return substr_replace($data, $record, $pid * CarFileParser::BLOCK_SIZE, strlen($record));
    }

    /**
     * The retirees came from the prior season's archive. The current season's
     * save lists one fewer, so that player loses his row and flag.
     */
    public function testRetireeDroppedByCurrentSaveLosesRowAndFlag(): void
    {
        $dropped = 200000303;
        $this->insertTestPlayer(self::JSB_PID, 'Prior Ret');
        $this->insertTestPlayer($dropped, 'Dropped Ret');
        $this->insertChampion(self::PRIOR_YEAR);
        $archive = $this->archiveResolver(['ret' => self::RET_DATA . "Dropped Ret 200000303\n"]);

        $this->buildStep($archive)->execute();
        self::assertSame(1, $this->countRetiredRows($dropped, self::PRIOR_YEAR));
        self::assertSame(1, $this->fetchRetiredFlag($dropped));

        $result = $this->buildStep($archive, $this->archiveResolver())->execute();

        self::assertContains(
            'Removed retiree Dropped Ret (200000303) at 2095: this save no longer lists him',
            $result->messages,
        );
        self::assertSame(0, $this->countRetiredRows($dropped, self::PRIOR_YEAR));
        self::assertSame(0, $this->fetchRetiredFlag($dropped));
        self::assertSame(1, $this->countRetiredRows(self::JSB_PID, self::PRIOR_YEAR));
        self::assertSame(1, $this->fetchRetiredFlag(self::JSB_PID));
    }

    /**
     * Uses real affected-row counts: a renamed retiree and a flag-only write are
     * reported, and a rerun that writes nothing is not.
     */
    public function testCurrentSaveRereadReportsOnlyRealWrites(): void
    {
        $this->insertTestPlayer(self::JSB_PID, 'Prior Ret');
        $this->insertChampion(self::PRIOR_YEAR);
        $archive = $this->archiveResolver();
        $retLines = static fn (array $messages): array => array_values(array_filter(
            $messages,
            static fn (mixed $message): bool => is_string($message) && str_starts_with($message, 'RET: '),
        ));

        $this->buildStep($archive)->execute();

        self::assertSame([], $retLines($this->buildStep($archive, $archive)->execute()->messages));

        $renamed = $this->archiveResolver(['ret' => str_replace('Prior Ret', 'Renamed Ret', self::RET_DATA)]);
        self::assertSame(['RET: 1 updated'], $retLines($this->buildStep($archive, $renamed)->execute()->messages));
        self::assertSame([], $retLines($this->buildStep($archive, $renamed)->execute()->messages));

        $this->db->query('UPDATE `ibl_plr` SET `retired` = 0 WHERE `pid` = ' . self::JSB_PID);
        self::assertSame(['RET: 1 updated'], $retLines($this->buildStep($archive, $renamed)->execute()->messages));
        self::assertSame(1, $this->fetchRetiredFlag(self::JSB_PID));
    }

    /**
     * @param list<string> $messages
     * @return list<string>
     */
    private static function retMessages(array $messages): array
    {
        return array_values(array_filter(
            $messages,
            static fn (string $message): bool => str_starts_with($message, 'RET:'),
        ));
    }

    private function buildStep(
        JsbSourceResolverInterface $resolver,
        ?JsbSourceResolverInterface $currentResolver = null,
    ): PriorSeasonEndOfSeasonImportStep {
        return new PriorSeasonEndOfSeasonImportStep(
            $this->repo,
            $this->service,
            self::PRIOR_YEAR,
            $resolver,
            $currentResolver ?? $this->archiveResolver([]),
        );
    }

    /**
     * Archive resolver that serves each extension's contents; a missing key
     * means the file is not in the archive.
     *
     * @param array<string, string> $files
     */
    private function archiveResolver(array $files = ['ret' => self::RET_DATA]): JsbSourceResolverInterface
    {
        $files += ['his' => self::hisEndingAt(self::PRIOR_YEAR)];
        $resolver = self::createStub(JsbSourceResolverInterface::class);
        $resolver->method('getContents')->willReturnCallback(
            static fn (string $extension): ?string => $files[$extension] ?? null
        );
        $resolver->method('describeLastSource')->willReturn(new SourceProvenance(
            kind: SourceProvenance::KIND_ARCHIVE,
            name: 'IBL5-2094-95.zip',
            declaredSeasonEndingYear: self::PRIOR_YEAR,
        ));

        return $resolver;
    }

    private function insertChampion(int $seasonYear): void
    {
        $stmt = $this->db->prepare(
            'INSERT INTO ibl_jsb_history (season_year, team_name, won_championship) VALUES (?, ?, ?)'
        );
        self::assertNotFalse($stmt);
        $teamName = 'Prior Champs';
        $won = 1;
        $stmt->bind_param('isi', $seasonYear, $teamName, $won);
        $stmt->execute();
        $stmt->close();
    }

    private function countRetiredRows(int $jsbPid, int $retirementYear): int
    {
        $stmt = $this->db->prepare(
            'SELECT COUNT(*) AS cnt FROM ibl_jsb_retired_players WHERE jsb_pid = ? AND retirement_year = ?'
        );
        self::assertNotFalse($stmt);
        $stmt->bind_param('ii', $jsbPid, $retirementYear);
        $stmt->execute();
        $row = $stmt->get_result()->fetch_assoc();
        $stmt->close();
        self::assertNotNull($row);

        return (int) $row['cnt'];
    }

    private function fetchRetiredFlag(int $pid): int
    {
        $stmt = $this->db->prepare('SELECT retired FROM ibl_plr WHERE pid = ?');
        self::assertNotFalse($stmt);
        $stmt->bind_param('i', $pid);
        $stmt->execute();
        $row = $stmt->get_result()->fetch_assoc();
        $stmt->close();
        self::assertNotNull($row);

        return (int) $row['retired'];
    }

    /**
     * One .his team line per ending year. JSB stores the beginning year.
     */
    private static function hisEndingAt(int ...$endingYears): string
    {
        return implode("\r\n", array_map(
            static fn (int $year): string => sprintf(self::HIS_LINE, $year - 1),
            $endingYears,
        ));
    }
}
