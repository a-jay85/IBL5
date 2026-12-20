<?php

declare(strict_types=1);

namespace Tests\Updater;

use JsbParser\HisFileParser;
use PHPUnit\Framework\TestCase;
use Updater\ClosedSeasonCheck;
use Updater\Contracts\JsbSourceResolverInterface;
use Updater\SourceProvenance;

/**
 * @covers \Updater\ClosedSeasonCheck
 * @covers \JsbParser\HisFileParser
 */
final class ClosedSeasonCheckTest extends TestCase
{
    private const HIS_LINE = 'Celtics (24-58) (%d)';
    private const RET_DATA = "Closed Ret 200000301\n";

    public function testLastSeasonEndingYearIsNewestYearInFile(): void
    {
        self::assertSame(2008, HisFileParser::lastSeasonEndingYear(self::hisEndingAt(2006, 2008, 2007)));
    }

    /**
     * The blank tail lines of a real .ret parse to no season at all.
     */
    public function testLastSeasonEndingYearIsNullForUnparseableFile(): void
    {
        self::assertNull(HisFileParser::lastSeasonEndingYear(" 0\r\n 0\r\n"));
    }

    public function testReadReturnsContentsWhenHisEndsAtTargetYear(): void
    {
        $read = ClosedSeasonCheck::read($this->archiveResolver(self::hisEndingAt(2007, 2008)), 'ret', 2008);

        self::assertSame(['contents' => self::RET_DATA, 'reason' => ''], $read);
    }

    public function testReadWaitsWhenHisEndsOneSeasonEarly(): void
    {
        $read = ClosedSeasonCheck::read($this->archiveResolver(self::hisEndingAt(2007)), 'ret', 2008);

        self::assertNull($read['contents']);
        self::assertSame('08-09_01_preseason.zip .his ends at season 2007', $read['reason']);
    }

    public function testReadWaitsWhenHisEndsOneSeasonLater(): void
    {
        $read = ClosedSeasonCheck::read($this->archiveResolver(self::hisEndingAt(2009)), 'ret', 2008);

        self::assertNull($read['contents']);
        self::assertSame('08-09_01_preseason.zip .his ends at season 2009', $read['reason']);
    }

    public function testReadWaitsWhenHisIsMissing(): void
    {
        $resolver = $this->resolver([
            'ret' => [self::RET_DATA, self::archive('08-09_01_preseason.zip')],
        ]);

        $read = ClosedSeasonCheck::read($resolver, 'ret', 2008);

        self::assertNull($read['contents']);
        self::assertSame('no .his file in the save', $read['reason']);
    }

    public function testReadWaitsWhenRetAndHisComeFromDifferentSaves(): void
    {
        $resolver = $this->resolver([
            'his' => [self::hisEndingAt(2008), self::archive('07-08_40_playoffs.zip')],
            'ret' => [self::RET_DATA, self::archive('08-09_01_preseason.zip')],
        ]);

        $read = ClosedSeasonCheck::read($resolver, 'ret', 2008);

        self::assertNull($read['contents']);
        self::assertSame(
            '.ret came from 08-09_01_preseason.zip but .his came from 07-08_40_playoffs.zip',
            $read['reason'],
        );
    }

    public function testReadReturnsContentsForTwoLooseDiskFiles(): void
    {
        $resolver = $this->resolver([
            'his' => [self::hisEndingAt(2008), new SourceProvenance(kind: SourceProvenance::KIND_DISK, name: 'IBL5.his')],
            'ret' => [self::RET_DATA, new SourceProvenance(kind: SourceProvenance::KIND_DISK, name: 'IBL5.ret')],
        ]);

        $read = ClosedSeasonCheck::read($resolver, 'ret', 2008);

        self::assertSame(self::RET_DATA, $read['contents']);
    }

    private static function archive(string $name): SourceProvenance
    {
        return new SourceProvenance(kind: SourceProvenance::KIND_ARCHIVE, name: $name);
    }

    private function archiveResolver(string $his): JsbSourceResolverInterface
    {
        $source = self::archive('08-09_01_preseason.zip');

        return $this->resolver([
            'his' => [$his, $source],
            'ret' => [self::RET_DATA, $source],
        ]);
    }

    /**
     * Records the provenance of the last read, like the real resolver.
     *
     * @param array<string, array{string, SourceProvenance}> $files
     */
    private function resolver(array $files): JsbSourceResolverInterface
    {
        $last = null;
        $resolver = self::createStub(JsbSourceResolverInterface::class);
        $resolver->method('getContents')->willReturnCallback(
            static function (string $extension) use (&$last, $files): ?string {
                $last = $files[$extension][1] ?? null;

                return $files[$extension][0] ?? null;
            },
        );
        $resolver->method('describeLastSource')->willReturnCallback(
            static function () use (&$last): ?SourceProvenance {
                return $last;
            },
        );

        return $resolver;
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
