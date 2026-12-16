package offseason

import (
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/rng"
)

func TestCampLoopBEmptySlotTakesOneDraw(t *testing.T) {
	r := replay(t, 1441, raw(0.5))
	if err := campLoopB(buildRoster(t), r); err != nil {
		t.Fatal(err)
	}
	if got := len(r.Draws()); got != 1440 {
		t.Errorf("an empty roster took %d draws, want 1440", got)
	}
	wantExhausted(t, func() { _ = campLoopB(buildRoster(t), replay(t, 1439, 0)) })
}

// rollsBy counts the draws the named function made.
func rollsBy(r *rng.RNG, caller string) int {
	n := 0
	for _, d := range r.Draws() {
		if d.Caller == caller {
			n++
		}
	}
	return n
}

func TestCampLoopBThreePointGate(t *testing.T) {
	// The reference player alone sets the league factor: he makes 1 in 3, so a
	// rate of .4544 scales to exactly .45. The test player sits past slot 960
	// and does not move the averages.
	ref := starter(1, 1, 25, 28)
	ref.stats[col3GM], ref.stats[col3GA] = 100, 300
	for _, c := range []struct {
		name         string
		made, tries  int
		talentDraws  int
		wantMade     int
		checkNewMade bool
	}{
		{"no tries", 0, 0, 0, 0, true},
		{"just under", 454, 1000, 0, 0, false},
		{"just over", 455, 1000, 1, 0, false},
		{"far over", 900, 1000, 1, 0, false},
	} {
		t.Run(c.name, func(t *testing.T) {
			p := starter(1000, 2, 25, 28)
			p.stats[col3GM], p.stats[col3GA] = c.made, c.tries
			ro := buildRoster(t, ref, p)
			r := replay(t, 1440+28+1, raw(0.5))
			if err := campLoopB(ro, r); err != nil {
				t.Fatal(err)
			}
			if got := rollsBy(r, "offseason.talentRoll"); got != c.talentDraws {
				t.Errorf("took %d talent rolls, want %d", got, c.talentDraws)
			}
			if got := ro.at(1000).stats()[col3GM]; c.checkNewMade && got != c.wantMade {
				t.Errorf("new threes made = %d, want %d", got, c.wantMade)
			}
		})
	}
}

func TestCampLoopBOccupiedDrawCount(t *testing.T) {
	cold, hot := starter(1, 1, 25, 28), starter(1, 1, 25, 28)
	hot.slot, hot.stats[col3GM] = 961, 200
	for _, c := range []struct {
		name    string
		players []player
		want    int
	}{
		{"one player", []player{cold}, 1440 + 14},
		{"a second player over the gate", []player{cold, hot}, 1440 + 14 + 15},
	} {
		t.Run(c.name, func(t *testing.T) {
			ro := buildRoster(t, c.players...)
			r := replay(t, c.want+5, raw(0.5))
			if err := campLoopB(ro, r); err != nil {
				t.Fatal(err)
			}
			if got := len(r.Draws()); got != c.want {
				t.Errorf("took %d draws, want %d", got, c.want)
			}
			s := ro.at(1).stats()
			if s[colGP] > maxSeasonGames || s[colORB] < ftol(2400.0/120) || s[colREB]-s[colORB] < ftol(2400.0/60) ||
				s[colSTL] < 24 || s[colAST] < 10 || s[colBLK] < 2 {
				t.Errorf("the new line %v breaks a floor or the games cap", s)
			}
			// One player is the whole league, so he lands on its averages: 70
			// games of 23.62 minutes, and a roll of one half adds 1 to each.
			if len(c.players) == 1 && (s[colGP] != 71 || s[colMIN] != 1654) {
				t.Errorf("%d games and %d minutes, want 71 and 1654", s[colGP], s[colMIN])
			}
		})
	}
}

func TestRaiseToFloors(t *testing.T) {
	got := raiseToFloors(statLine{col3GA: 2, col3GM: 1}, 2400, true)
	// Too few turnovers raises assists to 50, not turnovers. JSB does this.
	want := statLine{col3GA: 2, colORB: 20, colREB: 60, colSTL: 24, colAST: 50, colBLK: 2}
	if got != want {
		t.Errorf("floors for an empty line = %v, want %v", got, want)
	}
	fine := statLine{70, 2400, 500, 1100, 250, 320, 80, 240, 90, 420, 300, 90, 180, 50, 200}
	if got := raiseToFloors(fine, 2400, true); got != fine {
		t.Errorf("a line over every floor became %v", got)
	}
	if got := raiseToFloors(statLine{col3GA: 2, col3GM: 1}, 0, false); got[col3GM] != 1 {
		t.Error("the three-point reset ran in a league with no field goals")
	}
}

func TestCampRatingsFollowStatLine(t *testing.T) {
	ro := buildRoster(t, starter(1, 1, 25, 28), starter(1440, 2, 30, 28))
	if err := campLoopB(ro, rng.New(5)); err != nil {
		t.Fatal(err)
	}
	for _, slot := range []int{1, 1440} {
		rec := ro.at(slot)
		fresh := buildRoster(t, player{slot: slot, name: "A", stats: rec.stats()}).at(slot)
		calcRatings(fresh)
		if rec.ratings() != fresh.ratings() {
			t.Errorf("slot %d ratings %v do not follow its new line, want %v", slot, rec.ratings(), fresh.ratings())
		}
	}
}
