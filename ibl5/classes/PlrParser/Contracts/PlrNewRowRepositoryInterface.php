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
     * the ibl_draft_class row with the same name. dc_name and the draft-class columns are
     * null when no such row exists.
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
}
