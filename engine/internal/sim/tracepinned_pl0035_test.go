package sim

import (
	"encoding/json"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
)

// pl0035State is the game state the pl-0035 hook logs on entry and on exit of
// the substitution sweep.
type pl0035State struct {
	Period  int    `json:"period"`
	Clock   int    `json:"clock"`
	Score1  int    `json:"score1"`
	Score2  int    `json:"score2"`
	Garbage int    `json:"garbage"`
	Autosub [2]int `json:"autosub"`
}

type pl0035In struct {
	Rand  []int       `json:"rand"`
	State pl0035State `json:"state"`
}

type pl0035Out struct {
	State pl0035State `json:"state"`
}

// pl0035MinDraws is the sweep's draw floor when both teams sub automatically:
// two teams, five slots each, five candidate rolls per slot. The draws above
// the floor depend on player fields the capture does not hold, so the test
// pins only the floor.
const pl0035MinDraws = 2 * 5 * 5

// TestTracePinnedPl0035BlowoutFlag replays every capture record through
// blowoutFlag and asserts the exit flag with exact equality. It also pins the
// fields the sweep leaves alone (period, clock, both scores, the auto-sub
// flags) and the draw floor. The lineup choice is not pinned: the capture
// holds none of the player fields it reads.
func TestTracePinnedPl0035BlowoutFlag(t *testing.T) {
	c := jsbtrace.MustLoad(t, "pl-0035.jsonl")
	if len(c.Records) == 0 {
		t.Fatal("capture holds no records")
	}
	flips := 0
	for i, rec := range c.Records {
		var in pl0035In
		var out pl0035Out
		if err := json.Unmarshal(rec.In, &in); err != nil {
			t.Fatalf("record %d: decode in: %v", i, err)
		}
		if err := json.Unmarshal(rec.Out, &out); err != nil {
			t.Fatalf("record %d: decode out: %v", i, err)
		}
		s, o := in.State, out.State

		if s.Garbage != 0 && s.Garbage != 1 {
			t.Fatalf("record %d: entry flag %d is not 0 or 1", i, s.Garbage)
		}
		got := blowoutFlag(s.Period, s.Clock, s.Score1, s.Score2, s.Garbage == 1)
		want := o.Garbage == 1
		if o.Garbage != 0 && o.Garbage != 1 {
			t.Fatalf("record %d: exit flag %d is not 0 or 1", i, o.Garbage)
		}
		if got != want {
			t.Fatalf("record %d (period %d, clock %d, score %d-%d, entry flag %d): blowoutFlag = %v, capture exit flag = %d",
				i, s.Period, s.Clock, s.Score1, s.Score2, s.Garbage, got, o.Garbage)
		}
		if s.Garbage == 0 && o.Garbage == 1 {
			flips++
		}

		if o.Period != s.Period || o.Clock != s.Clock || o.Score1 != s.Score1 || o.Score2 != s.Score2 {
			t.Fatalf("record %d: sweep changed period/clock/score: in %d/%d/%d-%d, out %d/%d/%d-%d",
				i, s.Period, s.Clock, s.Score1, s.Score2, o.Period, o.Clock, o.Score1, o.Score2)
		}
		if o.Autosub != s.Autosub {
			t.Fatalf("record %d: sweep changed the auto-sub flags: in %v, out %v", i, s.Autosub, o.Autosub)
		}
		if s.Autosub == [2]int{1, 1} && len(in.Rand) < pl0035MinDraws {
			t.Fatalf("record %d: %d draws, want at least %d with both teams on auto-sub", i, len(in.Rand), pl0035MinDraws)
		}
	}
	if flips == 0 {
		t.Fatal("no record turns the flag on; the capture no longer exercises the rule")
	}
}

// TestBlowoutFlagBranches covers the branches the capture never reaches: the
// periods 1 to 3 margin, the period 4 boundary, overtime and the sticky flag.
func TestBlowoutFlagBranches(t *testing.T) {
	cases := []struct {
		name                          string
		period, clock, score1, score2 int
		prior, want                   bool
	}{
		{"early margin 48 holds", 2, 300, 100, 52, false, false},
		{"early margin 49 sets", 2, 300, 52, 101, false, true},
		{"period 3 margin 49 sets", 3, 10, 120, 71, false, true},
		{"q4 full clock needs above 38", 4, 720, 100, 62, false, false},
		{"q4 full clock 39 sets", 4, 720, 101, 62, false, true},
		{"q4 partial minute rounds down", 4, 119, 80, 64, false, false},
		{"q4 one minute left 17 sets", 4, 119, 80, 63, false, true},
		{"q4 last minute 15 sets", 4, 59, 80, 65, false, true},
		{"q4 last minute 14 holds", 4, 59, 80, 66, false, false},
		{"overtime never sets", 5, 100, 140, 80, false, false},
		{"sticky in overtime", 5, 300, 100, 100, true, true},
		{"sticky early", 1, 700, 2, 2, true, true},
	}
	for _, tc := range cases {
		if got := blowoutFlag(tc.period, tc.clock, tc.score1, tc.score2, tc.prior); got != tc.want {
			t.Errorf("%s: blowoutFlag(%d, %d, %d, %d, %v) = %v, want %v",
				tc.name, tc.period, tc.clock, tc.score1, tc.score2, tc.prior, got, tc.want)
		}
	}
}

func TestGameElapsedSeconds(t *testing.T) {
	cases := []struct{ period, clock, want int }{
		{1, 720, 0},
		{4, 0, 2880},
		{5, 300, 2880},
		{6, 100, 3380},
	}
	for _, tc := range cases {
		if got := gameElapsedSeconds(tc.period, tc.clock); got != tc.want {
			t.Errorf("gameElapsedSeconds(%d, %d) = %d, want %d", tc.period, tc.clock, got, tc.want)
		}
	}
}
