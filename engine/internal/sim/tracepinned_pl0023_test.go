package sim

import (
	"encoding/json"
	"errors"
	"fmt"
	"strings"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
)

// pl0023In is one capture input: the routine's stack arguments, its raw draws
// in draw order, the string-buffer pointer, the foul kind, the fouling team's
// foul count, the two location flags, and the team name.
type pl0023In struct {
	Args        []int   `json:"args"`
	Rand        []int   `json:"rand"`
	OutPtr      *int    `json:"out_ptr"`
	FoulKind    *int    `json:"foul_kind"`
	TeamFouls   *int    `json:"team_fouls"`
	BeforeShot  *int    `json:"before_shot"`
	OverTheBack *int    `json:"over_the_back"`
	Name        *string `json:"name"`
}

// pl0023Out is one capture output: the return register and the play-by-play
// text written. The text is empty for every foul kind but 0.
type pl0023Out struct {
	Ret  *int    `json:"ret"`
	Text *string `json:"text"`
}

// decodePl0023Record decodes one record and fails loudly when a field the test
// reads is missing, so a capture too thin to pin the port blocks the test.
func decodePl0023Record(inRaw, outRaw json.RawMessage) (pl0023In, pl0023Out, error) {
	var in pl0023In
	var out pl0023Out
	if err := json.Unmarshal(inRaw, &in); err != nil {
		return in, out, fmt.Errorf("decode in: %w", err)
	}
	if err := json.Unmarshal(outRaw, &out); err != nil {
		return in, out, fmt.Errorf("decode out: %w", err)
	}
	switch {
	case in.Rand == nil:
		return in, out, errors.New("capture in carries no rand list; port blocked")
	case len(in.Rand) != 0:
		return in, out, fmt.Errorf("capture in carries %d rand draws, want 0; port blocked", len(in.Rand))
	case len(in.Args) < 5:
		return in, out, fmt.Errorf("capture in carries %d args, want at least 5; port blocked", len(in.Args))
	case in.OutPtr == nil || in.FoulKind == nil || in.TeamFouls == nil || in.BeforeShot == nil || in.OverTheBack == nil || in.Name == nil:
		return in, out, errors.New("capture in lacks one of out_ptr, foul_kind, team_fouls, before_shot, over_the_back, name; port blocked")
	case out.Ret == nil:
		return in, out, errors.New("capture out carries no ret; port blocked")
	case out.Text == nil:
		return in, out, errors.New("capture out carries no text; port blocked")
	}
	return in, out, nil
}

// TestTracePinnedPl0023FoulCallText replays every capture record through
// foulCallText and asserts the text it writes equals the captured text byte
// for byte. The routine draws nothing, so the test also requires every record's
// rand list to be empty.
//
// It pins how the captured inputs map onto the routine's arguments: the
// routine returns its string-buffer argument (the third argument, also
// out_ptr) in the return register, the foul kind is the fourth argument, and
// the team foul count is the fifth.
//
// The capture does not exercise two branches: no record has over_the_back set,
// and no foul-kind-0 record has a team foul count of exactly 5. Those two
// branches of foulCallText are ported but not pinned by this capture.
func TestTracePinnedPl0023FoulCallText(t *testing.T) {
	c := jsbtrace.MustLoad(t, "pl-0023.jsonl")
	if len(c.Records) == 0 {
		t.Fatal("capture holds no records")
	}
	for i, rec := range c.Records {
		in, out, err := decodePl0023Record(rec.In, rec.Out)
		if err != nil {
			t.Fatalf("record %d: %v", i, err)
		}
		got := foulCallText(*in.FoulKind, *in.TeamFouls, *in.Name, *in.BeforeShot == 1, *in.OverTheBack == 1)
		if got != *out.Text {
			t.Fatalf("record %d: text %q, capture %q", i, got, *out.Text)
		}
		if *out.Ret != in.Args[2] || *out.Ret != *in.OutPtr {
			t.Fatalf("record %d: ret %d, want the third argument %d and out_ptr %d", i, *out.Ret, in.Args[2], *in.OutPtr)
		}
		if *in.FoulKind != in.Args[3] {
			t.Fatalf("record %d: foul_kind %d, want the fourth argument %d", i, *in.FoulKind, in.Args[3])
		}
		if *in.TeamFouls != in.Args[4] {
			t.Fatalf("record %d: team_fouls %d, want the fifth argument %d", i, *in.TeamFouls, in.Args[4])
		}
	}
	t.Logf("pinned %d capture records", len(c.Records))
}

