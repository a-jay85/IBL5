package offseason

import (
	"errors"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// rollFor gives the raw value that makes a 1-to-n roll come out as k.
func rollFor(k, n int) int { return raw((float64(k) - 0.5) / float64(n)) }

func TestCampProspectsNeedEveryPosition(t *testing.T) {
	players := onePerPosition()
	if err := campProspects(buildRoster(t, players...), rng.New(1)); err != nil {
		t.Errorf("a full league gives %v", err)
	}
	var missing *UndeterminedDrawsError
	if err := campProspects(buildRoster(t, players[1:]...), rng.New(1)); !errors.As(err, &missing) {
		t.Errorf("err = %v with no point guard, want *UndeterminedDrawsError", err)
	}
	in := campSave(t)
	in.PLR = buildPLR(t, players[:4]...)
	if _, err := Camp(in, rng.New(1)); !errors.As(err, &missing) {
		t.Errorf("Camp err = %v with no center, want *UndeterminedDrawsError", err)
	}
}

func TestProspectPoolBounds(t *testing.T) {
	at := func(slot, gp, minutes int) player {
		p := starter(slot, slot, 25, 28)
		p.stats[colGP], p.stats[colMIN] = gp, minutes
		return p
	}
	ro := buildRoster(t, at(1, 80, 2400), at(2, 20, 641), at(3, 19, 2000), at(4, 80, 640), at(961, 82, 2400))
	season := mostGames(ro)
	if season != 80 {
		t.Errorf("season = %d games, want 80", season)
	}
	if got := len(prospectPool(ro, season)); got != 2 {
		t.Errorf("pool has %d players, want slots 1 and 2 only", got)
	}
}

func TestRollNameRollsAgain(t *testing.T) {
	var same [2]int
	for same = range sameName {
		break
	}
	r := replayOf(t, rollFor(1, 1000), rollFor(lastNameCount+1, 3000),
		rollFor(same[0], 1000), rollFor(same[1], 3000), rollFor(1, 1000), rollFor(1, 3000), 0)
	rollName(r)
	want := 6
	if sameName[[2]int{1, 1}] {
		t.Fatal("names 1 and 1 are the same word, pick another pair")
	}
	if got := len(r.Draws()); got != want {
		t.Errorf("took %d draws, want %d", got, want)
	}
}

func TestRollAge(t *testing.T) {
	for _, c := range []struct {
		rolls []int
		want  int
	}{
		{[]int{rollFor(1, 4)}, 20},
		{[]int{rollFor(4, 4), rollFor(1, 6)}, 19},
		{[]int{rollFor(4, 4), rollFor(5, 6), rollFor(8, 8)}, 25},
	} {
		if got := rollAge(replayOf(t, c.rolls...)); got != c.want {
			t.Errorf("age = %d, want %d", got, c.want)
		}
	}
}

func TestClampRating(t *testing.T) {
	for _, c := range []struct {
		base float64
		roll int
		want int
	}{{6.691, 2, 6}, {1.93, 3, 2}, {4.5, 3, 4}, {0, 1, 1}, {15, 3, 9}} {
		if got := clampRating(c.base, c.roll); got != c.want {
			t.Errorf("clampRating(%v, %d) = %d, want %d", c.base, c.roll, got, c.want)
		}
	}
}

// TestCapStatsRerolls pins the order of the rerolls for a line with every stat
// out of range.
func TestCapStatsRerolls(t *testing.T) {
	p := prospectStats{twoPct: 0.9, ftPct: 0.95, threePct: 0.6, twoA: 10, threeA: 4, fta: 1, pf: 5, ast: 8, to: 1}
	r := replayOf(t, rollFor(25, 75), rollFor(25, 100), rollFor(25, 100), raw(0.5), raw(0.5), raw(0.5))
	p.capStats(r)
	if got := len(r.Draws()); got != 6 {
		t.Errorf("took %d draws, want 6", got)
	}
	for name, v := range map[string][2]float64{
		"two-point rate": {p.twoPct, 0.525}, "free throw rate": {p.ftm / p.fta, 0.85},
		"three-point rate": {p.threePct, 0.35}, "fouls": {p.pf, 4.25}, "turnovers": {p.to, 8 / 3.5},
		"free throws": {p.fta, 10 * (1.0/60 + 1.0/6)},
	} {
		if d := v[0] - v[1]; d > 1e-3 || d < -1e-3 {
			t.Errorf("%s = %v, want %v", name, v[0], v[1])
		}
	}
}
