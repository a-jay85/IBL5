<?php

declare(strict_types=1);

namespace Tests\PlrParser;

use PHPUnit\Framework\TestCase;
use PlrParser\PlrFileWriter;
use PlrParser\PlrRelocationResult;
use PlrParser\PlrTradeRelocator;

/**
 * @covers \PlrParser\PlrTradeRelocator
 */
class PlrTradeRelocatorTest extends TestCase
{
    private static function ordinalAt(string $line): int
    {
        return (int) trim(substr($line, 0, 4));
    }

    private static function pidAt(string $line): int
    {
        return (int) trim(substr($line, 38, 6));
    }

    public function testMovesInAscendingSourceOrdinalToFirstEmptySlot(): void
    {
        // Team 2 block = ordinals 31..60. Slots 31-33 filled, 34 and 35 empty.
        $lines = JsbExportFixtures::lines(2, [
            5 => ['pid' => 105, 'teamid' => 1],
            2 => ['pid' => 102, 'teamid' => 1],
            31 => ['pid' => 201, 'teamid' => 2],
            32 => ['pid' => 202, 'teamid' => 2],
            33 => ['pid' => 203, 'teamid' => 2],
        ]);

        $result = (new PlrTradeRelocator())->relocate($lines, [102 => 2, 105 => 2, 201 => 2]);

        self::assertSame(102, self::pidAt($result->lines[34]));
        self::assertSame(105, self::pidAt($result->lines[35]));
        self::assertSame(
            [[102, 2, 34], [105, 5, 35]],
            array_map(static fn (array $m): array => [$m['pid'], $m['oldOrdinal'], $m['newOrdinal']], $result->moves),
        );
        self::assertSame([], $result->warnings);
    }

    public function testVacatedSlotReceivesEmptyLineBytesWithVacatedOrdinal(): void
    {
        $lines = JsbExportFixtures::lines(2, [
            7 => ['pid' => 107, 'teamid' => 1],
            31 => ['pid' => 201, 'teamid' => 2],
        ]);
        $emptyTarget = $lines[32];

        $result = (new PlrTradeRelocator())->relocate($lines, [107 => 2]);

        $expected = substr_replace($emptyTarget, '   7', 0, 4);
        self::assertSame($expected, $result->lines[7]);
        self::assertSame(0, self::pidAt($result->lines[7]));
        self::assertCount(count($lines), $result->lines);
        self::assertSame(strlen(implode("\r\n", $lines)), strlen(implode("\r\n", $result->lines)));
    }

    public function testMovedRecordGetsTargetOrdinalAndTeamFields(): void
    {
        $lines = JsbExportFixtures::lines(2, [
            4 => ['pid' => 104, 'teamid' => 1, 'name' => 'Mover One', 'prev' => -1],
            31 => ['pid' => 201, 'teamid' => 2],
        ]);

        $result = (new PlrTradeRelocator())->relocate($lines, [104 => 2]);
        $moved = $result->lines[32];

        self::assertSame(32, self::ordinalAt($moved));
        self::assertSame(104, self::pidAt($moved));
        self::assertSame(2, PlrFileWriter::readField($moved, 'teamid'));
        self::assertSame(2, PlrFileWriter::readField($moved, 'contractOwnedBy'));
        self::assertSame(1, PlrFileWriter::readField($moved, 'currentTeamIndex'));
        self::assertSame(-1, PlrFileWriter::readField($moved, 'previousTeamIndex'));
        self::assertSame(substr($lines[4], 4, 34), substr($moved, 4, 34));
        self::assertSame(
            [['pid' => 104, 'name' => 'Mover One', 'oldOrdinal' => 4, 'newOrdinal' => 32, 'oldTid' => 1, 'newTid' => 2]],
            $result->moves,
        );
    }

    public function testFullTargetBlockLeavesRecordInPlaceWithWarning(): void
    {
        $players = [3 => ['pid' => 103, 'teamid' => 1]];
        for ($ordinal = 31; $ordinal <= 60; $ordinal++) {
            $players[$ordinal] = ['pid' => 1000 + $ordinal, 'teamid' => 2];
        }
        $lines = JsbExportFixtures::lines(2, $players);

        $result = (new PlrTradeRelocator())->relocate($lines, [103 => 2]);

        self::assertSame($lines, $result->lines);
        self::assertSame([], $result->moves);
        self::assertSame(
            ['WARNING: no empty slot in team 2 block for pid 103; teamid written in place'],
            $result->warnings,
        );
    }

