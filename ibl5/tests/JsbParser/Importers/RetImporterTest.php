<?php

declare(strict_types=1);

namespace Tests\JsbParser\Importers;

use JsbParser\Contracts\JsbImportRepositoryInterface;
use JsbParser\Importers\RetImporter;
use PHPUnit\Framework\TestCase;

/**
 * @covers \JsbParser\Importers\RetImporter
 */
final class RetImporterTest extends TestCase
{
    /** @var list<array{jsb_pid: int, retirement_year: int, player_name: string, pid: int|null}> */
    private array $upserts = [];

    /** @var list<int> */
    private array $marked = [];

    /** @var list<int> */
    private array $nameLookups = [];

    /** @var array<int, string> */
    private array $stored = [];

    /** @var list<array{int, int}> */
    private array $removals = [];

    private ?\RuntimeException $removeThrows = null;

    /** Affected rows markPlayerRetired() reports: 1 = flag flipped, 0 = already retired. */
    private int $flagFlips = 1;

    /**
     * Build a synthetic .ret file from structured data.
     *
     * @param list<array{name: string, pid: int}> $entries
     * @param int $totalSlots Total padded slots (default 40)
     */
    private function buildRetFile(array $entries, int $totalSlots = 40): string
    {
        $content = '';
        foreach ($entries as $entry) {
            $content .= "{$entry['name']} {$entry['pid']}\r\n";
        }
        // Pad remaining slots with " 0"
        $remaining = $totalSlots - count($entries);
        for ($i = 0; $i < $remaining; $i++) {
            $content .= " 0\r\n";
        }
        // Trailing whitespace
        $content .= str_repeat(' ', 60) . "\r\n";
        return $content;
    }

    /**
     * @param array<int, string> $known         jsb_pid => player name for getPlayerName()
     * @param list<int>          $upsertReturns affected-row values consumed in call order (last value repeats)
     */
    private function repository(
        array $known,
        array $upsertReturns = [1],
        ?\RuntimeException $upsertThrows = null,
        ?\RuntimeException $markThrows = null,
    ): JsbImportRepositoryInterface {
        $repo = self::createStub(JsbImportRepositoryInterface::class);
        $repo->method('getPlayerName')->willReturnCallback(function (int $jsbPid) use ($known): ?string {
            $this->nameLookups[] = $jsbPid;
            return $known[$jsbPid] ?? null;
        });
        $repo->method('upsertRetiredPlayer')->willReturnCallback(
            function (array $record) use (&$upsertReturns, $upsertThrows): int {
                /** @var array{jsb_pid: int, retirement_year: int, player_name: string, pid: int|null} $record */
                $this->upserts[] = $record;
                if ($upsertThrows !== null) {
                    throw $upsertThrows;
                }
                return count($upsertReturns) > 1 ? (int) array_shift($upsertReturns) : $upsertReturns[0];
            }
        );
        $repo->method('markPlayerRetired')->willReturnCallback(
            function (int $pid) use ($markThrows): int {
                $this->marked[] = $pid;
                if ($markThrows !== null) {
                    throw $markThrows;
                }
                return $this->flagFlips;
            }
        );
        $repo->method('getRetiredPlayersForYear')->willReturnCallback(fn (): array => $this->stored);
        $repo->method('removeRetiredPlayer')->willReturnCallback(
            function (int $jsbPid, int $year): int {
                $this->removals[] = [$jsbPid, $year];
                if ($this->removeThrows !== null) {
                    throw $this->removeThrows;
                }
                return 1;
            }
        );
        return $repo;
    }

    /**
     * Pins the unknown-player ternary in `RetImporter::import`: no name match means `pid` stays null.
     */
    public function testUnknownPlayerUpsertsWithNullPidAndSkipsMarkPlayerRetired(): void
    {
        $repo = $this->repository([]);
        $data = $this->buildRetFile([['name' => 'Unknown Retiree', 'pid' => 202]]);

        $result = (new RetImporter($repo))->import($data, 2031);

        $this->assertSame(
            [['jsb_pid' => 202, 'retirement_year' => 2031, 'player_name' => 'Unknown Retiree', 'pid' => null]],
            $this->upserts
        );
        $this->assertSame([], $this->marked);
        $this->assertSame(1, $result->inserted);
        $this->assertSame(0, $result->errors);
    }

