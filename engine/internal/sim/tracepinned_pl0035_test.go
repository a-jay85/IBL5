package sim

import (
	"encoding/json"
	"errors"
	"fmt"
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

// errPl0035NoTail marks a capture in which no record sets its exit blowout
// flag. On such a capture the swap tail branch of the sweep tests never runs.
var errPl0035NoTail = errors.New("no capture record has its exit blowout flag set; the swap tail branch would go untested")

// pl0035TailRecords lists the records of capture c whose exit blowout flag is
// set. Those are the records whose sweep reaches the position swap, a tail
// the port lacks: subSweep returns errSubSweepSwap when its blowout flag is
// set, and the sweep tests assert that flag against the capture on every
// record. The set comes from the capture, so a recapture of pl-0035 needs no
// edit here. An empty set is an error, so the tail branch cannot go untested.
func pl0035TailRecords(c jsbtrace.Capture) ([]int, error) {
	var tails []int
	for i, rec := range c.Records {
		var out pl0035SweepOut
		if err := json.Unmarshal(rec.Out, &out); err != nil {
			return nil, fmt.Errorf("record %d: decode out: %w", i, err)
		}
		if out.Garbage == 1 {
			tails = append(tails, i)
		}
	}
	if len(tails) == 0 {
		return nil, errPl0035NoTail
	}
	return tails, nil
}

// TestTracePinnedPl0035Sweep replays every capture record through subSweep
// with the record's draws as the stream. On all records it asserts with exact
// equality every draw's value, roll, team, slot, scale, taken flags and stream
// index, the exit blowout flag and the cleared flag.
//
// On a record with no tail it asserts the exit stage and lineup arrays
// exactly. The swap and the bench scan take no draws, so the draw checks
// still hold on the tail records, but their exit order cannot be pinned.
// The swap compares three adjacent slot pairs by per-player ratings the
// capture does not log, and the bench scan matches each roster player's
// position against the slot's, which the capture does not log either. On
// those records pl0035CheckTail pins what the logged fields allow.
func TestTracePinnedPl0035Sweep(t *testing.T) {
	pl0035Sweep(t, jsbtrace.MustLoad(t, "pl-0035.jsonl"))
}

// pl0035Sweep runs the sweep checks on capture c, so a test can feed it the
// real capture or an in-memory variant of it.
func pl0035Sweep(t *testing.T, c jsbtrace.Capture) {
	if len(c.Records) == 0 {
		t.Fatal("capture holds no records")
	}
	tails, tailErr := pl0035TailRecords(c)
	if tailErr != nil {
		t.Fatal(tailErr)
	}
	var swapRecs, benchRecs []int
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
		if len(in.Slots) != 10 || len(in.Stage) != 18 || len(in.Lineup) != 12 ||
			len(out.Stage) != 18 || len(out.Lineup) != 12 {
			t.Fatalf("record %d: %d slots, %d/%d stage, %d/%d lineup entries; want 10, 18, 12",
				i, len(in.Slots), len(in.Stage), len(out.Stage), len(in.Lineup), len(out.Lineup))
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
		res, sweepErr := subSweep(rr, sin)
		switch {
		case sweepErr == nil:
		case errors.Is(sweepErr, errSubSweepSwap):
			swapRecs = append(swapRecs, i)
		case errors.Is(sweepErr, errSubSweepBenchScan):
			benchRecs = append(benchRecs, i)
		default:
			t.Fatalf("record %d: %v", i, sweepErr)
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
		if in.Flag44 != 0 || out.Flag44 != 0 {
			t.Fatalf("record %d: flag %d on entry, %d on exit; the sweep clears it", i, in.Flag44, out.Flag44)
		}
		if want := out.Garbage == 1; res.Garbage != want {
			t.Fatalf("record %d: blowout flag %v, capture %d", i, res.Garbage, out.Garbage)
		}

		if sweepErr != nil {
			pl0035CheckTail(t, i, in, out, res, errors.Is(sweepErr, errSubSweepBenchScan))
			continue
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
	}
	// No pl-0035 record reached the bench scan when this test was written, so
	// pl0035CheckTail's bench branch has never run against a capture. A
	// recapture that reaches it needs that branch reviewed first.
	if len(benchRecs) != 0 {
		t.Fatalf("bench-scan records %v; review pl0035CheckTail's bench branch against the capture before accepting them", benchRecs)
	}
	if !reflect.DeepEqual(swapRecs, tails) {
		t.Fatalf("records where the port reports the swap tail %v, want the records whose capture exit blowout flag is set %v", swapRecs, tails)
	}
}

// pl0035Doubled returns capture c with its records appended to themselves.
// It models a recapture that moves every record: the second copy's records
// sit at new positions. The sweep tests rebuild all state per record, so the
// seam between the copies carries nothing.
func pl0035Doubled(c jsbtrace.Capture) jsbtrace.Capture {
	recs := make([]jsbtrace.Record, 0, 2*len(c.Records))
	recs = append(recs, c.Records...)
	recs = append(recs, c.Records...)
	return jsbtrace.Capture{Header: c.Header, Records: recs}
}

// TestTracePinnedPl0035SweepDoubledCapture runs the sweep checks on pl-0035
// with its records doubled. It fails if a check pins a record position.
func TestTracePinnedPl0035SweepDoubledCapture(t *testing.T) {
	c := jsbtrace.MustLoad(t, "pl-0035.jsonl")
	d := pl0035Doubled(c)
	if len(d.Records) != 2*len(c.Records) {
		t.Fatalf("doubled capture holds %d records, want %d", len(d.Records), 2*len(c.Records))
	}
	tails, err := pl0035TailRecords(c)
	if err != nil {
		t.Fatal(err)
	}
	dTails, err := pl0035TailRecords(d)
	if err != nil {
		t.Fatal(err)
	}
	if len(dTails) != 2*len(tails) {
		t.Fatalf("doubled capture has %d tail records, want %d", len(dTails), 2*len(tails))
	}
	pl0035Sweep(t, d)
}

// TestTracePinnedPl0035TailRecordsFloor checks the tail-set floor on the real
// capture: pl-0035 has tail records, and the same capture with them removed
// is rejected with errPl0035NoTail.
func TestTracePinnedPl0035TailRecordsFloor(t *testing.T) {
	c := jsbtrace.MustLoad(t, "pl-0035.jsonl")
	tails, err := pl0035TailRecords(c)
	if err != nil || len(tails) == 0 {
		t.Fatalf("pl-0035: tail records %v, error %v; want a non-empty set", tails, err)
	}
	isTail := map[int]bool{}
	for _, r := range tails {
		isTail[r] = true
	}
	calm := jsbtrace.Capture{Header: c.Header}
	for i, rec := range c.Records {
		if !isTail[i] {
			calm.Records = append(calm.Records, rec)
		}
	}
	if len(calm.Records) == 0 {
		t.Fatal("pl-0035 holds only tail records; the floor check has nothing to run on")
	}
	if got, err := pl0035TailRecords(calm); !errors.Is(err, errPl0035NoTail) {
		t.Fatalf("capture without blowout records: tail records %v, error %v; want errPl0035NoTail", got, err)
	}
}

// pl0035CheckTail pins a tail record's exit arrays as far as the logged
// fields allow. Every entry outside the two teams' slots is unchanged. Each
// team's exit slots hold the port's picks, with an empty slot filled by a
// player the port did not pick, which only the bench scan can do. The order
// must be one the swap can reach: it compares slots 1 and 2, then 3 and 4,
// then 4 and 5, and may swap each pair. The lineup mirrors the home slots.
func pl0035CheckTail(t *testing.T, rec int, in pl0035SweepIn, out pl0035SweepOut, res subSweepResult, bench bool) {
	t.Helper()
	for k := range out.Stage {
		if k >= 6 && k <= 10 || k >= 12 && k <= 16 {
			continue
		}
		if out.Stage[k] != in.Stage[k] {
			t.Fatalf("record %d: stage[%d] = %d on exit, %d on entry; the sweep writes only the team slots", rec, k, out.Stage[k], in.Stage[k])
		}
	}
	if !reflect.DeepEqual(out.Lineup[:7], in.Lineup[:7]) || !reflect.DeepEqual(out.Lineup[7:], out.Stage[12:17]) {
		t.Fatalf("record %d: lineup %v (entry %v) does not mirror the home slots %v", rec, out.Lineup, in.Lineup, out.Stage[12:17])
	}
	empties := 0
	for team := 0; team < 2; team++ {
		picks := res.Picks[team]
		var got [5]int
		copy(got[:], out.Stage[(team+1)*6:(team+1)*6+5])
		picked := map[int]bool{}
		for _, p := range picks {
			if p == 0 {
				empties++
			} else {
				picked[p] = true
			}
		}
		if !pl0035SwapReaches(picks, got, picked) {
			t.Fatalf("record %d team %d: exit slots %v are no swap order of the port's picks %v", rec, team+1, got, picks)
		}
	}
	if bench != (empties == 1) {
		t.Fatalf("record %d: %d empty slots after the sweep, bench scan %v; want exactly one on a bench-scan record", rec, empties, bench)
	}
}

// pl0035SwapReaches reports whether got is one of the eight orders the swap
// can leave picks in. A 0 in picks is the empty slot: its exit entry must be a
// player outside picked.
func pl0035SwapReaches(picks, got [5]int, picked map[int]bool) bool {
	pairs := [3][2]int{{0, 1}, {2, 3}, {3, 4}}
	for mask := 0; mask < 8; mask++ {
		q := picks
		for b, p := range pairs {
			if mask&(1<<b) != 0 {
				q[p[0]], q[p[1]] = q[p[1]], q[p[0]]
			}
		}
		ok := true
		for k := range q {
			if q[k] == 0 {
				ok = got[k] != 0 && !picked[got[k]]
			} else {
				ok = got[k] == q[k]
			}
			if !ok {
				break
			}
		}
		if ok {
			return true
		}
	}
	return false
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

// pl0035CallIn holds the fields the call-site test reads.
type pl0035CallIn struct {
	CallSite int   `json:"call_site"`
	Period   int   `json:"period_4c20"`
	Clock    int   `json:"clock_4c24"`
	Score1   int   `json:"score1_4c2c"`
	Score2   int   `json:"score2_4c30"`
	Lineup   []int `json:"lineup_a0"`
	Stage    []int `json:"stage_5c"`
}

// TestTracePinnedPl0035CallSites pins where the sweep runs, reading each
// record's caller as an opaque key. The capture holds four callers:
//
//   - Period end: every record sits at the start of the next period, so the
//     clock reads a full period and the period is 2 or more. Each game has one
//     per period 2 to 5, so the sweep runs after period 4 even when the game
//     ends there.
//   - The offensive foul's second sweep: every record directly follows a
//     record of one other caller at the same period, clock and score, and
//     enters with that record's exit arrays. Nothing between them changes the
//     game state.
//   - The turnover path: the caller the second sweep follows.
//   - The foul handler: the rest.
//
// The engine side is held by TestTracePinnedPl0025TurnoverDraws and
// TestSweepCallSitesInGame.
func TestTracePinnedPl0035CallSites(t *testing.T) {
	c := jsbtrace.MustLoad(t, "pl-0035.jsonl")
	ins := make([]pl0035CallIn, len(c.Records))
	outs := make([]pl0035SweepOut, len(c.Records))
	bySite := map[int][]int{}
	for i, rec := range c.Records {
		if err := json.Unmarshal(rec.In, &ins[i]); err != nil {
			t.Fatalf("record %d: decode in: %v", i, err)
		}
		if err := json.Unmarshal(rec.Out, &outs[i]); err != nil {
			t.Fatalf("record %d: decode out: %v", i, err)
		}
		bySite[ins[i].CallSite] = append(bySite[ins[i].CallSite], i)
	}
	if len(bySite) != 4 {
		t.Fatalf("%d distinct callers, want 4", len(bySite))
	}

	// Split the capture into games: the period or the total score drops at
	// each new game.
	game := make([]int, len(ins))
	for i := 1; i < len(ins); i++ {
		game[i] = game[i-1]
		if ins[i].Period < ins[i-1].Period || ins[i].Score1+ins[i].Score2 < ins[i-1].Score1+ins[i-1].Score2 {
			game[i]++
		}
	}
	games := game[len(game)-1] + 1

	periodEnd, second := -1, -1
	for site, recs := range bySite {
		atStart := true
		for _, i := range recs {
			if ins[i].Period < 2 || ins[i].Clock != periodStartSeconds(ins[i].Period) {
				atStart = false
				break
			}
		}
		if atStart {
			if periodEnd != -1 {
				t.Fatalf("callers %d and %d both sit only at period starts", periodEnd, site)
			}
			periodEnd = site
		}
		follows := true
		for _, i := range recs {
			if i == 0 || ins[i-1].CallSite == site {
				follows = false
				break
			}
			p, q := ins[i-1], ins[i]
			if p.Period != q.Period || p.Clock != q.Clock || p.Score1 != q.Score1 || p.Score2 != q.Score2 {
				follows = false
				break
			}
		}
		if follows {
			if second != -1 {
				t.Fatalf("callers %d and %d both follow another caller at the same game state", second, site)
			}
			second = site
		}
	}
	if periodEnd == -1 || second == -1 || periodEnd == second {
		t.Fatalf("period-end caller %d, second-sweep caller %d; want two distinct callers", periodEnd, second)
	}

	perGame := map[int][]int{}
	for _, i := range bySite[periodEnd] {
		perGame[game[i]] = append(perGame[game[i]], ins[i].Period)
	}
	if len(perGame) != games {
		t.Fatalf("period-end sweeps in %d of %d games", len(perGame), games)
	}
	for g, periods := range perGame {
		if !reflect.DeepEqual(periods, []int{2, 3, 4, 5}) {
			t.Fatalf("game %d: period-end sweeps enter periods %v, want [2 3 4 5]", g, periods)
		}
	}

	turnover := ins[bySite[second][0]-1].CallSite
	if turnover == periodEnd {
		t.Fatalf("the second sweep follows the period-end caller")
	}
	for _, i := range bySite[second] {
		if ins[i-1].CallSite != turnover {
			t.Fatalf("record %d: the second sweep follows caller %d, want %d", i, ins[i-1].CallSite, turnover)
		}
		if !reflect.DeepEqual(ins[i].Stage, outs[i-1].Stage) || !reflect.DeepEqual(ins[i].Lineup, outs[i-1].Lineup) {
			t.Fatalf("record %d: entry arrays differ from record %d's exit", i, i-1)
		}
	}
	foul := 0
	for site := range bySite {
		if site != periodEnd && site != second && site != turnover {
			foul = site
		}
	}
	t.Logf("%d games: %d foul, %d turnover, %d second, %d period-end sweeps",
		games, len(bySite[foul]), len(bySite[turnover]), len(bySite[second]), len(bySite[periodEnd]))
}
