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

    /** Below this many stored retirees, "more than half" means the only one, so a non-empty list may replace him. */
    private const MIN_STORED_FOR_REFUSAL = 2;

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

        // The newest save's list is the whole list for the season, so a stored
        // retiree it lacks was dropped. A file that lacks more than half of them is
        // truncated or from another season: write nothing, so a rerun refuses it too.
        $stored = $this->repository->getRetiredPlayersForYear($retirementYear);
        $dropped = array_diff_key($stored, array_flip(array_column($parsed, 'jsb_pid')));
        if ($this->looksTruncated($stored, $dropped, $parsed)) {
            $result->addError(sprintf(
                'RET for %d refused: it lacks %d of the %d stored retirees, so it looks truncated or from another season. Nothing was changed.',
                $retirementYear,
                count($dropped),
                count($stored),
            ));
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

            // Count only real writes. recordUpsert() would count an unchanged row as updated.
            $inserted = false;
            $changed = false;

            try {
                $affected = $this->repository->upsertRetiredPlayer([
                    'jsb_pid' => $entry['jsb_pid'],
                    'retirement_year' => $retirementYear,
                    'player_name' => $entry['player_name'],
                    'pid' => $pid,
                ]);
                $inserted = $affected === JsbImportResult::AFFECTED_ROWS_INSERTED;
                $changed = $affected > 0;
            } catch (\RuntimeException $e) {
                $result->addError('Retired player upsert failed for ' . $entry['player_name'] . ': ' . $e->getMessage());
            }

            if ($pid !== null) {
                try {
                    $changed = $this->repository->markPlayerRetired($pid) > 0 || $changed;
                } catch (\RuntimeException $e) {
                    $result->addError('Retired flag update failed for ' . $entry['player_name'] . ': ' . $e->getMessage());
                }
            }

            if ($inserted) {
                $result->addInserted();
            } elseif ($changed) {
                $result->addUpdated();
            }
        }

        foreach ($dropped as $jsbPid => $playerName) {
            try {
                $result->addRemoved($this->repository->removeRetiredPlayer($jsbPid, $retirementYear));
                $result->addMessage(sprintf(
                    'Removed retiree %s (%d) at %d: this save no longer lists him',
                    $playerName,
                    $jsbPid,
                    $retirementYear,
                ));
            } catch (\RuntimeException $e) {
                $result->addError('Retired player removal failed for ' . $playerName . ': ' . $e->getMessage());
            }
        }

        return $result;
    }

    /**
     * A lone stored retiree is exempt unless the file is empty, or he could never be replaced.
     *
     * @param array<int, string> $stored
     * @param array<int, string> $dropped
     * @param list<array{jsb_pid: int, player_name: string}> $parsed
     */
    private function looksTruncated(array $stored, array $dropped, array $parsed): bool
    {
        if (count($dropped) * 2 > count($stored)) {
            return $parsed === [] || count($stored) >= self::MIN_STORED_FOR_REFUSAL;
        }

        return false;
    }

    public function importFile(string $filePath, int $retirementYear): JsbImportResult
    {
        return FileReader::readOrFail($filePath, 'RET', fn (string $data) => $this->import($data, $retirementYear));
    }
}