    /**
     * A known jsb_pid calls `markPlayerRetired(101)` exactly once.
     */
    public function testKnownPlayerUpsertsWithPidAndMarksPlayerRetired(): void
    {
        $repo = $this->repository([101 => 'Known Retiree']);
        $data = $this->buildRetFile([['name' => 'Known Retiree', 'pid' => 101]]);

        $result = (new RetImporter($repo))->import($data, 2031);

        $this->assertCount(1, $this->upserts);
        $this->assertSame(101, $this->upserts[0]['pid']);
        $this->assertSame(101, $this->upserts[0]['jsb_pid']);
        $this->assertSame([101], $this->marked);
        $this->assertSame(1, $result->inserted);
        $this->assertSame(0, $result->errors);
    }

    public function testUpsertFailureAddsErrorAndStillMarksPlayerRetired(): void
    {
        $repo = $this->repository([101 => 'Known Retiree'], [1], new \RuntimeException('db down'));
        $data = $this->buildRetFile([['name' => 'Known Retiree', 'pid' => 101]]);

        $result = (new RetImporter($repo))->import($data, 2031);

        $this->assertSame(1, $result->errors);
        $this->assertSame('ERROR: Retired player upsert failed for Known Retiree: db down', $result->messages[0]);
        $this->assertSame(0, $result->inserted);
        $this->assertSame(1, $result->updated, 'the flag was still written');
        $this->assertSame([101], $this->marked);
    }

    public function testUpsertFailureWithNoFlagWriteCountsNoUpdate(): void
    {
        $repo = $this->repository([], [1], new \RuntimeException('db down'));
        $data = $this->buildRetFile([['name' => 'Unknown Retiree', 'pid' => 202]]);

        $result = (new RetImporter($repo))->import($data, 2031);

        $this->assertSame([], $this->marked);
        $this->assertSame(1, $result->errors);
        $this->assertSame(0, $result->inserted);
        $this->assertSame(0, $result->updated);
    }

    public function testMarkPlayerRetiredFailureAddsError(): void
    {
        $repo = $this->repository([101 => 'Known Retiree'], [1], null, new \RuntimeException('flag boom'));
        $data = $this->buildRetFile([['name' => 'Known Retiree', 'pid' => 101]]);

        $result = (new RetImporter($repo))->import($data, 2031);

        $this->assertSame(1, $result->errors);
        $this->assertSame('ERROR: Retired flag update failed for Known Retiree: flag boom', $result->messages[0]);
        $this->assertSame(1, $result->inserted);
    }

    /**
     * Padding lines are not entries, so no `getPlayerName(0)` lookup happens.
     */
    public function testPaddingOnlyInputMakesNoRepositoryCalls(): void
    {
        $repo = $this->repository([101 => 'Known Retiree']);

        $result = (new RetImporter($repo))->import($this->buildRetFile([]), 2031);

        $this->assertSame([], $this->nameLookups);
        $this->assertSame([], $this->upserts);
        $this->assertSame([], $this->marked);
        $this->assertSame(0, $result->inserted);
        $this->assertSame(0, $result->updated);
        $this->assertSame(0, $result->skipped);
        $this->assertSame(0, $result->errors);
    }

    public function testRecordUpsertCountsInsertAndUpdate(): void
    {
        $repo = $this->repository([101 => 'Known Retiree'], [1, 2]);
        $data = $this->buildRetFile([
            ['name' => 'Known Retiree', 'pid' => 101],
            ['name' => 'Unknown Retiree', 'pid' => 202],
        ]);

        $result = (new RetImporter($repo))->import($data, 2031);

        $this->assertSame(1, $result->inserted);
        $this->assertSame(1, $result->updated);
    }

    #[\PHPUnit\Framework\Attributes\DataProvider('realWriteProvider')]
    public function testCountsOnlyRealWrites(int $upsertRows, int $flagRows, string $summary): void
    {
        $this->flagFlips = $flagRows;
        $repo = $this->repository([101 => 'Known Retiree'], [$upsertRows]);

        $result = (new RetImporter($repo))->import(
            $this->buildRetFile([['name' => 'Known Retiree', 'pid' => 101]]),
            2031,
        );

        $this->assertSame([101], $this->marked);
        $this->assertSame($summary, $result->summary());
    }

    /** @return array<string, array{int, int, string}> */
    public static function realWriteProvider(): array
    {
        return [
            'new row and flag count one player once' => [1, 1, '1 inserted'],
            'changed row' => [2, 0, '1 updated'],
            'flag only' => [0, 1, '1 updated'],
            'changed row and flag count one player once' => [2, 1, '1 updated'],
            'nothing written' => [0, 0, 'No changes'],
        ];
    }

