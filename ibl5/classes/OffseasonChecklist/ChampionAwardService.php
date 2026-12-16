<?php

declare(strict_types=1);

namespace OffseasonChecklist;

/**
 * Gives every player on the Finals winner's title roster (ibl_plr_snapshots) an 'IBL Champion'
 * ibl_awards row, including players with 0 games.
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

        // The ibl_hist refresh marks the season's last save as loaded; mid-season rows alone do not.
        if (!$this->repository->hasCompletedIblHistRefresh($year)) {
            return [
                'success' => false,
                'message' => "The {$year} save from after the last playoff game has not been loaded. Upload it and run the sim updater while the phase is Playoffs.",
            ];
        }

        if ($this->repository->countTitleRoster($year, $winner) === 0) {
            return [
                'success' => false,
                'message' => "The {$year} save from after the last playoff game has no players for team {$winner}. Upload it again and run the sim updater while the phase is Playoffs.",
            ];
        }

        $inserted = $this->repository->insertChampionAwards($year, $winner, self::AWARD);

        return ['success' => true, 'message' => "Added {$inserted} " . self::AWARD . " rows for {$year}."];
    }
}
