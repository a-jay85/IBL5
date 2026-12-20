<?php

declare(strict_types=1);

namespace Tests\FreeAgency\DemandGenerator;

use FreeAgency\DemandGenerator\Contracts\DemandGeneratorRepositoryInterface;
use FreeAgency\DemandGenerator\DemandFormulaCalculator;
use FreeAgency\DemandGenerator\DemandGeneratorService;
use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\TestCase;

/**
 * Preview, phase gate and commit of the FA demands generator.
 *
 * Uses the real formula calculator and a recording fake repository.
 *
 * @phpstan-import-type RatingRow from \FreeAgency\DemandGenerator\Contracts\DemandFormulaCalculatorInterface
 * @phpstan-import-type YearDemands from \FreeAgency\DemandGenerator\Contracts\DemandFormulaCalculatorInterface
 */
final class DemandGeneratorServiceTest extends TestCase
{
    /**
     * @return RatingRow
     */
    private static function sanEpifanioRatings(): array
    {
        return [
            'r_fga' => 91, 'r_fgp' => 52, 'r_fta' => 54, 'r_ftp' => 76,
            'r_3ga' => 55, 'r_3gp' => 41, 'r_orb' => 18, 'r_drb' => 45,
            'r_ast' => 96, 'r_stl' => 69, 'r_tvr' => 67, 'r_blk' => 14,
            'oo' => 6, 'r_drive_off' => 6, 'po' => 5, 'r_trans_off' => 7,
            'od' => 5, 'dd' => 7, 'pd' => 6, 'td' => 7,
        ];
    }

    /**
     * Every rating 0 except ast 50 and oo 10: raw is exactly 92.5, which rounds up to 93.
     *
     * @return RatingRow
     */
    private static function smallRatings(): array
    {
        return [
            'r_fga' => 0, 'r_fgp' => 0, 'r_fta' => 0, 'r_ftp' => 0,
            'r_3ga' => 0, 'r_3gp' => 0, 'r_orb' => 0, 'r_drb' => 0,
            'r_ast' => 50, 'r_stl' => 0, 'r_tvr' => 0, 'r_blk' => 0,
            'oo' => 10, 'r_drive_off' => 0, 'po' => 0, 'r_trans_off' => 0,
            'od' => 0, 'dd' => 0, 'pd' => 0, 'td' => 0,
        ];
    }

    /**
     * @return list<array{pid: int, name: string, teamname: string, exp: int, stamina: int, ratings: RatingRow}>
     */
    private static function fixedPool(): array
    {
        return [
            [
                'pid' => 1,
                'name' => 'Juan Antonio San Epifanio',
                'teamname' => 'Metros',
                'exp' => 10,
                'stamina' => 39,
                'ratings' => self::sanEpifanioRatings(),
            ],
            [
                'pid' => 2,
                'name' => 'Second Player',
                'teamname' => 'Free Agents',
                'exp' => 3,
                'stamina' => 39,
                'ratings' => self::smallRatings(),
            ],
        ];
    }

    /**
     * Recording fake: serves the pool, keeps every replaceAllDemands() argument in $writes.
     *
     * @param list<array{pid: int, name: string, teamname: string, exp: int, stamina: int, ratings: RatingRow}> $pool
     * @return DemandGeneratorRepositoryInterface&object{writes: list<list<array{pid: int, name: string, dem1: int, dem2: int, dem3: int, dem4: int, dem5: int, dem6: int}>>}
     *
     * @phpstan-import-type RatingRow from \FreeAgency\DemandGenerator\Contracts\DemandFormulaCalculatorInterface
     */
    private static function createFakeRepository(array $pool): DemandGeneratorRepositoryInterface
    {
        return new class ($pool) implements DemandGeneratorRepositoryInterface {
            /** @var list<list<array{pid: int, name: string, dem1: int, dem2: int, dem3: int, dem4: int, dem5: int, dem6: int}>> */
            public array $writes = [];

            /**
             * @param list<array{pid: int, name: string, teamname: string, exp: int, stamina: int, ratings: RatingRow}> $pool
             */
            public function __construct(private readonly array $pool)
            {
            }

            public function getPoolRatings(): array
            {
                return $this->pool;
            }

            public function getCurrentDemands(): array
            {
                return [
                    1 => ['dem1' => 1400, 'dem2' => 1500, 'dem3' => 1600, 'dem4' => 1700, 'dem5' => 1800, 'dem6' => 1900],
                ];
            }

            public function replaceAllDemands(array $rows): int
            {
                $this->writes[] = $rows;

                return count($rows);
            }
        };
    }