    public function testImportFileReturnsErrorForMissingFile(): void
    {
        $repo = $this->repository([101 => 'Known Retiree']);
        $path = sys_get_temp_dir() . '/ret-missing-' . uniqid('', true) . '.ret';

        $result = (new RetImporter($repo))->importFile($path, 2031);

        $this->assertSame(1, $result->errors);
        $this->assertSame('ERROR: RET file not found: ' . $path, $result->messages[0]);
        $this->assertSame([], $this->upserts);
    }

    public function testImportFileReadsTempFileAndImportsEntries(): void
    {
        $repo = $this->repository([101 => 'Known Retiree']);
        $path = tempnam(sys_get_temp_dir(), 'ret');
        $this->assertIsString($path);
        file_put_contents($path, $this->buildRetFile([['name' => 'Known Retiree', 'pid' => 101]]));

        try {
            $result = (new RetImporter($repo))->importFile($path, 2031);
        } finally {
            unlink($path);
        }

        $this->assertSame(1, $result->inserted);
        $this->assertSame(2031, $this->upserts[0]['retirement_year']);
        $this->assertSame([101], $this->marked);
    }

    public function testImportSkipsKnownFalseRetirementPair(): void
    {
        $repository = $this->createMock(\JsbParser\Contracts\JsbImportRepositoryInterface::class);
        $repository->method('getPlayerName')->willReturn('Danny Granger');
        $repository->expects(self::never())->method('upsertRetiredPlayer');
        $repository->expects(self::never())->method('markPlayerRetired');

        $result = (new \JsbParser\Importers\RetImporter($repository))->import("Danny Granger 5645\r\n", 2007);

        self::assertSame(1, $result->skipped);
        self::assertSame(0, $result->inserted);
        self::assertSame(0, $result->errors);
        self::assertCount(1, $result->messages);
        self::assertStringStartsWith('Skipped retiree Danny Granger (5645) at 2007: ', $result->messages[0]);
    }

    public function testImportKeepsOtherRetireesOfTheSameSave(): void
    {
        $repository = $this->createMock(\JsbParser\Contracts\JsbImportRepositoryInterface::class);
        $repository->method('getPlayerName')->willReturn('Known Player');
        $repository->expects(self::once())->method('upsertRetiredPlayer')
            ->with([
                'jsb_pid' => 327,
                'retirement_year' => 2007,
                'player_name' => 'Arvydas Sabonis',
                'pid' => 327,
            ])
            ->willReturn(1);
        $repository->expects(self::once())->method('markPlayerRetired')->with(327)->willReturn(1);

        $result = (new \JsbParser\Importers\RetImporter($repository))
            ->import("Danny Granger 5645\r\nArvydas Sabonis 327\r\n", 2007);

        self::assertSame(1, $result->inserted);
        self::assertSame(1, $result->skipped);
    }

    public function testImportKeepsKnownFalsePlayerAtLaterSeason(): void
    {
        $repository = $this->createMock(\JsbParser\Contracts\JsbImportRepositoryInterface::class);
        $repository->method('getPlayerName')->willReturn('Danny Granger');
        $repository->expects(self::once())->method('upsertRetiredPlayer')
            ->with([
                'jsb_pid' => 5645,
                'retirement_year' => 2008,
                'player_name' => 'Danny Granger',
                'pid' => 5645,
            ])
            ->willReturn(1);
        $repository->expects(self::once())->method('markPlayerRetired')->with(5645)->willReturn(1);

        $result = (new \JsbParser\Importers\RetImporter($repository))->import("Danny Granger 5645\r\n", 2008);

        self::assertSame(1, $result->inserted);
        self::assertSame(0, $result->skipped);
        self::assertSame([], $result->messages);
    }

    public function testDroppedRetireeIsRemoved(): void
    {
        $this->stored = [101 => 'First Retiree', 202 => 'Second Retiree', 303 => 'Dropped Retiree'];
        $repo = $this->repository([]);
        $data = $this->buildRetFile([
            ['name' => 'First Retiree', 'pid' => 101],
            ['name' => 'Second Retiree', 'pid' => 202],
        ]);

        $result = (new RetImporter($repo))->import($data, 2031);

        $this->assertSame([[303, 2031]], $this->removals);
        $this->assertSame(1, $result->removed);
        $this->assertSame(0, $result->errors);
        $this->assertSame(
            ['Removed retiree Dropped Retiree (303) at 2031: this save no longer lists him'],
            $result->messages
        );
    }

