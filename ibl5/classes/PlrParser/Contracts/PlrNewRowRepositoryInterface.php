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
 *     dc_name: string|null, dc_name_shared: bool,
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
     * the ibl_draft_class row with the same name. dc_name and the draft-class columns are
     * null when no such row exists.
     *
     * Each pid comes back once. A name is shared when two rookies or two class rows share it,
     * or Draft\ProspectName says it is shared in the rookie's draft year. A rookie with a
     * shared name gets the class row whose drafted ratings, age and position equal its own. If that does
     * not leave exactly one row for exactly one rookie, dc_name and the draft-class columns
     * are null and dc_name_shared is true.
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
     * Draft-class players with drafted 0 or NULL whose name, cut to 32 characters, matches no
     * ibl_plr.name. Ordered by ibl_draft_class.id. The player at 0-based position n gets pid
     * $firstPid + n, teamid 0, draftround 0 and draftpickno 0.
     *
     * @return list<RookieCandidate>
     */
    public function getUndraftedCandidates(int $firstPid): array;

    /**
     * Names of draft-class rows with drafted 0 or NULL that getUndraftedCandidates() leaves
     * out because an ibl_plr row has the name (cut to 32 characters). Ordered by
     * ibl_draft_class.id. A row is not listed when its name is on one class row only and a
     * player with that name has the same ratings, age and position, because that is the
     * same person.
     *
     * @return list<string>
     */
    public function getUndraftedNamesHeldByPlayers(): array;
}