    public function testFreeAgentAndOutOfRangeTeamsAreNotRelocated(): void
    {
        $lines = JsbExportFixtures::lines(2, [
            1 => ['pid' => 101, 'teamid' => 1],
            2 => ['pid' => 102, 'teamid' => 1],
            3 => ['pid' => 103, 'teamid' => 0],
        ]);

        $result = (new PlrTradeRelocator())->relocate($lines, [101 => 0, 102 => 33, 103 => 2]);

        self::assertSame($lines, $result->lines);
        self::assertSame([], $result->moves);
        self::assertSame([], $result->warnings);
    }

    /**
     * @param array<int, array{pid: int, teamid: int, name?: string}> $players
     * @return array<int, array{pid: int, teamid: int, name?: string}>
     */
    private static function fillTeamTwo(array $players, int ...$emptyOrdinals): array
    {
        for ($ordinal = 31; $ordinal <= 60; $ordinal++) {
            if (!in_array($ordinal, $emptyOrdinals, true)) {
                $players[$ordinal] = ['pid' => 1000 + $ordinal, 'teamid' => 2];
            }
        }

        return $players;
    }

    /**
     * @return list<array{0: int, 1: int, 2: int}>
     */
    private static function moveSummary(PlrRelocationResult $result): array
    {
        return array_map(static fn (array $m): array => [$m['pid'], $m['oldOrdinal'], $m['newOrdinal']], $result->moves);
    }

    public function testFullTargetBlockDoesNotStopLaterCandidates(): void
    {
        $players = self::fillTeamTwo([3 => ['pid' => 103, 'teamid' => 1], 70 => ['pid' => 370, 'teamid' => 3]]);
        $lines = JsbExportFixtures::lines(3, $players);

        $result = (new PlrTradeRelocator())->relocate($lines, [103 => 2, 370 => 1]);

        self::assertSame([[370, 70, 1]], self::moveSummary($result));
        self::assertCount(1, $result->warnings);
    }

    public function testTradesBetweenFirstAndLastTeams(): void
    {
        $lines = JsbExportFixtures::lines(32, [
            1 => ['pid' => 101, 'teamid' => 1],
            931 => ['pid' => 3201, 'teamid' => 32],
        ]);

        $result = (new PlrTradeRelocator())->relocate($lines, [101 => 32, 3201 => 1]);

        self::assertSame([[101, 1, 932], [3201, 931, 1]], self::moveSummary($result));
    }

    public function testRecordAtLastPlayerOrdinalIsRelocated(): void
    {
        $lines = JsbExportFixtures::lines(48, [1440 => ['pid' => 144, 'teamid' => 1]]);

        $result = (new PlrTradeRelocator())->relocate($lines, [144 => 2]);

        self::assertSame([[144, 1440, 31]], self::moveSummary($result));
    }

    public function testRecordBeyondLastPlayerOrdinalIsIgnored(): void
    {
        $lines = JsbExportFixtures::lines(49, [1450 => ['pid' => 145, 'teamid' => 1]]);

        $result = (new PlrTradeRelocator())->relocate($lines, [145 => 2]);

        self::assertSame($lines, $result->lines);
        self::assertSame([], $result->moves);
    }

    public function testDuplicateOrdinalKeepsFirstLine(): void
    {
        $lines = JsbExportFixtures::lines(2, [5 => ['pid' => 105, 'teamid' => 1]]);
        $lines[6] = JsbExportFixtures::record(5, 106, 1);

        $result = (new PlrTradeRelocator())->relocate($lines, [105 => 2, 106 => 2]);

        self::assertSame([[105, 5, 31]], self::moveSummary($result));
    }

    public function testEmptySlotLineWithTeamidIsNotRelocated(): void
    {
        $lines = JsbExportFixtures::lines(2, []);
        $lines[5] = substr_replace($lines[5], ' 1', 44, 2);

        $result = (new PlrTradeRelocator())->relocate($lines, [0 => 2]);

        self::assertSame($lines, $result->lines);
        self::assertSame([], $result->moves);
    }

    public function testOnlyLastSlotOfTargetBlockEmpty(): void
    {
        $lines = JsbExportFixtures::lines(2, self::fillTeamTwo([3 => ['pid' => 103, 'teamid' => 1]], 60));

        $result = (new PlrTradeRelocator())->relocate($lines, [103 => 2]);

        self::assertSame([[103, 3, 60]], self::moveSummary($result));
    }