    public function testUnchangedListRemovesNobody(): void
    {
        $this->stored = [101 => 'First Retiree', 202 => 'Second Retiree'];
        $repo = $this->repository([]);
        $data = $this->buildRetFile([
            ['name' => 'First Retiree', 'pid' => 101],
            ['name' => 'Second Retiree', 'pid' => 202],
        ]);

        $result = (new RetImporter($repo))->import($data, 2031);

        $this->assertSame([], $this->removals);
        $this->assertSame([], $result->messages);
        $this->assertSame(0, $result->removed);
    }

    public function testExactlyHalfDroppedIsRemoved(): void
    {
        $this->stored = [101 => 'First Retiree', 202 => 'Dropped Retiree'];
        $repo = $this->repository([]);
        $data = $this->buildRetFile([['name' => 'First Retiree', 'pid' => 101]]);

        $result = (new RetImporter($repo))->import($data, 2031);

        $this->assertSame([[202, 2031]], $this->removals);
        $this->assertSame(0, $result->errors);
    }

    public function testMoreThanHalfDroppedRefusesFile(): void
    {
        $this->stored = [101 => 'First Retiree', 202 => 'Second Retiree', 303 => 'Third Retiree'];
        $repo = $this->repository([101 => 'First Retiree']);
        $data = $this->buildRetFile([
            ['name' => 'First Retiree', 'pid' => 101],
            ['name' => 'New Retiree', 'pid' => 404],
        ]);

        $result = (new RetImporter($repo))->import($data, 2031);

        $this->assertSame(1, $result->errors);
        $this->assertSame([], $this->upserts);
        $this->assertSame([], $this->marked);
        $this->assertSame([], $this->removals);
        $this->assertSame(
            ['ERROR: RET for 2031 refused: it lacks 2 of the 3 stored retirees, so it looks truncated or from another season. Nothing was changed.'],
            $result->messages
        );
    }

    public function testLoneStoredRetireeCanBeReplaced(): void
    {
        $this->stored = [101 => 'Old Retiree'];
        $repo = $this->repository([]);
        $data = $this->buildRetFile([['name' => 'New Retiree', 'pid' => 202]]);

        $result = (new RetImporter($repo))->import($data, 2031);

        $this->assertSame(0, $result->errors);
        $this->assertSame([202], array_column($this->upserts, 'jsb_pid'));
        $this->assertSame([[101, 2031]], $this->removals);
    }

    public function testBothOfTwoStoredRetireesDroppedRefusesFile(): void
    {
        $this->stored = [101 => 'First Retiree', 202 => 'Second Retiree'];
        $repo = $this->repository([]);
        $data = $this->buildRetFile([['name' => 'New Retiree', 'pid' => 404]]);

        $result = (new RetImporter($repo))->import($data, 2031);

        $this->assertSame(1, $result->errors);
        $this->assertSame([], $this->upserts);
        $this->assertSame([], $this->removals);
    }

    public function testEmptyFileWithStoredRetireesIsRefused(): void
    {
        $this->stored = [101 => 'First Retiree'];
        $repo = $this->repository([]);

        $result = (new RetImporter($repo))->import($this->buildRetFile([]), 2031);

        $this->assertSame(1, $result->errors);
        $this->assertSame([], $this->removals);
    }

    public function testRemovalFailureAddsError(): void
    {
        $this->stored = [101 => 'First Retiree', 303 => 'Dropped Retiree'];
        $this->removeThrows = new \RuntimeException('delete boom');
        $repo = $this->repository([]);
        $data = $this->buildRetFile([['name' => 'First Retiree', 'pid' => 101]]);

        $result = (new RetImporter($repo))->import($data, 2031);

        $this->assertSame(1, $result->errors);
        $this->assertSame(0, $result->removed);
        $this->assertSame(
            ['ERROR: Retired player removal failed for Dropped Retiree: delete boom'],
            $result->messages
        );
    }

    public function testSummaryAndMergeCarryRemovedCount(): void
    {
        $other = new \JsbParser\JsbImportResult();
        $other->addRemoved();
        $result = new \JsbParser\JsbImportResult();

        $result->merge($other);

        $this->assertSame(1, $result->removed);
        $this->assertSame('1 removed', $result->summary());
    }

    public function testRemovedCountsAddUpAcrossCallsAndMerges(): void
    {
        $result = new \JsbParser\JsbImportResult();
        $result->addRemoved();
        $result->addRemoved(2);
        $this->assertSame(3, $result->removed);

        $other = new \JsbParser\JsbImportResult();
        $other->addRemoved(4);
        $result->merge($other);

        $this->assertSame(7, $result->removed);
    }
}
