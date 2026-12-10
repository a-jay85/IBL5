package sim

import (
	"encoding/json"
	"fmt"
	"math"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// pl0043In is one capture input: which of the four routines ran, its arguments,
// the team record it ran on, the one raw draw, and the count of draws JSB took
// before it. The parking routine takes only the A2 argument.
type pl0043In struct {
	Fn          string   `json:"fn"`
	Rand        []int    `json:"rand"`
	DrawsBefore *int     `json:"draws_before"`
	Team        *int     `json:"team"`
	A1          *int     `json:"a1"`
	A2          *float64 `json:"a2"`
	A4          *int     `json:"a4"`
	A5          *int     `json:"a5"`
	A6          *int     `json:"a6"`
	A7          *int     `json:"a7"`
	D58         *float64 `json:"d58"`
	F79c        *int     `json:"f1b79c"`
	F7a0        *int     `json:"f1b7a0"`
	F7a4        *int     `json:"f1b7a4"`
	F7b8        *int     `json:"f1b7b8"`
	F7c8        *int     `json:"f1b7c8"`
	F7cc        *int     `json:"f1b7cc"`
	F7d0        *int     `json:"f1b7d0"`
	F7d4        *int     `json:"f1b7d4"`
	F7e8        *int     `json:"f1b7e8"`
	F7ec        *int     `json:"f1b7ec"`
	F7f4        *int     `json:"f1b7f4"`
	F814        *int     `json:"f1b814"`
	F818        *int     `json:"f1b818"`
	F81c        *int     `json:"f1b81c"`
	F820        *int     `json:"f1b820"`
}

// pl0043Out is one capture output. Model is nil when JSB's number was not
// finite. Base is absent for the two routines that never store it.
type pl0043Out struct {
	Base    *float64 `json:"base"`
	Model   *float64 `json:"model"`
	Price   *float64 `json:"price"`
	Count   *int     `json:"count"`
	Revenue *int     `json:"revenue"`
}

type pl0043Record struct {
	in  pl0043In
	out pl0043Out
}

// pl0043Order is the order of the four routines inside one game.
var pl0043Order = [HomeGatePassDraws]string{"005db7d0", "005dbc60", "005dba20", "005dc020"}

// loadPl0043 decodes every record and fails when a field the tests read is
// missing.
func loadPl0043(t *testing.T) []pl0043Record {
	t.Helper()
	c := jsbtrace.MustLoad(t, "pl-0043.jsonl")
	if len(c.Records) == 0 || len(c.Records)%HomeGatePassDraws != 0 {
		t.Fatalf("%d records, want a positive multiple of %d", len(c.Records), HomeGatePassDraws)
	}
	recs := make([]pl0043Record, len(c.Records))
	for i, rec := range c.Records {
		in, out := &recs[i].in, &recs[i].out
		if err := json.Unmarshal(rec.In, in); err != nil {
			t.Fatalf("record %d: decode in: %v", i, err)
		}
		if err := json.Unmarshal(rec.Out, out); err != nil {
			t.Fatalf("record %d: decode out: %v", i, err)
		}
		if len(in.Rand) != 1 || in.A2 == nil || in.D58 == nil {
			t.Fatalf("record %d: in lacks one draw, a2 or d58: %s", i, rec.In)
		}
		for _, p := range []*int{
			in.DrawsBefore, in.Team, in.F79c, in.F7a0, in.F7a4, in.F7b8, in.F7c8, in.F7cc, in.F7d0,
			in.F7d4, in.F7e8, in.F7ec, in.F7f4, in.F814, in.F818, in.F81c, in.F820,
		} {
			if p == nil {
				t.Fatalf("record %d: in lacks a field the test reads: %s", i, rec.In)
			}
		}
		if in.Fn != "005dc020" && (in.A1 == nil || in.A4 == nil || in.A5 == nil || in.A6 == nil || in.A7 == nil) {
			t.Fatalf("record %d: in lacks an argument: %s", i, rec.In)
		}
		if out.Price == nil || out.Count == nil || out.Revenue == nil {
			t.Fatalf("record %d: out lacks price, count or revenue: %s", i, rec.Out)
		}
		// The raw object says whether model is null or simply absent.
		var keys map[string]json.RawMessage
		if err := json.Unmarshal(rec.Out, &keys); err != nil {
			t.Fatalf("record %d: decode out keys: %v", i, err)
		}
		if _, ok := keys["model"]; !ok {
			t.Fatalf("record %d: out lacks model: %s", i, rec.Out)
		}
		if stores := in.Fn == "005db7d0" || in.Fn == "005dbc60"; stores != (out.Base != nil) {
			t.Fatalf("record %d: routine %s, base present %t", i, in.Fn, out.Base != nil)
		}
	}
	return recs
}

// teamRecord is the home team's record as the capture saw it.
func (in pl0043In) teamRecord() homeGateTeam {
	return homeGateTeam{
		Talent:       *in.D58,
		TicketPrice:  *in.F79c,
		BoxPrice:     *in.F7a0,
		ClubPrice:    *in.F7a4,
		ParkingPrice: *in.F7b8,
		Seats:        *in.F7c8,
		Boxes:        *in.F7cc,
		ClubSeats:    *in.F7d0,
		ParkingSpots: *in.F7d4,
		Interest:     *in.F814,
		Rating1:      *in.F7ec,
		Rating2:      *in.F7e8,
		Rating3:      *in.F818,
		Rating4:      *in.F81c,
		Rating5:      *in.F820,
		PriceRating:  *in.F7f4,
	}
}

// game is the routine's arguments.
func (in pl0043In) game() homeGateGame {
	g := homeGateGame{LeagueTalent: *in.A2}
	if in.A1 != nil {
		g.Rating, g.Wins, g.Losses, g.SeasonGames, g.GameFactor = *in.A1, *in.A4, *in.A5, *in.A6, *in.A7
	}
	return g
}

// pl0043Sale picks the sale one routine makes.
func pl0043Sale(s homeGateSales, fn string) (homeGateSale, error) {
	switch fn {
	case "005db7d0":
		return s.Tickets, nil
	case "005dbc60":
		return s.Boxes, nil
	case "005dba20":
		return s.Club, nil
	case "005dc020":
		return s.Parking, nil
	}
	return homeGateSale{}, fmt.Errorf("unknown routine %q", fn)
}

// checkPl0043Sale asserts that a sale equals a capture output exactly.
func checkPl0043Sale(got homeGateSale, out pl0043Out) error {
	if got.Price != *out.Price || got.Count != *out.Count || got.Revenue != *out.Revenue {
		return fmt.Errorf("price %v count %d revenue %d, capture %v, %d, %d",
			got.Price, got.Count, got.Revenue, *out.Price, *out.Count, *out.Revenue)
	}
	if out.Base != nil && got.Base != *out.Base {
		return fmt.Errorf("base %v, capture %v", got.Base, *out.Base)
	}
	if out.Model == nil {
		if !math.IsInf(got.Model, 0) && !math.IsNaN(got.Model) {
			return fmt.Errorf("model %v, capture holds a non-finite number", got.Model)
		}
		return nil
	}
	if got.Model != *out.Model {
		return fmt.Errorf("model %v, capture %v", got.Model, *out.Model)
	}
	return nil
}

// checkPl0043Draws asserts that the port took exactly the wanted raw draws.
func checkPl0043Draws(r *rng.RNG, want []int) error {
	d := r.Draws()
	if len(d) != len(want) {
		return fmt.Errorf("port took %d draws, capture holds %d", len(d), len(want))
	}
	for k := range d {
		if d[k].API != "raw" || d[k].Value != want[k] || d[k].Caller != "sim.homeGateFactor" {
			return fmt.Errorf("draw %d = %+v, want raw %d from sim.homeGateFactor", k, d[k], want[k])
		}
		if got := DrawSites[d[k].Caller]; got != "FUN_005c6100" {
			return fmt.Errorf("DrawSites[%q] = %q, want FUN_005c6100", d[k].Caller, got)
		}
	}
	return nil
}

// TestTracePinnedPl0043HomeGateSale replays every record on its own inputs. The
// record's one draw fills all four places of the pass, so the sale its routine
// makes sees that draw. The test asserts every captured output exactly.
func TestTracePinnedPl0043HomeGateSale(t *testing.T) {
	seen := map[string]int{}
	capped := map[bool]int{}
	for i, rec := range loadPl0043(t) {
		d := rec.in.Rand[0]
		r, err := rng.NewReplay([]int{d, d, d, d})
		if err != nil {
			t.Fatalf("record %d: replay: %v", i, err)
		}
		got, err := pl0043Sale(rollHomeGate(rec.in.teamRecord(), rec.in.game(), r), rec.in.Fn)
		if err != nil {
			t.Fatalf("record %d: %v", i, err)
		}
		if err := checkPl0043Sale(got, rec.out); err != nil {
			t.Errorf("record %d (%s): %v", i, rec.in.Fn, err)
		}
		seen[rec.in.Fn]++
		capped[rec.out.Model != nil && float64(*rec.out.Count) < *rec.out.Model*0.88]++
	}
	if len(seen) != len(pl0043Order) || len(capped) != 2 {
		t.Fatalf("coverage: routines %v, capped sales %v, want four routines and both cap cases", seen, capped)
	}
	t.Logf("pinned records per routine: %v", seen)
}

// TestTracePinnedPl0043HomeGatePass pins the whole step of a game: the four
// routines run on one team, in order, with no draw between them. The test
// replays the four draws as one stream and asserts all four sales. It then
// asserts that the exported pass the replay tool runs takes the same draws.
func TestTracePinnedPl0043HomeGatePass(t *testing.T) {
	recs := loadPl0043(t)
	for g := 0; g < len(recs); g += HomeGatePassDraws {
		game := recs[g : g+HomeGatePassDraws]
		var draws []int
		for k, rec := range game {
			if rec.in.Fn != pl0043Order[k] || *rec.in.Team != *game[0].in.Team {
				t.Fatalf("record %d: routine %s on team %d, want %s on team %d",
					g+k, rec.in.Fn, *rec.in.Team, pl0043Order[k], *game[0].in.Team)
			}
			if got, want := *rec.in.DrawsBefore, *game[0].in.DrawsBefore+k; got != want {
				t.Fatalf("record %d: JSB took %d draws before it, want %d", g+k, got, want)
			}
			if rec.in.teamRecord() != game[0].in.teamRecord() {
				t.Fatalf("record %d: the team record changed inside one game", g+k)
			}
			draws = append(draws, rec.in.Rand...)
		}
		r, err := rng.NewReplay(draws)
		if err != nil {
			t.Fatalf("game at record %d: replay: %v", g, err)
		}
		sales := rollHomeGate(game[0].in.teamRecord(), game[0].in.game(), r)
		for k, rec := range game {
			got, err := pl0043Sale(sales, rec.in.Fn)
			if err != nil {
				t.Fatalf("record %d: %v", g+k, err)
			}
			if err := checkPl0043Sale(got, rec.out); err != nil {
				t.Errorf("record %d (%s): %v", g+k, rec.in.Fn, err)
			}
		}
		if err := checkPl0043Draws(r, draws); err != nil {
			t.Fatalf("game at record %d: %v", g, err)
		}

		r, err = rng.NewReplay(draws)
		if err != nil {
			t.Fatalf("game at record %d: replay: %v", g, err)
		}
		HomeGatePass(r)
		if err := checkPl0043Draws(r, draws); err != nil {
			t.Fatalf("game at record %d: HomeGatePass: %v", g, err)
		}
	}
}
