package sim

import (
	"encoding/json"
	"fmt"
	"math"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// pl0044Float is a capture number. The capture writes a number that is not
// finite as a string.
type pl0044Float float64

func (f *pl0044Float) UnmarshalJSON(b []byte) error {
	switch string(b) {
	case `"NaN"`:
		*f = pl0044Float(math.NaN())
		return nil
	case `"Infinity"`:
		*f = pl0044Float(math.Inf(1))
		return nil
	}
	var v float64
	if err := json.Unmarshal(b, &v); err != nil {
		return err
	}
	*f = pl0044Float(v)
	return nil
}

// same reports whether got is exactly this number. Two not-a-numbers match.
func (f pl0044Float) same(got float64) bool {
	want := float64(f)
	return got == want || (math.IsNaN(got) && math.IsNaN(want))
}

type pl0044In struct {
	Rand        []int        `json:"rand"`
	DrawsBefore *int         `json:"draws_before"`
	Slot        *int         `json:"slot"`
	Mode        *int         `json:"mode"`
	FirstScore  *int         `json:"score_4c2c"`
	SecondScore *int         `json:"score_4c30"`
	SeasonGames *int         `json:"range1"`
	Games       *int         `json:"gp_after"`
	Minutes     *int         `json:"min_after"`
	BaseGames   *int         `json:"p144"`
	BaseMinutes *int         `json:"p148"`
	P5e0        *int         `json:"p5e0"`
	P5e4        *int         `json:"p5e4"`
	P5e8        *int         `json:"p5e8"`
	P6cc        *int         `json:"p6cc"`
	Confidence  *int         `json:"conf_before"`
	RangeLow    *int         `json:"range_low"`
	RangeHigh   *int         `json:"range_high"`
	Average     *pl0044Float `json:"avg"`
	Expected    *pl0044Float `json:"expected"`
	Limit       *float64     `json:"limit"`
}

type pl0044Out struct {
	D1        *int    `json:"d1"`
	Branch    *string `json:"branch"`
	D2        *int    `json:"d2"`
	ConfMid   *int    `json:"conf_mid"`
	ConfAfter *int    `json:"conf_after"`
}

type pl0044Record struct {
	in  pl0044In
	out pl0044Out
}

// loadPl0044 decodes every record and fails when a field the tests read is
// missing.
func loadPl0044(t *testing.T) []pl0044Record {
	t.Helper()
	c := jsbtrace.MustLoad(t, "pl-0044.jsonl")
	if len(c.Records) == 0 || len(c.Records)%confidenceSlots != 0 {
		t.Fatalf("%d records, want a positive multiple of %d", len(c.Records), confidenceSlots)
	}
	recs := make([]pl0044Record, len(c.Records))
	for i, rec := range c.Records {
		in, out := &recs[i].in, &recs[i].out
		if err := json.Unmarshal(rec.In, in); err != nil {
			t.Fatalf("record %d: decode in: %v", i, err)
		}
		if err := json.Unmarshal(rec.Out, out); err != nil {
			t.Fatalf("record %d: decode out: %v", i, err)
		}
		for _, p := range []*int{
			in.DrawsBefore, in.Slot, in.Mode, in.FirstScore, in.SecondScore, in.SeasonGames, in.Games,
			in.Minutes, in.BaseGames, in.BaseMinutes, in.P5e0, in.P5e4, in.P5e8, in.P6cc, in.Confidence,
			in.RangeLow, in.RangeHigh, out.D1, out.D2, out.ConfMid, out.ConfAfter,
		} {
			if p == nil {
				t.Fatalf("record %d: a field the test reads is missing: in %s, out %s", i, rec.In, rec.Out)
			}
		}
		if len(in.Rand) != 2 || in.Average == nil || in.Expected == nil || in.Limit == nil || out.Branch == nil {
			t.Fatalf("record %d: lacks two draws, avg, expected, limit or branch: in %s, out %s", i, rec.In, rec.Out)
		}
		if *in.Mode != 2 {
			t.Fatalf("record %d: mode %d, want 2, a regular-season game", i, *in.Mode)
		}
		if *in.Limit != confidenceMinutesCut {
			t.Fatalf("record %d: limit %v, want %v", i, *in.Limit, confidenceMinutesCut)
		}
	}
	return recs
}

func (in pl0044In) player() confidencePlayer {
	return confidencePlayer{
		Confidence:   *in.Confidence,
		Games:        *in.Games,
		Minutes:      *in.Minutes,
		BaseGames:    *in.BaseGames,
		BaseMinutes:  *in.BaseMinutes,
		ResultRating: *in.P5e4,
		Rating1:      *in.P6cc,
		Rating2:      *in.P5e0,
		Rating3:      *in.P5e8,
	}
}

func (in pl0044In) game() confidenceGame {
	return confidenceGame{FirstScore: *in.FirstScore, SecondScore: *in.SecondScore, SeasonGames: *in.SeasonGames}
}

// checkPl0044Change asserts that a result equals a capture record exactly.
func checkPl0044Change(got confidenceChange, rec pl0044Record) error {
	if !rec.in.Average.same(got.Average) || !rec.in.Expected.same(got.Expected) {
		return fmt.Errorf("average %v expected %v, capture %v, %v",
			got.Average, got.Expected, *rec.in.Average, *rec.in.Expected)
	}
	out := rec.out
	if got.ResultRoll != *out.D1 || string(got.Branch) != *out.Branch || got.MinutesRoll != *out.D2 ||
		got.AfterResult != *out.ConfMid || got.After != *out.ConfAfter {
		return fmt.Errorf("got %+v, capture d1 %d branch %s d2 %d conf_mid %d conf_after %d",
			got, *out.D1, *out.Branch, *out.D2, *out.ConfMid, *out.ConfAfter)
	}
	return nil
}

// checkPl0044Draws asserts that the port took exactly the wanted raw draws.
func checkPl0044Draws(r *rng.RNG, want []int) error {
	d := r.Draws()
	if len(d) != len(want) {
		return fmt.Errorf("port took %d draws, capture holds %d", len(d), len(want))
	}
	for k := range d {
		if d[k].API != "raw" || d[k].Value != want[k] || d[k].Caller != "sim.randInt" {
			return fmt.Errorf("draw %d = %+v, want raw %d from sim.randInt", k, d[k], want[k])
		}
		if got := DrawSites[d[k].Caller]; got != "FUN_0047f5a0" {
			return fmt.Errorf("DrawSites[%q] = %q, want FUN_0047f5a0", d[k].Caller, got)
		}
	}
	return nil
}

// TestTracePinnedPl0044Confidence replays every record on its own inputs and
// asserts every captured output exactly.
func TestTracePinnedPl0044Confidence(t *testing.T) {
	seen := map[string]int{}
	for i, rec := range loadPl0044(t) {
		r, err := rng.NewReplay(rec.in.Rand)
		if err != nil {
			t.Fatalf("record %d: replay: %v", i, err)
		}
		got := adjustConfidence(rec.in.player(), *rec.in.Slot, rec.in.game(), r)
		if err := checkPl0044Change(got, rec); err != nil {
			t.Errorf("record %d: %v", i, err)
		}
		if err := checkPl0044Draws(r, rec.in.Rand); err != nil {
			t.Errorf("record %d: %v", i, err)
		}
		// The second roll's bound, worked out again from the captured one.
		bound := *rec.in.RangeLow
		if *rec.out.Branch == "high" {
			bound = *rec.in.RangeHigh
		}
		if want := randIntOf(rec.in.Rand[1], bound); got.MinutesRoll != want {
			t.Errorf("record %d: second roll %d, want %d from the captured bound %d", i, got.MinutesRoll, want, bound)
		}
		seen[*rec.out.Branch]++
		seen[fmt.Sprintf("result%+d", *rec.out.ConfMid-*rec.in.Confidence)]++
		seen[fmt.Sprintf("minutes%+d", *rec.out.ConfAfter-*rec.out.ConfMid)]++
	}
	for _, k := range []string{"high", "low", "result+1", "result-1", "result+0", "minutes+1", "minutes-1", "minutes+0"} {
		if seen[k] == 0 {
			t.Errorf("the capture has no %q case: %v", k, seen)
		}
	}
	t.Logf("pinned cases: %v", seen)
}

// TestTracePinnedPl0044ConfidencePass pins the whole step of a game: all 64
// rows in slot order, with no draw between two rows. It then asserts that the
// exported pass the replay tool runs takes the same draws.
func TestTracePinnedPl0044ConfidencePass(t *testing.T) {
	recs := loadPl0044(t)
	for g := 0; g < len(recs); g += confidenceSlots {
		game := recs[g : g+confidenceSlots]
		var rows [confidenceSlots]confidencePlayer
		var draws []int
		for k, rec := range game {
			if *rec.in.Slot != k+1 || rec.in.game() != game[0].in.game() {
				t.Fatalf("record %d: slot %d, game %+v, want slot %d, game %+v",
					g+k, *rec.in.Slot, rec.in.game(), k+1, game[0].in.game())
			}
			if got, want := *rec.in.DrawsBefore, *game[0].in.DrawsBefore+2*k; got != want {
				t.Fatalf("record %d: JSB took %d draws before it, want %d", g+k, got, want)
			}
			rows[k] = rec.in.player()
			draws = append(draws, rec.in.Rand...)
		}
		if len(draws) != ConfidencePassDraws {
			t.Fatalf("game at record %d: %d draws, want %d", g, len(draws), ConfidencePassDraws)
		}
		r, err := rng.NewReplay(draws)
		if err != nil {
			t.Fatalf("game at record %d: replay: %v", g, err)
		}
		for k, got := range confidencePass(rows, game[0].in.game(), r) {
			if err := checkPl0044Change(got, game[k]); err != nil {
				t.Errorf("record %d: %v", g+k, err)
			}
		}
		if err := checkPl0044Draws(r, draws); err != nil {
			t.Fatalf("game at record %d: %v", g, err)
		}

		r, err = rng.NewReplay(draws)
		if err != nil {
			t.Fatalf("game at record %d: replay: %v", g, err)
		}
		ConfidencePass(nil, nil, 0, 0, r)
		if err := checkPl0044Draws(r, draws); err != nil {
			t.Fatalf("game at record %d: ConfidencePass: %v", g, err)
		}
	}
}
