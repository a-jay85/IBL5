<?php

declare(strict_types=1);

namespace FreeAgency\DemandGenerator\Contracts;

/**
 * Builds the FA demands preview and, in the allowed phases, replaces ibl_demands.
 *
 * @phpstan-import-type YearDemands from DemandFormulaCalculatorInterface
 */
interface DemandGeneratorServiceInterface
{
    /**
     * Whether ibl_demands may be written in the given season phase.
     *
     * Only the exact phase names 'Draft' and 'Free Agency' pass.
     *
     * @param string $phase Value of the `Current Season Phase` setting
     */
    public function canWrite(string $phase): bool;

    /**
     * Compute demands for every player in the pool without writing anything.
     *
     * @return list<array{pid: int, name: string, teamname: string, exp: int, stamina: int, raw: int,
     *   staminaFactor: float, demands: YearDemands, current: YearDemands|null}>
     */
    public function buildPreview(): array;

    /**
     * Recompute the demands from the database and replace every row of ibl_demands.
     *
     * @param string $phase Value of the `Current Season Phase` setting
     * @return int Number of rows written
     * @throws \DomainException If the phase does not allow writes, or the player pool is empty
     */
    public function commit(string $phase): int;
}
