package sim

import (
	"encoding/json"
	"errors"
	"fmt"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
)

// pl0018Team is the capture's 14 team-rate keys: seven rates for team 1 and
// the same seven for team 2.
type pl0018Team struct {
	T1FT    *float64 `json:"t1b98"`
	T1TwoPA *float64 `json:"t1bb0"`
	T1Three *float64 `json:"t1bd0"`
	T1ORB   *float64 `json:"t1be0"`
	T1DRB   *float64 `json:"t1be8"`
	T1STL   *float64 `json:"t1bf8"`
	T1TVR   *float64 `json:"t1c00"`
	T2FT    *float64 `json:"t29c0"`
	T2TwoPA *float64 `json:"t29d8"`
	T2Three *float64 `json:"t29f8"`
	T2ORB   *float64 `json:"t2a08"`
	T2DRB   *float64 `json:"t2a10"`
	T2STL   *float64 `json:"t2a20"`
	T2TVR   *float64 `json:"t2a28"`
}

// pl0018In is one capture input. The routine writes the stored possession
// time before it reads it, so the test ignores e33e8_before.
type pl0018In struct {
	ArgA   *float64    `json:"p2"`
	ArgB   *float64    `json:"p3"`
	U      *float64    `json:"e38"`
	Factor *float64    `json:"e63b8"`
	Team   *pl0018Team `json:"team"`
	Rand   []int       `json:"rand"`
}

// pl0018Out is one capture output: the stored possession time and u after
// the routine's clamp.
type pl0018Out struct {
	PossessionTime *float64 `json:"possession_time"`
	UAfter         *float64 `json:"e38_after"`
}

// rates splits the 14 keys into the two teams' rate sets. It fails when any
// key is missing.
func (tm *pl0018Team) rates() (t1, t2 tempoRates, err error) {
	vals := []*float64{
		tm.T1FT, tm.T1TwoPA, tm.T1Three, tm.T1ORB, tm.T1DRB, tm.T1STL, tm.T1TVR,
		tm.T2FT, tm.T2TwoPA, tm.T2Three, tm.T2ORB, tm.T2DRB, tm.T2STL, tm.T2TVR,
	}
	for k, v := range vals {
		if v == nil {
			return t1, t2, fmt.Errorf("capture team block lacks rate %d of 14; port blocked", k)
		}
	}
	t1 = tempoRates{FTComposite: *tm.T1FT, TwoPA: *tm.T1TwoPA, ThreePA: *tm.T1Three,
		ORB: *tm.T1ORB, DRB: *tm.T1DRB, STL44: *tm.T1STL, TVR: *tm.T1TVR}
	t2 = tempoRates{FTComposite: *tm.T2FT, TwoPA: *tm.T2TwoPA, ThreePA: *tm.T2Three,
		ORB: *tm.T2ORB, DRB: *tm.T2DRB, STL44: *tm.T2STL, TVR: *tm.T2TVR}
	return t1, t2, nil
}

// decodePl0018Record decodes one record and fails loudly when a field the
// test reads is missing, so a capture too thin to pin the port blocks the test.
func decodePl0018Record(inRaw, outRaw json.RawMessage) (pl0018In, pl0018Out, error) {
	var in pl0018In
	var out pl0018Out
	if err := json.Unmarshal(inRaw, &in); err != nil {
		return in, out, fmt.Errorf("decode in: %w", err)
	}
	if err := json.Unmarshal(outRaw, &out); err != nil {
		return in, out, fmt.Errorf("decode out: %w", err)
	}
	switch {
	case in.ArgA == nil || in.ArgB == nil || in.U == nil || in.Factor == nil:
		return in, out, errors.New("capture in lacks p2, p3, e38 or e63b8; port blocked")
	case in.Team == nil:
		return in, out, errors.New("capture in lacks the team block; port blocked")
	case len(in.Rand) != 0:
		return in, out, fmt.Errorf("capture in carries %d rand draws, want 0", len(in.Rand))
	case out.PossessionTime == nil || out.UAfter == nil:
		return in, out, errors.New("capture out lacks possession_time or e38_after; port blocked")
	}
	return in, out, nil
}

// TestTracePinnedPl0018BaseTime replays every capture record through
// computeBaseTime and asserts exact equality on both outputs: the stored
// possession time and u after the clamp. The routine draws no randoms.
func TestTracePinnedPl0018BaseTime(t *testing.T) {
	c := jsbtrace.MustLoad(t, "pl-0018.jsonl")
	if len(c.Records) == 0 {
		t.Fatal("capture holds no records")
	}
	clamped := 0
	for i, rec := range c.Records {
		in, out, err := decodePl0018Record(rec.In, rec.Out)
		if err != nil {
			t.Fatalf("record %d: %v", i, err)
		}
		t1, t2, err := in.Team.rates()
		if err != nil {
			t.Fatalf("record %d: %v", i, err)
		}
		pt, uAfter := computeBaseTime(*in.U, *in.ArgA, *in.ArgB, *in.Factor, t1, t2)
		if pt != *out.PossessionTime {
			t.Fatalf("record %d: possession time %v, capture %v", i, pt, *out.PossessionTime)
		}
		if uAfter != *out.UAfter {
			t.Fatalf("record %d: u after %v, capture %v", i, uAfter, *out.UAfter)
		}
		if *in.U > 1.0 {
			clamped++
		}
	}
	if clamped == 0 {
		t.Fatal("no record has u above 1.0, so the u clamp is unpinned")
	}
	t.Logf("pinned %d capture records (%d with u clamped to 1.0)", len(c.Records), clamped)
}

// TestTracePinnedPl0018GameBaseTime runs every capture record through
// gameBaseTime, the live caller, with the record's inputs laid out in a bundle.
// Every game stores the capture's possession time.
func TestTracePinnedPl0018GameBaseTime(t *testing.T) {
	for i, rec := range jsbtrace.MustLoad(t, "pl-0018.jsonl").Records {
		in, out, err := decodePl0018Record(rec.In, rec.Out)
		if err != nil {
			t.Fatalf("record %d: %v", i, err)
		}
		t1, t2, err := in.Team.rates()
		if err != nil {
			t.Fatalf("record %d: %v", i, err)
		}
		pace := func(r tempoRates) *bundle.TeamPace {
			return &bundle.TeamPace{D70: r.FTComposite, D88: r.TwoPA, DA8: r.ThreePA, DB8: r.ORB,
				DC0: r.DRB, DD0: r.STL44, DD8: r.TVR, GameMinutes: 1}
		}
		b := bundle.Bundle{
			LeagueGameMinutes: *in.U,
			LeagueRate48:      &bundle.LeagueRate48{FGA: *in.ArgA / 5, ORB: *in.ArgB / 5},
		}
		got := gameBaseTime(b, &bundle.Team{Pace: pace(t1)}, &bundle.Team{Pace: pace(t2)}, Options{})
		if got != *out.PossessionTime {
			t.Errorf("record %d: base time %v, capture %v", i, got, *out.PossessionTime)
		}
	}
}
