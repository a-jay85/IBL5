package sim

import (
	"os"
	"path/filepath"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/result"
)

// foulRateGames and foulRateSeed fix the J27 rate-port fixture run: the
// golden bundle (one game per Simulate) over foulRateGames consecutive seeds.
const (
	foulRateGames = 200
	foulRateSeed  = 20240601
)

// foulRateBands holds [lo, hi] PF per team-game for each foul site on the
// fixture run. Each band is a value captured from one run of the tree after
// the live-outcome-map port (engine/docs/j27-live-outcome-map-port.md), ±10%
// with a floor of ±0.05. Re-capture them only on an
// intended output change.
// Re-captured 2026-11-28: the pl-0009 port of the possession-opening draws.
// Re-captured 2026-12-02: the pl-0013 pass-target draw. Late-game fouls are
// rare (0.018 to 0.081 across 400-game seed blocks), so that band is noise-wide.
// Re-captured 2026-12-02: the pl-0011 play-outcome selector port. Putbacks now
// retry a 3pt or turnover pick, and each selector pass draws a fallback roll.
// Re-captured 2026-12-02: the pl-0009 port moved the turnover path's
// offensive-foul draw to a raw draw. The odds stay 0.1, but the seeded stream
// shifts, so every later draw moves.
// Re-captured 2026-12-02: the pl-0025 port dropped the turnover path's injury
// draw and read the steal roll raw. Across five 200-game seed blocks the tree
// before this change already spanned 0.193 to 0.258 (shooting-three) and 0.950
// to 1.075 (offensive-turnover). After it the same blocks span 0.195 to 0.268
// and 1.060 to 1.080, so most of the move is seed noise.
// Re-captured 2026-12-02: the pl-0014 round read the clock jitter draw raw,
// moved its redraw onto rand_int and took the full-precision steal cap. Across
// five 200-game seed blocks the shooting-three rate averaged 0.235 before and
// 0.230 after (0.175 to 0.268), so the fixture block's drop is seed noise.
// Re-captured 2026-12-02: the pl-0031 block sum added one discarded draw
// before each 2pt and 3pt make roll. It changes no odds, only the stream.
// Across six 200-game seed blocks after it, shooting-three spans 0.212 to
// 0.268 and offensive-turnover 1.042 to 1.133, so the fixture block's rise is
// seed noise.
// Re-captured 2026-12-02: the pl-0032 round sent field-goal make rolls through
// the shot-variety roll, which draws through rand_int and redraws on a used
// bucket. Across six 200-game seed blocks, shooting-three averaged 0.220
// before (0.180 to 0.255) and 0.226 after (0.195 to 0.287), so the fixture
// block's drop is seed noise.
// Re-captured 2026-12-02: the pl-0009 round read the shooting-foul draw raw.
// The odds stay 0.5, but the seeded stream shifts. Across six 200-game seed
// blocks, shooting-two spanned 0.807 to 0.870 before and 0.782 to 0.855 after,
// and late-game 0.030 to 0.068 before and 0.035 to 0.095 after, so the
// fixture block's moves are seed noise.
// Re-captured 2026-12-03: the pl-0034 port added the defender pick, two draws
// on every foul, and charges each foul to the picked defender. Across six
// 200-game seed blocks, shooting-three spanned 0.195 to 0.253 before and 0.207
// to 0.265 after, and non-shooting 0.750 to 0.843 before and 0.730 to 0.828
// after, so the fixture block's moves are seed noise.
// Re-captured 2026-12-03: the pl-0035 port added the substitution sweep's
// fixed draws, 50 or 60 on every foul. It changes no odds, only the stream.
// Across six 200-game seed blocks, shooting-three spanned 0.190 to 0.250
// before and 0.165 to 0.265 after, and late-game 0.033 to 0.092 before and
// 0.018 to 0.098 after, so the fixture block's moves are seed noise.
// Re-captured 2026-12-03: the pl-0022 port added two raw draws after every
// free-throw make roll. It changes no odds, only the stream. Across six
// 200-game seed blocks, shooting-three spanned 0.165 to 0.265 before and 0.203
// to 0.247 after, and non-shooting 0.725 to 0.805 before and 0.725 to 0.848
// after, so the fixture block's moves are seed noise.
// Re-captured 2026-12-03: the pl-0012 port read the rebound team pick's roll
// raw, scaled to [0, 100). The odds move by at most 1/32768, but the seeded
// stream shifts. Across six 200-game seed blocks, offensive-turnover spanned
// 1.000 to 1.120 before and 0.960 to 1.095 after, and the offensive-rebound
// share 0.360 to 0.370 before and 0.359 to 0.370 after, so the fixture
// block's moves are seed noise.
// Re-captured 2026-12-03: the pl-0025 rebounder port takes the pick's roll
// raw and then a randInt(5) default, one more draw per rebound. The band odds
// stay the same. Across eighteen 200-game seed blocks, non-shooting averaged
// 0.791 before (0.735 to 0.868) and 0.744 after (0.662 to 0.882). The old pick
// with one dummy draw added averaged 0.764 (0.688 to 0.845), so most of the
// move comes from the stream shift alone.
// Re-captured 2026-12-03: the pl-0036 port added three raw draws after every
// defensive rebounder pick. It changes no odds, only the stream. Across
// eighteen 200-game seed blocks, non-shooting averaged 0.744 before (0.662 to
// 0.882) and 0.768 after (0.720 to 0.815), and non-shooting-bonus 0.018 before
// (0.010 to 0.030) and 0.014 after (0.003 to 0.022), so the fixture block's
// moves are seed noise.
// Re-captured 2026-12-03: the pl-0037 port made an offensive board keep the
// ball only when the rebound-follow roll passes and the retention roll falls
// under orebProbability. Putback attempts fell from 21156 to 7820 and made 2s
// from 47373 to 37191 over the 500 and-one fixture seeds, so the shot-driven
// foul sites fell for real. Across six 200-game seed blocks after the port,
// shooting-two spanned 0.588 to 0.710, non-shooting 0.613 to 0.660, and
// and-one-made-two 1.762 to 2.018. The fixture block sets the new centers.
// Re-captured 2026-12-03: the pl-0038 port added three raw draws after every
// block of a missed two. It changes no odds, only the stream. Across six
// 200-game seed blocks, offensive-turnover spanned 0.938 to 1.087 before and
// 0.887 to 1.060 after, so the fixture block's drop is seed noise.
// Re-captured 2026-12-03: the pl-0008 port added the three block-text draws
// after a block of a missed three too. It changes no odds, only the stream.
// Across six 200-game seed blocks, shooting-two spanned 0.615 to 0.698 before
// and 0.657 to 0.698 after, and offensive-turnover 0.890 to 1.025 before and
// 0.880 to 1.040 after, so the fixture block's moves are seed noise.
// Re-captured 2026-12-06: the pl-0014 fix stopped flooring a defender's
// negative energy at 0 in the steal pool, which moves the stream wherever such
// a defender's steal bin shrinks. Across six 200-game seed blocks, shooting-two
// spanned 0.657 to 0.698 before and 0.613 to 0.703 after, with the fixture block
// the low end, so its drop is seed noise and only shooting-two re-centers.
// Re-captured 2026-12-07: the pl-0039 retention bar keeps more offensive
// boards, and a putback can only shoot a two or draw a foul. Across six
// 200-game seed blocks, non-shooting spanned 0.615 to 0.700 before and 0.640
// to 0.730 after, and and-one-made-two 1.790 to 1.978 before and 1.988 to
// 2.107 after, so both re-center. Shooting-two spanned 0.665 to 0.730 before
// and 0.640 to 0.752 after, so its move is seed noise; it re-centers because
// the fixture block left the old band.
// Re-captured 2026-12-07: the pl-0035 call-site port added the substitution
// sweep's fixed draws after every plain turnover, twice after every offensive
// foul, and at every period end. It changes no odds, only the stream. Across
// six 200-game seed blocks, non-shooting spanned 0.620 to 0.730 before and
// 0.598 to 0.677 after, with the fixture block the low end, so its drop is
// seed noise and only non-shooting re-centers.
// Re-captured 2026-12-07: the pl-0019 base-time port moved the stored
// possession time from 16.0 to 13.0, so a game holds about 19% more
// possessions and more fouls per team-game. Across six 200-game seed blocks,
// shooting-two spanned 0.660 to 0.718 before and 0.780 to 0.870 after,
// non-shooting 0.595 to 0.772 before and 0.772 to 0.877 after,
// and-one-made-two 1.942 to 2.062 before and 2.243 to 2.388 after, and
// offensive-turnover 0.907 to 1.022 before and 1.107 to 1.265 after. All four
// re-center on the fixture block. Shooting-three, late-game and
// non-shooting-bonus stay inside their bands.
// Re-captured 2026-12-08: the pl-0014 round kept the ball with the offense
// after an offensive board whose retention roll failed. Across six 200-game
// seed blocks, shooting-three spanned 0.228 to 0.268 before and 0.195 to 0.328
// after, and offensive-turnover 1.093 to 1.275 before and 1.058 to 1.240
// after. The ranges overlap, so the fixture block's moves are mostly seed
// noise, and only those two bands re-center on it.
// Re-captured 2026-12-08: the pl-0035 live sweep replaced the fixed sweep
// draws with the ported sweep, whose draw count varies with the players'
// fouls and energy, and the fixture gained roster positions for the sub
// ladder. Across six 200-game seed blocks, non-shooting spanned 0.723 to
// 0.887 before and 0.760 to 0.905 after, and offensive-turnover 1.058 to
// 1.350 before and 1.083 to 1.272 after. The ranges overlap, so the fixture
// block's moves are seed noise, and only those two bands re-center on it.
// Re-captured 2026-12-08: the pl-0011 round dropped the scaled home-court
// addend from the 2pt weight (FUN_004e1ba0 never adds HCA to it). Across six
// 200-game seed blocks, and-one-made-two spanned 2.243 to 2.388 at the 2026-12-07 capture and
// 2.312 to 2.495 after, with the fixture block the high end. Only that band
// re-centers on it; the other six stay inside their bands.
// Re-captured 2026-12-09: the pl-0041 round runs a rebound after a missed
// last free throw, so an offensive board can keep a foul trip alive. Across
// six 200-game seed blocks, non-shooting spanned 0.825 to 0.853 before and
// 0.735 to 0.858 after, and offensive-turnover 1.210 to 1.373 before and
// 1.212 to 1.403 after. The ranges overlap, so the fixture block's moves are
// seed noise, and only those two bands re-center on it.
// Re-captured 2026-12-09: the pl-0014 energy port charges energy and minutes
// only when a substitution sweep starts, not at every possession step, so the
// steal roll reads fresher energies. Across six 200-game seed blocks,
// shooting-two spanned 0.785 to 0.868 before and 0.748 to 0.860 after, with
// the fixture block the low end. The ranges overlap, so its drop is seed
// noise, and only shooting-two re-centers. The other eight stay inside their
// bands.
// Re-captured 2026-12-10: late-game forcing now rolls before the shot type and
// on fast breaks. Across eight 200-game seed blocks, shooting-two spanned 0.780
// to 0.907 (mean 0.861) before and 0.760 to 0.910 (mean 0.863) after. The
// ranges overlap, so the fixture block's 0.838 is seed noise, and only
// shooting-two re-centers, on the eight-block mean.
// Re-captured 2026-12-10: the fixture carries ratings only, so its players now
// tip off with the energy of withRatingStandIns rather than a stamina of 50.
// Fresher defenders steal more, and a steal comes before the offensive foul
// on a turnover. Without the energy change the fixture block reads 1.258; with
// it the eight-block mean is 1.069. Only offensive-turnover re-centers.
var foulRateBands = map[result.FoulSite][2]float64{
	result.FoulSiteUnknown:     foulRateBand(0, 0.10),
	result.FoulSiteShootingTwo: foulRateBand(0.863, 0.10),
	// Floor 0.213: the period-opening possession rule (#4659) moved this rate just under 0.223.
	result.FoulSiteShootingThree:     {0.213, 0.323},
	result.FoulSiteAndOne:            foulRateBand(0, 0.10),
	result.FoulSiteNonShooting:       foulRateBand(0.805, 0.10),
	result.FoulSiteLateGame:          foulRateBand(0.060, 0.10),
	result.FoulSiteAndOneMadeTwo:     foulRateBand(2.495, 0.10),
	result.FoulSiteNonShootingBonus:  foulRateBand(0.018, 0.10),
	result.FoulSiteOffensiveTurnover: foulRateBand(1.069, 0.10),
}

