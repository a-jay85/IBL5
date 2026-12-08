package sim

import (
	"encoding/binary"
	"encoding/json"
	"errors"
	"fmt"
	"math"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// pl0014Player is one on-court player the steal roll reads: live energy, the
// fatigue JSB derived from it, and the steal rate (defense) or the turnover
// rate (offense).
type pl0014Player struct {
	Energy  *int     `json:"energy"`
	Fatigue *float64 `json:"fatigue"`
	Stl     *float64 `json:"stl"`
	Tov     *float64 `json:"tov"`
}

// pl0014In is one capture input. Args carries the cap operand as a float64
// split over args[3] (low word) and args[4] (high word); CapParam is the same
// operand as a double. Def holds the defense in slots 1-5 and Off the offense
// in slots 1-5. Rolls[0].Range is the offense's turnover pool, the roll's
// range. LeagueSTL48 is the league STL/48 the operand is built from.
type pl0014In struct {
	Args        []int64        `json:"args"`
	Rand        []int          `json:"rand"`
	Def         []pl0014Player `json:"def"`
	Off         []pl0014Player `json:"off"`
	CapParam    *float64       `json:"cap_param"`
	LeagueSTL48 *float64       `json:"league_stl48"`
	Rolls       []struct {
		Range *float64 `json:"range"`
	} `json:"rolls"`
}

// pl0014Out is one capture output. Ret is 0 for no steal, else the stealer's
// slot. StlPool holds the defense's running steal pool after any rescale to
// the cap, TovPool the offense's running turnover pool, and StlPreTotal the
// defense's steal total before the cap.
type pl0014Out struct {
	Ret         *int      `json:"ret"`
	StlPool     []float64 `json:"stl_pool"`
	TovPool     []float64 `json:"tov_pool"`
	StlPreTotal *float64  `json:"stl_pre_total"`
}

// pl0014Record is one decoded capture record in the form the steal roll
// takes.
type pl0014Record struct {
	in       pl0014In
	out      pl0014Out
	def, off []stealRollInput
	param    float64
}

// decodePl0014Record decodes one record and fails loudly when a field the test
// reads is missing, so a capture too thin to pin the port blocks the test.
func decodePl0014Record(inRaw, outRaw json.RawMessage) (pl0014Record, error) {
	var rec pl0014Record
	in, out := &rec.in, &rec.out
	if err := json.Unmarshal(inRaw, in); err != nil {
		return rec, fmt.Errorf("decode in: %w", err)
	}
	if err := json.Unmarshal(outRaw, out); err != nil {
		return rec, fmt.Errorf("decode out: %w", err)
	}
	switch {
	case len(in.Rand) != 1:
		return rec, fmt.Errorf("capture in carries %d rand draws, want 1; port blocked", len(in.Rand))
	case len(in.Args) < 5:
		return rec, fmt.Errorf("capture in carries %d args, want at least 5; port blocked", len(in.Args))
	case len(in.Def) != 5 || len(in.Off) != 5:
		return rec, fmt.Errorf("capture in carries %d defenders and %d offensive players, want 5 each; port blocked", len(in.Def), len(in.Off))
	case len(in.Rolls) != 1 || in.Rolls[0].Range == nil:
		return rec, errors.New("capture in carries no roll range; port blocked")
	case in.CapParam == nil || in.LeagueSTL48 == nil:
		return rec, errors.New("capture in carries no cap_param or league_stl48; port blocked")
	case out.Ret == nil || out.StlPreTotal == nil:
		return rec, errors.New("capture out carries no ret or stl_pre_total; port blocked")
	case len(out.StlPool) != 5 || len(out.TovPool) != 5:
		return rec, fmt.Errorf("capture out carries %d steal and %d turnover edges, want 5 each; port blocked", len(out.StlPool), len(out.TovPool))
	}
	rec.def = make([]stealRollInput, 5)
	rec.off = make([]stealRollInput, 5)
	for k := range rec.def {
		d, o := in.Def[k], in.Off[k]
		if d.Energy == nil || d.Fatigue == nil || d.Stl == nil {
			return rec, fmt.Errorf("capture defender %d lacks energy, fatigue or stl; port blocked", k)
		}
		if o.Energy == nil || o.Fatigue == nil || o.Tov == nil {
			return rec, fmt.Errorf("capture offensive player %d lacks energy, fatigue or tov; port blocked", k)
		}
		rec.def[k] = stealRollInput{rate: *d.Stl, energy: *d.Energy}
		rec.off[k] = stealRollInput{rate: *o.Tov, energy: *o.Energy}
	}
	rec.param = pl0014Param(in.Args)
	return rec, nil
}

// pl0014Param rebuilds the cap operand from its two stack words.
func pl0014Param(args []int64) float64 {
	var b [8]byte
	binary.LittleEndian.PutUint32(b[0:4], uint32(args[3]))
	binary.LittleEndian.PutUint32(b[4:8], uint32(args[4]))
	return math.Float64frombits(binary.LittleEndian.Uint64(b[:]))
}

// sameBits reports whether two float64 values are equal bit for bit.
func sameBits(a, b float64) bool { return math.Float64bits(a) == math.Float64bits(b) }

// TestTracePinnedPl0014StealRoll replays every capture record through the
// steal roll and asserts exact equality with every out field. Per record:
//   - each player's captured fatigue equals turnoverFatigue(energy) bit for bit;
//   - turnoverEdges equals out.tov_pool bit for bit, and its last edge equals
//     the captured roll range;
//   - the uncapped steal total from stealTerms equals out.stl_pre_total;
//   - stealEdges, rescaled to the cap, equals out.stl_pool bit for bit;
//   - stealSlot, fed the capture's one raw draw, returns out.ret and draws once.
//
// The steal side does not floor negative energy at 0 before the 1.0 cap: the
// capture holds defenders with negative energy whose steal edges only match
// stealFatigue, so the test requires at least one. It also requires the
// capture to cover a miss, a steal, a defense over the cap, and a negative roll
// (an offense whose turnover pool is below zero). No bin holds a negative roll,
// and JSB credits it to the first defender.
func TestTracePinnedPl0014StealRoll(t *testing.T) {
	c := jsbtrace.MustLoad(t, "pl-0014.jsonl")
	if len(c.Records) == 0 {
		t.Fatal("capture holds no records")
	}
	var misses, steals, capped, negative, negRoll int
	for i, raw := range c.Records {
		rec, err := decodePl0014Record(raw.In, raw.Out)
		if err != nil {
			t.Fatalf("record %d: %v", i, err)
		}
		in, out := rec.in, rec.out

		for k := range rec.def {
			if got := turnoverFatigue(rec.def[k].energy); !sameBits(got, *in.Def[k].Fatigue) {
				t.Fatalf("record %d: defender %d fatigue %v, capture %v", i, k, got, *in.Def[k].Fatigue)
			}
			if got := turnoverFatigue(rec.off[k].energy); !sameBits(got, *in.Off[k].Fatigue) {
				t.Fatalf("record %d: offensive player %d fatigue %v, capture %v", i, k, got, *in.Off[k].Fatigue)
			}
		}

		tov := turnoverEdges(rec.off)
		for k := range tov {
			if !sameBits(tov[k], out.TovPool[k]) {
				t.Fatalf("record %d: turnover edge %d = %v, capture %v", i, k, tov[k], out.TovPool[k])
			}
		}
		if got := turnoverRange(rec.off); !sameBits(got, *in.Rolls[0].Range) {
			t.Fatalf("record %d: turnover pool %v, capture range %v", i, got, *in.Rolls[0].Range)
		}

		terms, total := stealTerms(rec.def)
		if !sameBits(total, *out.StlPreTotal) {
			t.Fatalf("record %d: steal total %v, capture stl_pre_total %v", i, total, *out.StlPreTotal)
		}
		ceiling := stealCap(rec.param)
		stl := stealEdges(terms, total, ceiling)
		for k := range stl {
			if !sameBits(stl[k], out.StlPool[k]) {
				t.Fatalf("record %d: steal edge %d = %v, capture %v", i, k, stl[k], out.StlPool[k])
			}
		}

		r, err := rng.NewReplay(in.Rand)
		if err != nil {
			t.Fatalf("record %d: replay: %v", i, err)
		}
		got := stealSlot(rec.def, rec.off, rec.param, r.Raw())
		if d := r.Draws(); len(d) != 1 || d[0].API != "raw" || d[0].Value != in.Rand[0] {
			t.Fatalf("record %d: draws %+v, want one raw %d", i, d, in.Rand[0])
		}
		if got != *out.Ret {
			t.Fatalf("record %d: steal slot %d, capture ret %d", i, got, *out.Ret)
		}

		if total > ceiling {
			capped++
		}
		if *in.Rolls[0].Range < 0 && in.Rand[0] > 0 {
			negRoll++
		}
		for _, d := range rec.def {
			if d.energy < 0 && d.rate > 0 {
				negative++
				break
			}
		}
		if got == 0 {
			misses++
		} else {
			steals++
		}
	}
	if misses == 0 || steals == 0 || capped == 0 || negative == 0 || negRoll == 0 {
		t.Fatalf("capture must cover a miss, a steal, a capped defense, a negative-energy defender and a negative roll, got %d misses, %d steals, %d capped, %d negative, %d negative rolls", misses, steals, capped, negative, negRoll)
	}
	t.Logf("pinned %d capture records: %d misses, %d steals, %d capped, %d negative, %d negative rolls", len(c.Records), misses, steals, capped, negative, negRoll)
}

// TestTracePinnedPl0014LiveCapOperand pins the steal roll as the live engine
// runs it. TestTracePinnedPl0014StealRoll feeds stealSlot the captured cap
// operand, so it passes even when the engine's own operand drifts. This test
// asserts, per record, that the captured league STL/48 equals
// stealCapLeagueSTL48, that the captured operand (both the stack words and
// cap_param) equals stealCapParam bit for bit, and that stealSlot run with the
// engine's stealCapParam returns the captured ret. It also pins the DrawSites
// label of the possession-clock draw: JSB makes that draw through the rand
// wrapper, so the engine label must be that wrapper too.
func TestTracePinnedPl0014LiveCapOperand(t *testing.T) {
	if got := DrawSites["sim.possessionTime"]; got != "FUN_005c6100" {
		t.Fatalf("DrawSites[sim.possessionTime] = %q, want FUN_005c6100", got)
	}
	c := jsbtrace.MustLoad(t, "pl-0014.jsonl")
	if len(c.Records) == 0 {
		t.Fatal("capture holds no records")
	}
	for i, raw := range c.Records {
		rec, err := decodePl0014Record(raw.In, raw.Out)
		if err != nil {
			t.Fatalf("record %d: %v", i, err)
		}
		if *rec.in.LeagueSTL48 != stealCapLeagueSTL48 {
			t.Fatalf("record %d: league STL/48 %v, engine %v", i, *rec.in.LeagueSTL48, stealCapLeagueSTL48)
		}
		if !sameBits(rec.param, stealCapParam) || !sameBits(*rec.in.CapParam, stealCapParam) {
			t.Fatalf("record %d: cap operand %v (cap_param %v), engine stealCapParam %v", i, rec.param, *rec.in.CapParam, stealCapParam)
		}
		r, err := rng.NewReplay(rec.in.Rand)
		if err != nil {
			t.Fatalf("record %d: replay: %v", i, err)
		}
		if got := stealSlot(rec.def, rec.off, stealCapParam, r.Raw()); got != *rec.out.Ret {
			t.Fatalf("record %d: steal slot %d, capture ret %d", i, got, *rec.out.Ret)
		}
	}
	t.Logf("pinned %d capture records", len(c.Records))
}
