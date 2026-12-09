<?php

declare(strict_types=1);

namespace OffseasonChecklist;

use Draft\Contracts\DraftRepositoryInterface;

/**
 * Rolls a finished draft year's picks into history and opens the year six years out.
 */
final class DraftPickRolloverService
{
    public function __construct(
        private readonly OffseasonRepository $repository,
        private readonly DraftRepositoryInterface $draftRepository,
    ) {
    }

    /**
     * @return array{success: bool, message: string}
     */
    public function run(int $year, string $phase): array
    {
        if (!in_array($phase, ['Draft', 'Free Agency'], true)) {
            return ['success' => false, 'message' => 'Pick rollover runs only in the Draft or Free Agency phase.'];
        }

        if ($this->repository->countDraftSlots($year) === 0) {
            return ['success' => false, 'message' => "No {$year} draft rows exist, so the draft has not run."];
        }

        $open = $this->draftRepository->getCurrentDraftPick($year);
        if ($open !== null) {
            return [
                'success' => false,
                'message' => "The {$year} draft is not complete: round {$open['round']} pick {$open['pick']} is still open.",
            ];
        }

        $result = $this->repository->rolloverDraftPicks($year, $this->repository->realTeams());
        $future = $year + 6;

        return [
            'success' => true,
            'message' => "Moved {$result['moved']} {$year} picks to history and added {$result['inserted']} {$future} picks.",
        ];
    }
}
