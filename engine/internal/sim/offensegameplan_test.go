package sim

import (
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// offRatings returns a handler's outside, drive, post and transition ratings.
func offRatings(h onCourt) [4]int { return [4]int{h.OO, h.DriveOff, h.PO, h.TransOff} }

func planHandler(focus, intensity int) onCourt {
	return onCourt{Player: bundle.Player{OO: 5, DriveOff: 6, PO: 7, TransOff: 8, DCOf: focus, DCOi: intensity}}
}

// checkDrawsTaken fails unless r stands exactly n raw draws past seed's start.
func checkDrawsTaken(t *testing.T, r *rng.RNG, seed uint64, n int) {
	t.Helper()
	twin := rng.New(seed)
	for i := 0; i < n; i++ {
		twin.Raw()
	}
	if got, want := r.Raw(), twin.Raw(); got != want {
		t.Errorf("next raw draw = %d, want %d: the call did not take %d draws", got, want, n)
	}
}

// seedWithCoin returns the first seed whose first raw draw lands above one half
// (high) or at or below it.
func seedWithCoin(t *testing.T, high bool) uint64 {
	t.Helper()
	for seed := uint64(1); seed < 100; seed++ {
		if (rng.New(seed).Raw() > (rng.RawMax+1)/2) == high {
			return seed
		}
	}
	t.Fatalf("no seed under 100 gives a first draw with high = %v", high)
	return 0
}

func TestOffenseGamePlanAllZeroTakesNoDraw(t *testing.T) {
	for _, s := range []struct{ focus, intensity int }{{0, 0}, {4, 3}} {
		const seed = 7
		r := rng.New(seed)
		h := planHandler(s.focus, s.intensity)
		if got, want := offRatings(offenseGamePlan(h, r)), offRatings(h); got != want {
			t.Errorf("focus %d intensity %d: ratings = %v, want %v unchanged", s.focus, s.intensity, got, want)
		}
		checkDrawsTaken(t, r, seed, 0)
	}
}

func TestOffenseGamePlanFocusBranches(t *testing.T) {
	cases := []struct {
		name  string
		focus int
		high  bool
		want  [4]int // outside, drive, post, transition
	}{
		{"outside, coin low", 1, false, [4]int{6, 5, 7, 8}},
		{"outside, coin high", 1, true, [4]int{6, 6, 6, 8}},
		{"drive, coin low", 2, false, [4]int{4, 7, 7, 8}},
		{"drive, coin high", 2, true, [4]int{5, 7, 6, 8}},
		{"post, coin low", 3, false, [4]int{5, 5, 8, 8}},
		{"post, coin high", 3, true, [4]int{4, 6, 8, 8}},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			seed := seedWithCoin(t, c.high)
			r := rng.New(seed)
			if got := offRatings(offenseGamePlan(planHandler(c.focus, 0), r)); got != c.want {
				t.Errorf("ratings = %v, want %v", got, c.want)
			}
			checkDrawsTaken(t, r, seed, 1)
		})
	}
}

// An intensity of -1 takes 1 off a rating only on the die's top face. The rolls
// run transition (die 4), drive, outside, post (die 8).
func TestOffenseGamePlanNegativeIntensity(t *testing.T) {
	cases := []struct {
		name  string
		faces [4]int // in draw order
		want  [4]int // outside, drive, post, transition
	}{
		{"no top face", [4]int{3, 7, 7, 7}, [4]int{5, 6, 7, 8}},
		{"transition rolls first", [4]int{4, 7, 7, 7}, [4]int{5, 6, 7, 7}},
		{"drive rolls second", [4]int{3, 8, 7, 7}, [4]int{5, 5, 7, 8}},
		{"outside rolls third", [4]int{3, 7, 8, 7}, [4]int{4, 6, 7, 8}},
		{"post rolls fourth", [4]int{3, 7, 7, 8}, [4]int{5, 6, 6, 8}},
		{"every top face", [4]int{4, 8, 8, 8}, [4]int{4, 5, 6, 7}},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			r, err := rng.NewReplay([]int{
				dieRaw(c.faces[0], 4), dieRaw(c.faces[1], 8), dieRaw(c.faces[2], 8), dieRaw(c.faces[3], 8),
			})
			if err != nil {
				t.Fatal(err)
			}
			if got := offRatings(offenseGamePlan(planHandler(0, -1), r)); got != c.want {
				t.Errorf("ratings = %v, want %v", got, c.want)
			}
			if n := len(r.Draws()); n != 4 {
				t.Errorf("took %d draws, want 4", n)
			}
		})
	}
}

// The possession hands the moved ratings to the shot-type pick and keeps the
// handler it stores stats for unmoved, on both the half court and the break.
func TestOffenseGamePlanRunsOncePerTrip(t *testing.T) {
	b := richBundle()
	for i := range b.Players {
		b.Players[i].DCOf = focusOutside
	}
	r, err := rng.NewReplay(planRaws(400000))
	if err != nil {
		t.Fatal(err)
	}
	if _, err := SimulateWith(b, 0, Options{RNG: r}); err != nil {
		t.Fatal(err)
	}
	plans, picks := 0, 0
	for _, d := range r.Draws() {
		for _, frame := range d.Chain {
			switch frame {
			case "sim.offenseGamePlan":
				plans++
			case "sim.selectShotType":
				picks++
			}
		}
	}
	if plans == 0 || picks != 2*plans {
		t.Errorf("%d game-plan coins for %d shot-type draws, want one coin for every two draws", plans, picks)
	}
}

// planRaws is n raw draws from a fixed seed, for a replay that logs each draw.
func planRaws(n int) []int {
	src := rng.New(11)
	out := make([]int, n)
	for i := range out {
		out[i] = src.Raw()
	}
	return out
}
