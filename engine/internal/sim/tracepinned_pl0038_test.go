package sim

import (
	"encoding/json"
	"errors"
	"fmt"
	"strings"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
	"github.com/a-jay85/IBL5/engine/internal/result"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// pl0038In is one capture input: the routine's stack arguments, its raw draws
// in draw order, and the blocker's player index (also the sixth argument).
type pl0038In struct {
	Args      []int `json:"args"`
	Rand      []int `json:"rand"`
	PlayerIdx *int  `json:"player_idx"`
}

// pl0038Out is one capture output: the return register and the three stored
// draws, each already scaled to [0, 1).
type pl0038Out struct {
	Ret   *int     `json:"ret"`
	R4bf0 *float64 `json:"r_4bf0"`
	R4bf8 *float64 `json:"r_4bf8"`
	R4c00 *float64 `json:"r_4c00"`
}

// decodePl0038Record decodes one record and fails loudly when a field the test
// reads is missing, so a capture too thin to pin the port blocks the test.
func decodePl0038Record(inRaw, outRaw json.RawMessage) (pl0038In, pl0038Out, error) {
	var in pl0038In
	var out pl0038Out
	if err := json.Unmarshal(inRaw, &in); err != nil {
		return in, out, fmt.Errorf("decode in: %w", err)
	}
	if err := json.Unmarshal(outRaw, &out); err != nil {
		return in, out, fmt.Errorf("decode out: %w", err)
	}
	switch {
	case len(in.Rand) != 3:
		return in, out, fmt.Errorf("capture in carries %d rand draws, want 3; port blocked", len(in.Rand))
	case len(in.Args) < 6:
		return in, out, fmt.Errorf("capture in carries %d args, want at least 6; port blocked", len(in.Args))
	case in.PlayerIdx == nil:
		return in, out, errors.New("capture in carries no player_idx; port blocked")
	case out.Ret == nil:
		return in, out, errors.New("capture out carries no ret; port blocked")
	case out.R4bf0 == nil || out.R4bf8 == nil || out.R4c00 == nil:
		return in, out, errors.New("capture out lacks one of the three stored draws; port blocked")
	}
	return in, out, nil
}

// TestTracePinnedPl0038BlockTextDraws replays every capture record through
// blockTextDraws. Per record it asserts that the port takes exactly the three
// captured raw draws, in order, and that the three values it returns equal the
// three values JSB stored, bit for bit. The routine returns its string-buffer
// argument (the third argument) in the return register, and the blocker's
// index is the sixth argument. This engine writes no play-by-play text, so the
// test pins those relations only to account for every out key. It also pins
// the DrawSites label: the JSB draw log tags these draws with the rand
// wrapper, so the engine label must be that wrapper too.
func TestTracePinnedPl0038BlockTextDraws(t *testing.T) {
	if got := DrawSites["sim.blockTextDraws"]; got != "FUN_005c6100" {
		t.Fatalf("DrawSites[sim.blockTextDraws] = %q, want FUN_005c6100", got)
	}
	c := jsbtrace.MustLoad(t, "pl-0038.jsonl")
	if len(c.Records) == 0 {
		t.Fatal("capture holds no records")
	}
	for i, rec := range c.Records {
		in, out, err := decodePl0038Record(rec.In, rec.Out)
		if err != nil {
			t.Fatalf("record %d: %v", i, err)
		}
		r, err := rng.NewReplay(in.Rand)
		if err != nil {
			t.Fatalf("record %d: replay: %v", i, err)
		}
		got := blockTextDraws(r)

		d := r.Draws()
		if len(d) != len(in.Rand) {
			t.Fatalf("record %d: took %d draws, capture holds %d", i, len(d), len(in.Rand))
		}
		for j := range d {
			if d[j].API != "raw" || d[j].Value != in.Rand[j] || d[j].Caller != "sim.blockTextDraws" {
				t.Fatalf("record %d: draw %d = %+v, want raw %d from blockTextDraws", i, j, d[j], in.Rand[j])
			}
		}
		want := [3]float64{*out.R4bf0, *out.R4bf8, *out.R4c00}
		if got != want {
			t.Fatalf("record %d: stored draws %v, capture %v", i, got, want)
		}
		if *in.PlayerIdx != in.Args[5] {
			t.Fatalf("record %d: player_idx %d, want the sixth argument %d", i, *in.PlayerIdx, in.Args[5])
		}
		if *out.Ret != in.Args[2] {
			t.Fatalf("record %d: ret %d, want the third argument %d", i, *out.Ret, in.Args[2])
		}
	}
	t.Logf("pinned %d capture records", len(c.Records))
}

// pl0038SlotPad is the raw value fed to the block step's default-slot draw.
// The zero roll that follows keeps that default slot, and creditBlock credits
// whoever fills it, so any value works.
const pl0038SlotPad = 16384

// TestTracePinnedPl0038LiveDraw pins the live wiring. For every capture record
// it runs creditBlock on a two-point miss with a stream of the slot pad, a
// zero uniform roll (a zero roll always blocks), then the record's three draws. creditBlock must take exactly five
// draws: the slot from sim.randInt, the roll from sim.blockRollDraw, then the
// three captured draws from sim.blockTextDraws. It must emit one EventBlock.
// A missed shot with no block takes only the first two draws; the pl-0032
// block test covers that case.
func TestTracePinnedPl0038LiveDraw(t *testing.T) {
	c := jsbtrace.MustLoad(t, "pl-0038.jsonl")
	for i, rec := range c.Records {
		in, _, err := decodePl0038Record(rec.In, rec.Out)
		if err != nil {
			t.Fatalf("record %d: %v", i, err)
		}
		r, err := rng.NewReplay(append([]int{pl0038SlotPad, 0}, in.Rand...))
		if err != nil {
			t.Fatalf("record %d: replay: %v", i, err)
		}
		offense, defense := &teamState{teamID: 1}, &teamState{teamID: 2}
		var shooter, defender onCourt
		shooter.PID = 7
		defender.PID = 9
		gs := &gameState{rng: r, period: 1, clock: 500, leagueBlk48: 1}
		gs.creditBlock(offense, defense, shooter, defender)

		d := r.Draws()
		callers := []string{"sim.randInt", "sim.blockRollDraw", "sim.blockTextDraws", "sim.blockTextDraws", "sim.blockTextDraws"}
		if len(d) != len(callers) {
			t.Fatalf("record %d: took %d draws, want %d", i, len(d), len(callers))
		}
		for j, want := range callers {
			if d[j].API != "raw" || d[j].Caller != want {
				t.Fatalf("record %d: draw %d = %+v, want raw from %s", i, j, d[j], want)
			}
		}
		for j, v := range in.Rand {
			if d[j+2].Value != v {
				t.Fatalf("record %d: text draw %d = %d, capture %d", i, j, d[j+2].Value, v)
			}
		}
		blocks := 0
		for _, e := range gs.events {
			if e.Kind == result.EventBlock {
				blocks++
			}
		}
		if blocks != 1 {
			t.Fatalf("record %d: %d block events, want 1", i, blocks)
		}
	}
}

func TestPl0038DecodeRejectsMissingFields(t *testing.T) {
	const fullIn = `{"args":[1,2,3,4,5,6],"rand":[1,2,3],"player_idx":6}`
	const fullOut = `{"ret":3,"r_4bf0":0.1,"r_4bf8":0.2,"r_4c00":0.3}`
	cases := []struct {
		name, in, out, wantErr string
	}{
		{"short rand", `{"args":[1,2,3,4,5,6],"rand":[1,2],"player_idx":6}`, fullOut, "rand"},
		{"short args", `{"args":[1,2,3],"rand":[1,2,3],"player_idx":6}`, fullOut, "args"},
		{"missing player_idx", `{"args":[1,2,3,4,5,6],"rand":[1,2,3]}`, fullOut, "player_idx"},
		{"missing ret", fullIn, `{"r_4bf0":0.1,"r_4bf8":0.2,"r_4c00":0.3}`, "ret"},
		{"missing draw", fullIn, `{"ret":3,"r_4bf0":0.1,"r_4bf8":0.2}`, "stored draws"},
		{"bad in", `{"rand":"x"}`, fullOut, "decode in"},
		{"bad out", fullIn, `{"ret":"x"}`, "decode out"},
		{"well formed", fullIn, fullOut, ""},
	}
	for _, tc := range cases {
		_, _, err := decodePl0038Record(json.RawMessage(tc.in), json.RawMessage(tc.out))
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
