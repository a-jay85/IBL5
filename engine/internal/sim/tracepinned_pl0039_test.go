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

// pl0039In is one capture input: the routine's stack arguments, its raw draws
// in draw order, the rebounder's player index, the own-miss and loose-ball
// flags, the seventh-argument flag, and the rebounding team's index.
type pl0039In struct {
	Args       []int `json:"args"`
	Rand       []int `json:"rand"`
	PlayerSlot *int  `json:"player_slot"`
	OwnMiss    *int  `json:"own_miss"`
	LooseBall  *int  `json:"loose_ball"`
	Flag7      *int  `json:"flag7"`
	TeamIdx    *int  `json:"team_idx_33e4"`
}

// pl0039Out is one capture output: the return register, the three stored
// draws (each already scaled to [0, 1)), and the play-by-play text written.
type pl0039Out struct {
	Ret   *int     `json:"ret"`
	R4bf0 *float64 `json:"r4bf0"`
	R4bf8 *float64 `json:"r4bf8"`
	R4c00 *float64 `json:"r4c00"`
	Text  *string  `json:"text"`
}

// decodePl0039Record decodes one record and fails loudly when a field the test
// reads is missing, so a capture too thin to pin the port blocks the test.
func decodePl0039Record(inRaw, outRaw json.RawMessage) (pl0039In, pl0039Out, error) {
	var in pl0039In
	var out pl0039Out
	if err := json.Unmarshal(inRaw, &in); err != nil {
		return in, out, fmt.Errorf("decode in: %w", err)
	}
	if err := json.Unmarshal(outRaw, &out); err != nil {
		return in, out, fmt.Errorf("decode out: %w", err)
	}
	switch {
	case len(in.Rand) != 3:
		return in, out, fmt.Errorf("capture in carries %d rand draws, want 3; port blocked", len(in.Rand))
	case len(in.Args) < 8:
		return in, out, fmt.Errorf("capture in carries %d args, want at least 8; port blocked", len(in.Args))
	case in.PlayerSlot == nil || in.OwnMiss == nil || in.LooseBall == nil || in.Flag7 == nil || in.TeamIdx == nil:
		return in, out, errors.New("capture in lacks one of player_slot, own_miss, loose_ball, flag7, team_idx_33e4; port blocked")
	case out.Ret == nil:
		return in, out, errors.New("capture out carries no ret; port blocked")
	case out.R4bf0 == nil || out.R4bf8 == nil || out.R4c00 == nil:
		return in, out, errors.New("capture out lacks one of the three stored draws; port blocked")
	case out.Text == nil || *out.Text == "":
		return in, out, errors.New("capture out carries no text; port blocked")
	}
	return in, out, nil
}

