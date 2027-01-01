<?php

declare(strict_types=1);

namespace PlrParser;

use PlrParser\Contracts\PlrNewRowRepositoryInterface;

/**
 * Turns rookie candidates from the database into the inputs PlrNewRowWriter needs.
 *
 * Pure: no database or file access. A draft-class column the commissioner left blank
 * falls back to PlrRookieDefaults (or the position's average body).
 *
 * @phpstan-import-type RookieCandidate from PlrNewRowRepositoryInterface
 * @phpstan-type NewRowInput array{
 *     name: string, age: int, pid: int, teamid: int, peak: int, pos: string,
 *     stats: array<string, int>, digits: array<string, int>,
 *     clutch: int, consistency: int, talent: int, skill: int, intangibles: int,
 *     height: int, weight: int, draftRound: int, draftPick: int
 * }
 */
final class PlrRookieRowAssembler
{
    /**
     * @param list<RookieCandidate> $candidates
     * @param array<string, array{height_in: int, weight_lb: int}> $bodyAverages by position, plus 'ALL'
     * @param array<int, int> $pidsInFile pids that already have a row in the .plr file (keys ignored)
     * @return array{inputs: list<NewRowInput>, warnings: list<string>}
     */
    public static function assemble(array $candidates, array $bodyAverages, array $pidsInFile): array
    {
        $inFile = array_flip($pidsInFile);
        $converter = new PlrStatLineConverter();
        $inputs = [];
        $warnings = [];

        foreach ($candidates as $candidate) {
            if (isset($inFile[$candidate['pid']])) {
                continue;
            }
            if ($candidate['dc_name'] === null) {
                $reason = $candidate['dc_name_shared']
                    ? ') shares a name with another prospect and no single ibl_draft_class row matches; no .plr row written'
                    : ') has no ibl_draft_class row; no .plr row written';
                $warnings[] = 'WARNING: pid ' . $candidate['pid'] . ' (' . $candidate['name'] . $reason;
                continue;
            }

            $games = $candidate['games'] ?? PlrRookieDefaults::GAMES;
            $avgMin = $candidate['avg_min'] ?? PlrRookieDefaults::AVG_MIN;
            $pf = $candidate['pf'] ?? (int) round(PlrRookieDefaults::PF_PER_1000_MIN * $games * $avgMin / 1000);

            // Draft-class column => converter key: fga->r2ga, fgp->r2gp, fta->rfta, ftp->rftp,
            // r_3ga->r3ga, r_3gp->r3gp, orb->rorb, drb->rdrb, ast->rast, stl->rstl, tvr->rtvr, blk->rblk.
            // fga lands in the 2-point-attempt slot, the same one ibl_plr.r_fga holds (plr 555).
            $ratings = [
                'r2ga' => $candidate['fga'] ?? 0,
                'r2gp' => $candidate['fgp'] ?? 0,
                'rfta' => $candidate['fta'] ?? 0,
                'rftp' => $candidate['ftp'] ?? 0,
                'r3ga' => $candidate['r_3ga'] ?? 0,
                'r3gp' => $candidate['r_3gp'] ?? 0,
                'rorb' => $candidate['orb'] ?? 0,
                'rdrb' => $candidate['drb'] ?? 0,
                'rast' => $candidate['ast'] ?? 0,
                'rstl' => $candidate['stl'] ?? 0,
                'rtvr' => $candidate['tvr'] ?? 0,
                'rblk' => $candidate['blk'] ?? 0,
            ];

            try {
                $stats = $converter->calculateStats($ratings, $games, $avgMin, $pf);
            } catch (\InvalidArgumentException $e) {
                $warnings[] = 'WARNING: pid ' . $candidate['pid'] . ' (' . $candidate['name'] . '): '
                    . $e->getMessage() . '; no .plr row written';
                continue;
            }

            $body = $bodyAverages[$candidate['pos']] ?? $bodyAverages['ALL'] ?? null;

            $inputs[] = [
                'name' => $candidate['name'],
                'age' => $candidate['age'],
                'pid' => $candidate['pid'],
                'teamid' => $candidate['teamid'],
                'peak' => $candidate['peak_age'] ?? $candidate['age'] + PlrRookieDefaults::PEAK_AGE_OFFSET,
                'pos' => $candidate['pos'],
                'stats' => $stats,
                'digits' => [
                    'oo' => $candidate['oo'],
                    'od' => $candidate['od'],
                    'do' => $candidate['r_drive_off'],
                    'dd' => $candidate['dd'],
                    'po' => $candidate['po'],
                    'pd' => $candidate['pd'],
                    'to' => $candidate['r_trans_off'],
                    'td' => $candidate['td'],
                ],
                'clutch' => $candidate['clutch'] ?? PlrRookieDefaults::CLUTCH,
                'consistency' => $candidate['consistency'] ?? PlrRookieDefaults::CONSISTENCY,
                'talent' => $candidate['talent'],
                'skill' => $candidate['skill'],
                'intangibles' => $candidate['intangibles'],
                'height' => $candidate['height_in'] ?? $body['height_in'] ?? PlrRookieDefaults::FALLBACK_HEIGHT_IN,
                'weight' => $candidate['weight_lb'] ?? $body['weight_lb'] ?? PlrRookieDefaults::FALLBACK_WEIGHT_LB,
                'draftRound' => $candidate['draftround'],
                'draftPick' => $candidate['draftpickno'],
            ];
        }

        return ['inputs' => $inputs, 'warnings' => $warnings];
    }
}
