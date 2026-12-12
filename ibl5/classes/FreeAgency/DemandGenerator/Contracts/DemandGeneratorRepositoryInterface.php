<?php

declare(strict_types=1);

namespace FreeAgency\DemandGenerator\Contracts;

/**
 * Database access for the FA demands generator.
 *
 * @phpstan-import-type RatingRow from DemandFormulaCalculatorInterface
 * @phpstan-import-type YearDemands from DemandFormulaCalculatorInterface
 */
interface DemandGeneratorRepositoryInterface
{
    /**
     * Every non-retired player with the ratings the demand formula reads.
     *
     * @return list<array{pid: int, name: string, teamname: string, exp: int, stamina: int, ratings: RatingRow}>
     */
    public function getPoolRatings(): array;

    /**
     * The demands now stored in ibl_demands.
     *
     * @return array<int, YearDemands> Keyed by pid
     */
    public function getCurrentDemands(): array;

    /**
     * Replace every row of ibl_demands in one transaction.
     *
     * @param list<array{pid: int, name: string, dem1: int, dem2: int, dem3: int, dem4: int, dem5: int, dem6: int}> $rows
     * @return int Number of rows written
     */
    public function replaceAllDemands(array $rows): int;
}
