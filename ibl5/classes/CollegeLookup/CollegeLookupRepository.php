<?php

declare(strict_types=1);

namespace CollegeLookup;

use SimRecap\ParkPolicy;

/**
 * Every SQL statement of the college lookup feature.
 *
 * The queue CLI and the admin review page only construct this class. A model
 * suggestion is stored on the queue row and touches ibl_plr / ibl_draft_class
 * only through approve(). This class owns the try cap (MAX_ATTEMPTS) and the
 * run-token skip: a row a run parked is not claimed again by that run.
 */
class CollegeLookupRepository extends \Database\BaseMysqliRepository
{
    /** First draft year the backfill covers. */
    public const BACKFILL_FROM_YEAR = 2005;

    /** Last draft year the backfill covers. */
    public const BACKFILL_TO_YEAR = 2008;

    /** A failed lookup claimed this many times ends as unresolved. */
    public const MAX_ATTEMPTS = 5;

    /** Claimable: pending, one draft year, and not parked by the asking run. */
    private const CLAIMABLE = "`status` = 'pending' AND `draft_year` = ? AND (`parked_run` IS NULL OR `parked_run` <> ?)";

    /**
     * Pin every query to the IBL tables. The review page runs with the shared
     * league context, which an `ibl_league=olympics` cookie flips to Olympics.
     * That would send approve() to ibl_olympics_plr instead of ibl_plr.
     */
    protected function rewriteTableNames(string $query): string
    {
        return $query;
    }

    /**
     * Re-apply earlier approvals to a freshly uploaded class, then queue every
     * class row that still has no college. Returns the number of rows queued.
     * A name on two class rows gets no re-applied college. $draftYear is the year
     * of the class just uploaded, so only that year's approvals are re-applied.
     */
    public function enqueueDraftClassMissingCollege(int $draftYear): int
    {
        $this->execute(
            "UPDATE `ibl_draft_class` dc
             JOIN (SELECT MIN(`id`) AS `id` FROM `ibl_draft_class`
                   GROUP BY `name` HAVING COUNT(*) = 1) solo ON solo.`id` = dc.`id`
             JOIN `ibl_college_lookups` l
               ON l.`target_kind` = 'draft_class' AND l.`player_name` = dc.`name`
              AND l.`draft_year` = ? AND l.`status` = 'approved'
             SET dc.`college` = l.`approved_college`
             WHERE COALESCE(dc.`college`, '') = ''",
            'i',
            $draftYear
        );

        return $this->execute(
            "INSERT INTO `ibl_college_lookups` (`target_kind`, `pid`, `player_name`, `pos`, `age`, `draft_year`)
             SELECT 'draft_class', 0, `name`, `pos`, `age`, ?
             FROM `ibl_draft_class`
             WHERE COALESCE(`college`, '') = ''
             ON DUPLICATE KEY UPDATE `ibl_college_lookups`.`id` = `ibl_college_lookups`.`id`",
            'i',
            $draftYear
        );
    }

    /**
     * Queue every ibl_plr row drafted in [$fromYear, $toYear] with a blank college.
     */
    public function enqueuePlrBackfill(int $fromYear, int $toYear): int
    {
        return $this->execute(
            "INSERT INTO `ibl_college_lookups` (`target_kind`, `pid`, `player_name`, `pos`, `age`, `draft_year`)
             SELECT 'plr', `pid`, `name`, `pos`, NULL, `draftyear`
             FROM `ibl_plr`
             WHERE `draftyear` BETWEEN ? AND ? AND COALESCE(`college`, '') = ''
             ON DUPLICATE KEY UPDATE `ibl_college_lookups`.`id` = `ibl_college_lookups`.`id`",
            'ii',
            $fromYear,
            $toYear
        );
    }

    /**
     * Claim the oldest pending row of one draft year that this run has not parked.
     * The SELECT is a hint; the UPDATE re-asserts every predicate and is the authority.
     * When another run claims the peeked row first, this peeks once more, so a
     * lost race does not read as an empty queue.
     *
     * @return array{id: int, kind: string, name: string, pos: string, age: ?int, draft_year: int}|null
     */
    public function claimNextPending(int $draftYear, int $runToken): ?array
    {
        for ($try = 0; $try < 2; $try++) {
            $row = $this->peekNextPending($draftYear, $runToken);
            if ($row === null) {
                return null;
            }

            $claimed = $this->execute(
                "UPDATE `ibl_college_lookups`
                 SET `status` = 'generating', `claimed_at` = NOW(),
                     `attempts` = `attempts` + 1
                 WHERE `id` = ? AND " . self::CLAIMABLE,
                'iii',
                $row['id'],
                $draftYear,
                $runToken
            ) === 1;
            if ($claimed) {
                return $row;
            }
        }

        return null;
    }

