package sim

import (
	"encoding/json"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// pl0025PickCaller is the capture's caller id for the half-court ball-handler pick.
const pl0025PickCaller = 5118752

type pl0025TeamIn struct {
	Caller int     `json:"caller"`
	Param  float64 `json:"param"`
	Rand   []int   `json:"rand"`
}

// pl0025TeamOut is one capture output: the scaled draw.
type pl0025TeamOut struct {
	Value float64 `json:"value"`
}

// TestTracePinnedPl0025OpeningTeam holds every capture record to scaledDraw,
// then drives simGame with the capture's first two ball-handler pick draws to
// pin which team the tip index hands the first possession to.
func TestTracePinnedPl0025OpeningTeam(t *testing.T) {
	c := jsbtrace.MustLoad(t, "pl-0025.jsonl")
	if len(c.Records) == 0 {
		t.Fatal("capture holds no records")
	}
	var picks []pl0025TeamIn
	var pickAt []int
	for i, rec := range c.Records {
		var in pl0025TeamIn
		var out pl0025TeamOut
		if err := json.Unmarshal(rec.In, &in); err != nil {
			t.Fatalf("record %d: decode in: %v", i, err)
		}
		if err := json.Unmarshal(rec.Out, &out); err != nil {
			t.Fatalf("record %d: decode out: %v", i, err)
		}
		r, err := rng.NewReplay(in.Rand)
		if err != nil {
			t.Fatalf("record %d: replay: %v", i, err)
		}
		if len(in.Rand) != 1 {
			t.Fatalf("record %d: want 1 raw draw in the input, got %d", i, len(in.Rand))
		}
		if got := r.Raw(); got != in.Rand[0] {
			t.Fatalf("record %d: raw draw %d, input rand %d", i, got, in.Rand[0])
		}
		rv, err := rng.NewReplay(in.Rand)
		if err != nil {
			t.Fatalf("record %d: replay: %v", i, err)
		}
		if got := scaledDraw(rv.Float64(), in.Param); got != out.Value {
			t.Fatalf("record %d: scaledDraw = %v, capture value = %v", i, got, out.Value)
		}
		if got := pl0025Scaled(pl0025In{Param: in.Param, Rand: in.Rand}); got != out.Value {
			t.Fatalf("record %d: scaled raw draw = %v, capture value = %v", i, got, out.Value)
		}
		if in.Caller == pl0025PickCaller && len(picks) < 2 {
			picks, pickAt = append(picks, in), append(pickAt, i)
		}
	}
	// The first two picks belong to the two teams, so their scales differ;
	// the drive below uses only their raw values.
	if len(picks) != 2 {
		t.Fatalf("capture must hold two picks, got records %v", pickAt)
	}

	const visitorID, homeID = 7, 3
	// Home players never pass the break roll and visitor players always do, so
	// the sixth draw shows which team holds the first possession.
	b := richBundle()
	for i := range b.Players {
		b.Players[i].TransOff = 0
		if b.Players[i].TeamID == visitorID {
			b.Players[i].TransOff = transitionTriggerDenom
		}
	}
	g := bundle.Game{HomeTeamID: homeID, VisitorTeamID: visitorID, Date: "1988-11-04", GameType: bundle.GameTypeRegular}

	for _, tc := range []struct {
		name   string
		tipRaw int
		sixth  string
	}{
		{"tip_two_gives_home_the_ball", (rng.RawMax + 1) / 2, "sim.selectBallHandlerJSB"},
		{"tip_one_gives_visitor_the_ball", 0, "sim.randInt"},
	} {
		t.Run(tc.name, func(t *testing.T) {
			// tip, game-start pick, coin, slot, roll, first possession.
			r, err := rng.NewReplay([]int{tc.tipRaw, picks[0].Rand[0], 0, 0, 0, picks[1].Rand[0]})
			if err != nil {
				t.Fatalf("replay: %v", err)
			}
			// The helper fails the test unless the replay ran out.
			_ = drawsUntilExhausted(t, func() { simGame(b, g, r) })
			d := r.Draws()
			assertDrawCallers(t, d, []string{
				"sim.randInt", "sim.selectBallHandlerJSB",
				"sim.randInt", "sim.randInt", "sim.randInt", tc.sixth,
			})
			if d[1].Value != picks[0].Rand[0] || d[5].Value != picks[1].Rand[0] {
				t.Fatalf("pick draws used %d and %d, capture rand %d and %d", d[1].Value, d[5].Value, picks[0].Rand[0], picks[1].Rand[0])
			}
		})
	}
}
