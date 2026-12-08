package sim

import (
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/result"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// withLiveSweep builds the sub ladder from the two teams' rosters, so a
// single-possession test runs the sweep the game loop runs.
func withLiveSweep(gs *gameState, visitor, home *teamState) *gameState {
	gs.sweepTeams = [2]*teamState{visitor, home}
	gs.buildSubLadder(ladderInputFor(gs.sweepTeams))
	return gs
}

// sweepDrawsAt is the fewest draws one sweep can take at elapsed el.
func sweepDrawsAt(el int) int {
	if subSweepMidGame(el) {
		return subSweepSlots * (subSweepSlotRolls + 1)
	}
	return subSweepSlots * subSweepSlotRolls
}

// TestSweepCallSitesInGame runs full games and checks the sweep runs at each
// call site capture pl-0035 shows. It counts the sweeps each event implies and
// asserts both teams ran exactly that many: one sweep per defensive foul, one
// per plain turnover, two per offensive foul on a turnover, none per steal,
// and one per period end at the next period's start. The sweep draws come
// from subSweep and number at least the fewest each sweep can take.
func TestSweepCallSitesInGame(t *testing.T) {
	b := richBundle()
	g := bundle.Game{HomeTeamID: 3, VisitorTeamID: 7, Date: "1988-11-04", GameType: bundle.GameTypeRegular}
	var plain, offensive, steals, periods int
	for seed := uint64(1); seed <= 5; seed++ {
		src := rng.New(seed)
		vals := make([]int, 200000)
		for i := range vals {
			vals[i] = src.Raw()
		}
		r, err := rng.NewReplay(vals)
		if err != nil {
			t.Fatalf("seed %d: replay: %v", seed, err)
		}
		gr, _, vis, home := simGame(b, g, r)

		want, wantMin := 0, 0
		evs := gr.Events
		for i, ev := range evs {
			el := gameElapsedSeconds(ev.Period, ev.Clock)
			switch ev.Kind {
			case result.EventFoul:
				if ev.FoulSite == result.FoulSiteOffensiveTurnover {
					offensive++
					want += 2
					wantMin += 2 * sweepDrawsAt(el)
				} else {
					want++
					wantMin += sweepDrawsAt(el)
				}
			case result.EventTurnover:
				if i+1 < len(evs) && (evs[i+1].Kind == result.EventSteal || evs[i+1].Kind == result.EventFoul) {
					if evs[i+1].Kind == result.EventSteal {
						steals++
					}
					continue
				}
				plain++
				want++
				wantMin += sweepDrawsAt(el)
			case result.EventPeriodBoundary:
				periods++
				want++
				wantMin += sweepDrawsAt(gameElapsedSeconds(ev.Period+1, periodStartSeconds(ev.Period+1)))
			}
		}
		got := 0
		for _, d := range r.Draws() {
			if d.Caller == "sim.subSweepRoll" {
				got++
			}
		}
		if vis.sweeps != want || home.sweeps != want {
			t.Fatalf("seed %d: %d visitor and %d home sweeps, events imply %d", seed, vis.sweeps, home.sweeps, want)
		}
		if got < wantMin {
			t.Fatalf("seed %d: %d sweep draws, fewer than the %d the sweeps must take", seed, got, wantMin)
		}
	}
	if plain == 0 || offensive == 0 || steals == 0 || periods == 0 {
		t.Fatalf("a call site never ran: %d plain turnovers, %d offensive fouls, %d steals, %d period ends", plain, offensive, steals, periods)
	}
	t.Logf("%d plain turnovers, %d offensive fouls, %d steals, %d period ends", plain, offensive, steals, periods)
}
