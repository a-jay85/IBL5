package sim

import (
	"encoding/json"
	"math"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// pl0011Locals is the selector's frame as the capture saw it at one
// FUN_005c6100 call. Tov44 is the ball handler's code-5 gate rating, an
// integer slot. Newer captures write it as a plain integer. Older captures
// read the slot as a double, which left the rating in its low 32 bits.
type pl0011Locals struct {
	W2pt   float64 `json:"w2pt_ac"`
	W3pt   float64 `json:"w3pt_8c"`
	AndOne float64 `json:"and1_e90"`
	Foul   float64 `json:"foul_e80"`
	Tov44  float64 `json:"tov_44"`
}

// pl0011Call is one FUN_005c6100 call inside the selector: its double argument
// split into two 32-bit stack words, and the frame at that moment.
type pl0011Call struct {
	A0     int64        `json:"a0"`
	A1     int64        `json:"a1"`
	Locals pl0011Locals `json:"locals"`
}

// gateRating returns the code-5 gate rating from Tov44 in either capture form.
// A whole number is the rating itself. Anything else is the old double read of
// the integer slot, whose low 32 bits hold the rating.
func (l pl0011Locals) gateRating() int {
	if l.Tov44 == math.Trunc(l.Tov44) {
		return int(l.Tov44)
	}
	return int(int32(uint32(math.Float64bits(l.Tov44))))
}

// arg rebuilds the call's double argument from its two stack words.
func (c pl0011Call) arg() float64 {
	return math.Float64frombits(uint64(uint32(c.A1))<<32 | uint64(uint32(c.A0)))
}

// pl0011In is one capture input: the raw draws in order, the putback flag
// (named forced_make by the capture tool), the shot-clock flag, the play type,
// the code-5 arming switch, and every FUN_005c6100 call the selector made.
type pl0011In struct {
	Rand       []int        `json:"rand"`
	Putback    int          `json:"forced_make"`
	ShotClock  int          `json:"shot_clock"`
	PlayType   int          `json:"play_type"`
	Eng171D0   int          `json:"eng_171d0"`
	ScaledRand []pl0011Call `json:"rd_calls"`
	// BandWeights is the four-weight band the selector rolled on, BandSum its
	// left-to-right sum, and BandIters the number of passes the selector made.
	BandWeights []float64 `json:"band_weights"`
	BandSum     float64   `json:"band_sum"`
	BandIters   int       `json:"band_iters"`
	ForcedFoul  int       `json:"forced_foul"`
}

// pl0011Out is one capture output: the path code the selector returned.
type pl0011Out struct {
	Ret int `json:"ret"`
}

// TestTracePinnedPl0011PlayOutcome replays every capture record through
// selectOutcome. The stream starts with the defensive lineup sum's draw and
// any bucket floor redraws, which the test takes itself. The selector must
// then take the rest of the stream exactly, logging each path roll under
// sim.selectOutcome and each fallback and gate roll under sim.randInt, and
// return the captured code at every record.
func TestTracePinnedPl0011PlayOutcome(t *testing.T) {
	c := jsbtrace.MustLoad(t, "pl-0011.jsonl")
	if len(c.Records) == 0 {
		t.Fatal("capture holds no records")
	}
	rets := map[int]int{}
	var putbackRetries, shotClockRetries, floorRedraws int
	for i, rec := range c.Records {
		requireKeys(t, i, "in", rec.In, "rand", "forced_make", "shot_clock", "play_type", "eng_171d0", "rd_calls",
			"band_weights", "band_sum", "band_iters", "forced_foul")
		requireKeys(t, i, "out", rec.Out, "ret")
		var in pl0011In
		var out pl0011Out
		if err := json.Unmarshal(rec.In, &in); err != nil {
			t.Fatalf("record %d: decode in: %v", i, err)
		}
		if err := json.Unmarshal(rec.Out, &out); err != nil {
			t.Fatalf("record %d: decode out: %v", i, err)
		}
		if in.Putback == 1 && in.ShotClock == 1 {
			t.Fatalf("record %d: putback and shot-clock flags both set; the caller never sends both", i)
		}

		// Split the calls into the leading floor redraws and the path rolls. A
		// path roll's argument is the sum of the four weights in its frame.
		var floors, rolls []pl0011Call
		for j, call := range in.ScaledRand {
			l := call.Locals
			switch a := call.arg(); {
			case a == l.W2pt+l.W3pt+l.AndOne+l.Foul:
				rolls = append(rolls, call)
			case len(rolls) == 0 && (a == andOneBucketFloor || a == foulFloor):
				floors = append(floors, call)
			default:
				t.Fatalf("record %d: call %d argument %v is neither a floor nor the weight sum", i, j, a)
			}
		}
		if len(rolls) == 0 {
			t.Fatalf("record %d: no path roll among %d calls", i, len(in.ScaledRand))
		}
		w := rolls[0].Locals
		for j, roll := range rolls {
			if roll.Locals != w {
				t.Fatalf("record %d: roll %d frame %+v differs from roll 0 frame %+v", i, j, roll.Locals, w)
			}
		}
		// The logged band must be the roll frame's four weights, its sum the
		// path roll's argument, and its pass count the number of path rolls.
		band := []float64{w.W2pt, w.W3pt, w.AndOne, w.Foul}
		if len(in.BandWeights) != len(band) {
			t.Fatalf("record %d: band_weights has %d entries, want %d", i, len(in.BandWeights), len(band))
		}
		for k := range band {
			if in.BandWeights[k] != band[k] {
				t.Fatalf("record %d: band_weights = %v, roll frame = %v", i, in.BandWeights, band)
			}
		}
		if sum := w.W2pt + w.W3pt + w.AndOne + w.Foul; in.BandSum != sum {
			t.Fatalf("record %d: band_sum = %v, roll frame sum = %v", i, in.BandSum, sum)
		}
		if in.BandIters != len(rolls) {
			t.Fatalf("record %d: band_iters = %d, path rolls = %d", i, in.BandIters, len(rolls))
		}
		if in.ForcedFoul != 0 && in.ForcedFoul != 1 {
			t.Fatalf("record %d: forced_foul = %d, want 0 or 1", i, in.ForcedFoul)
		}
		if want := 1 + len(floors) + 2*len(rolls) + 1; len(in.Rand) != want {
			t.Fatalf("record %d: %d raw draws, want %d (lineup sum, %d floors, 2 per pass for %d passes, gate)",
				i, len(in.Rand), want, len(floors), len(rolls))
		}

		r, err := rng.NewReplay(in.Rand)
		if err != nil {
			t.Fatalf("record %d: replay: %v", i, err)
		}
		r.Raw() // the defensive lineup sum's randInt draw, taken before the buckets
		for j, f := range floors {
			u := float64(r.Raw()) / float64(rng.RawMax+1)
			// The code-3 floor sits in the roll frame as drawn. The code-4 floor
			// does too, unless the shot-clock rescale grew it afterward.
			switch a := f.arg(); {
			case a == andOneBucketFloor && scaledDraw(u, andOneBucketFloor) != w.AndOne:
				t.Fatalf("record %d: floor %d gives %v, roll frame code-3 weight %v", i, j, scaledDraw(u, andOneBucketFloor), w.AndOne)
			case a == foulFloor && in.ShotClock == 0 && scaledDraw(u, foulFloor) != w.Foul:
				t.Fatalf("record %d: floor %d gives %v, roll frame code-4 weight %v", i, j, scaledDraw(u, foulFloor), w.Foul)
			}
		}
		floorRedraws += len(floors)

		// JSB's one caller never passes play kind 5 here, so production passes
		// noThree=false (rejectOutcome). A 5 in a new capture breaks that claim.
		if in.PlayType < 1 || in.PlayType > 3 {
			t.Fatalf("record %d: play kind %d reached the selector, want 1 to 3", i, in.PlayType)
		}

		sel := outcomeInputs{
			twoPtWeight:    w.W2pt,
			threePtWeight:  w.W3pt,
			foulWeight:     w.AndOne,
			turnoverWeight: w.Foul,
			overrideRating: w.gateRating(),
			overrideArmed:  in.Eng171D0 > 0,
		}
		// The roll frame already holds the shot-clock rescaled code-4 weight, so
		// the selector must not rescale it again.
		got := selectOutcome(sel, in.Putback == 1, in.ShotClock == 1, in.PlayType == 5, true, r)

		d := r.Draws()
		if len(d) != len(in.Rand) {
			t.Fatalf("record %d: took %d draws, capture holds %d", i, len(d), len(in.Rand))
		}
		lead := 1 + len(floors)
		for j := lead; j < len(d); j++ {
			want := "sim.randInt"
			if (j-lead)%2 == 0 && j < len(d)-1 {
				want = "sim.selectOutcome"
			}
			if d[j].Value != in.Rand[j] || d[j].API != "raw" || d[j].Caller != want {
				t.Fatalf("record %d: draw %d = %+v, want raw %d from %s", i, j, d[j], in.Rand[j], want)
			}
		}
		if int(got) != out.Ret {
			t.Fatalf("record %d: selectOutcome = %d, capture = %d", i, got, out.Ret)
		}
		rets[out.Ret]++
		if len(rolls) > 1 {
			if in.Putback == 1 {
				putbackRetries++
			}
			if in.ShotClock == 1 {
				shotClockRetries++
			}
		}
	}
	if got := DrawSites["sim.selectOutcome"]; got != "FUN_005c6100" {
		t.Errorf("DrawSites[sim.selectOutcome] = %q, want FUN_005c6100", got)
	}
	// The capture must reach every code and every retry kind, or an exact match
	// over the records proves less than it claims. Play type 5 never appears in
	// the capture, so its 3pt rejection stays unpinned.
	for code := int(outcome2pt); code <= int(outcomeOverride); code++ {
		if rets[code] == 0 {
			t.Errorf("capture never returns code %d; returns = %v", code, rets)
		}
	}
	if putbackRetries == 0 || shotClockRetries == 0 || floorRedraws == 0 {
		t.Errorf("putback retries %d, shot-clock retries %d, floor redraws %d; want each > 0",
			putbackRetries, shotClockRetries, floorRedraws)
	}
	t.Logf("pinned %d capture records; returns = %v, putback retries %d, shot-clock retries %d, floor redraws %d",
		len(c.Records), rets, putbackRetries, shotClockRetries, floorRedraws)
}
