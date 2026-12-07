package sim

import (
	"encoding/json"
	"errors"
	"reflect"
	"sort"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// pl0035In holds the entry fields the test reads from a pl-0035 record: the
// draw stream, the game clock and score, the blowout flag and the two auto-sub
// flags.
type pl0035In struct {
	Rand     []int `json:"rand"`
	Period   int   `json:"period_4c20"`
	Clock    int   `json:"clock_4c24"`
	Score1   int   `json:"score1_4c2c"`
	Score2   int   `json:"score2_4c30"`
	Garbage  int   `json:"garbage_3401"`
	Autosub1 int   `json:"autosub_18b50"`
	Autosub2 int   `json:"autosub_18b54"`
}

// pl0035Out holds the exit blowout flag.
type pl0035Out struct {
	Garbage int `json:"garbage_3401"`
}

// TestTracePinnedPl0035BlowoutFlag replays every capture record through
// blowoutFlag and asserts the exit flag with exact equality. It also pins the
// draw floors: 50 on every record with both teams on auto-sub, and 60 in the
// mid-game window. The lineup choice is not pinned: the capture holds none of
// the candidate list or per-player fields it reads.
func TestTracePinnedPl0035BlowoutFlag(t *testing.T) {
	c := jsbtrace.MustLoad(t, "pl-0035.jsonl")
	if len(c.Records) == 0 {
		t.Fatal("capture holds no records")
	}
	midGame := 0
	for i, rec := range c.Records {
		var in pl0035In
		var out pl0035Out
		if err := json.Unmarshal(rec.In, &in); err != nil {
			t.Fatalf("record %d: decode in: %v", i, err)
		}
		if err := json.Unmarshal(rec.Out, &out); err != nil {
			t.Fatalf("record %d: decode out: %v", i, err)
		}
		if in.Period < 1 {
			t.Fatalf("record %d: period %d; the capture lost the period field", i, in.Period)
		}
		if in.Garbage != 0 && in.Garbage != 1 {
			t.Fatalf("record %d: entry flag %d is not 0 or 1", i, in.Garbage)
		}
		if out.Garbage != 0 && out.Garbage != 1 {
			t.Fatalf("record %d: exit flag %d is not 0 or 1", i, out.Garbage)
		}
		got := blowoutFlag(in.Period, in.Clock, in.Score1, in.Score2, in.Garbage == 1)
		if want := out.Garbage == 1; got != want {
			t.Fatalf("record %d (period %d, clock %d, score %d-%d, entry flag %d): blowoutFlag = %v, capture exit flag = %d",
				i, in.Period, in.Clock, in.Score1, in.Score2, in.Garbage, got, out.Garbage)
		}

		if in.Autosub1 != 1 || in.Autosub2 != 1 {
			continue
		}
		if len(in.Rand) < subSweepSlots*subSweepSlotRolls {
			t.Fatalf("record %d: %d draws, want at least %d with both teams on auto-sub", i, len(in.Rand), subSweepSlots*subSweepSlotRolls)
		}
		if subSweepMidGame(gameElapsedSeconds(in.Period, in.Clock)) {
			midGame++
			if len(in.Rand) < subSweepSlots*(subSweepSlotRolls+1) {
				t.Fatalf("record %d (period %d, clock %d): %d draws, want at least %d in the mid-game window",
					i, in.Period, in.Clock, len(in.Rand), subSweepSlots*(subSweepSlotRolls+1))
			}
		}
	}
	if midGame == 0 {
		t.Fatal("no record falls in the mid-game window; the capture no longer exercises the sixth draw")
	}
}

// pl0035Cand is one candidate in a record's slot ladder. A missing candidate
// logs PID 0 and null fields.
type pl0035Cand struct {
	PID      int  `json:"pid"`
	Energy   *int `json:"energy"`
	Fouls    *int `json:"fouls"`
	Injury   *int `json:"injury"`
	TakenIdx *int `json:"taken_idx"`
}

// pl0035Slot is one slot's ladder and settings as the capture logs them.
type pl0035Slot struct {
	Team    int          `json:"team"`
	Slot    int          `json:"slot"`
	El      int          `json:"el"`
	Mode78  int          `json:"mode_78"`
	Mode98  int          `json:"mode_98"`
	T0      float64      `json:"t0"`
	T2      float64      `json:"t2"`
	Staging int          `json:"staging"`
	Cands   []pl0035Cand `json:"cands"`
}

// pl0035Draw is one logged draw: its roll, team, slot, scale, the taken
// flags set when it was drawn, and its index in the draw stream.
type pl0035Draw struct {
	Site      string  `json:"site"`
	Team      int     `json:"team"`
	Slot      int     `json:"slot"`
	El        int     `json:"el"`
	Max       float64 `json:"max"`
	Taken     []int   `json:"taken"`
	RandIndex int     `json:"rand_index"`
}

// pl0035SweepIn adds the ladder, the draw log and the entry arrays to pl0035In.
type pl0035SweepIn struct {
	pl0035In
	Slots    []pl0035Slot `json:"slots"`
	Draws    []pl0035Draw `json:"draws"`
	Lineup   []int        `json:"lineup_a0"`
	Stage    []int        `json:"stage_5c"`
	Flag44   int          `json:"flag_44"`
	ReadErrs []string     `json:"read_errors"`
}

// pl0035SweepOut is the routine's exit state. ret is left out: it holds the
// loop counter the routine leaves behind, which is 3 on every record by chance
// and carries no result.
type pl0035SweepOut struct {
	Lineup  []int `json:"lineup_a0"`
	Stage   []int `json:"stage_5c"`
	Flag44  int   `json:"flag_44"`
	Garbage int   `json:"garbage_3401"`
}

// pl0035Cand2Sweep turns a logged candidate into the port's form. The
// sweep reads positions 0 to 4 and 9; 5 to 8 are unread.
func pl0035Cand2Sweep(t *testing.T, rec int, c pl0035Cand, required bool) sweepCand {
	t.Helper()
	if c.PID == 0 {
		if required {
			t.Fatalf("record %d: a ladder position the sweep always reads is empty", rec)
		}
		return sweepCand{}
	}
	if c.Energy == nil || c.Fouls == nil || c.Injury == nil || c.TakenIdx == nil {
		t.Fatalf("record %d: candidate %d lacks a field the sweep reads", rec, c.PID)
	}
	return sweepCand{PID: c.PID, Energy: *c.Energy, Fouls: *c.Fouls, Injury: *c.Injury, TakenIdx: *c.TakenIdx}
}

// TestTracePinnedPl0035Sweep replays every capture record through subSweep
// with the record's draws as the stream. It asserts with exact equality every
// draw's value, roll, team, slot, scale, taken flags and stream index; the
// exit stage array, lineup array, flag and blowout flag. It also checks the
// live stand-in subSweepDraws never takes more draws than the port.
func TestTracePinnedPl0035Sweep(t *testing.T) {
	c := jsbtrace.MustLoad(t, "pl-0035.jsonl")
	if len(c.Records) == 0 {
		t.Fatal("capture holds no records")
	}
	for i, rec := range c.Records {
		var in pl0035SweepIn
		var out pl0035SweepOut
		if err := json.Unmarshal(rec.In, &in); err != nil {
			t.Fatalf("record %d: decode in: %v", i, err)
		}
		if err := json.Unmarshal(rec.Out, &out); err != nil {
			t.Fatalf("record %d: decode out: %v", i, err)
		}
		if len(in.ReadErrs) != 0 {
			t.Fatalf("record %d: capture read errors %v", i, in.ReadErrs)
		}
		if len(in.Slots) != 10 || len(in.Stage) != 18 || len(in.Lineup) != 12 {
			t.Fatalf("record %d: %d slots, %d stage, %d lineup entries; want 10, 18, 12", i, len(in.Slots), len(in.Stage), len(in.Lineup))
		}
		el := gameElapsedSeconds(in.Period, in.Clock)
		sin := subSweepInput{
			Period: in.Period, Clock: in.Clock, Score1: in.Score1, Score2: in.Score2,
			Garbage: in.Garbage == 1,
			AutoSub: [2]bool{in.Autosub1 != 0, in.Autosub2 != 0},
		}
		for _, s := range in.Slots {
			if s.Team < 1 || s.Team > 2 || s.Slot < 1 || s.Slot > 5 || len(s.Cands) != 10 {
				t.Fatalf("record %d: bad slot team %d slot %d with %d candidates", i, s.Team, s.Slot, len(s.Cands))
			}
			if s.El != el || s.Staging != 0 {
				t.Fatalf("record %d team %d slot %d: elapsed %d (want %d), staging %d", i, s.Team, s.Slot, s.El, el, s.Staging)
			}
			sin.Slots[s.Team-1][s.Slot-1] = sweepSlot{
				Starter:       pl0035Cand2Sweep(t, i, s.Cands[0], true),
				Backup:        pl0035Cand2Sweep(t, i, s.Cands[1], true),
				Alt1:          pl0035Cand2Sweep(t, i, s.Cands[2], false),
				Alt2:          pl0035Cand2Sweep(t, i, s.Cands[3], false),
				Alt3:          pl0035Cand2Sweep(t, i, s.Cands[4], false),
				Final:         pl0035Cand2Sweep(t, i, s.Cands[9], true),
				StarterTarget: s.T0,
				Alt2Target:    s.T2,
				ModeStarter:   s.Mode78,
				ModeAlternate: s.Mode98,
			}
		}

		rr, err := rng.NewReplay(in.Rand)
		if err != nil {
			t.Fatalf("record %d: %v", i, err)
		}
		res, err := subSweep(rr, sin)
		if err != nil {
			t.Fatalf("record %d: %v", i, err)
		}

		draws := rr.Draws()
		if len(draws) != len(in.Rand) || len(res.Rolls) != len(in.Draws) || len(in.Draws) != len(in.Rand) {
			t.Fatalf("record %d: took %d draws (%d logged rolls), capture has %d draws and %d logged rolls",
				i, len(draws), len(res.Rolls), len(in.Rand), len(in.Draws))
		}
		for k, d := range draws {
			if d.API != "raw" || d.Value != in.Rand[k] || d.Caller != "sim.subSweepRoll" || DrawSites[d.Caller] != "FUN_005c6100" {
				t.Fatalf("record %d draw %d = %+v (label %q), want raw %d from sim.subSweepRoll (FUN_005c6100)",
					i, k, d, DrawSites[d.Caller], in.Rand[k])
			}
			got, want := res.Rolls[k], in.Draws[k]
			wantTaken := append([]int{}, want.Taken...)
			sort.Ints(wantTaken)
			if want.RandIndex != k || want.El != el || got.Site != want.Site || got.Team != want.Team || got.Slot != want.Slot ||
				got.Scale != want.Max || !reflect.DeepEqual(got.Taken, wantTaken) {
				t.Fatalf("record %d draw %d: port %+v, capture %+v", i, k, got, want)
			}
		}

		wantStage := append([]int{}, in.Stage...)
		for team := 0; team < 2; team++ {
			for slot := 0; slot < 5; slot++ {
				wantStage[(team+1)*6+slot] = res.Picks[team][slot]
			}
		}
		if !reflect.DeepEqual(wantStage, out.Stage) {
			t.Fatalf("record %d: stage %v, capture %v", i, wantStage, out.Stage)
		}
		// The lineup array mirrors the home team's picks at positions 7 to 11.
		wantLineup := append([]int{}, in.Lineup...)
		copy(wantLineup[7:], res.Picks[1][:])
		if !reflect.DeepEqual(wantLineup, out.Lineup) {
			t.Fatalf("record %d: lineup %v, capture %v", i, wantLineup, out.Lineup)
		}
		if in.Flag44 != 0 || out.Flag44 != 0 {
			t.Fatalf("record %d: flag %d on entry, %d on exit; the sweep clears it", i, in.Flag44, out.Flag44)
		}
		if want := out.Garbage == 1; res.Garbage != want {
			t.Fatalf("record %d: blowout flag %v, capture %d", i, res.Garbage, out.Garbage)
		}

		live, err := rng.NewReplay(in.Rand)
		if err != nil {
			t.Fatalf("record %d: %v", i, err)
		}
		if n := subSweepDraws(live, el); n > len(in.Rand) {
			t.Fatalf("record %d: live stand-in took %d draws, port took %d", i, n, len(in.Rand))
		}
	}
}

// TestSubSweepUnportedTails checks the port stops with an error at the two
// tails it lacks, which the capture never reaches.
func TestSubSweepUnportedTails(t *testing.T) {
	stream := make([]int, 200)
	for k := range stream {
		stream[k] = 16384
	}
	fresh := sweepCand{PID: 1, Energy: 100, TakenIdx: 1}
	slot := sweepSlot{Starter: fresh, Backup: fresh, Final: fresh, StarterTarget: 10, Alt2Target: 5, ModeStarter: 1, ModeAlternate: 1}
	in := subSweepInput{Period: 1, Clock: 600, AutoSub: [2]bool{true, false}}
	for s := range in.Slots[0] {
		in.Slots[0][s] = slot
	}

	r, err := rng.NewReplay(stream)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := subSweep(r, in); !errors.Is(err, errSubSweepBenchScan) {
		t.Fatalf("one player for five slots: err %v, want the bench-scan error", err)
	}

	in.Garbage = true
	for s := range in.Slots[0] {
		c := sweepCand{PID: s + 1, Energy: 100, TakenIdx: s + 1}
		in.Slots[0][s] = sweepSlot{Starter: c, Backup: c, Final: c, StarterTarget: 10, Alt2Target: 5, ModeStarter: 1, ModeAlternate: 1}
	}
	r, err = rng.NewReplay(stream)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := subSweep(r, in); !errors.Is(err, errSubSweepSwap) {
		t.Fatalf("blowout flag set: err %v, want the swap error", err)
	}
}

// TestBlowoutFlagBranches covers the branches the capture never reaches: the
// periods 1 to 3 margin, the period 4 boundary, overtime and the sticky flag.
func TestBlowoutFlagBranches(t *testing.T) {
	cases := []struct {
		name                          string
		period, clock, score1, score2 int
		prior, want                   bool
	}{
		{"early margin 48 holds", 2, 300, 100, 52, false, false},
		{"early margin 49 sets", 2, 300, 52, 101, false, true},
		{"period 3 margin 49 sets", 3, 10, 120, 71, false, true},
		{"q4 full clock needs above 38", 4, 720, 100, 62, false, false},
		{"q4 full clock 39 sets", 4, 720, 101, 62, false, true},
		{"q4 partial minute rounds down", 4, 119, 80, 64, false, false},
		{"q4 one minute left 17 sets", 4, 119, 80, 63, false, true},
		{"q4 last minute 15 sets", 4, 59, 80, 65, false, true},
		{"q4 last minute 14 holds", 4, 59, 80, 66, false, false},
		{"overtime never sets", 5, 100, 140, 80, false, false},
		{"sticky in overtime", 5, 300, 100, 100, true, true},
		{"sticky early", 1, 700, 2, 2, true, true},
	}
	for _, tc := range cases {
		if got := blowoutFlag(tc.period, tc.clock, tc.score1, tc.score2, tc.prior); got != tc.want {
			t.Errorf("%s: blowoutFlag(%d, %d, %d, %d, %v) = %v, want %v",
				tc.name, tc.period, tc.clock, tc.score1, tc.score2, tc.prior, got, tc.want)
		}
	}
}

func TestSubSweepMidGameWindow(t *testing.T) {
	cases := []struct {
		elapsed int
		want    bool
	}{
		{0, false}, {240, false}, {241, true}, {1199, true}, {1200, false},
		{1379, false}, {1380, false}, {1440, false}, {1441, false}, {1680, false}, {1681, true}, {2579, true}, {2580, false},
	}
	for _, tc := range cases {
		if got := subSweepMidGame(tc.elapsed); got != tc.want {
			t.Errorf("subSweepMidGame(%d) = %v, want %v", tc.elapsed, got, tc.want)
		}
	}
}

func TestGameElapsedSeconds(t *testing.T) {
	cases := []struct{ period, clock, want int }{
		{1, 720, 0},
		{4, 0, 2880},
		{5, 300, 2880},
		{6, 100, 3380},
	}
	for _, tc := range cases {
		if got := gameElapsedSeconds(tc.period, tc.clock); got != tc.want {
			t.Errorf("gameElapsedSeconds(%d, %d) = %d, want %d", tc.period, tc.clock, got, tc.want)
		}
	}
}
