<?php

declare(strict_types=1);

namespace PlrParser;

/**
 * Port of the JSB Player Editor's "Calculate Stats" and "Calculate Ratings" buttons.
 *
 * Operation order, truncation and rounding calls mirror the checked Python
 * reference (conv.py) exactly. Do not rewrite with integer arithmetic: the float
 * order decides which side of an integer boundary a count lands on.
 *
 * Stats -> ratings applies a minutes-per-game factor; ratings -> stats does not
 * (the GUI ignores it there), so the round trip is only faithful at AvgMin >= 24.
 *
 * @phpstan-type Ratings array{r2ga: int, r2gp: int, rfta: int, rftp: int, r3ga: int, r3gp: int, rorb: int, rdrb: int, rast: int, rstl: int, rtvr: int, rblk: int}
 * @phpstan-type StatLine array{g: int, min: int, fgm: int, fga: int, ftm: int, fta: int, tgm: int, tga: int, orb: int, reb: int, ast: int, stl: int, to: int, blk: int}
 */
final class PlrStatLineConverter
{
    private const K_2GA = 159.467;
    private const K_FTA = 338.026;
    private const K_3GA = 374.95;
    private const K_ORB = 350.37;
    private const K_DRB = 305.734;
    private const K_AST = 282.33;
    private const K_STL = 827.6;
    private const K_BLK = 516.12;
    private const K_TO = 413.785;

    /**
     * @param Ratings $ratings Ratings, 0-99
     * @return array{g: int, min: int, fgm: int, fga: int, ftm: int, fta: int, tgm: int, tga: int, orb: int, reb: int, ast: int, stl: int, to: int, blk: int, pf: int}
     * @throws \InvalidArgumentException when $avgMin is outside the supported range
     */
    public function calculateStats(array $ratings, int $games, int $avgMin, int $pf): array
    {
        if ($avgMin < PlrRookieDefaults::MIN_AVG_MIN || $avgMin > PlrRookieDefaults::MAX_AVG_MIN) {
            throw new \InvalidArgumentException(sprintf(
                'AvgMin %d is outside %d..%d',
                $avgMin,
                PlrRookieDefaults::MIN_AVG_MIN,
                PlrRookieDefaults::MAX_AVG_MIN,
            ));
        }

        $min = $games * $avgMin;

        $twoGa = (int) (($ratings['r2ga'] + 1) * $min / self::K_2GA);
        $fta = (int) (($ratings['rfta'] + 1) * $min / self::K_FTA);
        $threeGa = (int) (($ratings['r3ga'] + 1) * $min / self::K_3GA);
        $orb = (int) (($ratings['rorb'] + 1) * $min / self::K_ORB);
        $drb = (int) (($ratings['rdrb'] + 1) * $min / self::K_DRB);
        $ast = (int) (($ratings['rast'] + 1) * $min / self::K_AST);
        $stl = (int) (($ratings['rstl'] + 1) * $min / self::K_STL);
        $blk = (int) (($ratings['rblk'] + 1) * $min / self::K_BLK);
        $to = (int) ((101 - $ratings['rtvr']) * $min / self::K_TO);

        $twoGm = (int) ($ratings['r2gp'] / 100 * $twoGa + 0.5);
        $threeGm = (int) ($ratings['r3gp'] / 100 * $threeGa);
        $ftm = (int) ($ratings['rftp'] / 100 * $fta + 0.5);

        return [
            'g' => $games,
            'min' => $min,
            'fgm' => $twoGm + $threeGm,
            'fga' => $twoGa + $threeGa,
            'ftm' => $ftm,
            'fta' => $fta,
            'tgm' => $threeGm,
            'tga' => $threeGa,
            'orb' => $orb,
            'reb' => $drb + $orb,
            'ast' => $ast,
            'stl' => $stl,
            'to' => $to,
            'blk' => $blk,
            'pf' => $pf,
        ];
    }

    /**
     * @param StatLine $statLine
     * @return Ratings
     * @throws \InvalidArgumentException when the stat line has no minutes
     */
    public function calculateRatings(array $statLine): array
    {
        $min = $statLine['min'];
        $games = $statLine['g'];
        if ($min <= 0) {
            throw new \InvalidArgumentException('Stat line has no minutes');
        }

        $factor = $games > 0 ? min(1.0, ($min / $games + 72) / 96) : 1.0;

        return [
            'r2ga' => $this->perMinute(self::K_2GA, $statLine['fga'] - $statLine['tga'], $min, $factor),
            'r2gp' => $this->percentage($statLine['fgm'] - $statLine['tgm'], $statLine['fga'] - $statLine['tga']),
            'rfta' => $this->perMinute(self::K_FTA, $statLine['fta'], $min, $factor),
            'rftp' => $this->percentage($statLine['ftm'], $statLine['fta']),
            'r3ga' => $this->perMinute(self::K_3GA, $statLine['tga'], $min, $factor),
            'r3gp' => $this->percentage($statLine['tgm'], $statLine['tga']),
            'rorb' => $this->perMinute(self::K_ORB, $statLine['orb'], $min, $factor),
            'rdrb' => $this->perMinute(self::K_DRB, $statLine['reb'] - $statLine['orb'], $min, $factor),
            'rast' => $this->perMinute(self::K_AST, $statLine['ast'], $min, $factor),
            'rstl' => $this->perMinute(self::K_STL, $statLine['stl'], $min, $factor),
            'rtvr' => $this->clamp((int) (101 - self::K_TO * $statLine['to'] / $min * $factor)),
            'rblk' => $this->perMinute(self::K_BLK, $statLine['blk'], $min, $factor),
        ];
    }

    private function perMinute(float $k, int $count, int $min, float $factor): int
    {
        return $this->clamp((int) ($k * $count / $min * $factor));
    }

    /** 100 * made / attempted, exact .5 rounding down, capped at 99; 0 with no attempts. */
    private function percentage(int $made, int $attempted): int
    {
        if ($attempted <= 0) {
            return 0;
        }

        return min(99, (int) ceil(100 * $made / $attempted - 0.5));
    }

    private function clamp(int $value): int
    {
        return max(0, min(99, $value));
    }
}
