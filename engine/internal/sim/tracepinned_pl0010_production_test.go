package sim

import (
	"math"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// pl0010Context is the possession context every pl-0010 record shares. The
// production adapter must pass the same values.
type pl0010Context struct {
	homeCourt  int
	hca        float64
	weightGate int
	posBase    [5]float64
}

// loadPl0010Context decodes every capture record, requires the context the
// production adapter hard-wires (no prior handler, p8 0, play type 1 or 6) and a
// single shared home-court flag, home-court size, weight gate and position
// table. It returns that context and every record's raw draws in order.
func loadPl0010Context(t *testing.T) (pl0010Context, []int) {
	t.Helper()
	c := jsbtrace.MustLoad(t, "pl-0010.jsonl")
	if len(c.Records) == 0 {
		t.Fatal("capture holds no records")
	}
	var ctx pl0010Context
	var stream []int
	for i, rec := range c.Records {
		in, _ := decodePl0010(t, i, rec)
		var pos [5]float64
		copy(pos[:], in.PosBase)
		if i == 0 {
			ctx = pl0010Context{homeCourt: in.HomeCourt, hca: in.Hca, weightGate: in.E16ea8, posBase: pos}
		}
		if in.HomeCourt != ctx.homeCourt || in.Hca != ctx.hca || in.E16ea8 != ctx.weightGate || pos != ctx.posBase {
			t.Fatalf("record %d: context home_court %d hca %v e16ea8 %d pos_base %v differs from record 0", i, in.HomeCourt, in.Hca, in.E16ea8, pos)
		}
		if in.PrevHandler != 0 || in.P8In != 0 {
			t.Fatalf("record %d: prev_handler %d p8_in %d, want 0 and 0", i, in.PrevHandler, in.P8In)
		}
		if in.PlayType != ballHandlerPlayPossession && in.PlayType != ballHandlerPlayGameStart {
			t.Fatalf("record %d: play_type %d, want %d or %d", i, in.PlayType, ballHandlerPlayPossession, ballHandlerPlayGameStart)
		}
		stream = append(stream, in.Rand...)
	}
	return ctx, stream
}

// pl0010ProductionBundle is richBundle with the capture's position table and a
// home point guard whose two-point composite clears the flag gate, so the
// usage-dominance flags roll and carry from pick to pick.
func pl0010ProductionBundle(ctx pl0010Context) bundle.Bundle {
	b := richBundle()
	copy(b.LeaguePosTwoPtPct[1:], ctx.posBase[:])
	for i := range b.Players {
		if b.Players[i].TeamID == 3 && b.Players[i].DCPGDepth == 1 {
			b.Players[i].FGA = 300
		}
	}
	return b
}

// bhCall is one ball-handler pick the trace hook saw.
type bhCall struct {
	in  ballHandlerInputs
	res ballHandlerResult
}

// TestTracePinnedPl0010ProductionPick drives a simulated game over the
// capture's raw draws and pins that both production call sites pick the ball
// handler with selectBallHandlerJSB: the game-start pick with play type 6, and
// each half-court possession with play type 1. Through the trace hook it
// requires every input the adapter builds: the capture's home-court flag and
// size, weight gate and position table, no prior handler, p8 0, OffTeam 2 for
// the home team, the lineup's players at their slots with the engine's
// composites, and a flag table that starts at zero and carries each pick's
// flags into the next. Each pick must return the player at its slot. Every
// draw from the pick must read Raw and carry the FUN_005c6100 label, and no
// draw may come from selectBallHandler.
func TestTracePinnedPl0010ProductionPick(t *testing.T) {
	ctx, stream := loadPl0010Context(t)
	b := pl0010ProductionBundle(ctx)
	byPID := map[int]bundle.Player{}
	for _, p := range b.Players {
		byPID[p.PID] = p
	}
	g := b.Schedule[0]

	var calls []bhCall
	opts := Options{ballHandlerTrace: func(in ballHandlerInputs, res ballHandlerResult) {
		calls = append(calls, bhCall{in, res})
	}}
	r, err := rng.NewReplay(stream)
	if err != nil {
		t.Fatalf("replay: %v", err)
	}
	_ = drawsUntilExhausted(t, func() { simGameWith(b, g, r, opts) })

	if len(calls) < 2 {
		t.Fatalf("trace hook saw %d picks, want the game-start pick and at least one possession pick", len(calls))
	}
	if calls[0].in.PlayType != ballHandlerPlayGameStart {
		t.Errorf("first pick play type %d, want %d (game start)", calls[0].in.PlayType, ballHandlerPlayGameStart)
	}
	var flags [ballHandlerFlagCount]int
	rolled := 0
	for i, c := range calls {
		in := c.in
		if i > 0 && in.PlayType != ballHandlerPlayPossession {
			t.Errorf("pick %d: play type %d, want %d", i, in.PlayType, ballHandlerPlayPossession)
		}
		if in.HomeCourt != ctx.homeCourt || in.HomeCourtAdv != ctx.hca || in.WeightGate != ctx.weightGate || in.PosTwoPtPct != ctx.posBase {
			t.Errorf("pick %d: home court %d size %v gate %d positions %v, capture %d %v %d %v",
				i, in.HomeCourt, in.HomeCourtAdv, in.WeightGate, in.PosTwoPtPct, ctx.homeCourt, ctx.hca, ctx.weightGate, ctx.posBase)
		}
		if in.PrevHandler != 0 || in.P8In != 0 {
			t.Errorf("pick %d: prior handler %d p8 %d, want 0 and 0", i, in.PrevHandler, in.P8In)
		}
		if in.FlagsBefore != flags {
			t.Errorf("pick %d: flags before %v, want the last pick's %v", i, in.FlagsBefore, flags)
		}
		if c.res.Flags != in.FlagsBefore {
			rolled++
		}
		flags = c.res.Flags

		team := byPID[in.Players[0].ID].TeamID
		wantOff := 1
		if team == g.HomeTeamID {
			wantOff = 2
		}
		if in.OffTeam != wantOff {
			t.Errorf("pick %d: OffTeam %d for team %d, want %d", i, in.OffTeam, team, wantOff)
		}
		for k, p := range in.Players {
			bp, ok := byPID[p.ID]
			if !ok || bp.TeamID != team {
				t.Fatalf("pick %d slot %d: player %d is not on team %d", i, k+1, p.ID, team)
			}
			o := onCourt{Player: bp, slot: k + 1}
			want := ballHandlerPlayer{
				ID: bp.PID, OutsideOff: bp.OO, DriveOff: bp.DriveOff, PostOff: bp.PO,
				TwoPtComposite: twoPtBucketWeight(o), Aux1: bp.FGP, Aux2: d78Composite(o),
				Aux3: threePtBucketWeight(o), Aux4: tovRate(o),
			}
			if p != want {
				t.Errorf("pick %d slot %d: player %+v, want %+v", i, k+1, p, want)
			}
		}
		if c.res.Slot < 1 || c.res.Slot > 5 || c.res.Ret != in.Players[c.res.Slot-1].ID {
			t.Errorf("pick %d: ret %d at slot %d is not the slot's player", i, c.res.Ret, c.res.Slot)
		}
	}
	if rolled == 0 {
		t.Error("no pick changed a usage-dominance flag, so the carry check saw nothing")
	}

	picks := 0
	for i, d := range r.Draws() {
		switch d.Caller {
		case "sim.selectBallHandler":
			t.Fatalf("draw %d came from selectBallHandler; production must pick with selectBallHandlerJSB", i)
		case "sim.selectBallHandlerJSB", "sim.usageDominanceFlagsFor":
			if d.Caller == "sim.selectBallHandlerJSB" {
				picks++
			}
			if d.API != "raw" || DrawSites[d.Caller] != "FUN_005c6100" {
				t.Errorf("draw %d in %s: api %q label %q, want raw FUN_005c6100", i, d.Caller, d.API, DrawSites[d.Caller])
			}
		}
	}
	if picks < len(calls) {
		t.Errorf("%d pick draws for %d picks, want at least one each", picks, len(calls))
	}
	t.Logf("%d picks, %d changed flags, %d draws", len(calls), rolled, len(r.Draws()))
}

// TestTracePinnedPl0010WeightGateIsLive pins ballHandlerWeightGate to the
// capture: with the gate at 0 the port mispicks some of the records, and at 1
// (the capture's value, which TestTracePinnedPl0010BallHandler replays) it
// mispicks none.
func TestTracePinnedPl0010WeightGateIsLive(t *testing.T) {
	c := jsbtrace.MustLoad(t, "pl-0010.jsonl")
	miss := 0
	for i, rec := range c.Records {
		in, out := decodePl0010(t, i, rec)
		if in.E16ea8 != ballHandlerWeightGate {
			t.Fatalf("record %d: e16ea8 %d, ballHandlerWeightGate %d", i, in.E16ea8, ballHandlerWeightGate)
		}
		b := pl0010Inputs(in)
		b.WeightGate = 0
		// Pad the stream: a mispick can roll again past the captured draws.
		draws := append(append([]int{}, in.Rand...), make([]int, 64)...)
		for k := len(in.Rand); k < len(draws); k++ {
			draws[k] = (rng.RawMax + 1) / 2
		}
		rp, err := rng.NewReplay(draws)
		if err != nil {
			t.Fatalf("record %d: replay: %v", i, err)
		}
		if selectBallHandlerJSB(b, rp).Slot != out.Slot {
			miss++
		}
	}
	if miss == 0 {
		t.Error("gate 0 mispicks no record; this capture cannot tell the gate from 0")
	}
	t.Logf("gate 0 mispicks %d of %d records", miss, len(c.Records))
}

// TestPickBallHandlerDegrades pins the two degrades in pickBallHandler. With no
// position table the multiplier would divide by 0, so the pick runs with the
// gate off and still goes through selectBallHandlerJSB. With no lineup player
// holding an ID, the JSB pick loop could never land, so selectBallHandler picks
// and the trace hook sees nothing.
func TestPickBallHandlerDegrades(t *testing.T) {
	newGame := func(b bundle.Bundle, r *rng.RNG, hook func(ballHandlerInputs, ballHandlerResult)) (*gameState, *teamState) {
		home := newTeamState(b.Players, b.Schedule[0].HomeTeamID, true)
		return &gameState{rng: r, gameType: bundle.GameTypeRegular, posTwoPtPct: b.LeaguePosTwoPtPct, ballHandlerTrace: hook}, home
	}

	t.Run("no_position_table", func(t *testing.T) {
		b := richBundle()
		r, err := rng.NewReplay([]int{(rng.RawMax + 1) / 2})
		if err != nil {
			t.Fatalf("replay: %v", err)
		}
		var seen []ballHandlerInputs
		gs, home := newGame(b, r, func(in ballHandlerInputs, _ ballHandlerResult) { seen = append(seen, in) })
		in, _ := gs.ballHandlerInputs(home, ballHandlerPlayPossession)
		if ballHandlerWeightsUsable(in) {
			t.Fatal("weights with a zero position table are usable, so this case tests nothing")
		}
		gs.pickBallHandler(home, ballHandlerPlayPossession)
		if len(seen) != 1 || seen[0].WeightGate != 0 {
			t.Fatalf("hook saw %v, want one pick with the gate off", seen)
		}
		assertDrawCallers(t, r.Draws(), []string{"sim.selectBallHandlerJSB"})
	})

	t.Run("no_player_id", func(t *testing.T) {
		b := richBundle()
		copy(b.LeaguePosTwoPtPct[1:], []float64{50, 50, 50, 50, 50})
		r, err := rng.NewReplay([]int{(rng.RawMax + 1) / 2})
		if err != nil {
			t.Fatalf("replay: %v", err)
		}
		calls := 0
		gs, home := newGame(b, r, func(ballHandlerInputs, ballHandlerResult) { calls++ })
		for i := range home.players {
			home.players[i].PID = 0
		}
		in, _ := gs.ballHandlerInputs(home, ballHandlerPlayPossession)
		if cum := ballHandlerWeights(in, 0); !(cum[5] > 0) || math.IsInf(cum[5], 0) {
			t.Fatalf("weights %v are not finite and positive, so the ID check is untested", cum)
		}
		if ballHandlerWeightsUsable(in) {
			t.Fatal("weights with no player ID are usable")
		}
		gs.pickBallHandler(home, ballHandlerPlayPossession)
		if calls != 0 {
			t.Errorf("hook saw %d picks, want 0", calls)
		}
		assertDrawCallers(t, r.Draws(), []string{"sim.selectBallHandler"})
	})
}
