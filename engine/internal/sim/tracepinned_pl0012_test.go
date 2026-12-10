package sim

import (
	"encoding/json"
	"errors"
	"fmt"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// pl0012Term is one slot's captured term: the per-game rebound rating, the
// energy term before its cap, and the running sum before the slot.
type pl0012Term struct {
	Rating     *float64 `json:"rating"`
	FatigueRaw *float64 `json:"fatigue_raw"`
	SumBefore  *float64 `json:"sum_before"`
}

// pl0012In is one capture input. The test feeds the port only the ratings,
// the energies, the two league rebound terms, the draw and the two team
// numbers. The captured sums and values are checked as outputs.
type pl0012In struct {
	Rand      []int        `json:"rand"`
	Side      *int         `json:"side"`
	Other     *int         `json:"other"`
	LeagueO   *float64     `json:"eng_6818"`
	LeagueD   *float64     `json:"eng_6848"`
	OffPlayer []pl0012Term `json:"off_players"`
	DefPlayer []pl0012Term `json:"def_players"`
	OffEnergy []float64    `json:"off_energy_24"`
	DefEnergy []float64    `json:"def_energy_24"`
}

// pl0012Out is one capture output: the winning team, both strengths, the
// centered advantage, the gate-1 value, and each slot's term.
type pl0012Out struct {
	Ret      *int         `json:"ret"`
	OffSum   *float64     `json:"off_sum"`
	DefSum   *float64     `json:"def_sum"`
	Adv      *float64     `json:"advantage"`
	Value    *float64     `json:"value"`
	OffTerms []pl0012Term `json:"off_terms"`
	DefTerms []pl0012Term `json:"def_terms"`
}

func pl0012TermsComplete(terms []pl0012Term) bool {
	if len(terms) != 5 {
		return false
	}
	for _, x := range terms {
		if x.Rating == nil || x.FatigueRaw == nil || x.SumBefore == nil {
			return false
		}
	}
	return true
}

// decodePl0012Record decodes one record and fails loudly when a field the test
// reads is missing, so a capture too thin to pin the port blocks the test.
func decodePl0012Record(inRaw, outRaw json.RawMessage) (pl0012In, pl0012Out, error) {
	var in pl0012In
	var out pl0012Out
	if err := json.Unmarshal(inRaw, &in); err != nil {
		return in, out, fmt.Errorf("decode in: %w", err)
	}
	if err := json.Unmarshal(outRaw, &out); err != nil {
		return in, out, fmt.Errorf("decode out: %w", err)
	}
	switch {
	case len(in.Rand) != 1:
		return in, out, fmt.Errorf("capture in carries %d rand draws, want 1; port blocked", len(in.Rand))
	case in.Side == nil || in.Other == nil || *in.Side+*in.Other != 3 || *in.Side < 1 || *in.Side > 2:
		return in, out, errors.New("capture in carries no side and other of 1 and 2; port blocked")
	case in.LeagueO == nil || in.LeagueD == nil:
		return in, out, errors.New("capture in lacks a league rebound term; port blocked")
	case !pl0012TermsComplete(in.OffPlayer) || !pl0012TermsComplete(in.DefPlayer):
		return in, out, errors.New("capture in lacks a slot rating; port blocked")
	case len(in.OffEnergy) != 5 || len(in.DefEnergy) != 5:
		return in, out, errors.New("capture in lacks a slot energy; port blocked")
	case out.Ret == nil || (*out.Ret != 1 && *out.Ret != 2):
		return in, out, errors.New("capture out carries no ret of 1 or 2; port blocked")
	case out.OffSum == nil || out.DefSum == nil || out.Adv == nil || out.Value == nil:
		return in, out, errors.New("capture out lacks a sum, advantage or value; port blocked")
	case !pl0012TermsComplete(out.OffTerms) || !pl0012TermsComplete(out.DefTerms):
		return in, out, errors.New("capture out lacks a slot term; port blocked")
	}
	return in, out, nil
}

// pl0012Strength runs reboundTeamSum on one team's captured ratings and
// energies and checks each slot's term against the capture.
func pl0012Strength(t *testing.T, rec int, team string, players []pl0012Term, energies []float64, want []pl0012Term) float64 {
	t.Helper()
	var ratings, en [5]float64
	for i := range ratings {
		ratings[i] = *players[i].Rating
		en[i] = energies[i]
	}
	sum, terms := reboundTeamSum(ratings, en)
	for i, got := range terms {
		w := want[i]
		if got.rating != *w.Rating || got.fatigue != *w.FatigueRaw || got.sumBefore != *w.SumBefore {
			t.Fatalf("record %d %s slot %d: term = {%v %v %v}, capture {%v %v %v}",
				rec, team, i+1, got.rating, got.fatigue, got.sumBefore, *w.Rating, *w.FatigueRaw, *w.SumBefore)
		}
	}
	return sum
}

// TestTracePinnedPl0012TeamPick replays every capture record through the
// team rebound pick and asserts exact equality with every captured output.
// Per record it builds both team strengths with reboundTeamSum from the slot
// ratings and energies, checking each slot's uncapped energy term and running
// sum. It then checks both strengths, the league baseline from the two league
// terms, the centered advantage and the gate-1 value from reboundTeamValue,
// and the winning team from the raw draw through reboundTeamRollDraw and
// offenseWinsBoard. The draw must be one raw draw from
// sim.reboundTeamRollDraw under the FUN_005c6100 label. Both signs of the
// advantage and both winners occur. No record has the offense above the
// defense, so the capture does not pin the off≤def cap.
func TestTracePinnedPl0012TeamPick(t *testing.T) {
	c := jsbtrace.MustLoad(t, "pl-0012.jsonl")
	if len(c.Records) == 0 {
		t.Fatal("capture holds no records")
	}
	var posAdv, nonPosAdv, sideWins, otherWins int
	for i, raw := range c.Records {
		in, out, err := decodePl0012Record(raw.In, raw.Out)
		if err != nil {
			t.Fatalf("record %d: %v", i, err)
		}
		off := pl0012Strength(t, i, "off", in.OffPlayer, in.OffEnergy, out.OffTerms)
		def := pl0012Strength(t, i, "def", in.DefPlayer, in.DefEnergy, out.DefTerms)
		if off != *out.OffSum || def != *out.DefSum {
			t.Fatalf("record %d: sums = %v, %v, capture %v, %v", i, off, def, *out.OffSum, *out.DefSum)
		}
		if off > def {
			t.Fatalf("record %d: offense %v above defense %v; extend the test to pin the cap", i, off, def)
		}

		adv, value := reboundTeamValue(off, def, reboundBaseline(*in.LeagueO, *in.LeagueD))
		if adv != *out.Adv || value != *out.Value {
			t.Fatalf("record %d: advantage %v, value %v, capture %v, %v", i, adv, value, *out.Adv, *out.Value)
		}
		if adv > 0 {
			posAdv++
		} else {
			nonPosAdv++
		}

		r, err := rng.NewReplay(in.Rand)
		if err != nil {
			t.Fatalf("record %d: replay: %v", i, err)
		}
		roll := reboundTeamRollDraw(r)
		d := r.Draws()
		if len(d) != 1 {
			t.Fatalf("record %d: took %d draws, want 1", i, len(d))
		}
		if d[0].API != "raw" || d[0].Value != in.Rand[0] || d[0].Caller != "sim.reboundTeamRollDraw" {
			t.Fatalf("record %d: draw = %+v, want raw %d from sim.reboundTeamRollDraw", i, d[0], in.Rand[0])
		}
		if label := DrawSites[d[0].Caller]; label != "FUN_005c6100" {
			t.Fatalf("record %d: DrawSites[%q] = %q, want FUN_005c6100", i, d[0].Caller, label)
		}

		ret := *in.Other
		if offenseWinsBoard(roll, value) {
			ret = *in.Side
			sideWins++
		} else {
			otherWins++
		}
		if ret != *out.Ret {
			t.Fatalf("record %d: roll %v, value %v: ret %d, capture %d", i, roll, value, ret, *out.Ret)
		}
	}
	if posAdv == 0 || nonPosAdv == 0 {
		t.Fatalf("advantage above 0 in %d records and at or below 0 in %d, want both", posAdv, nonPosAdv)
	}
	if sideWins == 0 || otherWins == 0 {
		t.Fatalf("asking team won %d boards and the other team %d, want both", sideWins, otherWins)
	}
}

// pl0012LiveIn is the part of a capture input the live-path test reads: the
// two lineups by PID, each slot's rating and raw energy, and the league terms.
type pl0012LiveIn struct {
	pl0012In
	OffPids   []int     `json:"off_pids"`
	DefPids   []int     `json:"def_pids"`
	OffRating []float64 `json:"off_rating"`
	DefRating []float64 `json:"def_rating"`
}

// pl0012Rates collects each player's offensive rate (logged when the player's
// team holds the offense) and defensive rate (logged when it defends). A
// player logged with two different values on the same side fails the test.
func pl0012Rates(t *testing.T, recs []pl0012LiveIn) (orb, drb map[int]float64) {
	t.Helper()
	orb, drb = map[int]float64{}, map[int]float64{}
	put := func(m map[int]float64, rec, pid int, v float64) {
		if old, ok := m[pid]; ok && old != v {
			t.Fatalf("record %d pid %d: rate %v, an earlier record logged %v", rec, pid, v, old)
		}
		m[pid] = v
	}
	for i, in := range recs {
		for s := 0; s < 5; s++ {
			put(orb, i, in.OffPids[s], in.OffRating[s])
			put(drb, i, in.DefPids[s], in.DefRating[s])
		}
	}
	return orb, drb
}

// pl0012Team builds a team's on-court five by slot from the capture: each
// player carries its DB8 and DC0 rates and its raw energy, the way the live
// game hands them to the rebound picks.
func pl0012Team(pids []int, energies []float64, orb, drb map[int]float64, rates bool) *teamState {
	tm := &teamState{reboundRates: rates}
	for s, pid := range pids {
		p := bundle.Player{PID: pid, Composites: true, DB8: orb[pid], DC0: drb[pid], ORB: 1, DRB: 1}
		tm.players = append(tm.players, onCourt{Player: p, slot: s + 1, energy: int(energies[s])})
	}
	return tm
}

// TestTracePinnedPl0012LiveStrength replays every capture record through the
// path the live game takes. Each player's rebound rates are the ones the
// capture logs for that PID, so every record's ratings must agree with every
// other record's (TestTracePinnedPl0012ReboundRates in internal/backup pins
// those rates to the bundle's DB8 and DC0). The bundle carries the captured
// league ORB/48 and DRB/48, so hasLeagueReboundRates turns the per-48 rates
// on. Per record the test asserts, with exact equality, both
// teamReboundStrength sums, the leagueReboundBaseline value and advantage
// through reboundTeamValue, and the winning team from the raw draw.
func TestTracePinnedPl0012LiveStrength(t *testing.T) {
	c := jsbtrace.MustLoad(t, "pl-0012.jsonl")
	if len(c.Records) == 0 {
		t.Fatal("capture holds no records")
	}
	recs := make([]pl0012LiveIn, len(c.Records))
	outs := make([]pl0012Out, len(c.Records))
	for i, raw := range c.Records {
		in, out, err := decodePl0012Record(raw.In, raw.Out)
		if err != nil {
			t.Fatalf("record %d: %v", i, err)
		}
		recs[i].pl0012In, outs[i] = in, out
		if err := json.Unmarshal(raw.In, &recs[i]); err != nil {
			t.Fatalf("record %d: decode in: %v", i, err)
		}
		if len(recs[i].OffPids) != 5 || len(recs[i].DefPids) != 5 || len(recs[i].OffRating) != 5 || len(recs[i].DefRating) != 5 {
			t.Fatalf("record %d: capture in lacks a lineup PID or slot rating; port blocked", i)
		}
	}
	orb, drb := pl0012Rates(t, recs)

	var sideWins, otherWins int
	for i, in := range recs {
		out := outs[i]
		b := bundle.Bundle{LeagueRate48: &bundle.LeagueRate48{ORB: *in.LeagueO, DRB: *in.LeagueD}}
		rates := hasLeagueReboundRates(b)
		if !rates {
			t.Fatalf("record %d: hasLeagueReboundRates false for league terms %v, %v", i, *in.LeagueO, *in.LeagueD)
		}
		off := teamReboundStrength(pl0012Team(in.OffPids, in.OffEnergy, orb, drb, rates), true)
		def := teamReboundStrength(pl0012Team(in.DefPids, in.DefEnergy, orb, drb, rates), false)
		if off != *out.OffSum || def != *out.DefSum {
			t.Fatalf("record %d: strengths %v, %v, capture %v, %v", i, off, def, *out.OffSum, *out.DefSum)
		}
		adv, value := reboundTeamValue(off, def, leagueReboundBaseline(b))
		if adv != *out.Adv || value != *out.Value {
			t.Fatalf("record %d: advantage %v, value %v, capture %v, %v", i, adv, value, *out.Adv, *out.Value)
		}
		r, err := rng.NewReplay(in.Rand)
		if err != nil {
			t.Fatalf("record %d: replay: %v", i, err)
		}
		ret := *in.Other
		if offenseWinsBoard(reboundTeamRollDraw(r), value) {
			ret = *in.Side
			sideWins++
		} else {
			otherWins++
		}
		if ret != *out.Ret {
			t.Fatalf("record %d: ret %d, capture %d", i, ret, *out.Ret)
		}
	}
	if sideWins == 0 || otherWins == 0 {
		t.Fatalf("asking team won %d boards and the other team %d, want both", sideWins, otherWins)
	}
}