// foulRateBand widens a captured rate by frac of itself, with a floor of ±0.05.
func foulRateBand(v, frac float64) [2]float64 {
	d := max(frac*v, 0.05)
	return [2]float64{v - d, v + d}
}

// TestFoulRatesByTypeFixture pins per-type foul rates on a fast fixture run,
// so a revert of a J27 rate-port knob fails here without the archive walk.
func TestFoulRatesByTypeFixture(t *testing.T) {
	in, err := os.ReadFile(filepath.Join("testdata", "bundle.json"))
	if err != nil {
		t.Fatalf("read fixture: %v", err)
	}
	b, err := bundle.Decode(in)
	if err != nil {
		t.Fatalf("decode fixture: %v", err)
	}
	counts := map[result.FoulSite]int{}
	games := 0
	for i := uint64(0); i < foulRateGames; i++ {
		for _, g := range Simulate(b, foulRateSeed+i).Games {
			games++
			for _, e := range g.Events {
				if e.Kind == result.EventFoul {
					counts[e.FoulSite]++
				}
			}
		}
	}
	if games == 0 {
		t.Fatal("fixture run simulated no games")
	}
	teamGames := float64(2 * games)
	for _, site := range result.FoulSites {
		rate := float64(counts[site]) / teamGames
		t.Logf("FOUL_RATE site=%s per_team_game=%.3f", site, rate)
		band, ok := foulRateBands[site]
		if !ok {
			continue
		}
		if rate < band[0] || rate > band[1] {
			t.Errorf("site %s: %.3f PF per team-game, want within [%.3f, %.3f]", site, rate, band[0], band[1])
		}
	}
	if len(foulRateBands) == 0 {
		t.Error("foulRateBands is empty")
	}
}
