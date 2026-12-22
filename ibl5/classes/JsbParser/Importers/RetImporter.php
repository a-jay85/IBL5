<?php

declare(strict_types=1);

namespace JsbParser\Importers;

use JsbParser\Contracts\JsbImportRepositoryInterface;
use JsbParser\JsbImportResult;
use JsbParser\RetFileParser;

class RetImporter
{
    /**
     * Retirements a save lists that did not happen: retirement year => jsb_pid => reason.
     * import() writes no row and sets no retired flag for a listed pair. The same player
     * still imports at any other year.
     *
     * @var array<int, array<int, string>>
     */
    private const KNOWN_FALSE_RETIREMENTS = [
        2007 => [
            5645 => 'The 06-07_36_finals save lists him, but the next save of the same closed season (07-08_01_preseason) does not. Migration 164 deleted the row.',
        ],
    ];

    private JsbImportRepositoryInterface $repository;

    public function __construct(JsbImportRepositoryInterface $repository)
    {
        $this->repository = $repository;
    }

    public function import(string $data, int $retirementYear): JsbImportResult
    {
        $result = new JsbImportResult();

        try {
            $parsed = RetFileParser::parse($data);
        } catch (\RuntimeException $e) {
            $result->addError('RET parse failed: ' . $e->getMessage());
            return $result;
        }

        foreach ($parsed as $entry) {
            $falseReason = self::KNOWN_FALSE_RETIREMENTS[$retirementYear][$entry['jsb_pid']] ?? null;
            if ($falseReason !== null) {
                $result->addSkipped();
                $result->addMessage(sprintf(
                    'Skipped retiree %s (%d) at %d: %s',
                    $entry['player_name'],
                    $entry['jsb_pid'],
                    $retirementYear,
                    $falseReason,
                ));
                continue;
            }

            $pid = $this->repository->getPlayerName($entry['jsb_pid']) !== null
                ? $entry['jsb_pid']
                : null;

            try {
                $affected = $this->repository->upsertRetiredPlayer([
                    'jsb_pid' => $entry['jsb_pid'],
                    'retirement_year' => $retirementYear,
                    'player_name' => $entry['player_name'],
                    'pid' => $pid,
                ]);
                $result->recordUpsert($affected);
            } catch (\RuntimeException $e) {
                $result->addError('Retired player upsert failed for ' . $entry['player_name'] . ': ' . $e->getMessage());
            }

            if ($pid !== null) {
                try {
                    $this->repository->markPlayerRetired($pid);
                } catch (\RuntimeException $e) {
                    $result->addError('Retired flag update failed for ' . $entry['player_name'] . ': ' . $e->getMessage());
                }
            }
        }

        return $result;
    }

    public function importFile(string $filePath, int $retirementYear): JsbImportResult
    {
        return FileReader::readOrFail($filePath, 'RET', fn (string $data) => $this->import($data, $retirementYear));
    }
}