    public function testMissingOrdinalInTargetBlockIsSkipped(): void
    {
        $lines = JsbExportFixtures::lines(2, self::fillTeamTwo([3 => ['pid' => 103, 'teamid' => 1]], 32, 33));
        $lines[32] = '';

        $result = (new PlrTradeRelocator())->relocate($lines, [103 => 2]);

        self::assertSame([[103, 3, 33]], self::moveSummary($result));
    }

    public function testCandidatesMoveInOrdinalOrderEvenWhenFileOrderDiffers(): void
    {
        $lines = JsbExportFixtures::lines(2, self::fillTeamTwo([
            2 => ['pid' => 102, 'teamid' => 1],
            5 => ['pid' => 105, 'teamid' => 1],
        ], 60));
        [$lines[2], $lines[5]] = [$lines[5], $lines[2]];

        $result = (new PlrTradeRelocator())->relocate($lines, [102 => 2, 105 => 2]);

        self::assertSame([[102, 2, 60]], self::moveSummary($result));
    }

    public function testNameStartingWithDigitDoesNotChangeOrdinal(): void
    {
        $lines = JsbExportFixtures::lines(2, [5 => ['pid' => 105, 'teamid' => 1, 'name' => '9 Lives']]);

        $result = (new PlrTradeRelocator())->relocate($lines, [105 => 2]);

        self::assertSame([[105, 5, 31]], self::moveSummary($result));
        self::assertSame(5, PlrTradeRelocator::readOrdinal($result->lines[5]));
    }

    public function testFreeAgentSigningMovesIntoTeamBlockWhenEnabled(): void
    {
        // Team 5 block = ordinals 121..150. Slots 121-122 filled, 123 is the first empty one.
        $lines = JsbExportFixtures::lines(33, [
            121 => ['pid' => 501, 'teamid' => 5],
            122 => ['pid' => 502, 'teamid' => 5],
            965 => ['pid' => 105, 'teamid' => 0],
        ]);

        $result = (new PlrTradeRelocator(true))->relocate($lines, [105 => 5, 501 => 5, 502 => 5]);

        self::assertSame([[105, 965, 123]], self::moveSummary($result));
        self::assertSame(105, self::pidAt($result->lines[123]));
        self::assertSame(5, PlrFileWriter::readField($result->lines[123], 'teamid'));
        self::assertSame(0, self::pidAt($result->lines[965]));
        self::assertSame(965, self::ordinalAt($result->lines[965]));
        self::assertSame([], $result->warnings);
    }

    public function testReleasedPlayerMovesAboveOrdinal960WhenEnabled(): void
    {
        $lines = JsbExportFixtures::lines(33, [
            4 => ['pid' => 103, 'teamid' => 3],
            961 => ['pid' => 901, 'teamid' => 0],
        ]);

        $result = (new PlrTradeRelocator(true))->relocate($lines, [103 => 0, 901 => 0]);

        self::assertSame([[103, 4, 962]], self::moveSummary($result));
        self::assertSame(103, self::pidAt($result->lines[962]));
        self::assertSame(0, PlrFileWriter::readField($result->lines[962], 'teamid'));
        self::assertSame(0, self::pidAt($result->lines[4]));
    }

    public function testFreeAgentMovesIgnoredByDefault(): void
    {
        $lines = JsbExportFixtures::lines(33, [
            4 => ['pid' => 103, 'teamid' => 3],
            965 => ['pid' => 105, 'teamid' => 0],
        ]);

        $result = (new PlrTradeRelocator())->relocate($lines, [103 => 0, 105 => 5]);

        self::assertSame($lines, $result->lines);
        self::assertSame([], $result->moves);
        self::assertSame([], $result->warnings);
    }

    public function testReleasesExpiredPlayerToFirstEmptyFreeAgentSlot(): void
    {
        $lines = JsbExportFixtures::lines(33, [
            121 => ['pid' => 700, 'teamid' => 5],
            961 => ['pid' => 901, 'teamid' => 0],
        ]);

        $result = (new PlrTradeRelocator(true))->relocate($lines, [700 => 5, 901 => 0], [700 => true]);

        self::assertSame(700, self::pidAt($result->lines[962]));
        self::assertSame(962, self::ordinalAt($result->lines[962]));
        self::assertSame(5, PlrFileWriter::readField($result->lines[962], 'teamid'));
        // contractOwnedBy 5, currentTeamIndex -1, previousTeamIndex -1.
        self::assertSame(' 5-1-1', substr($result->lines[962], 331, 6));
        self::assertSame(0, self::pidAt($result->lines[121]));
        self::assertSame(121, self::ordinalAt($result->lines[121]));
        self::assertSame(901, self::pidAt($result->lines[961]));
    }

