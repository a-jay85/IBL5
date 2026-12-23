<?php

declare(strict_types=1);

namespace PlrParser\Contracts;

/**
 * Database reads for the offseason export's new rookie rows.
 *
 * @phpstan-type RookieCandidate array{
 *     pid: int, teamid: int, name: string, age: int, pos: string,
 *     oo: int, od: int, r_drive_off: int, dd: int, po: int, pd: int, r_trans_off: int, td: int,
 *     talent: int, skill: int, intangibles: int, draftround: int, draftpickno: int,
 *     dc_name: string|null,
 *     fga: int|null, fgp: int|null, fta: int|null, ftp: int|null, r_3ga: int|null, r_3gp: int|null,
 *     orb: int|null, drb: int|null, ast: int|null, stl: int|null, tvr: int|null, blk: int|null,
 *     height_in: int|null, weight_lb: int|null, peak_age: int|null, clutch: int|null,
 *     consistency: int|null, games: int|null, avg_min: int|null, pf: int|null
 * }
 */
interface PlrNewRowRepositoryInterface
{
    /**
     * Players shaped like a fresh draft pick (no experience, not retired), each joined to
     * the ibl_draft_class row with the same name, one entry per pid. When several class rows
     * share the name, the one whose position, age and ratings equal the player's is used.
     * dc_name and the draft-class columns are null when no row exists, or when several share
     * the name and none or more than one matches.
     *
     * @return list<RookieCandidate>
     */
    public function getRookieCandidates(): array;

    /**
     * Average height (inches) and weight (pounds) of active players, keyed by position.
     * The key 'ALL' holds the average over every position.
     *
     * @return array<string, array{height_in: int, weight_lb: int}>
     */
    public function getPositionBodyAverages(): array;

    /**
     * True when the latest draft year with any made pick still has an open pick.
     */
    public function hasOpenDraftPicks(): bool;

    /**
     * True when at least one draft-class player has drafted = 1. False before the first pick,
     * and after a fresh upload of the draft class.
     */
    public function hasDraftedClassPlayer(): bool;

    /**
     * Highest ibl_plr.pid that fits the 6-digit .plr pid field, 0 when there is none.
     * A wider pid (the 4040404 placeholder player, for one) can never be in a .plr file, so
     * it cannot collide with a new row. Counting it would push new pids past the field width.
     */
    public function getMaxPid(): int;

    /**
     * Draft-class players with drafted 0 or NULL whom no ibl_plr row with the same name (cut
     * to 32 characters) accounts for. A same-name row is somebody else when it holds a draft
     * round and either comes from an earlier draft year or is explained by a drafted class row
     * with that name. Every other same-name row blocks.
     * Ordered by ibl_draft_class.id. The player at 0-based position n gets pid $firstPid + n,
     * teamid 0, draftround 0 and draftpickno 0.
     *
     * @return list<RookieCandidate>
     */
    public function getUndraftedCandidates(int $firstPid): array;
}