// TestFoulCallTextBranches covers the branch order of foulCallText, including
// the two branches the pl-0023 capture does not exercise. It is not a parity
// pin.
func TestFoulCallTextBranches(t *testing.T) {
	cases := []struct {
		name                    string
		kind, fouls             int
		beforeShot, overTheBack bool
		want                    string
	}{
		{"other kind writes nothing", 1, 5, true, true, ""},
		{"over the back wins", 0, 2, true, true, "Over the back foul.\n"},
		{"before the shot", 0, 2, true, false, "Foul called before the shot.\n"},
		{"away from the ball", 0, 2, false, false, "Foul called away from the ball.\n"},
		{"limit line at exactly 5", 0, 5, false, false, "Foul called away from the ball.\nClippers now over the limit.\n"},
		{"no limit line past 5", 0, 6, true, false, "Foul called before the shot.\n"},
	}
	for _, tc := range cases {
		if got := foulCallText(tc.kind, tc.fouls, "Clippers", tc.beforeShot, tc.overTheBack); got != tc.want {
			t.Errorf("%s: got %q, want %q", tc.name, got, tc.want)
		}
	}
}

func TestPl0023DecodeRejectsMissingFields(t *testing.T) {
	const fullIn = `{"args":[1,2,2,0,1,3],"rand":[],"out_ptr":2,"foul_kind":0,"team_fouls":1,"before_shot":1,"over_the_back":0,"name":"Clippers"}`
	const fullOut = `{"ret":2,"text":"x\n"}`
	cases := []struct {
		name, in, out, wantErr string
	}{
		{"missing rand", `{"args":[1,2,2,0,1,3],"out_ptr":2,"foul_kind":0,"team_fouls":1,"before_shot":1,"over_the_back":0,"name":"Clippers"}`, fullOut, "rand"},
		{"nonempty rand", `{"args":[1,2,2,0,1,3],"rand":[7],"out_ptr":2,"foul_kind":0,"team_fouls":1,"before_shot":1,"over_the_back":0,"name":"Clippers"}`, fullOut, "rand"},
		{"short args", `{"args":[1,2,2],"rand":[],"out_ptr":2,"foul_kind":0,"team_fouls":1,"before_shot":1,"over_the_back":0,"name":"Clippers"}`, fullOut, "args"},
		{"missing name", `{"args":[1,2,2,0,1,3],"rand":[],"out_ptr":2,"foul_kind":0,"team_fouls":1,"before_shot":1,"over_the_back":0}`, fullOut, "name"},
		{"missing over_the_back", `{"args":[1,2,2,0,1,3],"rand":[],"out_ptr":2,"foul_kind":0,"team_fouls":1,"before_shot":1,"name":"Clippers"}`, fullOut, "over_the_back"},
		{"missing ret", fullIn, `{"text":"x\n"}`, "ret"},
		{"missing text", fullIn, `{"ret":2}`, "text"},
		{"bad in", `{"rand":"x"}`, fullOut, "decode in"},
		{"bad out", fullIn, `{"ret":"x"}`, "decode out"},
		{"well formed", fullIn, fullOut, ""},
		{"empty text is well formed", fullIn, `{"ret":2,"text":""}`, ""},
	}
	for _, tc := range cases {
		_, _, err := decodePl0023Record(json.RawMessage(tc.in), json.RawMessage(tc.out))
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