    /**
     * The row claimNextPending would take, without claiming it.
     *
     * @return array{id: int, kind: string, name: string, pos: string, age: ?int, draft_year: int}|null
     */
    public function peekNextPending(int $draftYear, int $runToken): ?array
    {
        /** @infection-ignore-all Equivalent: idx_claim is (status, draft_year, id), so MariaDB reads the claimable rows of one draft year in id order and LIMIT 1 takes the lowest id with or without the ORDER BY. */
        $row = $this->fetchOne(
            "SELECT `id`, `target_kind`, `player_name`, `pos`, `age`, `draft_year`
             FROM `ibl_college_lookups`
             WHERE " . self::CLAIMABLE . " ORDER BY `id` ASC LIMIT 1",
            'ii',
            $draftYear,
            $runToken
        );
        if ($row === null) {
            return null;
        }

        return [
            'id' => self::scalarToInt($row['id']),
            'kind' => self::scalarToString($row['target_kind']),
            'name' => self::scalarToString($row['player_name']),
            'pos' => self::scalarToString($row['pos']),
            'age' => $row['age'] === null ? null : self::scalarToInt($row['age']),
            'draft_year' => self::scalarToInt($row['draft_year']),
        ];
    }

    /**
     * Return an abandoned generating row to pending. Returns its id, or null.
     */
    public function reclaimStaleClaim(int $staleMinutes = 45): ?int
    {
        $row = $this->fetchOne(
            "SELECT `id` FROM `ibl_college_lookups`
             WHERE `status` = 'generating'
               AND `claimed_at` < NOW() - INTERVAL ? MINUTE
             ORDER BY `id` ASC LIMIT 1",
            'i',
            $staleMinutes
        );
        if ($row === null) {
            return null;
        }
        $id = self::scalarToInt($row['id']);

        $claimed = $this->execute(
            "UPDATE `ibl_college_lookups`
             SET `status` = 'pending', `claimed_at` = NULL
             WHERE `id` = ? AND `status` = 'generating'
               AND `claimed_at` < NOW() - INTERVAL ? MINUTE",
            'ii',
            $id,
            $staleMinutes
        ) === 1;

        return $claimed ? $id : null;
    }

    /**
     * Park a claimed row after a failed lookup. The row goes back to pending and
     * carries this run's token, so this run skips it and the next run retries it.
     * An auth or usage_limit park refunds the claim and never counts toward the
     * cap. Any other failure on the MAX_ATTEMPTS-th claim ends the row as
     * unresolved, so the commissioner can type the value by hand.
     *
     * @return array{outcome: 'pending'|'unresolved'|'none'}
     */
    public function parkByCause(int $id, int $runToken, string $cause): array
    {
        ParkPolicy::assertCause($cause);

        $row = $this->fetchOne(
            "SELECT `attempts` FROM `ibl_college_lookups` WHERE `id` = ? AND `status` = 'generating'",
            'i',
            $id
        );
        if ($row === null) {
            return ['outcome' => 'none'];
        }

        $attempts = self::scalarToInt($row['attempts']);
        $refund = in_array($cause, ['auth', 'usage_limit'], true) ? min(1, $attempts) : 0;
        $status = ($refund > 0 || $attempts < self::MAX_ATTEMPTS) ? 'pending' : 'unresolved';

        $updated = $this->execute(
            "UPDATE `ibl_college_lookups`
             SET `status` = ?, `claimed_at` = NULL, `last_cause` = ?, `parked_run` = ?,
                 `attempts` = `attempts` - ?,
                 `suggested_college` = IF(? = 'unresolved', NULL, `suggested_college`)
             WHERE `id` = ? AND `status` = 'generating'",
            'ssiisi',
            $status,
            $cause,
            $runToken,
            $refund,
            $status,
            $id
        );
        if ($updated !== 1) {
            return ['outcome' => 'none'];
        }

        return ['outcome' => $status];
    }

    /**
     * Store a validated suggestion on a claimed row. Low confidence stores as
     * unresolved. Never writes ibl_plr or ibl_draft_class.
     *
     * @param array{college: string, confidence: 'high'|'medium'|'low', source_url: ?string} $validated
     */
    public function storeSuggestion(int $id, array $validated): bool
    {
        $status = $validated['confidence'] === 'low' ? 'unresolved' : 'suggested';
        $college = $validated['college'] === '' ? null : $validated['college'];

        return $this->execute(
            "UPDATE `ibl_college_lookups`
             SET `status` = ?, `suggested_college` = ?, `confidence` = ?, `source_url` = ?,
                 `claimed_at` = NULL
             WHERE `id` = ? AND `status` = 'generating'",
            'ssssi',
            $status,
            $college,
            $validated['confidence'],
            $validated['source_url'],
            $id
        ) === 1;
    }

    /**
     * Rows waiting for the commissioner: suggested first, then unresolved.
     *
     * @return list<array<string, mixed>>
     */
    public function listForReview(): array
    {
        /** @var list<array<string, mixed>> $rows */
        $rows = $this->fetchAll(
            "SELECT `id`, `target_kind`, `pid`, `player_name`, `pos`, `age`, `draft_year`, `status`,
                    `suggested_college`, `confidence`, `source_url`
             FROM `ibl_college_lookups`
             WHERE `status` IN ('suggested', 'unresolved')
             ORDER BY FIELD(`status`, 'suggested', 'unresolved'), `id` ASC"
        );

        return $rows;
    }

