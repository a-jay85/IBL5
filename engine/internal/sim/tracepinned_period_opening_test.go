package sim

import (
	"encoding/json"
	"fmt"
	"strings"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
)

// periodTripState is the JSB 5.60 game object around one FUN_004d8570 call (one trip).
// period +0x4c20, clock +0x4c24, offense +0x33e4 (1 visitor, 2 home),
// opening +0x48 (side that opened the current period), tip_done +0x4c19,
// period_adv +0x4c79.
type periodTripState struct {
	Seq       int   `json:"seq"`
	Self      int64 `json:"self"`
	Period    int   `json:"period"`
	Clock     int   `json:"clock"`
	Offense   int   `json:"offense"`
	Opening   int   `json:"opening"`
	TipDone   int   `json:"tip_done"`
	PeriodAdv int   `json:"period_adv"`
}

type openingTrip struct{ In, Out periodTripState }

type openingGame struct {
	start   int         // index of the tip-off trip
	winner  int         // side JSB recorded as the opener when the tip trip returned
	openers map[int]int // period -> offense at entry of its first trip after the tip
	last    int         // period of the latest trip read
}

// loadOpeningTrips reads the capture in file order. A missing file or a missing
// field fails the test, so no value silently decodes to zero.
func loadOpeningTrips(t *testing.T) []openingTrip {
	t.Helper()
	c := jsbtrace.MustLoad(t, "period-opening-offense.jsonl")
	keys := []string{"period", "clock", "offense", "opening", "tip_done", "period_adv"}
	trips := make([]openingTrip, len(c.Records))
	for i, rec := range c.Records {
		requireKeys(t, i, "in", rec.In, append([]string{"seq", "self"}, keys...)...)
		requireKeys(t, i, "out", rec.Out, keys...)
		if err := json.Unmarshal(rec.In, &trips[i].In); err != nil {
			t.Fatalf("record %d: decode in: %v", i, err)
		}
		if err := json.Unmarshal(rec.Out, &trips[i].Out); err != nil {
			t.Fatalf("record %d: decode out: %v", i, err)
		}
	}
	return trips
}

// splitOpeningGames cuts the capture at each tip-off and returns an error when it is
// too thin to pin the alternation: under 2 games, no opener for a period up to 5, a
// period that goes down with no tip-off, or only one side ever winning the tip. No
// captured trip starts in period 5, so its opener is the offense that the last trip
// of period 4 returned.
func splitOpeningGames(trips []openingTrip) ([]openingGame, error) {
	var games []openingGame
	for i, tr := range trips {
		if tr.In.TipDone == 0 {
			if tr.Out.TipDone == 1 {
				games = append(games, openingGame{start: i, winner: tr.Out.Opening, openers: map[int]int{}})
			}
			continue
		}
		if len(games) == 0 {
			return nil, fmt.Errorf("trip %d comes before any tip-off", i)
		}
		g := &games[len(games)-1]
		if _, seen := g.openers[tr.In.Period]; !seen {
			g.openers[tr.In.Period] = tr.In.Offense
		}
		if tr.In.Period < g.last {
			return nil, fmt.Errorf("trip %d goes back to period %d with no tip-off", i, tr.In.Period)
		}
		g.last = tr.In.Period
		if tr.In.Period == 4 && tr.Out.Period == 5 {
			g.openers[5] = tr.Out.Offense
		}
	}
	if len(games) < 2 {
		return nil, fmt.Errorf("want at least 2 games, got %d", len(games))
	}
	tipWins := map[int]bool{}
	for i, g := range games {
		if g.winner != 1 && g.winner != 2 {
			return nil, fmt.Errorf("game %d has tip winner %d", i, g.winner)
		}
		if _, ok := g.openers[1]; !ok {
			return nil, fmt.Errorf("game %d has no opener for period 1", i)
		}
		for p := 2; p <= 4; p++ {
			if _, ok := g.openers[p]; !ok {
				return nil, fmt.Errorf("game %d has no opener for period %d", i, p)
			}
		}
		if _, ok := g.openers[5]; !ok {
			return nil, fmt.Errorf("game %d has no opener for period 5", i)
		}
		tipWins[g.winner] = true
	}
	if !tipWins[1] || !tipWins[2] {
		return nil, fmt.Errorf("want both sides as tip winner, got %v", tipWins)
	}
	return games, nil
}

func TestTracePinnedPeriodOpeningOffense(t *testing.T) {
	games, err := splitOpeningGames(loadOpeningTrips(t))
	if err != nil {
		t.Fatal(err)
	}
	sides := map[int]*teamState{1: {}, 2: {}}
	for i, g := range games {
		check := func(period, want int) {
			offense, defense := periodOpeningOffense(period, sides[g.winner], sides[3-g.winner])
			if offense != sides[want] || defense != sides[3-want] {
				t.Errorf("game %d period %d: tip winner %d, JSB opened with side %d, port disagrees",
					i, period, g.winner, want)
			}
		}
		for period, want := range g.openers {
			check(period, want)
		}
	}
}

func TestPeriodOpeningCaptureRejectsThin(t *testing.T) {
	trips := loadOpeningTrips(t)
	games, err := splitOpeningGames(trips)
	if err != nil {
		t.Fatal(err)
	}
	first := trips[games[0].start:games[1].start]
	rest := trips[games[1].start:]
	var short []openingTrip
	for _, tr := range first {
		if tr.In.Period < 4 {
			short = append(short, tr)
		}
	}
	for _, tc := range []struct {
		name, want string
		trips      []openingTrip
	}{
		{"single_game", "want at least 2 games", first},
		{"missing_period_four", "no opener for period 4", append(short, rest...)},
		{"missing_period_five", "no opener for period 5", append(append([]openingTrip{}, first[:len(first)-1]...), rest...)},
		{"missing_tip_off", "goes back to period 1 with no tip-off", append(append([]openingTrip{}, first...), rest[1:]...)},
		{"one_tip_side", "want both sides as tip winner", append(append([]openingTrip{}, first...), first...)},
	} {
		t.Run(tc.name, func(t *testing.T) {
			_, err := splitOpeningGames(tc.trips)
			if err == nil || !strings.Contains(err.Error(), tc.want) {
				t.Fatalf("want error containing %q, got %v", tc.want, err)
			}
		})
	}
}
