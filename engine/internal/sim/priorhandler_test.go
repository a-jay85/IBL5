package sim

import (
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// priorTestInputs gives jsbTestInputs with player 13 (slot 3) as the prior
// handler. Tests read the weight total from ballHandlerWeights.
// The rate terms sum to 20, so the limit's cap is 60 and its floor is 10.
func priorTestInputs(playType int) ballHandlerInputs {
	in := jsbTestInputs()
	in.PlayType = playType
	in.PrevHandler = 13
	in.Prior = priorHandlerState{
		Slot: 3, Limit: 30,
		Type5Limit: 1.5, Type5Cap: 10,
		Terms:      [4]float64{3, 1, 2, 14},
		StaffFocus: [3]int{3, 3, 3},
	}
	return in
}

// rawAt returns the raw draw whose value on [0, total) is the first at or past
// x.
func rawAt(x, total float64) int {
	raw := int(x / total * (rng.RawMax + 1))
	for float64(raw)/(rng.RawMax+1)*total < x {
		raw++
	}
	return raw
}

func TestSelectBallHandlerPriorHandlerTypeSixDraw(t *testing.T) {
	in := priorTestInputs(6)
	in.Prior.StaffFocus = [3]int{1, 3, 5}
	total := ballHandlerWeights(in, 0)[5]
	// Staff focus 1, 3 and 5 move the limit of 30 to 24, 30 and 36.
	for _, c := range []struct {
		name string
		face int
		at   float64
		kept bool
	}{
		{"first focus, under 24", 1, 23, true},
		{"first focus, over 24", 1, 25, false},
		{"second focus, under 30", 2, 29, true},
		{"second focus, over 30", 2, 31, false},
		{"third focus, under 36", 3, 35, true},
		{"third focus, over 36", 3, 37, false},
	} {
		t.Run(c.name, func(t *testing.T) {
			// Slot 1's flag roll, the focus die, the keep roll, then the pick.
			rp := jsbReplay(t, 0, dieRaw(c.face, 3), rawAt(c.at, total), rng.RawMax)
			got := selectBallHandlerJSB(in, rp)
			wantRet, wantSlot, wantP6 := 15, 5, 0
			if c.kept {
				wantRet, wantSlot, wantP6 = 13, 3, 1
			}
			if got.Ret != wantRet || got.Slot != wantSlot || got.P6 != wantP6 || got.PlayCalled != c.kept {
				t.Errorf("ret %d slot %d p6 %d called %v, want %d %d %d %v",
					got.Ret, got.Slot, got.P6, got.PlayCalled, wantRet, wantSlot, wantP6, c.kept)
			}
			if got.Prior.Limit != 28 {
				t.Errorf("limit after = %v, want 28", got.Prior.Limit)
			}
			if n := len(rp.Draws()); n != 4 {
				t.Errorf("took %d draws, want 4", n)
			}
		})
	}
}

// Play type 1 names its staff focus, so it skips the die. The same seed takes
// one draw fewer than play type 6. The limit is far under or over any roll, so
// the pick after it runs once in both.
func TestSelectBallHandlerPriorHandlerOtherTypeSkipsDie(t *testing.T) {
	const seed = 21
	for _, c := range []struct{ playType, draws int }{{6, 4}, {1, 3}, {2, 3}, {3, 3}, {4, 3}} {
		in := priorTestInputs(c.playType)
		in.Prior.Limit, in.Prior.Terms = 1e9, [4]float64{1e9, 0, 0, 0}
		r := rng.New(seed)
		got := selectBallHandlerJSB(in, r)
		if got.Ret != 13 || got.Slot != 3 || !got.PlayCalled {
			t.Errorf("play type %d: ret %d slot %d called %v, want 13 3 true", c.playType, got.Ret, got.Slot, got.PlayCalled)
		}
		checkDrawsTaken(t, r, seed, c.draws)
	}
}

// A prior handler who loses the ball cannot be picked again, so a draw on his
// slot rolls again. Play type 5 is the one that lets him be picked.
func TestSelectBallHandlerPriorHandlerBarredAfterReject(t *testing.T) {
	for _, c := range []struct {
		playType int
		want     int
		draws    int
	}{{1, 11, 4}, {5, 13, 3}} {
		in := priorTestInputs(c.playType)
		in.Prior.Limit, in.Prior.Type5Limit = 0, 0
		cum := ballHandlerWeights(in, 0)
		onPrior := rawAt((cum[2]+cum[3])/2, cum[5])
		rp := jsbReplay(t, 0, rng.RawMax, onPrior, 1)
		got := selectBallHandlerJSB(in, rp)
		if got.Ret != c.want || got.PlayCalled || got.P6 != 0 {
			t.Errorf("play type %d: ret %d called %v p6 %d, want %d false 0", c.playType, got.Ret, got.PlayCalled, got.P6, c.want)
		}
		if n := len(rp.Draws()); n != c.draws {
			t.Errorf("play type %d: took %d draws, want %d", c.playType, n, c.draws)
		}
	}
}

func TestPriorHandlerRollLimits(t *testing.T) {
	for _, c := range []struct {
		name     string
		playType int
		setup    func(*priorHandlerState)
		limit    float64
		after    func(*priorHandlerState)
	}{
		{"plain", 1, nil, 30, func(p *priorHandlerState) { p.Limit = 28 }},
		{"first one-shot triples, capped at 60", 1, func(p *priorHandlerState) { p.OneShot = [3]bool{true, true, true} }, 60,
			func(p *priorHandlerState) { p.Limit, p.OneShot = 28, [3]bool{false, true, true} }},
		{"second one-shot doubles", 1, func(p *priorHandlerState) { p.Limit, p.OneShot = 15, [3]bool{false, true, true} }, 30,
			func(p *priorHandlerState) { p.Limit, p.OneShot = 13, [3]bool{false, false, true} }},
		{"third one-shot triples", 1, func(p *priorHandlerState) { p.Limit, p.OneShot = 15, [3]bool{false, false, true} }, 45,
			func(p *priorHandlerState) { p.Limit, p.OneShot = 13, [3]bool{} }},
		{"limit floors at half the terms", 1, func(p *priorHandlerState) { p.Limit = 11 }, 11, func(p *priorHandlerState) { p.Limit = 10 }},
		{"play type 5 has its own limit", 5, nil, 1.5, func(p *priorHandlerState) { p.Limit, p.Type5Limit = 28, 1 }},
		{"play type 5 cap", 5, func(p *priorHandlerState) { p.Type5Limit = 50 }, 40,
			func(p *priorHandlerState) { p.Limit, p.Type5Limit = 28, 49 }},
	} {
		t.Run(c.name, func(t *testing.T) {
			in := priorTestInputs(c.playType)
			if c.setup != nil {
				c.setup(&in.Prior)
			}
			want := in.Prior
			c.after(&want)
			const total = 64
			at := rawAt(c.limit, total) // lands exactly on the limit
			kept, after := priorHandlerRoll(in, total, jsbReplay(t, at))
			if !kept || after != want {
				t.Errorf("on the limit: kept %v state %+v, want true %+v", kept, after, want)
			}
			if kept, _ = priorHandlerRoll(in, total, jsbReplay(t, at+1)); kept {
				t.Error("kept the ball one draw past the limit")
			}
		})
	}
}

func TestBallHandlerWeightsUsablePriorHandler(t *testing.T) {
	in := priorTestInputs(1)
	if !ballHandlerWeightsUsable(in) {
		t.Error("a prior handler in his own slot is usable")
	}
	in.Prior.Slot = 2
	if ballHandlerWeightsUsable(in) {
		t.Error("a prior handler outside his slot is usable")
	}
	in = priorTestInputs(1)
	for k := range in.Players {
		if k != 2 {
			in.Players[k].ID = 0
		}
	}
	if ballHandlerWeightsUsable(in) {
		t.Error("usable with nobody but the barred prior handler, so the pick loop would never end")
	}
	in.PlayType = 5
	if !ballHandlerWeightsUsable(in) {
		t.Error("play type 5 can pick the prior handler again")
	}
}
