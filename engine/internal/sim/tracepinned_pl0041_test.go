package sim

import (
	"encoding/json"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// pl0041In is one capture input: the rebounding team, whether the board is
// offensive, the five on-court player ids in slot order, their live energies,
// and the routine's raw draws in draw order.
type pl0041In struct {
	Team      int   `json:"team"`
	Side      int   `json:"side"`
	Offensive *int  `json:"offensive"`
	Lineup    []int `json:"lineup"`
	Energy    []int `json:"energy"`
	Rand      []int `json:"rand"`
}

// pl0041Rates is one slot's two rebound rates, the offensive and the
// defensive one.
type pl0041Rates struct {
	Oreb float64 `json:"oreb"`
	Dreb float64 `json:"dreb"`
}

// pl0041Out is one capture output: the per-slot rates, the running weights,
// the scaled roll, the randInt(5) default, the picked slot, and the slot the
// routine stores on the engine.
type pl0041Out struct {
	PerPlayer  []pl0041Rates `json:"per_player"`
	Cumulative []float64     `json:"cumulative"`
	Roll       *float64      `json:"roll"`
	Fallback   *int          `json:"fallback"`
	Ret        *int          `json:"ret"`
	Slot4c08   *int          `json:"slot_4c08"`
}

// TestTracePinnedPl0041RebounderPick replays every pl-0041 record through
// rebounderCum and rebounderSlot. Each record's in.rand is the replay stream.
// The test asserts with exact equality, on every record, the five running
// weights, the scaled roll, the randInt(5) default, the picked slot, and the
// stored slot. The port must take exactly the two captured draws, raw, under
// the expected Go caller and DrawSites label.
//
// The capture's in carries no per-player rebound rate and none of the player
// stats behind it. The rates show up only as out.per_player. So the test feeds
// them in as the weights (the offensive rate on an offensive board, the
// defensive rate otherwise) and cannot check them here. They are the same
// per-48 rates the team rebound pick weighs, which the pl-0012 tests pin to
// the bundle's DB8 and DC0 (reboundRating).
//
// Coverage asserts hold that the capture has offensive boards, defensive
// boards, and boards where a negative energy pulls the clamp below 1. No
// record falls to the randInt default; TestRebounderSlotBands covers that.
func TestTracePinnedPl0041RebounderPick(t *testing.T) {
	c := jsbtrace.MustLoad(t, "pl-0041.jsonl")
	if len(c.Records) == 0 {
		t.Fatal("capture holds no records")
	}
	want := []struct{ caller, label string }{
		{"sim.rebounderSlot", "FUN_005c6100"},
		{"sim.randInt", "FUN_0047f5a0"},
	}
	var offensive, defensive, clamped, defaults int
	for i, rec := range c.Records {
		var in pl0041In
		var out pl0041Out
		if err := json.Unmarshal(rec.In, &in); err != nil {
			t.Fatalf("record %d: decode in: %v", i, err)
		}
		if err := json.Unmarshal(rec.Out, &out); err != nil {
			t.Fatalf("record %d: decode out: %v", i, err)
		}
		switch {
		case in.Offensive == nil || len(in.Energy) != 5 || len(in.Lineup) != 5 || len(in.Rand) != 2:
			t.Fatalf("record %d: in lacks offensive, five energies, five lineup ids or two draws: %s", i, rec.In)
		case len(out.PerPlayer) != 5 || len(out.Cumulative) != 5 || out.Roll == nil ||
			out.Fallback == nil || out.Ret == nil || out.Slot4c08 == nil:
			t.Fatalf("record %d: out lacks a field the test asserts: %s", i, rec.Out)
		}

		off := *in.Offensive != 0
		if off {
			offensive++
		} else {
			defensive++
		}
		var rates, energies [5]float64
		neg := false
		for s := 0; s < 5; s++ {
			rates[s] = out.PerPlayer[s].Dreb
			if off {
				rates[s] = out.PerPlayer[s].Oreb
			}
			energies[s] = float64(in.Energy[s])
			if in.Energy[s] < 0 {
				neg = true
			}
		}
		if neg {
			clamped++
		}

		cum := rebounderCum(rates, energies)
		for s := 1; s <= 5; s++ {
			if cum[s] != out.Cumulative[s-1] {
				t.Fatalf("record %d: cum[%d] = %v, capture %v", i, s, cum[s], out.Cumulative[s-1])
			}
		}

		r, err := rng.NewReplay(in.Rand)
		if err != nil {
			t.Fatalf("record %d: replay: %v", i, err)
		}
		p := rebounderSlot(cum, r)
		if p.roll != *out.Roll {
			t.Fatalf("record %d: roll = %v, capture %v", i, p.roll, *out.Roll)
		}
		if p.fallback != *out.Fallback {
			t.Fatalf("record %d: default = %d, capture %d", i, p.fallback, *out.Fallback)
		}
		if p.slot != *out.Ret || p.slot != *out.Slot4c08 {
			t.Fatalf("record %d: slot = %d, capture ret %d, stored slot %d", i, p.slot, *out.Ret, *out.Slot4c08)
		}
		if p.slot == p.fallback && !(cum[p.slot-1] < p.roll && p.roll <= cum[p.slot]) {
			defaults++
		}

		d := r.Draws()
		if len(d) != len(want) {
			t.Fatalf("record %d: port took %d draws, capture holds %d", i, len(d), len(in.Rand))
		}
		for k := range d {
			if d[k].API != "raw" || d[k].Value != in.Rand[k] || d[k].Caller != want[k].caller {
				t.Fatalf("record %d draw %d = %+v, want raw %d from %s", i, k, d[k], in.Rand[k], want[k].caller)
			}
			if got := DrawSites[d[k].Caller]; got != want[k].label {
				t.Fatalf("record %d draw %d: DrawSites[%q] = %q, want %s", i, k, d[k].Caller, got, want[k].label)
			}
		}
	}
	if offensive == 0 || defensive == 0 || clamped == 0 {
		t.Fatalf("coverage: %d offensive, %d defensive, %d negative-energy records; want each above 0", offensive, defensive, clamped)
	}
	t.Logf("%d records: %d offensive, %d defensive, %d with a negative energy, %d took the randInt default",
		len(c.Records), offensive, defensive, clamped, defaults)
}

// pl0041Args is the part of a capture input the board-side test reads: the
// routine's four arguments, the rebounding team and the team on offense.
type pl0041Args struct {
	Args      []int `json:"args"`
	Team      *int  `json:"team"`
	Side      *int  `json:"side"`
	Offensive *int  `json:"offensive"`
}

// TestTracePinnedPl0041BoardSide pins how the routine knows a board is
// offensive. Its second argument is the rebounding team and its fourth is the
// team on offense; the board is offensive exactly when the two are the same
// team. That is the rule rebound follows when it passes offenseWon to
// selectRebounder, and the rule ftRebound relies on when it hands the shooting
// team the offense on a missed last free throw.
//
// On every record the test checks that in.team and in.side are those two
// arguments, that in.offensive equals team == side, and that the rates the
// derived flag picks (oreb on an offensive board, dreb otherwise) rebuild the
// captured running weights, roll and slot with exact equality.
func TestTracePinnedPl0041BoardSide(t *testing.T) {
	c := jsbtrace.MustLoad(t, "pl-0041.jsonl")
	if len(c.Records) == 0 {
		t.Fatal("capture holds no records")
	}
	same, other := 0, 0
	for i, rec := range c.Records {
		var a pl0041Args
		var in pl0041In
		var out pl0041Out
		if err := json.Unmarshal(rec.In, &a); err != nil {
			t.Fatalf("record %d: decode in: %v", i, err)
		}
		if err := json.Unmarshal(rec.In, &in); err != nil {
			t.Fatalf("record %d: decode in: %v", i, err)
		}
		if err := json.Unmarshal(rec.Out, &out); err != nil {
			t.Fatalf("record %d: decode out: %v", i, err)
		}
		if len(a.Args) != 4 || a.Team == nil || a.Side == nil || a.Offensive == nil {
			t.Fatalf("record %d: in lacks four args, team, side or offensive: %s", i, rec.In)
		}
		if len(in.Energy) != 5 || len(in.Rand) != 2 || len(out.PerPlayer) != 5 ||
			len(out.Cumulative) != 5 || out.Roll == nil || out.Ret == nil {
			t.Fatalf("record %d: record lacks a field the test asserts", i)
		}
		if *a.Team != a.Args[1] || *a.Side != a.Args[3] {
			t.Fatalf("record %d: team %d, side %d; args %v", i, *a.Team, *a.Side, a.Args)
		}
		off := *a.Team == *a.Side
		if off != (*a.Offensive != 0) {
			t.Fatalf("record %d: team %d == side %d is %v, capture offensive %d", i, *a.Team, *a.Side, off, *a.Offensive)
		}
		if off {
			same++
		} else {
			other++
		}

		var rates, energies [5]float64
		for s := 0; s < 5; s++ {
			rates[s] = out.PerPlayer[s].Dreb
			if off {
				rates[s] = out.PerPlayer[s].Oreb
			}
			energies[s] = float64(in.Energy[s])
		}
		cum := rebounderCum(rates, energies)
		for s := 1; s <= 5; s++ {
			if cum[s] != out.Cumulative[s-1] {
				t.Fatalf("record %d: cum[%d] = %v, capture %v", i, s, cum[s], out.Cumulative[s-1])
			}
		}
		r, err := rng.NewReplay(in.Rand)
		if err != nil {
			t.Fatalf("record %d: replay: %v", i, err)
		}
		p := rebounderSlot(cum, r)
		if p.roll != *out.Roll || p.slot != *out.Ret {
			t.Fatalf("record %d: roll %v slot %d, capture roll %v slot %d", i, p.roll, p.slot, *out.Roll, *out.Ret)
		}
	}
	if same == 0 || other == 0 {
		t.Fatalf("coverage: %d same-team boards, %d other-team boards; want each above 0", same, other)
	}
	t.Logf("%d records: %d offensive boards, %d defensive boards", len(c.Records), same, other)
}