    public function testReleasedPlayerAlreadyInFreeAgentAreaIsFixedInPlace(): void
    {
        // File row sits at ordinal 1106 with teamid 0; the DB says team 13 (signed, then released).
        $lines = JsbExportFixtures::lines(48, [1106 => ['pid' => 112, 'teamid' => 0]]);

        $result = (new PlrTradeRelocator(true))->relocate($lines, [112 => 13], [112 => true]);

        self::assertSame(112, self::pidAt($result->lines[1106]));
        self::assertSame(1106, self::ordinalAt($result->lines[1106]));
        self::assertSame(13, PlrFileWriter::readField($result->lines[1106], 'teamid'));
        // contractOwnedBy 13, currentTeamIndex -1, previousTeamIndex -1.
        self::assertSame('13-1-1', substr($result->lines[1106], 331, 6));
        self::assertSame([], $result->moves);
        self::assertSame([], $result->warnings);
    }

    public function testReleasedPlayerInFreeAgentAreaIgnoredByDefault(): void
    {
        $lines = JsbExportFixtures::lines(48, [1106 => ['pid' => 112, 'teamid' => 0]]);

        $result = (new PlrTradeRelocator())->relocate($lines, [112 => 13], [112 => true]);

        self::assertSame($lines, $result->lines);
        self::assertSame([], $result->moves);
    }

    public function testSameTeamResigningMovesFreeAgentAreaRowIntoTeamBlock(): void
    {
        // Released by team 13 (file row 1106 keeps teamid 13), then signed back by team 13.
        $lines = JsbExportFixtures::lines(48, [1106 => ['pid' => 1529, 'teamid' => 13]]);

        $result = (new PlrTradeRelocator(true))->relocate($lines, [1529 => 13]);

        // Team 13 block = ordinals 361..390; 361 is the first empty slot.
        self::assertSame(1529, self::pidAt($result->lines[361]));
        self::assertSame(361, self::ordinalAt($result->lines[361]));
        self::assertSame(13, PlrFileWriter::readField($result->lines[361], 'teamid'));
        self::assertSame(12, PlrFileWriter::readField($result->lines[361], 'currentTeamIndex'));
        self::assertSame(0, self::pidAt($result->lines[1106]));
        self::assertSame(1106, self::ordinalAt($result->lines[1106]));
        self::assertCount(1, $result->moves);
    }

    public function testSameTeamResigningKeepsCheckingLaterRows(): void
    {
        $lines = JsbExportFixtures::lines(48, [
            1106 => ['pid' => 1529, 'teamid' => 13],
            1110 => ['pid' => 1530, 'teamid' => 14],
        ]);

        $result = (new PlrTradeRelocator(true))->relocate($lines, [1529 => 13, 1530 => 14]);

        self::assertSame(1529, self::pidAt($result->lines[361]));
        self::assertSame(1530, self::pidAt($result->lines[391]));
        self::assertCount(2, $result->moves);
    }

    public function testSameTeamRowAtLastTeamOrdinalStaysPut(): void
    {
        // Ordinal 960 is team 32's last slot, inside the team blocks.
        $lines = JsbExportFixtures::lines(48, [960 => ['pid' => 1529, 'teamid' => 32]]);

        $result = (new PlrTradeRelocator(true))->relocate($lines, [1529 => 32]);

        self::assertSame($lines, $result->lines);
        self::assertSame([], $result->moves);
    }

    public function testSameTeamFreeAgentAreaRowStaysPutByDefault(): void
    {
        $lines = JsbExportFixtures::lines(48, [1106 => ['pid' => 1529, 'teamid' => 13]]);

        $result = (new PlrTradeRelocator())->relocate($lines, [1529 => 13]);

        self::assertSame($lines, $result->lines);
        self::assertSame([], $result->moves);
    }

    public function testReleasedFreeAgentAreaRowWithMatchingTeamidIsByteIdentical(): void
    {
        $lines = JsbExportFixtures::lines(48, [1106 => ['pid' => 1529, 'teamid' => 13]]);

        $result = (new PlrTradeRelocator(true))->relocate($lines, [1529 => 13], [1529 => true]);

        self::assertSame($lines, $result->lines);
        self::assertSame([], $result->moves);
    }

