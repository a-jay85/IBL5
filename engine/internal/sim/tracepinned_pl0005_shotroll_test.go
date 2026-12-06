package sim

import (
	"encoding/json"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// pl0005ShotIn is one capture input with the shot fields: the bound, the raw
// draw, the caller's return address, the make value, the fatigue factor, the
// shooter's base stamina (dfc), the shooter, and the frame words, whose second
// word is the shooter's shot-variety span.
type pl0005ShotIn struct {
	Caller     int     `json:"caller"`
	Max        int     `json:"max"`
	Rand       []int   `json:"rand"`
	ShotValue  *int    `json:"shot_value"`
	Fatigue    float64 `json:"fatigue"`
	DFC        int     `json:"dfc"`
	ShooterPID int     `json:"shooter_pid"`
	FrameWords []int   `json:"frame_words"`
}

const (
	// pl0005CallerShotRoll is the return address of the field-goal make roll.
	// Every capture record that carries shot_value has it.
	pl0005CallerShotRoll = 5120453
	// pl0005CallerMissPath is the return address of the first rand_int on the
	// missed-shot path. Only a missed field goal reaches it straight after the
	// make roll; a made shot runs its and-one or 3-point foul roll first.
	pl0005CallerMissPath = 5125339
)

// TestTracePinnedPl0005ShotRoll replays every capture record. Every record's
// one raw draw must give randInt(in.max) == out.ret. Every shot record must
// carry a fatigue factor equal to fatigueFactor(in.dfc). Its roll, replayed
// through shotDecision on a fresh shot-variety row at the captured make value,
// span, and stamina, must give the verdict JSB reached:
//
//   - A shot record followed by another make roll from the same shooter at the
//     same make value is a shot-variety redraw. Its verdict does not count.
//   - Otherwise the attempt missed exactly when the next record is the first
//     rand_int on the missed-shot path.
//
// A fresh row holds no used bucket, so shotDecision draws once and the
// consistency rating cannot change the verdict.
func TestTracePinnedPl0005ShotRoll(t *testing.T) {
	c := jsbtrace.MustLoad(t, "pl-0005.jsonl")
	if len(c.Records) == 0 {
		t.Fatal("capture holds no records")
	}
	ins := make([]pl0005ShotIn, len(c.Records))
	for i, rec := range c.Records {
		requireKeys(t, i, "in", rec.In, "caller", "max", "rand")
		requireKeys(t, i, "out", rec.Out, "ret")
		var out pl0005Out
		if err := json.Unmarshal(rec.In, &ins[i]); err != nil {
			t.Fatalf("record %d: decode in: %v", i, err)
		}
		if err := json.Unmarshal(rec.Out, &out); err != nil {
			t.Fatalf("record %d: decode out: %v", i, err)
		}
		in := ins[i]
		if len(in.Rand) != 1 {
			t.Fatalf("record %d: want 1 raw draw in the input, got %d", i, len(in.Rand))
		}
		r, err := rng.NewReplay(in.Rand)
		if err != nil {
			t.Fatalf("record %d: replay: %v", i, err)
		}
		if got := randInt(r, in.Max); got != out.Ret {
			t.Fatalf("record %d: randInt(%d) = %d, capture ret = %d", i, in.Max, got, out.Ret)
		}
		if d := r.Draws(); len(d) != 1 || d[0].API != "raw" || d[0].Value != in.Rand[0] {
			t.Fatalf("record %d: draws %+v, want one raw draw equal to in.rand[0] = %d", i, d, in.Rand[0])
		}
		if (in.ShotValue != nil) != (in.Caller == pl0005CallerShotRoll) {
			t.Fatalf("record %d: caller %d with shot_value present %v; only the make roll carries it", i, in.Caller, in.ShotValue != nil)
		}
		if in.ShotValue != nil {
			requireKeys(t, i, "in", rec.In, "shot_value", "fatigue", "dfc", "shooter_pid", "frame_words")
		}
	}

	made, missed, redraws := 0, 0, 0
	for i, in := range ins {
		if in.ShotValue == nil {
			continue
		}
		if in.Max != 1000 {
			t.Fatalf("record %d: make roll bound %d, want 1000", i, in.Max)
		}
		if len(in.FrameWords) < 2 || in.FrameWords[0] != *in.ShotValue {
			t.Fatalf("record %d: frame_words %v, want [shot_value %d, span, ...]", i, in.FrameWords, *in.ShotValue)
		}
		if got := fatigueFactor(in.DFC); got != in.Fatigue {
			t.Fatalf("record %d: fatigueFactor(%d) = %v, capture fatigue = %v", i, in.DFC, got, in.Fatigue)
		}
		if i+1 >= len(ins) {
			continue // no next record shows JSB's verdict
		}
		next := ins[i+1]
		if next.Caller == pl0005CallerShotRoll && next.ShotValue != nil &&
			next.ShooterPID == in.ShooterPID && *next.ShotValue == *in.ShotValue {
			redraws++
			continue
		}
		jsbMade := next.Caller != pl0005CallerMissPath
		r, err := rng.NewReplay(in.Rand)
		if err != nil {
			t.Fatalf("record %d: replay: %v", i, err)
		}
		var row shotVarietyRow
		got := shotDecision(*in.ShotValue, in.FrameWords[1], 2, in.DFC, &row, r)
		if got != jsbMade {
			t.Fatalf("record %d: shooter %d make value %d roll %d: shotDecision made = %v, JSB made = %v",
				i, in.ShooterPID, *in.ShotValue, randIntOf(in.Rand[0], 1000), got, jsbMade)
		}
		if d := r.Draws(); len(d) != 1 || d[0].Value != in.Rand[0] || d[0].Caller != "sim.randInt" {
			t.Fatalf("record %d: draws %+v, want one raw draw %d from sim.randInt", i, d, in.Rand[0])
		}
		if got {
			made++
		} else {
			missed++
		}
	}
	if made == 0 || missed == 0 || redraws == 0 {
		t.Fatalf("capture covers made=%d missed=%d redraws=%d, want all three", made, missed, redraws)
	}
}

// randIntOf is randInt on a single raw value, for failure messages.
func randIntOf(raw, bound int) int {
	r, err := rng.NewReplay([]int{raw})
	if err != nil {
		return -1
	}
	return randInt(r, bound)
}
