package sim

import (
	"encoding/json"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
)

// pl0011Phase4In is the part of a pl-0011 record the phase-4 check reads: the
// handler, his team (1 or 2), both lineups, and the accumulator the net
// advantage read.
type pl0011Phase4In struct {
	Team      int `json:"eng_33e4"`
	HandlerID int `json:"handler_pid"`
	Lineup    []struct {
		Side int     `json:"side"`
		K    int     `json:"k"`
		PID  int     `json:"pid"`
		X350 float64 `json:"x350"`
	} `json:"lineup_players"`
	NQ struct {
		Phase4 float64 `json:"eng_33f0"`
	} `json:"nq_inputs"`
}

// TestTracePinnedPl0011Phase4Teammates pins whose term usageAdjustFor adds to
// the net advantage when a usage flag is set. The capture does not record the
// flags, so the test finds the flagged slots: the teammates whose positive
// terms sum to the captured accumulator. It sets those flags for the handler's
// team and requires usageAdjustFor to return the captured value bit for bit.
// A port that reads the opposing lineup returns another value. With no flag
// set, the accumulator must be 0.
func TestTracePinnedPl0011Phase4Teammates(t *testing.T) {
	c := jsbtrace.MustLoad(t, "pl-0011.jsonl")
	if len(c.Records) == 0 {
		t.Fatal("capture holds no records")
	}
	var fired [3]int // by team; team 2 is at home
	for i, rec := range c.Records {
		requireKeys(t, i, "in", rec.In, "eng_33e4", "handler_pid", "lineup_players", "nq_inputs")
		var in pl0011Phase4In
		if err := json.Unmarshal(rec.In, &in); err != nil {
			t.Fatalf("record %d: decode in: %v", i, err)
		}
		if in.Team != 1 && in.Team != 2 || len(in.Lineup) != 10 {
			t.Fatalf("record %d: team %d, %d lineup players", i, in.Team, len(in.Lineup))
		}
		offense := &teamState{isHome: in.Team == 2}
		defense := &teamState{isHome: in.Team != 2}
		var bh onCourt
		for _, p := range in.Lineup {
			oc := onCourt{Player: bundle.Player{PID: p.PID, NonMatchedTerm: p.X350}, slot: p.K + 1}
			if p.Side == in.Team {
				offense.players = append(offense.players, oc)
			} else {
				defense.players = append(defense.players, oc)
			}
			if p.PID == in.HandlerID {
				bh = oc
			}
		}
		if bh.slot == 0 {
			t.Fatalf("record %d: handler %d is not in the lineup", i, in.HandlerID)
		}

		// The flag table holds the home team at 1..5 and the away team at 6..10.
		first := slotPG
		if !offense.isHome {
			first = slotC + 1
		}
		gs := &gameState{}
		found := false
		for mask := 0; mask < 1<<5 && !found; mask++ {
			gs.usageFlags = [ballHandlerFlagCount]int{}
			var sum float64
			usable := true
			for _, p := range offense.players {
				if mask&(1<<(p.slot-1)) == 0 {
					continue
				}
				if p.PID == bh.PID || p.NonMatchedTerm <= 0 {
					usable = false
					break
				}
				sum += p.NonMatchedTerm
				gs.usageFlags[first+p.slot-1] = ballHandlerFlagValue
			}
			found = usable && sum == in.NQ.Phase4
		}
		if !found {
			t.Fatalf("record %d: no set of teammates sums to the captured %v", i, in.NQ.Phase4)
		}
		if got, _ := gs.usageAdjustFor(bh, offense, defense); got != in.NQ.Phase4 {
			t.Fatalf("record %d (team %d): phase4 = %v, capture %v", i, in.Team, got, in.NQ.Phase4)
		}
		if in.NQ.Phase4 != 0 {
			fired[in.Team]++
		}
	}
	if fired[1] == 0 || fired[2] == 0 {
		t.Fatalf("non-zero records: away %d, home %d; the capture cannot pin both sides", fired[1], fired[2])
	}
}
