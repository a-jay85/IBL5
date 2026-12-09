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

// pl0008In is one capture input: the check's raw draws in draw order, the
// block step's return (0 for no block, else the blocker's slot), and the caller
// flag that picks which play-by-play routine a block runs.
type pl0008In struct {
	Rand     []int `json:"rand"`
	BlockRet *int  `json:"block_ret"`
	Flag     *int  `json:"flag_2a94"`
}

// pl0008Out is one capture output: the check's return, 1 on a block.
type pl0008Out struct {
	Ret *int `json:"ret"`
}

// decodePl0008Record decodes one record and fails loudly when a field the test
// reads is missing, so a capture too thin to pin the port blocks the test.
func decodePl0008Record(inRaw, outRaw json.RawMessage) (pl0008In, pl0008Out, error) {
	var in pl0008In
	var out pl0008Out
	if err := json.Unmarshal(inRaw, &in); err != nil {
		return in, out, fmt.Errorf("decode in: %w", err)
	}
	if err := json.Unmarshal(outRaw, &out); err != nil {
		return in, out, fmt.Errorf("decode out: %w", err)
	}
	switch {
	case in.Rand == nil:
		return in, out, errors.New("capture in carries no rand; port blocked")
	case in.BlockRet == nil:
		return in, out, errors.New("capture in carries no block_ret; port blocked")
	case in.Flag == nil:
		return in, out, errors.New("capture in carries no flag_2a94; port blocked")
	case out.Ret == nil:
		return in, out, errors.New("capture out carries no ret; port blocked")
	}
	return in, out, nil
}

// TestTracePinnedPl0008MissBlockCheck replays every capture record through
// missBlockCheck. The capture holds the block step's return but not the block
// weights it read, so the test's roll runs the real blockRoll for its two draws
// (a zero-rated defender never blocks) and then reports the captured block_ret.
// Per record it asserts the caller flag is clear (the only ported branch), the
// check takes exactly the captured draws in order, with the slot from
// sim.randInt, the uniform roll from sim.blockRollDraw and, on a block, three
// draws from sim.blockTextDraws, and its return equals the capture's ret.
func TestTracePinnedPl0008MissBlockCheck(t *testing.T) {
	c := jsbtrace.MustLoad(t, "pl-0008.jsonl")
	blocks, misses := 0, 0
	for i, rec := range c.Records {
		in, out, err := decodePl0008Record(rec.In, rec.Out)
		if err != nil {
			t.Fatalf("record %d: %v", i, err)
		}
		if *in.Flag != 0 {
			t.Fatalf("record %d: flag_2a94 = %d; only the clear-flag branch is ported", i, *in.Flag)
		}
		r, err := rng.NewReplay(in.Rand)
		if err != nil {
			t.Fatalf("record %d: replay: %v", i, err)
		}
		gs := &gameState{rng: r}
		blocked := gs.missBlockCheck(func() bool {
			_, _ = gs.blockRoll(nil, onCourt{}, false)
			return *in.BlockRet != 0
		})

		want := 0
		if blocked {
			want = 1
			blocks++
		} else {
			misses++
		}
		if want != *out.Ret {
			t.Fatalf("record %d: returned %v, capture ret %d", i, blocked, *out.Ret)
		}
		callers := []string{"sim.randInt", "sim.blockRollDraw"}
		if blocked {
			callers = append(callers, "sim.blockTextDraws", "sim.blockTextDraws", "sim.blockTextDraws")
		}
		d := r.Draws()
		if len(d) != len(in.Rand) || len(d) != len(callers) {
			t.Fatalf("record %d: took %d draws, capture holds %d, want %d", i, len(d), len(in.Rand), len(callers))
		}
		for j, caller := range callers {
			if d[j].API != "raw" || d[j].Value != in.Rand[j] || d[j].Caller != caller {
				t.Fatalf("record %d: draw %d = %+v, want raw %d from %s", i, j, d[j], in.Rand[j], caller)
			}
		}
	}
	if blocks == 0 || misses == 0 {
		t.Fatalf("capture holds %d blocks and %d unblocked misses, want both", blocks, misses)
	}
	t.Logf("pinned %d capture records (%d blocks)", len(c.Records), blocks)
}

