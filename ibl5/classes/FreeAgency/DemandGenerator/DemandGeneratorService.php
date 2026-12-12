<?php

declare(strict_types=1);

namespace FreeAgency\DemandGenerator;

use FreeAgency\DemandGenerator\Contracts\DemandFormulaCalculatorInterface;
use FreeAgency\DemandGenerator\Contracts\DemandGeneratorRepositoryInterface;
use FreeAgency\DemandGenerator\Contracts\DemandGeneratorServiceInterface;

/**
 * Orchestrates the FA demands generator: preview, phase gate and commit.
 *
 * @see DemandGeneratorServiceInterface
 *
 * @phpstan-import-type YearDemands from DemandFormulaCalculatorInterface
 */
final class DemandGeneratorService implements DemandGeneratorServiceInterface
{
    private const WRITE_PHASES = ['Draft', 'Free Agency'];

    public function __construct(
        private readonly DemandGeneratorRepositoryInterface $repository,
        private readonly DemandFormulaCalculatorInterface $calculator,
    ) {
    }

    /**
     * @see DemandGeneratorServiceInterface::canWrite()
     */
    public function canWrite(string $phase): bool
    {
        return in_array($phase, self::WRITE_PHASES, true);
    }

    /**
     * Reads only; never calls replaceAllDemands().
     *
     * @see DemandGeneratorServiceInterface::buildPreview()
     *
     * @return list<array{pid: int, name: string, teamname: string, exp: int, stamina: int, raw: int,
     *   staminaFactor: float, demands: YearDemands, current: YearDemands|null}>
     */
    public function buildPreview(): array
    {
        $pool = $this->repository->getPoolRatings();
        $currentDemands = $this->repository->getCurrentDemands();

        $preview = [];
        foreach ($pool as $row) {
            $result = $this->calculator->calculate($row['ratings'], $row['stamina'], $row['exp']);
            $preview[] = [
                'pid' => $row['pid'],
                'name' => $row['name'],
                'teamname' => $row['teamname'],
                'exp' => $row['exp'],
                'stamina' => $row['stamina'],
                'raw' => $result['raw'],
                'staminaFactor' => $result['staminaFactor'],
                'demands' => $result['demands'],
                'current' => $currentDemands[$row['pid']] ?? null,
            ];
        }

        return $preview;
    }

    /**
     * @see DemandGeneratorServiceInterface::commit()
     */
    public function commit(string $phase): int
    {
        if (!$this->canWrite($phase)) {
            throw new \DomainException('FA demands can only be written during the Draft or Free Agency phase.');
        }

        $preview = $this->buildPreview();
        if ($preview === []) {
            throw new \DomainException('No active players found. ibl_demands was left unchanged.');
        }

        return $this->repository->replaceAllDemands(array_map(
            static fn (array $r): array => ['pid' => $r['pid'], 'name' => $r['name']] + $r['demands'],
            $preview
        ));
    }
}
