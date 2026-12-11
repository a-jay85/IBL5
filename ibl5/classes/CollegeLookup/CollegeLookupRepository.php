<?php

declare(strict_types=1);

namespace CollegeLookup;

use SimRecap\ParkPolicy;

/**
 * Every SQL statement of the college lookup feature.
 *
 * The queue CLI and the admin review page only construct this class. A model
 * suggestion is stored on the queue row and touches ibl_plr / ibl_draft_class
 * only through approve(). The claim, reclaim and park bodies copy
 * SimRecap\SimSummaryRepository so ParkPolicy stays the single routing owner.
 */
class CollegeLookupRepository extends \Database\BaseMysqliRepository
{
    /** First draft year the backfill covers. */
    public const BACKFILL_FROM_YEAR = 2005;

    /** Last draft year the backfill covers. */
    public const BACKFILL_TO_YEAR = 2008;

    /** True of every claimable row, whichever host asks. */
    private const CLAIMABLE = "`status` = 'pending' AND (`blocked_until` IS NULL OR `blocked_until` <= NOW())";

    private const CLAIMABLE_BY_ACTIONS = self::CLAIMABLE . " AND (`route` IN ('any','actions')"
        . " OR (`route` = 'mac' AND COALESCE(`routed_at`, `created_at`) <= NOW() - INTERVAL 15 MINUTE))";

    private const CLAIMABLE_BY_MAC = self::CLAIMABLE . " AND (`route` = 'mac'"
        . " OR (`route` IN ('any','actions') AND COALESCE(`routed_at`, `created_at`) <= NOW() - INTERVAL 45 MINUTE))";

