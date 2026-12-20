package sim

import (
	"encoding/json"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// TestTracePinnedPl0035LiveSweep replays every capture record through the
// live sweep, runSubSweep, the way the game loop calls it. Each record's
// slots fill a sub ladder: the starter, backup, three alternates and final
// starter go to ladder entries 0 to 4 and 9, the two minutes targets to the
// starter's and first alternate's minutes, and the two slot modes to the
// second and third alternates' flags. Each candidate's energy, fouls and
// injury go into its team's live state, and the entry stage array gives the
// players on the floor.
//
// On every record it asserts with exact equality the draw stream and the exit
// blowout flag, and that each team ran one sweep. On a record with no
// unported tail it asserts every slot's player on exit against the capture's
// exit stage array. A slot whose pick is empty keeps its player.
func TestTracePinnedPl0035LiveSweep(t *testing.T) {
	pl0035LiveSweep(t, jsbtrace.MustLoad(t, "pl-0035.jsonl"))
}

// pl0035LiveSweep runs the live-sweep checks on capture c, so a test can feed
// it the real capture or an in-memory variant of it.
func pl0035LiveSweep(t *testing.T, c jsbtrace.Capture) {
	if len(c.Records) == 0 {
		t.Fatal("capture holds no records")
	}
	tailList, tailErr := pl0035TailRecords(c)
	if tailErr != nil {
		t.Fatal(tailErr)
	}
	tails := map[int]bool{}
	for _, r := range tailList {
		tails[r] = true
	}
	checked := 0
	for i, rec := range c.Records {
		var in pl0035SweepIn
		var out pl0035SweepOut
		if err := json.Unmarshal(rec.In, &in); err != nil {
			t.Fatalf("record %d: decode in: %v", i, err)
		}
		if err := json.Unmarshal(rec.Out, &out); err != nil {
			t.Fatalf("record %d: decode out: %v", i, err)
		}
		if in.Autosub1 != 1 || in.Autosub2 != 1 {
			t.Fatalf("record %d: auto-sub flags %d and %d; the live sweep runs both teams", i, in.Autosub1, in.Autosub2)
		}
		if len(in.Stage) != 18 || len(out.Stage) != 18 {
			t.Fatalf("record %d: %d/%d stage entries, want 18", i, len(in.Stage), len(out.Stage))
		}
		rr, err := rng.NewReplay(in.Rand)
		if err != nil {
			t.Fatalf("record %d: %v", i, err)
		}
		gs := &gameState{rng: rr, garbage: in.Garbage == 1, subLadder: &subLadder{}}
		var teams [2]*teamState
		for team := range teams {
			teams[team] = &teamState{
				energy:      map[int]float64{},
				minutes:     map[int]float64{},
				fouls:       map[int]int{},
				injured:     map[int]bool{},
				playerByPID: map[int]bundle.Player{},
			}
		}
		teams[0].score, teams[1].score = in.Score1, in.Score2
		seen := map[int]sweepCand{}
		for _, s := range in.Slots {
			if s.Team < 1 || s.Team > 2 || s.Slot < 1 || s.Slot > 5 || len(s.Cands) != 10 {
				t.Fatalf("record %d: bad slot team %d slot %d with %d candidates", i, s.Team, s.Slot, len(s.Cands))
			}
			if s.Mode78 != 0 && s.Mode78 != 1 || s.Mode98 != 0 && s.Mode98 != 1 {
				t.Fatalf("record %d team %d slot %d: modes %d and %d; a ladder flag holds only 0 or 1", i, s.Team, s.Slot, s.Mode78, s.Mode98)
			}
			ts := teams[s.Team-1]
			lr := gs.subLadder.at(s.Team, s.Slot)
			for _, k := range []int{ladderEntryStarter, ladderEntryBackup, ladderEntryAlt1, ladderEntryAlt2, ladderEntryAlt3, ladderEntryFinal} {
				sc := pl0035Cand2Sweep(t, i, s.Cands[k], false)
				lr[k].Cand = sc.PID
				if sc.PID == 0 {
					continue
				}
				key := sc.PID
				if s.Team == 2 {
					key = -key
				}
				if prev, ok := seen[key]; ok && (prev.Energy != sc.Energy || prev.Fouls != sc.Fouls || prev.Injury != sc.Injury) {
					t.Fatalf("record %d: candidate %d logs %+v and %+v", i, sc.PID, prev, sc)
				}
				seen[key] = sc
				ts.playerByPID[sc.PID] = bundle.Player{PID: sc.PID}
				ts.energy[sc.PID] = float64(sc.Energy)
				ts.fouls[sc.PID] = sc.Fouls
				ts.injured[sc.PID] = sc.Injury > 0
			}
			lr[ladderEntryStarter].Min = s.T0
			lr[ladderEntryAlt1].Min = s.T2
			lr[ladderEntryAlt2].Flag = s.Mode78 == 1
			lr[ladderEntryAlt3].Flag = s.Mode98 == 1
		}
		for team, ts := range teams {
			for slot := 0; slot < 5; slot++ {
				if pid := in.Stage[(team+1)*6+slot]; pid != 0 {
					ts.players = append(ts.players, onCourt{Player: bundle.Player{PID: pid}, slot: slot + 1})
				}
			}
		}
		gs.sweepTeams = teams
		// The capture logs the energies the sweep reads, so energy is
		// already settled up to the sweep's time.
		gs.energyElapsed = gameElapsedSeconds(in.Period, in.Clock)

		gs.runSubSweep(in.Period, in.Clock)

		draws := rr.Draws()
		if len(draws) != len(in.Rand) {
			t.Fatalf("record %d: live sweep took %d draws, capture has %d", i, len(draws), len(in.Rand))
		}
		for k, d := range draws {
			if d.Value != in.Rand[k] || d.Caller != "sim.subSweepRoll" {
				t.Fatalf("record %d draw %d = %+v, want %d from sim.subSweepRoll", i, k, d, in.Rand[k])
			}
		}
		if want := out.Garbage == 1; gs.garbage != want {
			t.Fatalf("record %d: blowout flag %v, capture %d", i, gs.garbage, out.Garbage)
		}
		for team, ts := range teams {
			if ts.sweeps != 1 {
				t.Fatalf("record %d team %d: %d sweeps, want 1", i, team+1, ts.sweeps)
			}
		}
		if tails[i] {
			continue
		}
		for team, ts := range teams {
			bySlot := map[int]int{}
			for _, p := range ts.players {
				bySlot[p.slot] = p.PID
			}
			for slot := 0; slot < 5; slot++ {
				want := out.Stage[(team+1)*6+slot]
				if want == 0 {
					want = in.Stage[(team+1)*6+slot]
				}
				if got := bySlot[slot+1]; got != want {
					t.Fatalf("record %d team %d slot %d: player %d on the floor, capture %d", i, team+1, slot+1, got, want)
				}
			}
		}
		checked++
	}
	if checked == 0 {
		t.Fatal("no record without a tail; the lineup check never ran")
	}
	t.Logf("%d records, lineups checked on %d", len(c.Records), checked)
}

// TestTracePinnedPl0035LiveSweepDoubledCapture runs the live-sweep checks on
// pl-0035 with its records doubled. It fails if a check pins a record position.
func TestTracePinnedPl0035LiveSweepDoubledCapture(t *testing.T) {
	c := jsbtrace.MustLoad(t, "pl-0035.jsonl")
	d := pl0035Doubled(c)
	if len(d.Records) != 2*len(c.Records) {
		t.Fatalf("doubled capture holds %d records, want %d", len(d.Records), 2*len(c.Records))
	}
	pl0035LiveSweep(t, d)
}
