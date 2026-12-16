<?php

declare(strict_types=1);

namespace Tests\LeagueConfig;

use LeagueConfig\LgeFileWriter;
use PHPUnit\Framework\TestCase;

/**
 * Covers LgeFileWriter::markPreCamp on an in-memory predraft buffer built from the tracked IBL5.lge.
 */
final class LgeFileWriterTest extends TestCase
{
    private static function predraftBuffer(string $year = '1993'): string
    {
        $bytes = file_get_contents(dirname(__DIR__, 2) . '/IBL5.lge');
        self::assertIsString($bytes);
        $bytes = substr_replace($bytes, $year, 3992, 4);
        $bytes[10432] = '0';
        $bytes[10482] = '0';
        $bytes[12002] = '3';
        $bytes[12004] = '3';

        return $bytes;
    }

    public function testMarkPreCampChangesExactlyFiveBytes(): void
    {
        $in = self::predraftBuffer();
        $out = LgeFileWriter::markPreCamp($in);

        self::assertSame(strlen($in), strlen($out));
        $changed = [];
        for ($i = 0, $n = strlen($in); $i < $n; $i++) {
            if ($in[$i] !== $out[$i]) {
                $changed[$i] = $out[$i];
            }
        }
        self::assertSame([3995, 10432, 10482, 12002, 12004], array_keys($changed));
        self::assertSame(['4', '1', '1', '7', '7'], array_values($changed));
    }

    public function testMarkPreCampLeavesPreCampFileUnchanged(): void
    {
        $preCamp = LgeFileWriter::markPreCamp(self::predraftBuffer());

        self::assertSame($preCamp, LgeFileWriter::markPreCamp($preCamp));
    }

    public function testMarkPreCampRejectsUnexpectedPhase(): void
    {
        $bytes = self::predraftBuffer();
        $bytes[12002] = '5';

        $this->expectException(\RuntimeException::class);
        $this->expectExceptionMessageIs("LGE phase byte at offset 12002 is '5'; expected '3' or '7'.");
        LgeFileWriter::markPreCamp($bytes);
    }

    public function testMarkPreCampRejectsSaveFromBeforeEndSeason(): void
    {
        $bytes = self::predraftBuffer();
        $bytes[12002] = '1';
        $bytes[12004] = '1';

        $this->expectException(\RuntimeException::class);
        $this->expectExceptionMessageIs(
            'JSB has not ended the season in this save. Load it in JSB, click Progress, End Season, then Yes,'
            . ' and close Season Awards. JSB saves the league. Upload that save as the newest backup and run this export again.'
        );
        LgeFileWriter::markPreCamp($bytes);
    }

    public function testMarkPreCampReadsEndSeasonStateFromPrimaryPhaseByte(): void
    {
        $bytes = self::predraftBuffer();
        $bytes[12002] = '1';

        $this->expectException(\RuntimeException::class);
        $this->expectExceptionMessageIsOrContains('JSB has not ended the season in this save.');
        LgeFileWriter::markPreCamp($bytes);
    }

    public function testMarkPreCampRejectsUnexpectedMirrorPhase(): void
    {
        $bytes = self::predraftBuffer();
        $bytes[12004] = '0';

        $this->expectException(\RuntimeException::class);
        $this->expectExceptionMessageIs("LGE phase byte at offset 12004 is '0'; expected '3' or '7'.");
        LgeFileWriter::markPreCamp($bytes);
    }

    public function testMarkPreCampRejectsShortFile(): void
    {
        $this->expectException(\RuntimeException::class);
        $this->expectExceptionMessageIs('LGE file is 12004 bytes; need at least 12005.');
        LgeFileWriter::markPreCamp(substr(self::predraftBuffer(), 0, 12004));
    }

    public function testMarkPreCampAcceptsFileOfExactlyMinimumLength(): void
    {
        $out = LgeFileWriter::markPreCamp(substr(self::predraftBuffer(), 0, 12005));

        self::assertSame(12005, strlen($out));
        self::assertSame('7', $out[12004]);
    }

    public function testMarkPreCampRejectsNonDigitYear(): void
    {
        $this->expectException(\RuntimeException::class);
        $this->expectExceptionMessageIs('LGE year field at offset 3992 is not 4 digits.');
        LgeFileWriter::markPreCamp(self::predraftBuffer('19a3'));
    }

    public function testMarkPreCampRejectsPreCampPhasesWithOnlyOneFlagSet(): void
    {
        $bytes = LgeFileWriter::markPreCamp(self::predraftBuffer());
        $bytes[10482] = '0';

        $this->expectException(\RuntimeException::class);
        $this->expectExceptionMessageIs('LGE phase bytes at offsets 12002 and 12004 disagree.');
        LgeFileWriter::markPreCamp($bytes);
    }

    public function testMarkPreCampStillAdvancesPredraftFileWhoseFlagsAreAlreadySet(): void
    {
        $in = self::predraftBuffer();
        $in[10432] = '1';
        $in[10482] = '1';

        $out = LgeFileWriter::markPreCamp($in);

        self::assertSame('1994', substr($out, 3992, 4));
        self::assertSame('77', $out[12002] . $out[12004]);
    }

    public function testMarkPreCampCarriesYearAcrossDecade(): void
    {
        $in = self::predraftBuffer('1999');
        $out = LgeFileWriter::markPreCamp($in);

        self::assertSame('2000', substr($out, 3992, 4));
        self::assertSame(strlen($in), strlen($out));
        $yearBytesChanged = 0;
        for ($i = 3992; $i < 3996; $i++) {
            if ($in[$i] !== $out[$i]) {
                $yearBytesChanged++;
            }
        }
        self::assertSame(4, $yearBytesChanged);
    }
}
