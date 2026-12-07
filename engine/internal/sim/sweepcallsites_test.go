package sim

import (
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/result"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// sweepDrawsAt is the live stand-in's draw count for one sweep at elapsed el.
func sweepDrawsAt(el int) int {
	if subSweepMidGame(el) {
		return subSweepSlots * (subSweepSlotRolls + 1)
	}
	return subSweepSlots * subSweepSlotRolls
}

// TestSweepCallSitesInGame runs full games and checks the sweep runs at each
// call site capture pl-0035 shows. It sums the sweep draws each event implies
// and asserts the game took exactly that many: one sweep per defensive foul,
// one per plain turnover, two per offensive foul on a turnover, none per
// steal, and one per period end at the next period's start.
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
		gr, _, _, _ := simGame(b, g, r)

		want := 0
		evs := gr.Events
		for i, ev := range evs {
			el := gameElapsedSeconds(ev.Period, ev.Clock)
			switch ev.Kind {
			case result.EventFoul:
				if ev.FoulSite == result.FoulSiteOffensiveTurnover {
					offensive++
					want += 2 * sweepDrawsAt(el)
				} else {
					want += sweepDrawsAt(el)
				}
			case result.EventTurnover:
				if i+1 < len(evs) && (evs[i+1].Kind == result.EventSteal || evs[i+1].Kind == result.EventFoul) {
					if evs[i+1].Kind == result.EventSteal {
						steals++
					}
					continue
				}
				plain++
				want += sweepDrawsAt(el)
			case result.EventPeriodBoundary:
				periods++
				want += sweepDrawsAt(gameElapsedSeconds(ev.Period+1, periodStartSeconds(ev.Period+1)))
			}
		}
		got := 0
		for _, d := range r.Draws() {
			if d.Caller == "sim.subSweepDraws" {
				got++
			}
		}
		if got != want {
			t.Fatalf("seed %d: %d sweep draws, events imply %d", seed, got, want)
		}
	}
	if plain == 0 || offensive == 0 || steals == 0 || periods == 0 {
		t.Fatalf("a call site never ran: %d plain turnovers, %d offensive fouls, %d steals, %d period ends", plain, offensive, steals, periods)
	}
	t.Logf("%d plain turnovers, %d offensive fouls, %d steals, %d period ends", plain, offensive, steals, periods)
}