// TestThreePtBlockedMissTakesNoTextDraws pins that a blocked three takes the
// block roll and then the foul roll, with no block-text draws between them.
// FUN_004d7e10 gets flag 1 from the three-point caller (0x4d9c14 push 1,
// 0x4d9c21 call), tests it at 0x4d7f08 and goes to 0x4d7f8a -> FUN_004efcd0,
// which draws nothing. The caller then jumps 0x4d9c31 -> 0x4d9c90 to the foul
// roll at 0x4d9c9d (rec-20261209-0837 day 1 draw 449, caller 0x4d9ca2). With a
// zero uniform roll against a rated defender the block fires, so after the make
// roll's draws come the slot, the roll and the foul roll. The pad value does not
// fire the foul roll, so the shot ends as a miss with one block event.
func TestThreePtBlockedMissTakesNoTextDraws(t *testing.T) {
	// Count the make roll's draws with a pad stream that never blocks.
	probe := make([]int, 64)
	for i := range probe {
		probe[i] = pl0032BlockPad
	}
	r, err := rng.NewReplay(probe)
	if err != nil {
		t.Fatal(err)
	}
	offense, defense := twoTeams()
	gs := &gameState{rng: r, period: 1, clock: 600}
	if res := gs.threePtShot(offense, defense, offense.players[0], defense.players[0], 0, result.OriginInitial, 0); res != threePtMissed {
		t.Fatalf("probe threePtShot = %v, want threePtMissed", res)
	}
	makeDraws := len(r.Draws()) - 3

	values := make([]int, 64)
	for i := range values {
		values[i] = pl0032BlockPad
	}
	if kind := r.Draws()[makeDraws+1].Caller; kind != "sim.blockRollDraw" {
		t.Fatalf("forced draw %d is %q, want sim.blockRollDraw", makeDraws+1, kind)
	}
	values[makeDraws+1] = 0 // uniform block roll: a zero roll always blocks
	r, err = rng.NewReplay(values)
	if err != nil {
		t.Fatal(err)
	}
	offense, defense = twoTeams()
	defender := defense.players[0]
	gs = &gameState{rng: r, period: 1, clock: 600, leagueBlk48: 1}
	if res := gs.threePtShot(offense, defense, offense.players[0], defender, 0, result.OriginInitial, 0); res != threePtMissed {
		t.Fatalf("threePtShot = %v, want threePtMissed", res)
	}
	d := r.Draws()
	want := []string{"sim.randInt", "sim.blockRollDraw", "sim.threePtFoulRoll"}
	if len(d) != makeDraws+len(want) {
		t.Fatalf("took %d draws, want %d", len(d), makeDraws+len(want))
	}
	got := make([]string, 0, len(want))
	for _, x := range d[makeDraws:] {
		got = append(got, x.Caller)
	}
	if strings.Join(got, ",") != strings.Join(want, ",") {
		t.Fatalf("block draws %v, want %v", got, want)
	}
	blocks := 0
	for _, e := range gs.events {
		if e.Kind == result.EventBlock {
			blocks++
		}
	}
	if blocks != 1 {
		t.Fatalf("%d block events, want 1", blocks)
	}
}

func TestPl0008DecodeRejectsMissingFields(t *testing.T) {
	const fullIn = `{"rand":[1,2],"block_ret":0,"flag_2a94":0}`
	const fullOut = `{"ret":0}`
	if _, _, err := decodePl0008Record(json.RawMessage(fullIn), json.RawMessage(fullOut)); err != nil {
		t.Fatalf("full record: %v", err)
	}
	for _, tc := range []struct{ name, in, out, want string }{
		{"missing rand", `{"block_ret":0,"flag_2a94":0}`, fullOut, "no rand"},
		{"missing block_ret", `{"rand":[1,2],"flag_2a94":0}`, fullOut, "no block_ret"},
		{"missing flag", `{"rand":[1,2],"block_ret":0}`, fullOut, "no flag_2a94"},
		{"missing ret", fullIn, `{}`, "no ret"},
		{"bad in", `[`, fullOut, "decode in"},
		{"bad out", fullIn, `[`, "decode out"},
	} {
		_, _, err := decodePl0008Record(json.RawMessage(tc.in), json.RawMessage(tc.out))
		if err == nil || !strings.Contains(err.Error(), tc.want) {
			t.Errorf("%s: err = %v, want it to mention %q", tc.name, err, tc.want)
		}
	}
}
