<?php

declare(strict_types=1);

namespace JsbParser\Importers;

use JsbParser\AwaFileParser;
use JsbParser\CarFileParser;
use JsbParser\Contracts\JsbImportRepositoryInterface;
use JsbParser\JsbImportResult;
use JsbParser\Repositories\AwaRepository;
use PlrParser\PlrFieldSerializer;

class AwaImporter
{
    /** @var list<string> */
    private const RANK_SUFFIXES = ['(1st)', '(2nd)', '(3rd)', '(4th)', '(5th)'];

    private JsbImportRepositoryInterface $repository;

    public function __construct(JsbImportRepositoryInterface $repository)
    {
        $this->repository = $repository;
    }

    /** @param bool $claimOnly Only give stored rows their pid; add no rows */
    public function import(string $awaData, string $carData, ?int $filterYear = null, bool $claimOnly = false): JsbImportResult
    {
        $result = new JsbImportResult();

        try {
            $awaParsed = AwaFileParser::parse($awaData);
        } catch (\RuntimeException $e) {
            $result->addError('AWA parse failed: ' . $e->getMessage());
            return $result;
        }

        try {
            $carParsed = CarFileParser::parse($carData);
        } catch (\RuntimeException $e) {
            $result->addError('CAR parse failed (for AWA name resolution): ' . $e->getMessage());
            return $result;
        }

        /** @var array<int, string> $pidNameMap */
        $pidNameMap = [];
        foreach ($carParsed['players'] as $player) {
            $name = PlrFieldSerializer::toUtf8($player['name']);
            $pidNameMap[$player['block_index']] = $name;
        }

        foreach ($awaParsed['seasons'] as $season) {
            if ($filterYear !== null && $season['year'] !== $filterYear) {
                continue;
            }

            foreach ($season['stat_leaders'] as $category => $leaders) {
                foreach ($leaders as $leader) {
                    $carName = $pidNameMap[$leader['pid']] ?? null;
                    if ($carName === null) {
                        $result->addSkipped();
                        continue;
                    }

                    $rankIndex = $leader['rank'] - 1;
                    if ($rankIndex < 0 || $rankIndex >= 5) {
                        $result->addSkipped();
                        continue;
                    }

                    $awardName = $category . ' ' . self::RANK_SUFFIXES[$rankIndex];
                    $playerName = $carName;

                    try {
                        // .car names are cut at 16 characters and drop "(I)"; ibl_plr.name is the canonical form.
                        $canonicalName = $this->repository->getPlayerName($leader['pid']);
                        $playerName = $canonicalName ?? $carName;
                        $pid = $canonicalName !== null ? $leader['pid'] : null;
                        // Checked before the claim, so a second row under his other name never takes his pid too.
                        if ($this->repository->leaderSpotHasPlayer($season['year'], $awardName, $playerName, $carName, $pid)) {
                            $result->addSkipped();
                            continue;
                        }
                        if ($pid !== null && $this->repository->claimLeaderSpot($season['year'], $awardName, $playerName, $carName, $pid)) {
                            $result->addUpdated();
                            continue;
                        }
                        if ($this->repository->leaderSpotIsFilled($season['year'], $awardName)) {
                            $result->addSkipped();
                            continue;
                        }
                        if ($claimOnly) {
                            $result->addSkipped();
                            continue;
                        }
                        // A player the site does not have gets no pid, not a namesake's.
                        $affected = $this->repository->upsertAward($season['year'], $awardName, $playerName, $pid ?? AwaRepository::UNKNOWN_PLAYER);
                        $result->recordUpsert($affected);
                        if ($pid === null && $affected !== 0) {
                            $result->addMessage("{$season['year']} {$awardName} for {$playerName} is not linked to a player because no player has ID {$leader['pid']}.");
                        }
                    } catch (\RuntimeException $e) {
                        $result->addError('Award upsert failed for ' . $playerName . ': ' . $e->getMessage());
                    }
                }
            }
        }

        return $result;
    }

    public function importFiles(string $awaPath, string $carPath, ?int $filterYear = null): JsbImportResult
    {
        if (!file_exists($awaPath) || !file_exists($carPath)) {
            $result = new JsbImportResult();
            $result->addError('AWA or CAR file not found');
            return $result;
        }

        $awaData = file_get_contents($awaPath);
        $carData = file_get_contents($carPath);
        if ($awaData === false || $carData === false) {
            $result = new JsbImportResult();
            $result->addError('Failed to read AWA or CAR file');
            return $result;
        }

        return $this->import($awaData, $carData, $filterYear);
    }
}