// TestTracePinnedPl0039OffensiveReboundTextDraws replays every capture record
// through offensiveReboundTextDraws. Per record it asserts that the port takes
// exactly the three captured raw draws, in order, and that the three values it
// returns equal the three values JSB stored, bit for bit. The routine draws
// all three on every call, whatever its own-miss and loose-ball flags say.
//
// It also pins how the captured inputs map onto the routine's arguments: the
// rebounder's index is the fifth argument, the own-miss and loose-ball flags
// are the sixth and seventh, flag7 is the low byte of the eighth (a char
// argument whose upper bytes are stack junk), and the rebounding team index is
// 1 or 2. The routine returns its string-buffer argument (the third argument)
// in the return register.
//
// The text is not pinned. This engine writes no play-by-play text, and the
// capture's in lacks the rebounder's name, the team name, and the rebound
// counts the lines quote, so a text port would be blocked on missing fields.
// The decoder only requires the text to be present.
//
// The test pins the DrawSites label too, so the replay matches the JSB draw
// log's wrapper tag. The pl-0037 test pins where reboundTail calls the port.
//
// flag7 is the caller's kept-board flag. The caller sets it from the
// rebounder's own two-point-attempt and offensive-rebound rates
// (retentionThreshold). This capture cannot pin that decision: its in lacks
// the retention roll and the rebounder's two-point-attempt rate. The day-1
// week replay pins it, and rebound_retention_test.go pins the rule.
func TestTracePinnedPl0039OffensiveReboundTextDraws(t *testing.T) {
	if got := DrawSites["sim.offensiveReboundTextDraws"]; got != "FUN_005c6100" {
		t.Fatalf("DrawSites[sim.offensiveReboundTextDraws] = %q, want FUN_005c6100", got)
	}
	c := jsbtrace.MustLoad(t, "pl-0039.jsonl")
	if len(c.Records) == 0 {
		t.Fatal("capture holds no records")
	}
	for i, rec := range c.Records {
		in, out, err := decodePl0039Record(rec.In, rec.Out)
		if err != nil {
			t.Fatalf("record %d: %v", i, err)
		}
		r, err := rng.NewReplay(in.Rand)
		if err != nil {
			t.Fatalf("record %d: replay: %v", i, err)
		}
		got := offensiveReboundTextDraws(r)

		d := r.Draws()
		if len(d) != len(in.Rand) {
			t.Fatalf("record %d: took %d draws, capture holds %d", i, len(d), len(in.Rand))
		}
		for j := range d {
			if d[j].API != "raw" || d[j].Value != in.Rand[j] || d[j].Caller != "sim.offensiveReboundTextDraws" {
				t.Fatalf("record %d: draw %d = %+v, want raw %d from offensiveReboundTextDraws", i, j, d[j], in.Rand[j])
			}
		}
		want := [3]float64{*out.R4bf0, *out.R4bf8, *out.R4c00}
		if got != want {
			t.Fatalf("record %d: stored draws %v, capture %v", i, got, want)
		}
		if *out.Ret != in.Args[2] {
			t.Fatalf("record %d: ret %d, want the third argument %d", i, *out.Ret, in.Args[2])
		}
		if *in.PlayerSlot != in.Args[4] {
			t.Fatalf("record %d: player_slot %d, want the fifth argument %d", i, *in.PlayerSlot, in.Args[4])
		}
		if *in.OwnMiss != in.Args[5] {
			t.Fatalf("record %d: own_miss %d, want the sixth argument %d", i, *in.OwnMiss, in.Args[5])
		}
		if *in.LooseBall != in.Args[6] {
			t.Fatalf("record %d: loose_ball %d, want the seventh argument %d", i, *in.LooseBall, in.Args[6])
		}
		if *in.Flag7 != in.Args[7]&0xff {
			t.Fatalf("record %d: flag7 %d, want the eighth argument's low byte %d", i, *in.Flag7, in.Args[7]&0xff)
		}
		if *in.TeamIdx != 1 && *in.TeamIdx != 2 {
			t.Fatalf("record %d: team_idx_33e4 %d, want 1 or 2", i, *in.TeamIdx)
		}
	}
	t.Logf("pinned %d capture records", len(c.Records))
}

func TestPl0039DecodeRejectsMissingFields(t *testing.T) {
	const fullIn = `{"args":[1,2,3,4,5,0,1,1],"rand":[1,2,3],"player_slot":5,"own_miss":0,"loose_ball":1,"flag7":1,"team_idx_33e4":1}`
	const fullOut = `{"ret":3,"r4bf0":0.1,"r4bf8":0.2,"r4c00":0.3,"text":"x\n"}`
	cases := []struct {
		name, in, out, wantErr string
	}{
		{"short rand", `{"args":[1,2,3,4,5,0,1,1],"rand":[1,2],"player_slot":5,"own_miss":0,"loose_ball":1,"flag7":1,"team_idx_33e4":1}`, fullOut, "rand"},
		{"short args", `{"args":[1,2,3],"rand":[1,2,3],"player_slot":5,"own_miss":0,"loose_ball":1,"flag7":1,"team_idx_33e4":1}`, fullOut, "args"},
		{"missing player_slot", `{"args":[1,2,3,4,5,0,1,1],"rand":[1,2,3],"own_miss":0,"loose_ball":1,"flag7":1,"team_idx_33e4":1}`, fullOut, "player_slot"},
		{"missing team_idx", `{"args":[1,2,3,4,5,0,1,1],"rand":[1,2,3],"player_slot":5,"own_miss":0,"loose_ball":1,"flag7":1}`, fullOut, "team_idx_33e4"},
		{"missing ret", fullIn, `{"r4bf0":0.1,"r4bf8":0.2,"r4c00":0.3,"text":"x\n"}`, "ret"},
		{"missing draw", fullIn, `{"ret":3,"r4bf0":0.1,"r4bf8":0.2,"text":"x\n"}`, "stored draws"},
		{"underscored draw tags", fullIn, `{"ret":3,"r_4bf0":0.1,"r_4bf8":0.2,"r_4c00":0.3,"text":"x\n"}`, "stored draws"},
		{"missing text", fullIn, `{"ret":3,"r4bf0":0.1,"r4bf8":0.2,"r4c00":0.3}`, "text"},
		{"empty text", fullIn, `{"ret":3,"r4bf0":0.1,"r4bf8":0.2,"r4c00":0.3,"text":""}`, "text"},
		{"bad in", `{"rand":"x"}`, fullOut, "decode in"},
		{"bad out", fullIn, `{"ret":"x"}`, "decode out"},
		{"well formed", fullIn, fullOut, ""},
	}
	for _, tc := range cases {
		_, _, err := decodePl0039Record(json.RawMessage(tc.in), json.RawMessage(tc.out))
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
