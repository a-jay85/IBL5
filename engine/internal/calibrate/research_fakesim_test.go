package calibrate

import (
	"errors"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/result"
	"github.com/a-jay85/IBL5/engine/internal/sim"
)

// fakeSimCall is one researchSimulate call the fake saw.
type fakeSimCall struct {
	seed uint64
	opts sim.Options
}

// useFakeResearchSim swaps researchSimulate for fakeResearchResult for the
// rest of the test and returns the calls it records. The research-walk term
// tests use it so their wanted numbers come from fixed games and stay put when
// a parity port changes how the real sim plays. failSeed, when non-zero, makes
// the call with that seed return an error.
func useFakeResearchSim(t *testing.T, failSeed uint64) *[]fakeSimCall {
	t.Helper()
	calls := &[]fakeSimCall{}
	orig := researchSimulate
	researchSimulate = func(b bundle.Bundle, seed uint64, opts sim.Options) (result.Result, error) {
		*calls = append(*calls, fakeSimCall{seed: seed, opts: opts})
		if failSeed != 0 && seed == failSeed {
			return result.Result{}, errors.New("fake sim failure")
		}
		return fakeResearchResult(b, seed), nil
	}
	t.Cleanup(func() { researchSimulate = orig })
	return calls
}

// fakeResearchResult builds one game per scheduled game. Box numbers depend on
// the seed, the game index and the team's summed FGP rating, so stride,
// per-run seeding and per-team accumulation all change the terms. Event lists
// cycle through steal, independent turnover, defensive rebound, made shot and
// FT endings, with a trailing possession that has no closing start event.
func fakeResearchResult(b bundle.Bundle, seed uint64) result.Result {
	fgp := map[int]int{}
	for _, p := range b.Players {
		fgp[p.TeamID] += p.FGP
	}
	s := int(seed % 7)
	res := result.Result{Seed: seed}
	for gi, g := range b.Schedule {
		gr := result.GameResult{HomeTeamID: g.HomeTeamID, VisitorTeamID: g.VisitorTeamID}
		for side, tid := range []int{g.VisitorTeamID, g.HomeTeamID} {
			f := fgp[tid]
			tb := result.TeamBox{
				TeamID:  tid,
				Q1:      f/10 + s,
				Q2:      18 + (gi+side)%5,
				Q3:      20 + (s*3+gi)%7,
				Q4:      19 + (f+gi)%6,
				Game2GA: 55 + f%9 + (s+gi)%4,
				Game3GA: 14 + (f+s)%5,
				GameFTA: 18 + (gi*3+side+s)%8,
				GameORB: 9 + (f/7+gi)%5,
				GameTOV: 11 + (s+gi*2+side)%6,
			}
			if (gi+s)%3 == 0 {
				tb.OT = []int{4 + side, 2 + s%3}
			}
			gr.TeamBoxes = append(gr.TeamBoxes, tb)
		}
		n := 7 + (s+gi)%4
		for i := 0; i < n; i++ {
			if i > 0 {
				gr.Events = append(gr.Events, result.Event{Kind: result.EventPossessionStart})
			}
			gr.Events = append(gr.Events, result.Event{Kind: result.EventShotAttempt})
			switch (i*3 + gi + s) % 7 {
			case 0:
				gr.Events = append(gr.Events, result.Event{Kind: result.EventSteal}, result.Event{Kind: result.EventTurnover})
			case 1, 5:
				gr.Events = append(gr.Events, result.Event{Kind: result.EventTurnover})
			case 2:
				gr.Events = append(gr.Events, result.Event{Kind: result.EventRebound})
			case 3:
				gr.Events = append(gr.Events, result.Event{Kind: result.EventRebound, OffensiveRebound: true},
					result.Event{Kind: result.EventShotMake})
			case 4:
				gr.Events = append(gr.Events, result.Event{Kind: result.EventFreeThrow, FTAttempts: 2, FTMade: 1})
			default:
				gr.Events = append(gr.Events, result.Event{Kind: result.EventShotMake})
			}
		}
		res.Games = append(res.Games, gr)
	}
	return res
}
