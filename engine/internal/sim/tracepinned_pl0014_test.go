package sim

import (
	"encoding/binary"
	"encoding/json"
	"errors"
	"fmt"
	"math"
	"math/rand/v2"
	"reflect"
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
//
// The test runs over every file in pl0014Captures and sums the coverage counts
// over them: the re-captured pl-0014.jsonl holds no negative roll, and the
// older copy keeps one.
func TestTracePinnedPl0014StealRoll(t *testing.T) {
	var cov pl0014Coverage
	records := 0
	for _, name := range pl0014Captures {
		c := jsbtrace.MustLoad(t, name)
		if len(c.Records) == 0 {
			t.Fatalf("%s holds no records", name)
		}
		records += len(c.Records)
		for i, raw := range c.Records {
			pl0014CheckRecord(t, fmt.Sprintf("%s record %d", name, i), raw.In, raw.Out, &cov)
		}
	}
	if cov.misses == 0 || cov.steals == 0 || cov.capped == 0 || cov.negative == 0 || cov.negRoll == 0 {
		t.Fatalf("captures must cover a miss, a steal, a capped defense, a negative-energy defender and a negative roll, got %+v", cov)
	}
	t.Logf("pinned %d capture records: %+v", records, cov)
}

// pl0014Captures lists the pl-0014 captures the pinned tests run over: the
// current capture, and the older copy from IBL5 commit 3f0e600, which holds a
// negative-roll record the current one lacks.
var pl0014Captures = []string{"pl-0014.jsonl", "pl-0014-3f0e600.jsonl"}

// pl0014Coverage counts the cases TestTracePinnedPl0014StealRoll requires.
type pl0014Coverage struct {
	misses, steals, capped, negative, negRoll int
}

// pl0014CheckRecord asserts exact equality for one capture record, labeled at
// in failure messages, and adds the record's cases to cov.
func pl0014CheckRecord(t *testing.T, at string, inRaw, outRaw json.RawMessage, cov *pl0014Coverage) {
	t.Helper()
	rec, err := decodePl0014Record(inRaw, outRaw)
	if err != nil {
		t.Fatalf("%s: %v", at, err)
	}
	in, out := rec.in, rec.out

	for k := range rec.def {
		if got := turnoverFatigue(rec.def[k].energy); !sameBits(got, *in.Def[k].Fatigue) {
			t.Fatalf("%s: defender %d fatigue %v, capture %v", at, k, got, *in.Def[k].Fatigue)
		}
		if got := turnoverFatigue(rec.off[k].energy); !sameBits(got, *in.Off[k].Fatigue) {
			t.Fatalf("%s: offensive player %d fatigue %v, capture %v", at, k, got, *in.Off[k].Fatigue)
		}
	}

	tov := turnoverEdges(rec.off)
	for k := range tov {
		if !sameBits(tov[k], out.TovPool[k]) {
			t.Fatalf("%s: turnover edge %d = %v, capture %v", at, k, tov[k], out.TovPool[k])
		}
	}
	if got := turnoverRange(rec.off); !sameBits(got, *in.Rolls[0].Range) {
		t.Fatalf("%s: turnover pool %v, capture range %v", at, got, *in.Rolls[0].Range)
	}

	terms, total := stealTerms(rec.def)
	if !sameBits(total, *out.StlPreTotal) {
		t.Fatalf("%s: steal total %v, capture stl_pre_total %v", at, total, *out.StlPreTotal)
	}
	ceiling := stealCap(rec.param)
	stl := stealEdges(terms, total, ceiling)
	for k := range stl {
		if !sameBits(stl[k], out.StlPool[k]) {
			t.Fatalf("%s: steal edge %d = %v, capture %v", at, k, stl[k], out.StlPool[k])
		}
	}

	r, err := rng.NewReplay(in.Rand)
	if err != nil {
		t.Fatalf("%s: replay: %v", at, err)
	}
	got := stealSlot(rec.def, rec.off, rec.param, r.Raw())
	if d := r.Draws(); len(d) != 1 || d[0].API != "raw" || d[0].Value != in.Rand[0] {
		t.Fatalf("%s: draws %+v, want one raw %d", at, d, in.Rand[0])
	}
	if got != *out.Ret {
		t.Fatalf("%s: steal slot %d, capture ret %d", at, got, *out.Ret)
	}

	if total > ceiling {
		cov.capped++
	}
	if *in.Rolls[0].Range < 0 && in.Rand[0] > 0 {
		cov.negRoll++
	}
	for _, d := range rec.def {
		if d.energy < 0 && d.rate > 0 {
			cov.negative++
			break
		}
	}
	if got == 0 {
		cov.misses++
	} else {
		cov.steals++
	}
}

// TestTracePinnedPl0014LiveCapOperand pins the steal roll as the live engine
// runs it. TestTracePinnedPl0014StealRoll feeds stealSlot the captured cap
// operand, so it passes even when the engine's own operand drifts. This test
// asserts, per record, that the captured league STL/48 equals
// stealCapLeagueSTL48, that the captured operand (both the stack words and
// cap_param) equals stealCapParam bit for bit, and that stealSlot run with the
// engine's stealCapParam returns the captured ret. It also pins the DrawSites
// label of the possession-clock draw: JSB makes that draw through the rand
// wrapper, so the engine label must be that wrapper too. It runs over every
// file in pl0014Captures.
func TestTracePinnedPl0014LiveCapOperand(t *testing.T) {
	if got := DrawSites["sim.possessionTime"]; got != "FUN_005c6100" {
		t.Fatalf("DrawSites[sim.possessionTime] = %q, want FUN_005c6100", got)
	}
	records := 0
	for _, name := range pl0014Captures {
		c := jsbtrace.MustLoad(t, name)
		if len(c.Records) == 0 {
			t.Fatalf("%s holds no records", name)
		}
		records += len(c.Records)
		for i, raw := range c.Records {
			rec, err := decodePl0014Record(raw.In, raw.Out)
			if err != nil {
				t.Fatalf("%s record %d: %v", name, i, err)
			}
			if *rec.in.LeagueSTL48 != stealCapLeagueSTL48 {
				t.Fatalf("%s record %d: league STL/48 %v, engine %v", name, i, *rec.in.LeagueSTL48, stealCapLeagueSTL48)
			}
			if !sameBits(rec.param, stealCapParam) || !sameBits(*rec.in.CapParam, stealCapParam) {
				t.Fatalf("%s record %d: cap operand %v (cap_param %v), engine stealCapParam %v", name, i, rec.param, *rec.in.CapParam, stealCapParam)
			}
			r, err := rng.NewReplay(rec.in.Rand)
			if err != nil {
				t.Fatalf("%s record %d: replay: %v", name, i, err)
			}
			if got := stealSlot(rec.def, rec.off, stealCapParam, r.Raw()); got != *rec.out.Ret {
				t.Fatalf("%s record %d: steal slot %d, capture ret %d", name, i, got, *rec.out.Ret)
			}
		}
	}
	t.Logf("pinned %d capture records", records)
}

// pl0014HoldPlayer and pl0014HoldIn are the parts of a capture input the
// energy-hold check reads: each on-court player's roster index and energy,
// and which side has the ball.
type pl0014HoldPlayer struct {
	Idx    int `json:"idx"`
	Energy int `json:"energy"`
}

type pl0014HoldIn struct {
	Def   []pl0014HoldPlayer `json:"def"`
	Off   []pl0014HoldPlayer `json:"off"`
	Court struct {
		OffSide int `json:"off_side"`
	} `json:"court"`
}

// TestTracePinnedPl0014EnergyHeldBetweenSweeps pins when the steal roll's
// energy input moves. In the capture, consecutive steal rolls with the same
// ten players on the floor and the ball on the other side carry identical
// energies: the possession steps between them charged no energy. The engine
// must match. It settles energy only when a substitution sweep starts, so in a
// simulated game two consecutive draws in one period with the same lineups
// and no sweep between them carry the same energies, even when the clock ran.
func TestTracePinnedPl0014EnergyHeldBetweenSweeps(t *testing.T) {
	held := 0
	for _, name := range pl0014Captures {
		c := jsbtrace.MustLoad(t, name)
		var prev *pl0014HoldIn
		for i, raw := range c.Records {
			var in pl0014HoldIn
			if err := json.Unmarshal(raw.In, &in); err != nil {
				t.Fatalf("%s record %d: decode: %v", name, i, err)
			}
			if prev != nil && prev.Court.OffSide != in.Court.OffSide && pl0014SameFloor(*prev, in) {
				if !pl0014SameEnergy(*prev, in) {
					continue // a sweep ran between them
				}
				held++
			}
			prev = &in
		}
	}
	if held == 0 {
		t.Fatalf("capture has no consecutive steal rolls across a change of possession with energies held")
	}

	checked := 0
	for _, seed := range []uint64{14, 2341, 99} {
		src := rand.New(rand.NewPCG(seed, 0x14))
		values := make([]int, 400000)
		for i := range values {
			values[i] = src.IntN(32768)
		}
		r, err := rng.NewReplay(values)
		if err != nil {
			t.Fatalf("replay: %v", err)
		}
		sweepAt := map[int]bool{}
		opts := Options{subSweepTrace: func(int, int) { sweepAt[len(r.Draws())] = true }}
		b := rotationBundle()
		simGameWith(b, b.Schedule[0], r, opts)
		if len(sweepAt) == 0 {
			t.Fatalf("seed %d: no substitution sweep ran", seed)
		}
		draws := r.Draws()
		for i := 1; i < len(draws); i++ {
			a, z := draws[i-1].State, draws[i].State
			if a == nil || z == nil || sweepAt[i] {
				continue
			}
			if a["period"] != z["period"] || a["clock"] == z["clock"] ||
				!reflect.DeepEqual(a["oncourt_v"], z["oncourt_v"]) || !reflect.DeepEqual(a["oncourt_h"], z["oncourt_h"]) {
				continue
			}
			checked++
			for _, k := range []string{"energy_v", "energy_h"} {
				if !reflect.DeepEqual(a[k], z[k]) {
					t.Fatalf("seed %d draw %d (%s): %s moved from %v to %v with no sweep between (clock %v -> %v)",
						seed, i, draws[i].Caller, k, a[k], z[k], a["clock"], z["clock"])
				}
			}
		}
	}
	if checked == 0 {
		t.Fatalf("no draw pair crossed a clock step without a sweep")
	}
	t.Logf("capture: %d held pairs; engine: %d clock-step pairs", held, checked)
}

// pl0014SameFloor reports whether a and b have the same ten players on the
// floor, whichever side has the ball.
func pl0014SameFloor(a, b pl0014HoldIn) bool {
	ea, eb := pl0014EnergyByIdx(a), pl0014EnergyByIdx(b)
	if len(ea) != 10 || len(eb) != 10 {
		return false
	}
	for idx := range ea {
		if _, ok := eb[idx]; !ok {
			return false
		}
	}
	return true
}

// pl0014SameEnergy reports whether every player on the floor in a has the
// same energy in b.
func pl0014SameEnergy(a, b pl0014HoldIn) bool {
	ea, eb := pl0014EnergyByIdx(a), pl0014EnergyByIdx(b)
	for idx, e := range ea {
		if eb[idx] != e {
			return false
		}
	}
	return true
}

func pl0014EnergyByIdx(in pl0014HoldIn) map[int]int {
	m := map[int]int{}
	for _, p := range append(append([]pl0014HoldPlayer(nil), in.Def...), in.Off...) {
		m[p.Idx] = p.Energy
	}
	return m
}
