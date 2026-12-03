package sim

import (
	"encoding/json"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
)

// pl0035In holds the entry fields the test reads from a pl-0035 record: the
// draw stream, the game clock and score, the blowout flag and the two auto-sub
// flags.
type pl0035In struct {
	Rand     []int `json:"rand"`
	Period   int   `json:"period_4c20"`
	Clock    int   `json:"clock_4c24"`
	Score1   int   `json:"score1_4c2c"`
	Score2   int   `json:"score2_4c30"`
	Garbage  int   `json:"garbage_3401"`
	Autosub1 int   `json:"autosub_18b50"`
	Autosub2 int   `json:"autosub_18b54"`
}

// pl0035Out holds the exit blowout flag.
type pl0035Out struct {
	Garbage int `json:"garbage_3401"`
}

// pl0035MinDraws is the sweep's draw floor when both teams sub automatically:
// two teams, five slots each, five candidate rolls per slot. The draws above
// the floor depend on player fields the capture does not hold, so the test
// pins only the floor.
const pl0035MinDraws = 2 * 5 * 5

// pl0035MidGameMinDraws is the floor outside the windows where a slot can keep
// its period starter or take its backup without a further roll: every slot
// then takes a sixth draw.
const pl0035MidGameMinDraws = 2 * 5 * 6

// pl0035MidGame reports whether elapsed game seconds fall outside both the
// starter windows (the first 240 seconds, and 1380 to 1680) and the backup
// windows (1200 to 1440, and 2580 on).
func pl0035MidGame(elapsed int) bool {
	if elapsed < 240 || (elapsed > 1379 && elapsed < 1681) {
		return false
	}
	return (elapsed < 1200 || elapsed > 1440) && elapsed < 2580
}

// TestTracePinnedPl0035BlowoutFlag replays every capture record through
// blowoutFlag and asserts the exit flag with exact equality. It also pins the
// draw floors: 50 on every record with both teams on auto-sub, and 60 in the
// mid-game window. The lineup choice is not pinned: the capture holds none of
// the candidate list or per-player fields it reads.
func TestTracePinnedPl0035BlowoutFlag(t *testing.T) {
	c := jsbtrace.MustLoad(t, "pl-0035.jsonl")
	if len(c.Records) == 0 {
		t.Fatal("capture holds no records")
	}
	midGame := 0
	for i, rec := range c.Records {
		var in pl0035In
		var out pl0035Out
		if err := json.Unmarshal(rec.In, &in); err != nil {
			t.Fatalf("record %d: decode in: %v", i, err)
		}
		if err := json.Unmarshal(rec.Out, &out); err != nil {
			t.Fatalf("record %d: decode out: %v", i, err)
		}
		if in.Period < 1 {
			t.Fatalf("record %d: period %d; the capture lost the period field", i, in.Period)
		}
		if in.Garbage != 0 && in.Garbage != 1 {
			t.Fatalf("record %d: entry flag %d is not 0 or 1", i, in.Garbage)
		}
		if out.Garbage != 0 && out.Garbage != 1 {
			t.Fatalf("record %d: exit flag %d is not 0 or 1", i, out.Garbage)
		}
		got := blowoutFlag(in.Period, in.Clock, in.Score1, in.Score2, in.Garbage == 1)
		if want := out.Garbage == 1; got != want {
			t.Fatalf("record %d (period %d, clock %d, score %d-%d, entry flag %d): blowoutFlag = %v, capture exit flag = %d",
				i, in.Period, in.Clock, in.Score1, in.Score2, in.Garbage, got, out.Garbage)
		}

		if in.Autosub1 != 1 || in.Autosub2 != 1 {
			continue
		}
		if len(in.Rand) < pl0035MinDraws {
			t.Fatalf("record %d: %d draws, want at least %d with both teams on auto-sub", i, len(in.Rand), pl0035MinDraws)
		}
		if pl0035MidGame(gameElapsedSeconds(in.Period, in.Clock)) {
			midGame++
			if len(in.Rand) < pl0035MidGameMinDraws {
				t.Fatalf("record %d (period %d, clock %d): %d draws, want at least %d in the mid-game window",
					i, in.Period, in.Clock, len(in.Rand), pl0035MidGameMinDraws)
			}
		}
	}
	if midGame == 0 {
		t.Fatal("no record falls in the mid-game window; the capture no longer exercises the sixth draw")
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

func TestPl0035MidGameWindow(t *testing.T) {
	cases := []struct {
		elapsed int
		want    bool
	}{
		{0, false}, {239, false}, {240, true}, {1199, true}, {1200, false},
		{1440, false}, {1441, false}, {1680, false}, {1681, true}, {2579, true}, {2580, false},
	}
	for _, tc := range cases {
		if got := pl0035MidGame(tc.elapsed); got != tc.want {
			t.Errorf("pl0035MidGame(%d) = %v, want %v", tc.elapsed, got, tc.want)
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