    /**
     * Re-apply earlier approvals to a freshly uploaded class, then queue every
     * class row that still has no college. Returns the number of rows queued.
     */
    public function enqueueDraftClassMissingCollege(int $draftYear): int
    {
        $this->execute(
            "UPDATE `ibl_draft_class` dc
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
     * Claim the oldest pending row this host may take. The SELECT is a hint;
     * the UPDATE re-asserts every predicate and is the authority.
     *
     * @return array{id: int, kind: string, name: string, pos: string, age: ?int, draft_year: int}|null
     */
    public function claimNextPending(string $host): ?array
    {
        $row = $this->peekNextPending($host);
        if ($row === null) {
            return null;
        }

        $claimable = self::claimableSql($host);
        $claimed = $this->execute(
            "UPDATE `ibl_college_lookups`
             SET `status` = 'generating', `claimed_at` = NOW(),
                 `attempts` = `attempts` + 1, `blocked_until` = NULL
             WHERE `id` = ? AND " . $claimable,
            'i',
            $row['id']
        ) === 1;

        return $claimed ? $row : null;
    }

    /**
     * The row claimNextPending would take, without claiming it.
     *
     * @return array{id: int, kind: string, name: string, pos: string, age: ?int, draft_year: int}|null
     */
    public function peekNextPending(string $host): ?array
    {
        $claimable = self::claimableSql($host);
        $row = $this->fetchOne(
            "SELECT `id`, `target_kind`, `player_name`, `pos`, `age`, `draft_year`
             FROM `ibl_college_lookups`
             WHERE " . $claimable . " ORDER BY `id` ASC LIMIT 1"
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
     * Park a claimed row after a failed lookup, routed by ParkPolicy.
     * A ParkPolicy `failed` outcome becomes `unresolved`, so the commissioner
     * can type the value by hand.
     *
     * @return array{outcome: string, route: ?string, blocked_until: ?string}
     */
    public function parkByCause(int $id, string $host, string $cause, ?int $resetEpoch): array
    {
        ParkPolicy::assertHost($host);
        ParkPolicy::assertCause($cause);
        $none = ['outcome' => 'none', 'route' => null, 'blocked_until' => null];

        $row = $this->fetchOne(
            "SELECT `route`, `attempts`, `flaky_failures`, `transport_failures`, `usage_waits`,
                    `auth_failed_hosts`,
                    UNIX_TIMESTAMP(`created_at`) AS `created_epoch`, UNIX_TIMESTAMP(NOW()) AS `now_epoch`
             FROM `ibl_college_lookups`
             WHERE `id` = ? AND `status` = 'generating'",
            'i',
            $id
        );
        if ($row === null) {
            return $none;
        }

        $decision = ParkPolicy::decide($cause, $host, [
            'route' => self::scalarToString($row['route']),
            'attempts' => self::scalarToInt($row['attempts']),
            'flaky_failures' => self::scalarToInt($row['flaky_failures']),
            'transport_failures' => self::scalarToInt($row['transport_failures']),
            'usage_waits' => self::scalarToInt($row['usage_waits']),
            'auth_failed_hosts' => self::scalarToString($row['auth_failed_hosts']),
            'created_epoch' => self::scalarToInt($row['created_epoch']),
        ], $resetEpoch, self::scalarToInt($row['now_epoch']));

        $status = $decision['outcome'] === 'failed' ? 'unresolved' : 'pending';
        $blockedEpoch = self::scalarToInt($decision['blockedUntilEpoch']);
        $counters = $decision['counters'];

        $updated = $this->execute(
            "UPDATE `ibl_college_lookups`
             SET `status` = ?, `claimed_at` = NULL, `route` = ?, `last_cause` = ?,
                 `flaky_failures` = ?, `transport_failures` = ?, `usage_waits` = ?,
                 `auth_failed_hosts` = ?,
                 `attempts` = `attempts` - LEAST(`attempts`, ?),
                 `blocked_until` = IF(? > 0, FROM_UNIXTIME(?), NULL),
                 `routed_at` = IF(? > 0, FROM_UNIXTIME(?), NOW()),
                 `suggested_college` = IF(? = 'unresolved', NULL, `suggested_college`)
             WHERE `id` = ? AND `status` = 'generating'",
            'sssiiisiiiiisi',
            $status,
            $decision['route'],
            $cause,
            $counters['flaky_failures'],
            $counters['transport_failures'],
            $counters['usage_waits'],
            $counters['auth_failed_hosts'],
            $counters['attempts_refund'],
            $blockedEpoch,
            $blockedEpoch,
            $blockedEpoch,
            $blockedEpoch,
            $status,
            $id
        );
        if ($updated !== 1) {
            return $none;
        }

        $after = $this->fetchOne(
            "SELECT `blocked_until` FROM `ibl_college_lookups` WHERE `id` = ?",
            'i',
            $id
        );
        $blockedUntil = $after['blocked_until'] ?? null;

        return [
            'outcome' => $decision['outcome'],
            'route' => $decision['route'],
            'blocked_until' => is_string($blockedUntil) ? $blockedUntil : null,
        ];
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
     * it to the target player table. Returns approved, invalid or stale.
     */
    public function approve(int $id, string $college): string
    {
        $college = trim($college);
        if (!SuggestionValidator::isValidCollege($college)) {
            return 'invalid';
        }

        return $this->transactional(function () use ($id, $college): string {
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
                $this->execute(
                    "UPDATE `ibl_plr` SET `college` = ? WHERE `pid` = ?",
                    'si',
                    $college,
                    self::scalarToInt($row['pid'])
                );
            } else {
                $this->execute(
                    "UPDATE `ibl_draft_class` SET `college` = ? WHERE `name` = ?",
                    'ss',
                    $college,
                    $name
                );
                // The draft year keeps an older player with the same name out.
                $draftYear = self::scalarToInt($row['draft_year']);
                $match = $this->fetchOne(
                    "SELECT COUNT(*) AS `n` FROM `ibl_plr`
                     WHERE `name` = ? AND `draftyear` = ? AND COALESCE(`college`, '') = ''",
                    'si',
                    $name,
                    $draftYear
                );
                if ($match !== null && self::scalarToInt($match['n']) === 1) {
                    $this->execute(
                        "UPDATE `ibl_plr` SET `college` = ?
                         WHERE `name` = ? AND `draftyear` = ? AND COALESCE(`college`, '') = ''",
                        'ssi',
                        $college,
                        $name,
                        $draftYear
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

            return 'approved';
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

    /**
     * The predicates a row must meet before $host may claim it. The SELECT hint
     * and the claiming UPDATE share it, so the two cannot drift apart.
     *
     * @return self::CLAIMABLE_BY_ACTIONS|self::CLAIMABLE_BY_MAC
     */
    private static function claimableSql(string $host): string
    {
        ParkPolicy::assertHost($host);

        return match ($host) {
            'actions' => self::CLAIMABLE_BY_ACTIONS,
            default => self::CLAIMABLE_BY_MAC,
        };
    }
}
