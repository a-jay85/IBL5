package sim

import (
	"encoding/json"
	"errors"
	"fmt"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// pl0040In is one capture input: the routine's stack arguments, its raw draws
// in draw order, the attempt's per-mille make value, the shooter's slot, and
// the shooter's live current energy. Args index 2 is the make value and
// index 3 the slot. FTPStruct is the make value as stored on the player, and
// EnergyCeiling the shooter's energy cap. The port reads neither: the make
// value equals FTPStruct on every record, and with the fatigue capped at 1.0
// no positive energy shows the ceiling at work.
type pl0040In struct {
	Args          []int `json:"args"`
	Rand          []int `json:"rand"`
	FTPValue      *int  `json:"ftp_value"`
	FTPStruct     *int  `json:"ftp_struct"`
	Slot          *int  `json:"slot"`
	Energy        *int  `json:"energy"`
	EnergyCeiling *int  `json:"energy_ceiling"`
}

// pl0040Out is one capture output. Made is the make flag. Only the low byte of
// Ret carries it; the upper bytes are leftover register bits.
type pl0040Out struct {
	Ret  *int `json:"ret"`
	Made *int `json:"made"`
}

// pl0040Record is one decoded record in the form the port and the asserts use.
type pl0040Record struct {
	rand     []int
	ftpValue int
	energy   int
	made     bool
}

// decodePl0040Record decodes one record and fails loudly when a field the
// port reads or the test asserts is missing or inconsistent.
func decodePl0040Record(inRaw, outRaw json.RawMessage) (pl0040Record, error) {
	var in pl0040In
	var out pl0040Out
	var rec pl0040Record
	if err := json.Unmarshal(inRaw, &in); err != nil {
		return rec, fmt.Errorf("decode in: %w", err)
	}
	if err := json.Unmarshal(outRaw, &out); err != nil {
		return rec, fmt.Errorf("decode out: %w", err)
	}
	switch {
	case len(in.Rand) != 1:
		return rec, fmt.Errorf("capture in carries %d rand draws, want 1; port blocked", len(in.Rand))
	case len(in.Args) < 4:
		return rec, fmt.Errorf("capture in carries %d args, want at least 4; port blocked", len(in.Args))
	case in.FTPValue == nil:
		return rec, errors.New("capture in carries no ftp_value; port blocked")
	case *in.FTPValue != stackInt(in.Args[2]):
		return rec, fmt.Errorf("capture ftp_value %d differs from args[2] %d", *in.FTPValue, in.Args[2])
	case in.FTPStruct == nil:
		return rec, errors.New("capture in carries no ftp_struct; port blocked")
	case *in.FTPStruct != *in.FTPValue:
		return rec, fmt.Errorf("capture ftp_struct %d differs from ftp_value %d", *in.FTPStruct, *in.FTPValue)
	case in.EnergyCeiling == nil:
		return rec, errors.New("capture in carries no energy_ceiling; port blocked")
	case in.Slot == nil:
		return rec, errors.New("capture in carries no slot; port blocked")
	case *in.Slot != stackInt(in.Args[3]):
		return rec, fmt.Errorf("capture slot %d differs from args[3] %d", *in.Slot, in.Args[3])
	case in.Energy == nil:
		return rec, errors.New("capture in carries no energy; port blocked")
	case out.Made == nil:
		return rec, errors.New("capture out carries no made; port blocked")
	case *out.Made != 0 && *out.Made != 1:
		return rec, fmt.Errorf("capture made %d is not a make flag", *out.Made)
	case out.Ret == nil:
		return rec, errors.New("capture out carries no ret; port blocked")
	case *out.Ret&0xFF != *out.Made:
		return rec, fmt.Errorf("capture ret low byte %d differs from made %d", *out.Ret&0xFF, *out.Made)
	}
	rec.rand = in.Rand
	rec.ftpValue = *in.FTPValue
	rec.energy = *in.Energy
	rec.made = *out.Made == 1
	return rec, nil
}

// TestTracePinnedPl0040FreeThrowMade replays every capture record through
// freeThrowMade. Per record it asserts the port takes exactly the one captured
// raw draw, logged by sim.randInt, and returns the captured make flag. The
// capture's make value is already per-mille, so it goes in as is. The capture
// must hold both makes and misses so a one-sided port cannot pass. It must
// also hold a negative-energy record whose outcome flips when energy is
// floored at 0, so a port that floors energy, as fatigueFactor does, fails.
func TestTracePinnedPl0040FreeThrowMade(t *testing.T) {
	c := jsbtrace.MustLoad(t, "pl-0040.jsonl")
	if len(c.Records) == 0 {
		t.Fatal("capture holds no records")
	}
	makes, misses, floorFlips := 0, 0, 0
	for i, raw := range c.Records {
		rec, err := decodePl0040Record(raw.In, raw.Out)
		if err != nil {
			t.Fatalf("record %d: %v", i, err)
		}
		r, err := rng.NewReplay(rec.rand)
		if err != nil {
			t.Fatalf("record %d: replay: %v", i, err)
		}
		made := freeThrowMade(float64(rec.ftpValue), rec.energy, r)

		d := r.Draws()
		if len(d) != len(rec.rand) {
			t.Fatalf("record %d: took %d draws, capture holds %d", i, len(d), len(rec.rand))
		}
		for j := range d {
			if d[j].Value != rec.rand[j] || d[j].API != "raw" || d[j].Caller != "sim.randInt" {
				t.Fatalf("record %d: draw %d = %+v, want raw %d from sim.randInt", i, j, d[j], rec.rand[j])
			}
		}
		if made != rec.made {
			t.Fatalf("record %d: made %v, capture %v", i, made, rec.made)
		}
		if rec.energy < 0 {
			floored, err := rng.NewReplay(rec.rand)
			if err != nil {
				t.Fatalf("record %d: replay: %v", i, err)
			}
			if rollMake(float64(rec.ftpValue), fatigueFactor(rec.energy), floored) != rec.made {
				floorFlips++
			}
		}
		if made {
			makes++
		} else {
			misses++
		}
	}
	if makes == 0 || misses == 0 {
		t.Fatalf("capture holds %d makes and %d misses, want both", makes, misses)
	}
	if floorFlips == 0 {
		t.Fatal("capture holds no negative-energy record that flooring energy at 0 would flip")
	}
	t.Logf("pinned %d capture records (%d makes, %d misses, %d flipped by an energy floor)",
		len(c.Records), makes, misses, floorFlips)
}
