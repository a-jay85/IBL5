package sim

import (
	"encoding/json"
	"errors"
	"fmt"
	"strings"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// pl0031BlockKey is the capture key of each defender's BLK/MIN×48 value, the
// one player field the routine sums.
const pl0031BlockKey = "0xde8"

// pl0031In is one capture input: the raw draws, the cap base the caller
// passes, and the five defenders' record fields in lineup order.
type pl0031In struct {
	Rand    []int                `json:"rand"`
	CapBase *float64             `json:"cap_base"`
	Players []map[string]float64 `json:"players"`
}

// pl0031Out is one capture output: the five running-sum slots before the cap,
// the pre-cap total, and whether the cap fired. The capture logs the slots
// before the rescale even on a capped record, and it logs no value after the
// cap, so the rescale itself is pinned by TestBlockLineupSumCapRescale.
type pl0031Out struct {
	Prefix   []float64 `json:"prefix"`
	PreTotal *float64  `json:"pre_total"`
	Capped   *bool     `json:"capped"`
}

// decodePl0031Record decodes one record and fails loudly when a field the
// port reads or the test asserts is missing.
func decodePl0031Record(inRaw, outRaw json.RawMessage) (pl0031In, pl0031Out, [5]float64, error) {
	var in pl0031In
	var out pl0031Out
	var blk [5]float64
	if err := json.Unmarshal(inRaw, &in); err != nil {
		return in, out, blk, fmt.Errorf("decode in: %w", err)
	}
	if err := json.Unmarshal(outRaw, &out); err != nil {
		return in, out, blk, fmt.Errorf("decode out: %w", err)
	}
	switch {
	case len(in.Rand) == 0:
		return in, out, blk, errors.New("capture in carries no rand draw; port blocked")
	case in.CapBase == nil:
		return in, out, blk, errors.New("capture in carries no cap_base; port blocked")
	case len(in.Players) != 5:
		return in, out, blk, fmt.Errorf("capture in carries %d players, want 5; port blocked", len(in.Players))
	case len(out.Prefix) != 5:
		return in, out, blk, fmt.Errorf("capture out carries %d prefix slots, want 5; port blocked", len(out.Prefix))
	case out.PreTotal == nil:
		return in, out, blk, errors.New("capture out carries no pre_total; port blocked")
	case out.Capped == nil:
		return in, out, blk, errors.New("capture out carries no capped; port blocked")
	}
	for i, p := range in.Players {
		v, ok := p[pl0031BlockKey]
		if !ok {
			return in, out, blk, fmt.Errorf("capture player %d carries no %s; port blocked", i, pl0031BlockKey)
		}
		blk[i] = v
	}
	return in, out, blk, nil
}

// TestTracePinnedPl0031BlockLineupSum replays every capture record through
// blockLineupSum. Per record it asserts exact equality on the one raw draw,
// all five running-sum slots before the cap, the pre-cap total, and the cap
// flag. A capped record must also return the ceiling-scaled total. The
// capture logs no value after the cap, so TestBlockLineupSumCapRescale pins
// the rescale of every slot.
func TestTracePinnedPl0031BlockLineupSum(t *testing.T) {
	c := jsbtrace.MustLoad(t, "pl-0031.jsonl")
	if len(c.Records) == 0 {
		t.Fatal("capture holds no records")
	}
	capped := 0
	for i, rec := range c.Records {
		in, out, blk, err := decodePl0031Record(rec.In, rec.Out)
		if err != nil {
			t.Fatalf("record %d: %v", i, err)
		}
		r, err := rng.NewReplay(in.Rand)
		if err != nil {
			t.Fatalf("record %d: replay: %v", i, err)
		}
		got := blockLineupSum(blk, *in.CapBase, r)

		d := r.Draws()
		if len(d) != len(in.Rand) {
			t.Fatalf("record %d: took %d draws, capture holds %d", i, len(d), len(in.Rand))
		}
		for j := range d {
			if d[j].Value != in.Rand[j] || d[j].API != "raw" {
				t.Fatalf("record %d: draw %d = %+v, want raw %d", i, j, d[j], in.Rand[j])
			}
		}
		for j := range got.pre {
			if got.pre[j] != out.Prefix[j] {
				t.Fatalf("record %d: pre-cap slot %d = %v, capture %v", i, j, got.pre[j], out.Prefix[j])
			}
		}
		if got.total != *out.PreTotal {
			t.Fatalf("record %d: total %v, capture pre_total %v", i, got.total, *out.PreTotal)
		}
		if got.capped != *out.Capped {
			t.Fatalf("record %d: capped %v, capture %v", i, got.capped, *out.Capped)
		}
		if want := pl0031Value(*in.CapBase, out); got.value() != want {
			t.Fatalf("record %d: value %v, want %v from the capture total", i, got.value(), want)
		}
		if got.capped {
			capped++
		}
	}
	t.Logf("pinned %d capture records, %d capped", len(c.Records), capped)
}

// pl0031Value is the routine's return built from a capture record: the
// pre-cap total, or (ceiling/total)·total when the cap fired.
func pl0031Value(capBase float64, out pl0031Out) float64 {
	total := *out.PreTotal
	if !*out.Capped {
		return total
	}
	return (capBase * defQualityCapMultiplier / total) * total
}

func TestBlockLineupSumCapRescale(t *testing.T) {
	r, err := rng.NewReplay([]int{0})
	if err != nil {
		t.Fatal(err)
	}
	got := blockLineupSum([5]float64{4, 4, 4, 4, 4}, 10, r)
	if !got.capped || got.total != 20 || got.pre != [5]float64{4, 8, 12, 16, 20} {
		t.Fatalf("got %+v, want capped pre-cap running sum 4..20", got)
	}
	k := 15.0 / 20.0
	want := [5]float64{k * 4, k * 8, k * 12, k * 16, k * 20}
	if got.slots != want || got.value() != k*20 {
		t.Fatalf("slots %v, want %v", got.slots, want)
	}
}

func TestBlockLineupSumZeroLeagueForcesZero(t *testing.T) {
	gs := &gameState{leagueBlk48: 0}
	defenders := make([]onCourt, 2)
	defenders[0].DE8 = 2
	defenders[1].DE8 = 1
	if got := gs.defBlockSum(defenders); got != 0 {
		t.Fatalf("defBlockSum = %v with league BLK/48 0, want 0", got)
	}
}

func TestBlockLineupSumExhaustedStreamPanics(t *testing.T) {
	r, err := rng.NewReplay(nil)
	if err != nil {
		t.Fatal(err)
	}
	defer func() {
		v := recover()
		if _, ok := v.(*rng.ExhaustedError); !ok {
			t.Fatalf("recovered %v, want *rng.ExhaustedError", v)
		}
	}()
	blockLineupSum([5]float64{}, 10, r)
	t.Fatal("no panic on an empty stream")
}

func TestPl0031DecodeRejectsMissingFields(t *testing.T) {
	const pl = `"players":[{"0xde8":1},{"0xde8":2},{"0xde8":3},{"0xde8":4},{"0xde8":5}]`
	const fullOut = `{"prefix":[1,3,6,10,15],"pre_total":15,"capped":false}`
	cases := []struct {
		name, in, out, wantErr string
	}{
		{"missing rand", `{"cap_base":9,` + pl + `}`, fullOut, "rand"},
		{"missing cap", `{"rand":[3],` + pl + `}`, fullOut, "cap_base"},
		{"short players", `{"rand":[3],"cap_base":9,"players":[{"0xde8":1}]}`, fullOut, "players"},
		{"missing blk key", `{"rand":[3],"cap_base":9,"players":[{"0xde8":1},{"0xde8":2},{"0xde0":3},{"0xde8":4},{"0xde8":5}]}`, fullOut, "0xde8"},
		{"short prefix", `{"rand":[3],"cap_base":9,` + pl + `}`, `{"prefix":[1],"pre_total":15,"capped":false}`, "prefix"},
		{"missing total", `{"rand":[3],"cap_base":9,` + pl + `}`, `{"prefix":[1,3,6,10,15],"capped":false}`, "pre_total"},
		{"missing capped", `{"rand":[3],"cap_base":9,` + pl + `}`, `{"prefix":[1,3,6,10,15],"pre_total":15}`, "capped"},
		{"bad in", `{"rand":"x"}`, fullOut, "decode in"},
		{"bad out", `{"rand":[3],"cap_base":9,` + pl + `}`, `{"prefix":"x"}`, "decode out"},
		{"well formed", `{"rand":[3],"cap_base":9,` + pl + `}`, fullOut, ""},
	}
	for _, tc := range cases {
		_, _, _, err := decodePl0031Record(json.RawMessage(tc.in), json.RawMessage(tc.out))
		if tc.wantErr == "" {
			if err != nil {
				t.Errorf("%s: unexpected error %v", tc.name, err)
			}
			continue
		}
		if err == nil || !strings.Contains(err.Error(), tc.wantErr) {
			t.Errorf("%s: err = %v, want one naming %q", tc.name, err, tc.wantErr)
		}
	}
}

// TestTracePinnedPl0031LiveDraw pins the live wiring of the block sum. For
// every capture record it runs liveBlockLineupSum on the capture's five
// defenders with a league BLK/48 that rebuilds the capture's cap base. The
// call must take exactly the one capture draw, as a raw draw from
// sim.randInt whose DrawSites label is FUN_0047f5a0. It must return the
// capture's pre-cap total, scaled to the ceiling on a capped record, the same
// value defBlockSum gives without a draw.
func TestTracePinnedPl0031LiveDraw(t *testing.T) {
	c := jsbtrace.MustLoad(t, "pl-0031.jsonl")
	for i, rec := range c.Records {
		in, out, blk, err := decodePl0031Record(rec.In, rec.Out)
		if err != nil {
			t.Fatalf("record %d: %v", i, err)
		}
		league := *in.CapBase / defQualityCapTeamMult
		if blockCapBase(league) != *in.CapBase {
			t.Fatalf("record %d: league %v does not rebuild cap base %v", i, league, *in.CapBase)
		}
		r, err := rng.NewReplay(in.Rand)
		if err != nil {
			t.Fatalf("record %d: replay: %v", i, err)
		}
		defenders := make([]onCourt, len(blk))
		for j, v := range blk {
			defenders[j].DE8 = v
		}
		gs := &gameState{rng: r, leagueBlk48: league}
		want := pl0031Value(*in.CapBase, out)
		if got := gs.liveBlockLineupSum(defenders); got != want {
			t.Fatalf("record %d: live value %v, want %v from the capture total", i, got, want)
		}
		if got := gs.defBlockSum(defenders); got != want {
			t.Fatalf("record %d: defBlockSum %v, want %v from the capture total", i, got, want)
		}
		d := r.Draws()
		if len(d) != len(in.Rand) {
			t.Fatalf("record %d: took %d draws, capture holds %d", i, len(d), len(in.Rand))
		}
		for j := range d {
			if d[j].API != "raw" || d[j].Value != in.Rand[j] || d[j].Caller != "sim.randInt" {
				t.Fatalf("record %d: draw %d = %+v, want raw %d from sim.randInt", i, j, d[j], in.Rand[j])
			}
			if got := DrawSites[d[j].Caller]; got != "FUN_0047f5a0" {
				t.Fatalf("record %d: DrawSites[%q] = %q, want FUN_0047f5a0", i, d[j].Caller, got)
			}
		}
	}
}