    public function testReleaseThrowsWhenNoFreeAgentSlotIsEmpty(): void
    {
        $players = [121 => ['pid' => 700, 'teamid' => 5]];
        for ($ordinal = 961; $ordinal <= 1440; $ordinal++) {
            $players[$ordinal] = ['pid' => 10000 + $ordinal, 'teamid' => 0];
        }
        $lines = JsbExportFixtures::lines(33, $players);

        try {
            (new PlrTradeRelocator(true))->relocate($lines, [700 => 5], [700 => true]);
            self::fail('Expected a RuntimeException when every free-agent slot is full');
        } catch (\RuntimeException $e) {
            self::assertSame('No empty free-agent slot (961-1440) for pid 700; export stopped', $e->getMessage());
        }
    }

    public function testReleasedPlayerIsNotMovedBackToTeamBlock(): void
    {
        // The file has him on team 5, the DB on team 7. A release wins over the trade move.
        $lines = JsbExportFixtures::lines(33, [121 => ['pid' => 700, 'teamid' => 5]]);

        $result = (new PlrTradeRelocator(true))->relocate($lines, [700 => 7], [700 => true]);

        self::assertSame(0, self::pidAt($result->lines[121]));
        self::assertSame(700, self::pidAt($result->lines[961]));
        self::assertSame(7, PlrFileWriter::readField($result->lines[961], 'teamid'));
        for ($ordinal = 181; $ordinal <= 210; $ordinal++) {
            self::assertNotSame(700, self::pidAt($result->lines[$ordinal]), 'team 7 slot ' . $ordinal);
        }
        self::assertSame(
            ['pid' => 700, 'name' => 'Player 700', 'oldOrdinal' => 121, 'newOrdinal' => 961, 'oldTid' => 7, 'newTid' => 7],
            $result->moves[0],
        );
    }

    public function testReleaseFromLastTeamSlotMovesToFreeAgentArea(): void
    {
        $lines = JsbExportFixtures::lines(33, [960 => ['pid' => 700, 'teamid' => 32]]);

        $result = (new PlrTradeRelocator(true))->relocate($lines, [700 => 32], [700 => true]);

        self::assertSame(0, self::pidAt($result->lines[960]));
        self::assertSame(700, self::pidAt($result->lines[961]));
        self::assertCount(1, $result->moves);
    }

    public function testFixesEveryReleasedRowInFreeAgentArea(): void
    {
        $lines = JsbExportFixtures::lines(48, [
            1106 => ['pid' => 112, 'teamid' => 0],
            1107 => ['pid' => 113, 'teamid' => 0],
        ]);

        $result = (new PlrTradeRelocator(true))->relocate($lines, [112 => 13, 113 => 14], [112 => true, 113 => true]);

        self::assertSame(13, PlrFileWriter::readField($result->lines[1106], 'teamid'));
        self::assertSame(14, PlrFileWriter::readField($result->lines[1107], 'teamid'));
    }

    public function testReleaseWritesContractOwnerWhenTeamidIsUnchanged(): void
    {
        $lines = JsbExportFixtures::lines(33, [121 => ['pid' => 700, 'teamid' => 5]]);
        // A stale contract owner (9) on a row whose teamid stays 5.
        $lines[121] = substr_replace($lines[121], ' 9', 331, 2);

        $result = (new PlrTradeRelocator(true))->relocate($lines, [700 => 5], [700 => true]);

        self::assertSame(' 5-1-1', substr($result->lines[961], 331, 6));
    }

    public function testStandardModeIgnoresReleasePids(): void
    {
        $lines = JsbExportFixtures::lines(33, [121 => ['pid' => 700, 'teamid' => 5]]);

        $result = (new PlrTradeRelocator())->relocate($lines, [700 => 5], [700 => true]);

        self::assertSame($lines, $result->lines);
        self::assertSame([], $result->moves);
    }

    public function testRelocatedRecordCarriesDerivedTeamFields(): void
    {
        $lines = JsbExportFixtures::lines(33, [965 => ['pid' => 105, 'teamid' => 0]]);

        $result = (new PlrTradeRelocator(true))->relocate($lines, [105 => 5]);

        // Bytes 331-336 (contractOwnedBy, currentTeamIndex, previousTeamIndex) from one run of applyChangesToRecord.
        self::assertSame(' 5 4-1', substr($result->lines[121], 331, 6));
    }
}
