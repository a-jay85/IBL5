package sim

import (
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

func TestPlayCallShotRollSkipsTypesFiveAndSix(t *testing.T) {
	for _, pt := range []int{5, 6} {
		const seed = 3
		r := rng.New(seed)
		if rolled, over := playCallShotRoll(true, pt, 1, 2, 3, r); rolled || over {
			t.Errorf("play type %d: rolled %v over %v, want neither", pt, rolled, over)
		}
		checkDrawsTaken(t, r, seed, 0)
	}
}

// The three weights sum to 20 and the draw is 10. The thresholds are 8, 10 and
// 22, so only play type 1 is over. A type outside 1 to 3 keeps a threshold of 0.
func TestPlayCallShotRollPicksWeightByPlayType(t *testing.T) {
	for _, c := range []struct {
		playType, face int
		over           bool
	}{
		{1, 10, true}, {2, 10, false}, {3, 10, false},
		{1, 8, false}, {1, 9, true}, {2, 11, true}, {3, 20, false}, {4, 1, true},
	} {
		r, err := rng.NewReplay([]int{dieRaw(c.face, 20)})
		if err != nil {
			t.Fatal(err)
		}
		rolled, over := playCallShotRoll(true, c.playType, 4, 5, 11, r)
		if !rolled || over != c.over {
			t.Errorf("play type %d draw %d: rolled %v over %v, want true %v", c.playType, c.face, rolled, over, c.over)
		}
		if n := len(r.Draws()); n != 1 {
			t.Errorf("play type %d: took %d draws, want 1", c.playType, n)
		}
	}
}

func TestPlayCallShotRollNotCalledTakesNoDraw(t *testing.T) {
	for pt := 0; pt <= 7; pt++ {
		const seed = 5
		r := rng.New(seed)
		if rolled, over := playCallShotRoll(false, pt, 1, 2, 3, r); rolled || over {
			t.Errorf("play type %d: rolled %v over %v, want neither", pt, rolled, over)
		}
		checkDrawsTaken(t, r, seed, 0)
	}
}

// pickShotType's branches, worked by hand from decompile 93104-93250. The
// handler is unmoved at 4, 5 and 11. The moved copy and the slot weights cancel
// to 2, 2 and 2, so a pick draw of 1, 3 or 5 gives outside, drive or post.
func TestPickShotType(t *testing.T) {
	handler := onCourt{Player: bundle.Player{OO: 4, DriveOff: 5, PO: 11}, slot: slotPG}
	moved := onCourt{Player: bundle.Player{OO: 2, DriveOff: 2, PO: 2}, slot: slotPG}
	defender := onCourt{slot: slotPG}
	roll := func(face int) int { return dieRaw(face, 20) }
	pick := func(face int) int { return dieRaw(face, 6) }
	for _, c := range []struct {
		name    string
		call    playCall
		putback bool
		raws    []int
		want    playType
		after   playCall
	}{
		{"nothing called", playCall{playType: 1}, false, []int{pick(1), pick(5)}, playPost, playCall{playType: 3}},
		{"nothing called, prior handler", playCall{playType: 1, prior: true}, false, []int{pick(3)}, playDrive, playCall{playType: 2, prior: true}},
		{"nothing called, play type 6", playCall{playType: 6}, false, []int{pick(5)}, playPost, playCall{playType: 3}},
		{"call holds", playCall{playType: 1, prior: true, called: true}, false, []int{roll(8)}, playOutside, playCall{playType: 1, prior: true, called: true}},
		{"call holds on a putback", playCall{playType: 1, prior: true, called: true}, true, []int{roll(8), pick(5)}, playPost, playCall{playType: 3, prior: true, called: true}},
		{"call ends", playCall{playType: 1, prior: true, called: true}, false, []int{roll(9), pick(3)}, playDrive, playCall{playType: 2, prior: true}},
		{"called play type 5 stays", playCall{playType: 5, prior: true, called: true}, false, nil, playType(4), playCall{playType: 5, prior: true, called: true}},
		{"called play type 6 picks", playCall{playType: 6, prior: true, called: true}, false, []int{pick(1)}, playOutside, playCall{playType: 1, prior: true, called: true}},
	} {
		t.Run(c.name, func(t *testing.T) {
			r, err := rng.NewReplay(c.raws)
			if err != nil {
				t.Fatal(err)
			}
			call := c.call
			if got := call.pickShotType(c.putback, handler, moved, defender, r); got != c.want {
				t.Errorf("play type = %d, want %d", got, c.want)
			}
			if call != c.after {
				t.Errorf("call after = %+v, want %+v", call, c.after)
			}
			if n := len(r.Draws()); n != len(c.raws) {
				t.Errorf("took %d draws, want %d", n, len(c.raws))
			}
		})
	}
}