    /**
     * @return array<string, int> status => row count
     */
    public function countByStatus(): array
    {
        $counts = [];
        foreach ($this->fetchAll("SELECT `status`, COUNT(*) AS `n` FROM `ibl_college_lookups` GROUP BY `status`") as $row) {
            $counts[self::scalarToString($row['status'])] = self::scalarToInt($row['n']);
        }

        return $counts;
    }

    /**
     * Approve a row with $college (the suggestion or an edited value) and write
     * it to the target player table. An existing college is never overwritten:
     * only a blank college is filled.
     *
     * $classYear is the draft year ibl_draft_class belongs to (Season::endingYear,
     * the year uploadDraftClass.php queues the class under). The table has no year
     * of its own. A lookup from any other year skips it, so a new prospect with the
     * same name is neither filled nor counted as a namesake.
     *
     * Returns:
     * - approved: a player row or draft class row got the college.
     * - approved_later: a draft_class row was approved but no player row changed
     *   yet; the college is kept for the next .plr import or class upload.
     * - unmatched: the player is gone (plr rows), already has a college, or two
     *   or more current class rows share the name; nothing was written and the
     *   lookup stays reviewable.
     * - invalid: $college failed validation; nothing was written.
     * - stale: the row is not suggested or unresolved; nothing was written.
     */
    public function approve(int $id, string $college, int $classYear): string
    {
        $college = trim($college);
        if (!SuggestionValidator::isValidCollege($college)) {
            return 'invalid';
        }

        return $this->transactional(function () use ($id, $college, $classYear): string {
            $row = $this->fetchOne(
                "SELECT `target_kind`, `pid`, `player_name`, `draft_year` FROM `ibl_college_lookups`
                 WHERE `id` = ? AND `status` IN ('suggested', 'unresolved') FOR UPDATE",
                'i',
                $id
            );
            if ($row === null) {
                return 'stale';
            }

            $name = self::scalarToString($row['player_name']);
            if ($row['target_kind'] === 'plr') {
                $changed = $this->execute(
                    "UPDATE `ibl_plr` SET `college` = ? WHERE `pid` = ? AND COALESCE(`college`, '') = ''",
                    'si',
                    $college,
                    self::scalarToInt($row['pid'])
                );
                if ($changed === 0) {
                    return 'unmatched';
                }
            } else {
                $changed = 0;
                $draftYear = self::scalarToInt($row['draft_year']);
                // The queue holds a name because a class re-upload renumbers every
                // row. Two rows with the name cannot be told apart, so write neither.
                $classRows = $draftYear !== $classYear ? [] : $this->fetchAll(
                    "SELECT `id` FROM `ibl_draft_class` WHERE `name` = ? LIMIT 2",
                    's',
                    $name
                );
                if (count($classRows) > 1) {
                    return 'unmatched';
                }
                if ($classRows !== []) {
                    $changed = $this->execute(
                        "UPDATE `ibl_draft_class` SET `college` = ? WHERE `id` = ? AND COALESCE(`college`, '') = ''",
                        'si',
                        $college,
                        self::scalarToInt($classRows[0]['id'])
                    );
                    // Approving a second college for a class row that has one would leave
                    // two that disagree, and FillCollegeStep then skips the player.
                    if ($changed === 0) {
                        return 'unmatched';
                    }
                }
                // The draft year keeps an older player with the same name out. Count
                // every namesake of that year, including one that has a college.
                $players = $this->fetchAll(
                    "SELECT `pid` FROM `ibl_plr` WHERE `name` = ? AND `draftyear` = ? LIMIT 2",
                    'si',
                    $name,
                    $draftYear
                );
                if (count($players) === 1) {
                    $changed += $this->execute(
                        "UPDATE `ibl_plr` SET `college` = ? WHERE `pid` = ? AND COALESCE(`college`, '') = ''",
                        'si',
                        $college,
                        self::scalarToInt($players[0]['pid'])
                    );
                }
            }

            $this->execute(
                "UPDATE `ibl_college_lookups`
                 SET `status` = 'approved', `approved_college` = ?, `reviewed_at` = NOW()
                 WHERE `id` = ?",
                'si',
                $college,
                $id
            );

            // A draft-class lookup is approved even when no player changed:
            // FillCollegeStep and enqueueDraftClassMissingCollege re-read approved
            // lookups, so the college is still used at the next .plr import or
            // class upload.
            return $changed > 0 ? 'approved' : 'approved_later';
        });
    }

    /**
     * Reject a suggestion. Never writes a player table.
     */
    public function reject(int $id): bool
    {
        return $this->execute(
            "UPDATE `ibl_college_lookups`
             SET `status` = 'rejected', `reviewed_at` = NOW()
             WHERE `id` = ? AND `status` IN ('suggested', 'unresolved')",
            'i',
            $id
        ) === 1;
    }
}