    public function testBuildPreviewNeverWrites(): void
    {
        $repository = self::createFakeRepository(self::fixedPool());
        $service = new DemandGeneratorService($repository, new DemandFormulaCalculator());

        $preview = $service->buildPreview();

        self::assertCount(2, $preview);
        self::assertSame(1, $preview[0]['pid']);
        self::assertSame('Juan Antonio San Epifanio', $preview[0]['name']);
        self::assertSame('Metros', $preview[0]['teamname']);
        self::assertSame(10, $preview[0]['exp']);
        self::assertSame(39, $preview[0]['stamina']);
        self::assertSame(2496, $preview[0]['raw']);
        self::assertSame(1.0, $preview[0]['staminaFactor']);
        self::assertSame(1451, $preview[0]['demands']['dem1']);
        self::assertSame(
            ['dem1' => 1400, 'dem2' => 1500, 'dem3' => 1600, 'dem4' => 1700, 'dem5' => 1800, 'dem6' => 1900],
            $preview[0]['current']
        );
        self::assertSame(2, $preview[1]['pid']);
        self::assertSame(93, $preview[1]['demands']['dem1']);
        self::assertNull($preview[1]['current']);
        self::assertSame([], $repository->writes);
    }

    #[DataProvider('blockedPhaseProvider')]
    public function testCommitRefusesOutsideDraftAndFreeAgency(string $phase): void
    {
        $repository = self::createFakeRepository(self::fixedPool());
        $service = new DemandGeneratorService($repository, new DemandFormulaCalculator());

        try {
            $service->commit($phase);
            self::fail('commit() should refuse phase "' . $phase . '"');
        } catch (\DomainException $e) {
            self::assertStringContainsString('Draft or Free Agency', $e->getMessage());
        }

        self::assertSame([], $repository->writes);
    }

    /**
     * @return array<string, array{string}>
     */
    public static function blockedPhaseProvider(): array
    {
        return [
            'Preseason' => ['Preseason'],
            'HEAT' => ['HEAT'],
            'Regular Season' => ['Regular Season'],
            'Playoffs' => ['Playoffs'],
            'empty string' => [''],
            'wrong case' => ['free agency'],
        ];
    }

    #[DataProvider('writePhaseProvider')]
    public function testCommitWritesRecomputedRowsInWritePhases(string $phase): void
    {
        $repository = self::createFakeRepository(self::fixedPool());
        $service = new DemandGeneratorService($repository, new DemandFormulaCalculator());

        $written = $service->commit($phase);

        self::assertSame(2, $written);
        self::assertCount(1, $repository->writes);
        self::assertCount(2, $repository->writes[0]);
        self::assertSame(
            [
                'pid' => 1,
                'name' => 'Juan Antonio San Epifanio',
                'dem1' => 1451,
                'dem2' => 1596,
                'dem3' => 1741,
                'dem4' => 1886,
                'dem5' => 2031,
                'dem6' => 2177,
            ],
            $repository->writes[0][0]
        );
        self::assertSame(2, $repository->writes[0][1]['pid']);
    }

    /**
     * @return array<string, array{string}>
     */
    public static function writePhaseProvider(): array
    {
        return [
            'Draft' => ['Draft'],
            'Free Agency' => ['Free Agency'],
        ];
    }

    public function testCommitRefusesEmptyPool(): void
    {
        $repository = self::createFakeRepository([]);
        $service = new DemandGeneratorService($repository, new DemandFormulaCalculator());

        try {
            $service->commit('Free Agency');
            self::fail('commit() should refuse an empty pool');
        } catch (\DomainException $e) {
            self::assertStringContainsString('No active players', $e->getMessage());
        }

        self::assertSame([], $repository->writes);
    }
}
