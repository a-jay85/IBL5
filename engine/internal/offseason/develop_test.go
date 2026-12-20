package offseason

import (
	"math"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/rng"
)

func TestPeakLoopStopsAtFirstHighRoll(t *testing.T) {
	ro := buildRoster(t, starter(1, 10, 25, 28))
	r := replayOf(t, raw(0.3), raw(0.4), raw(0.6), raw(0.1))
	if got := peakLoop(ro.at(1), r); got != 30 {
		t.Errorf("rolled peak = %d, want 30", got)
	}
	if got := len(r.Draws()); got != 3 {
		t.Errorf("took %d draws, want 3", got)
	}
	if got := ro.at(1).num(offPeak, widthStat); got != 28 {
		t.Errorf("stored peak = %d, want it left at 28", got)
	}
}

func TestDevStatGatedDraws(t *testing.T) {
	cases := []struct {
		name  string
		delta int
		roll  float64
		want  int
	}{
		{"before the peak", 3, 0.5, 3},
		{"at the peak", 0, 0.5, 4},
		{"6 past the peak", -6, 0.5, 3},
		{"7 past the peak", -7, 0.5, 4},
		{"wild change", 3, 0, 4},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			r := replay(t, 8, raw(c.roll))
			devStat(c.delta, 1, 3, 3, r)
			if got := len(r.Draws()); got != c.want {
				t.Errorf("took %d draws, want %d", got, c.want)
			}
		})
	}
}

func TestDevStatValues(t *testing.T) {
	// 3 years before the peak, skill 3, drive 3: up = 1, so a spread roll of 72
	// keeps the scale at 2/3. f = 1 and size = 3 / (2/3) = 4.5, so half of the
	// 9-point range is 4.5 points of growth.
	// 3 years after it: down = 1, scale 12, size = 1/36, and half of the range
	// is 1/36 of a point of decline.
	for _, c := range []struct {
		delta int
		want  float64
	}{{3, 1.045}, {-3, 1 - 1.0/3600}} {
		got := devStat(c.delta, 1, 3, 3, replay(t, 3, raw(0.5)))
		if math.Abs(got-c.want) > 1e-12 {
			t.Errorf("devStat(%d) = %v, want %v", c.delta, got, c.want)
		}
	}
}

func TestDevelopRecordDrawCount(t *testing.T) {
	// With every roll at one half: 21 devStat calls of 3 draws, 2 percentage
	// noise rolls, 2 rolls for each of 8 ratings, then weight, minutes and
	// games. A player under 22 also rolls for height.
	const base = 21*3 + 2 + 8*2 + 3
	for _, c := range []struct{ age, want int }{{21, base + 1}, {22, base}, {26, base}} {
		ro := buildRoster(t, starter(1, 10, c.age, 30))
		r := replay(t, base+5, raw(0.5))
		if err := developRecord(ro.at(1), 0.5, 82, neutralCoach, r); err != nil {
			t.Fatal(err)
		}
		if got := len(r.Draws()); got != c.want {
			t.Errorf("age %d took %d draws, want %d", c.age, got, c.want)
		}
	}
}

func TestDevelopSkipsUnnamedPastTeamBlocks(t *testing.T) {
	blank := buildRoster(t, player{slot: 900}).at(900)
	for _, c := range []struct {
		name string
		rec  record
		slot int
		want int
	}{
		{"no record, last team's last slot", nil, 840, 0},
		{"no record, past the blocks", nil, 841, 1},
		{"blank record, past the blocks", blank, 900, 1},
		{"slot 0", nil, 0, 0},
	} {
		t.Run(c.name, func(t *testing.T) {
			r := replay(t, 4, raw(0.5))
			if err := developSlot(c.rec, c.slot, testTeams, 0.5, 82, r); err != nil {
				t.Fatal(err)
			}
			if got := len(r.Draws()); got != c.want {
				t.Errorf("took %d draws, want %d", got, c.want)
			}
		})
	}
}

func TestDevelopKeepsLineBelievable(t *testing.T) {
	for seed := uint64(1); seed <= 200; seed++ {
		ro := buildRoster(t, starter(1, 10, 19+int(seed%20), 28))
		rec := ro.at(1)
		if err := developRecord(rec, 0.8, 82, neutralCoach, rng.New(seed)); err != nil {
			t.Fatal(err)
		}
		s := rec.stats()
		if s[colGP] < 1 || s[colGP] > 82 || s[colMIN] < 1 || s[colMIN] > 82*41 ||
			s[colFGM] > s[colFGA] || s[colFTM] > s[colFTA] || s[colORB] > s[colREB] {
			t.Errorf("seed %d gave the line %v", seed, s)
		}
		for i := 0; i < groupCount; i++ {
			if g := rec.num(offGroupRatings+i*widthPair, widthPair); g < 1 || g > 9 {
				t.Errorf("seed %d gave rating %d the value %d", seed, i, g)
			}
		}
	}
}

func TestTurnoverFloorDrawsForEmptyLines(t *testing.T) {
	few := starter(1, 10, 25, 28)
	few.stats[colTO] = 20
	ro := buildRoster(t, few, starter(2, 11, 25, 28), player{slot: 3}, player{slot: 1321})
	r := replay(t, lastPlayerSlot+1, raw(0.5))
	if err := turnoverFloor(ro, r); err != nil {
		t.Fatal(err)
	}
	// Every slot from 0 to 1440 draws but slot 2, whose line is fine.
	if got := len(r.Draws()); got != lastPlayerSlot {
		t.Errorf("took %d draws, want %d", got, lastPlayerSlot)
	}
	for slot, want := range map[int]int{1: 51, 2: 180, 3: 1, 1321: 0} {
		if got := ro.at(slot).stats()[colTO]; got != want {
			t.Errorf("slot %d has %d turnovers, want %d", slot, got, want)
		}
	}
}

func TestPlayingTimeGames(t *testing.T) {
	// Rolls of one half leave games at the season share, and the value unchanged
	// keeps the ratio at 1. A player over 70 games keeps his pace. One under it
	// gets his minutes per game plus 50, up to 70.
	for _, c := range []struct{ games, minutes, season, want int }{
		{78, 1560, 82, 78}, {60, 600, 82, 60}, {60, 1800, 82, 70}, {60, 600, 0, 82},
	} {
		line := statLine{colGP: c.games, colMIN: c.minutes, colFGA: 400, colFGM: 200}
		d := &developer{r: replay(t, 2, raw(0.5))}
		if got := d.playingTime(line, line, 0, c.season)[colGP]; got != c.want {
			t.Errorf("%d games at %d minutes in a season of %d gave %d games, want %d", c.games, c.minutes, c.season, got, c.want)
		}
	}
}
