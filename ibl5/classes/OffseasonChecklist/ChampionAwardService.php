<?php

declare(strict_types=1);

namespace OffseasonChecklist;

/**
 * Gives every ibl_hist player of the Finals winner an 'IBL Champion' ibl_awards row.
 */
final class ChampionAwardService
{
    public const AWARD = 'IBL Champion';

    public function __construct(private readonly OffseasonRepository $repository)
    {
    }

    /**
     * @return array{success: bool, message: string}
     */
    public function run(int $year): array
    {
        $winner = $this->repository->findFinalsWinner($year);
        if ($winner === null) {
            return ['success' => false, 'message' => "The {$year} Finals (round 4) are not complete."];
        }

        // ibl_hist fills on every sim, so rows alone can hold a mid-season roster.
        if (!$this->repository->hasCompletedIblHistRefresh($year)) {
            return [
                'success' => false,
                'message' => "The {$year} end-of-season ibl_hist refresh has not run. Run the sim updater first.",
            ];
        }

        if ($this->repository->countHistRows($year, $winner) === 0) {
            return [
                'success' => false,
                'message' => "ibl_hist has no {$year} rows for team {$winner}. Run the updater's ibl_hist refresh first.",
            ];
        }

        $result = $this->repository->insertChampionAwards($year, $winner, self::AWARD);

        $message = "Added {$result['inserted']} " . self::AWARD . " rows for {$year}.";
        if ($result['skipped'] !== []) {
            $message .= ' Skipped names longer than 32 characters: ' . implode(', ', $result['skipped']) . '.';
        }

        return ['success' => true, 'message' => $message];
    }
}
