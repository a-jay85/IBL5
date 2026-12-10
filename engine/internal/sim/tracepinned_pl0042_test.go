package sim

import (
	"encoding/json"
	"fmt"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// pl0042In is one capture input: which of the three routines ran, the team
// record it ran on, the base it read, all three bases on that record, the
// three stored amounts before the call, the one raw draw, and the count of draws
// JSB took before it.
type pl0042In struct {
	Fn     string `json:"fn"`
	Rand   []int  `json:"rand"`
	Team   *int   `json:"team"`
	Base   *int   `json:"base"`
	F24    *int   `json:"f24"`
	F28    *int   `json:"f28"`
	F2c    *int   `json:"f2c"`
	F18Pre *int   `json:"f18_pre"`
	F1cPre *int   `json:"f1c_pre"`
	F20Pre *int   `json:"f20_pre"`
	// DrawsBefore counts the draws JSB took before this one.
	DrawsBefore *int `json:"draws_before"`
}

// pl0042Out is one capture output: the return value and the stored amount.
type pl0042Out struct {
	Ret     *int `json:"ret"`
	Written *int `json:"written"`
}

type pl0042Record struct {
	in  pl0042In
	out pl0042Out
}

// loadPl0042 decodes every record and fails when a field the tests read is
// missing.
func loadPl0042(t *testing.T) []pl0042Record {
	t.Helper()
	c := jsbtrace.MustLoad(t, "pl-0042.jsonl")
	if len(c.Records) == 0 {
		t.Fatal("capture holds no records")
	}
	recs := make([]pl0042Record, len(c.Records))
	for i, rec := range c.Records {
		in, out := &recs[i].in, &recs[i].out
		if err := json.Unmarshal(rec.In, in); err != nil {
			t.Fatalf("record %d: decode in: %v", i, err)
		}
		if err := json.Unmarshal(rec.Out, out); err != nil {
			t.Fatalf("record %d: decode out: %v", i, err)
		}
		if len(in.Rand) != 1 || in.Team == nil || in.Base == nil || in.F24 == nil || in.F28 == nil ||
			in.F2c == nil || in.F18Pre == nil || in.F1cPre == nil || in.F20Pre == nil || in.DrawsBefore == nil {
			t.Fatalf("record %d: in lacks one draw or a field the test reads: %s", i, rec.In)
		}
		if out.Ret == nil || out.Written == nil {
			t.Fatalf("record %d: out lacks ret or written: %s", i, rec.Out)
		}
	}
	return recs
}

// checkPl0042Draws asserts that the port took exactly the wanted raw draws.
func checkPl0042Draws(r *rng.RNG, want []int) error {
	d := r.Draws()
	if len(d) != len(want) {
		return fmt.Errorf("port took %d draws, capture holds %d", len(d), len(want))
	}
	for k := range d {
		if d[k].API != "raw" || d[k].Value != want[k] || d[k].Caller != "sim.postGameTeamAmount" {
			return fmt.Errorf("draw %d = %+v, want raw %d from sim.postGameTeamAmount", k, d[k], want[k])
		}
		if got := DrawSites[d[k].Caller]; got != "FUN_005c6100" {
			return fmt.Errorf("DrawSites[%q] = %q, want FUN_005c6100", d[k].Caller, got)
		}
	}
	return nil
}

// TestTracePinnedPl0042PostGameAmount replays every record on its own. in.fn
// picks the base field and the multiplier. The test asserts that in.base is
// that field, that the port takes the one captured draw, and that its result
// equals both the returned and the stored amount exactly.
func TestTracePinnedPl0042PostGameAmount(t *testing.T) {
	seen := map[string]int{}
	for i, rec := range loadPl0042(t) {
		in, out := rec.in, rec.out
		var base int
		var mult float64
		switch in.Fn {
		case "005dc7e0":
			base, mult = *in.F2c, postGameLargeMult
		case "005dc810":
			base, mult = *in.F24, postGameSmallMult
		case "005dc840":
			base, mult = *in.F28, postGameMiddleMult
		default:
			t.Fatalf("record %d: unknown routine %q", i, in.Fn)
		}
		seen[in.Fn]++
		if *in.Base != base {
			t.Fatalf("record %d: capture base %d, the routine's field holds %d", i, *in.Base, base)
		}
		r, err := rng.NewReplay(in.Rand)
		if err != nil {
			t.Fatalf("record %d: replay: %v", i, err)
		}
		got := postGameTeamAmount(base, mult, r)
		if got != *out.Ret || got != *out.Written {
			t.Fatalf("record %d (%s): amount %d, capture ret %d, written %d", i, in.Fn, got, *out.Ret, *out.Written)
		}
		if err := checkPl0042Draws(r, in.Rand); err != nil {
			t.Fatalf("record %d: %v", i, err)
		}
	}
	if len(seen) != 3 {
		t.Fatalf("coverage: capture holds routines %v, want all three", seen)
	}
	t.Logf("pinned records per routine: %v", seen)
}

// TestTracePinnedPl0042TeamOrder pins the order of the three routines. The
// records come in threes, one three per team per game. The test replays each
// three's draws as one stream through rollPostGameTeamAmounts and asserts all
// three stored amounts. It also asserts that each routine stores its own
// amount: the next record's pre-call fields must show it.
func TestTracePinnedPl0042TeamOrder(t *testing.T) {
	recs := loadPl0042(t)
	if len(recs)%3 != 0 {
		t.Fatalf("%d records, want a multiple of 3", len(recs))
	}
	order := [3]string{"005dc7e0", "005dc810", "005dc840"}
	for g := 0; g < len(recs); g += 3 {
		large, small, middle := recs[g], recs[g+1], recs[g+2]
		var draws []int
		for k, rec := range recs[g : g+3] {
			if rec.in.Fn != order[k] || *rec.in.Team != *large.in.Team {
				t.Fatalf("record %d: routine %s on team %d, want %s on team %d",
					g+k, rec.in.Fn, *rec.in.Team, order[k], *large.in.Team)
			}
			draws = append(draws, rec.in.Rand...)
		}
		if *small.in.F20Pre != *large.out.Written || *middle.in.F20Pre != *large.out.Written ||
			*middle.in.F18Pre != *small.out.Written {
			t.Fatalf("records %d-%d: a stored amount does not carry to the next record", g, g+2)
		}
		if *middle.in.F1cPre != *large.in.F1cPre {
			t.Fatalf("records %d-%d: the middle amount changed before its routine ran", g, g+2)
		}
		r, err := rng.NewReplay(draws)
		if err != nil {
			t.Fatalf("records %d-%d: replay: %v", g, g+2, err)
		}
		got := rollPostGameTeamAmounts(postGameTeamBases{
			Large: *large.in.F2c, Small: *large.in.F24, Middle: *large.in.F28,
		}, r)
		want := postGameTeamAmounts{
			Large: *large.out.Written, Small: *small.out.Written, Middle: *middle.out.Written,
		}
		if got != want {
			t.Fatalf("records %d-%d: amounts %+v, capture %+v", g, g+2, got, want)
		}
		if err := checkPl0042Draws(r, draws); err != nil {
			t.Fatalf("records %d-%d: %v", g, g+2, err)
		}
	}
}

// TestTracePinnedPl0042PostGamePass pins the whole post-game step of a game:
// the two teams' routines run back to back, with no draw between them. Each six
// records are one game. The test asserts that the captured draw counts run
// without a gap, replays the six draws as one stream, and asserts every stored
// amount of both teams. It then asserts that the exported pass the replay tool
// runs takes the same six draws.
func TestTracePinnedPl0042PostGamePass(t *testing.T) {
	recs := loadPl0042(t)
	if len(recs)%PostGamePassDraws != 0 {
		t.Fatalf("%d records, want a multiple of %d", len(recs), PostGamePassDraws)
	}
	for g := 0; g < len(recs); g += PostGamePassDraws {
		game := recs[g : g+PostGamePassDraws]
		var draws []int
		for k, rec := range game {
			if got, want := *rec.in.DrawsBefore, *game[0].in.DrawsBefore+k; got != want {
				t.Fatalf("record %d: JSB took %d draws before it, want %d", g+k, got, want)
			}
			draws = append(draws, rec.in.Rand...)
		}
		if *game[0].in.Team == *game[3].in.Team {
			t.Fatalf("records %d-%d: both halves ran on one team", g, g+5)
		}

		var bases [2]postGameTeamBases
		var want [2]postGameTeamAmounts
		for s := range bases {
			large, small, middle := game[3*s], game[3*s+1], game[3*s+2]
			bases[s] = postGameTeamBases{Large: *large.in.F2c, Small: *large.in.F24, Middle: *large.in.F28}
			want[s] = postGameTeamAmounts{
				Large: *large.out.Written, Small: *small.out.Written, Middle: *middle.out.Written,
			}
		}
		r, err := rng.NewReplay(draws)
		if err != nil {
			t.Fatalf("records %d-%d: replay: %v", g, g+5, err)
		}
		if got := postGamePass(bases, r); got != want {
			t.Fatalf("records %d-%d: amounts %+v, capture %+v", g, g+5, got, want)
		}
		if err := checkPl0042Draws(r, draws); err != nil {
			t.Fatalf("records %d-%d: %v", g, g+5, err)
		}

		r, err = rng.NewReplay(draws)
		if err != nil {
			t.Fatalf("records %d-%d: replay: %v", g, g+5, err)
		}
		PostGamePass(r)
		if err := checkPl0042Draws(r, draws); err != nil {
			t.Fatalf("records %d-%d: PostGamePass: %v", g, g+5, err)
		}
	}
}
