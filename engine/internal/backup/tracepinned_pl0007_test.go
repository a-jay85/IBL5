package backup

import (
	"encoding/json"
	"fmt"
	"math"
	"sort"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// pl0007Player is one player record in a capture input. f maps a record
// offset key ("i14" is the int at +0x14) to its value.
type pl0007Player struct {
	PID int                `json:"pid"`
	F   map[string]float64 `json:"f"`
}

type pl0007Team struct {
	Team    int            `json:"team"`
	Players []pl0007Player `json:"players"`
}

// pl0007In is one capture input: the stack arguments, the raw draws logged
// over the call, and the two teams' player records.
type pl0007In struct {
	Args  []int        `json:"args"`
	Rand  []int        `json:"rand"`
	Teams []pl0007Team `json:"teams"`
}

// pl0007OutPlayer is one player in a capture output. c maps "d" plus a record
// offset to the 8 bytes there, read as a double. A key that covers two int32
// fields carries them packed: the low word is the field at the key's offset.
type pl0007OutPlayer struct {
	PID int                `json:"pid"`
	C   map[string]float64 `json:"c"`
}

type pl0007Out struct {
	Ret       *int              `json:"ret"`
	ReadError *string           `json:"read_error"`
	Players   []pl0007OutPlayer `json:"players"`
}

// pl0007Unpinned lists every output half the capture cannot pin, with the
// reason. The pl-0007 note in engine/docs/jsb-trace-capture.md carries the
// same list. A key ending in ".hi" is the high int32 of a packed pair.
var pl0007Unpinned = map[string]string{
	"dd40":    "carried from the earlier record; the capture input holds no prior block",
	"dd48":    "carried from the earlier record; the capture input holds no prior block",
	"dd50":    "carried from the earlier record; the capture input holds no prior block",
	"dd58":    "needs dc_minutes (+0xD3C) and the two coach-name strings; the capture input holds neither",
	"dd60.hi": "d64 needs d90, which needs the league foul table",
	"dd68.hi": "carried from the earlier record; the capture input holds no prior block",
	"dd70":    "needs the league foul table (league PF/48, TOV/48, FTA/48)",
	"dd78":    "needs the league foul table",
	"dd80.hi": "carried from the earlier record; the capture input holds no prior block",
	"dd90":    "needs the league foul table; second-pass shrink not ported",
	"dd98":    "written by the unported second pass; needs the league foul table",
	"ddb0":    "second-pass shrink not ported; its factor needs the league foul table",
	"dde0":    "second-pass shrink not ported; its factor needs the league foul table",
	"ddf8.lo": "df8 needs the season length and the engine mode flag",
	"de00":    "snapshot of d78, which needs the league foul table",
	"de08":    "snapshot of d90, which needs the league foul table",
}

func pl0007Line(f map[string]float64) (seasonLine, error) {
	keys := []string{"i14", "i18", "i144", "i148", "i14c", "i150", "i154", "i158", "i15c", "i160", "i164", "i168", "i16c", "i170", "i174", "i178", "i17c"}
	v := make([]int, len(keys))
	for i, k := range keys {
		x, ok := f[k]
		if !ok {
			return seasonLine{}, fmt.Errorf("player record lacks %s; port blocked", k)
		}
		v[i] = int(x)
	}
	return seasonLine{
		Confidence: v[0], Conditioning: v[1], GP: v[2], MIN: v[3],
		FGM: v[4], FGA: v[5], FTM: v[6], FTA: v[7], TGM: v[8], TGA: v[9],
		ORB: v[10], REB: v[11], AST: v[12], STL: v[13], TOV: v[14], BLK: v[15], PF: v[16],
	}, nil
}

// pl0007Pinned returns the port's value for every output half the capture
// pins, as raw bits keyed like pl0007Unpinned.
func pl0007Pinned(c seasonComposites) map[string]uint64 {
	f := math.Float64bits
	i := func(v int32) uint64 { return uint64(uint32(v)) }
	return map[string]uint64{
		"dd60.lo": i(c.D60),
		"dd68.lo": i(c.D68),
		"dd80.lo": i(c.D80),
		"dd88":    f(c.D88),
		"dda0":    f(c.DA0),
		"dda8":    f(c.DA8),
		"ddb8":    f(c.DB8),
		"ddc0":    f(c.DC0),
		"ddc8":    f(c.DC8),
		"ddd0":    f(c.DD0),
		"ddd8":    f(c.DD8),
		"dde8":    f(c.DE8),
		"ddf0":    f(c.DF0),
		"ddf8.hi": i(c.DFC),
		"de10":    f(c.E10),
		"de18":    f(c.E18),
		"de20":    f(c.E20),
	}
}

// pl0007Halves splits each captured key into the halves the test compares:
// the four packed int pairs into .lo and .hi, every other key whole.
func pl0007Halves(c map[string]float64) map[string]uint64 {
	out := make(map[string]uint64, len(c)+4)
	for k, v := range c {
		b := math.Float64bits(v)
		switch k {
		case "dd60", "dd68", "dd80", "ddf8":
			out[k+".lo"] = b & 0xffffffff
			out[k+".hi"] = b >> 32
		default:
			out[k] = b
		}
	}
	return out
}

// TestTracePinnedPl0007SeasonComposites replays every capture record through
// seasonCompositesFor, the first-pass port of FUN_004cfa50, and asserts bit
// equality on every output field the capture input determines. Every other
// output half must sit in pl0007Unpinned with its reason, so a new capture key
// fails the test until someone accounts for it.
//
// FUN_004cfa50 calls no rand wrapper. The test still replays the captured
// draws and asserts the port consumes none of them.
func TestTracePinnedPl0007SeasonComposites(t *testing.T) {
	c := jsbtrace.MustLoad(t, "pl-0007.jsonl")
	if len(c.Records) == 0 {
		t.Fatal("capture holds no records")
	}
	pinned := 0
	for ri, rec := range c.Records {
		var in pl0007In
		var out pl0007Out
		if err := json.Unmarshal(rec.In, &in); err != nil {
			t.Fatalf("record %d: decode in: %v", ri, err)
		}
		if err := json.Unmarshal(rec.Out, &out); err != nil {
			t.Fatalf("record %d: decode out: %v", ri, err)
		}
		if len(out.Players) == 0 {
			t.Fatalf("record %d: capture out carries no players; port blocked", ri)
		}
		r, err := rng.NewReplay(in.Rand)
		if err != nil {
			t.Fatalf("record %d: replay: %v", ri, err)
		}

		lines := map[int]seasonLine{}
		for _, tm := range in.Teams {
			for _, p := range tm.Players {
				l, err := pl0007Line(p.F)
				if err != nil {
					t.Fatalf("record %d pid %d: %v", ri, p.PID, err)
				}
				lines[p.PID] = l
			}
		}

		for _, op := range out.Players {
			l, ok := lines[op.PID]
			if !ok {
				t.Fatalf("record %d: out pid %d has no input record", ri, op.PID)
			}
			got := pl0007Pinned(seasonCompositesFor(seasonComposites{}, l, compositeLeague{}))
			want := pl0007Halves(op.C)
			keys := make([]string, 0, len(want))
			for k := range want {
				keys = append(keys, k)
			}
			sort.Strings(keys)
			for _, k := range keys {
				g, isPinned := got[k]
				if !isPinned {
					if _, known := pl0007Unpinned[k]; !known {
						t.Fatalf("record %d pid %d: out key %s is neither pinned nor listed as unpinned", ri, op.PID, k)
					}
					continue
				}
				if g != want[k] {
					t.Fatalf("record %d pid %d: %s bits %#x, capture %#x", ri, op.PID, k, g, want[k])
				}
				pinned++
			}
			for k := range got {
				if _, ok := want[k]; !ok {
					t.Fatalf("record %d pid %d: capture out lacks pinned key %s; port blocked", ri, op.PID, k)
				}
			}
		}
		if d := r.Draws(); len(d) != 0 {
			t.Fatalf("record %d: port took %d draws, want 0", ri, len(d))
		}
	}
	t.Logf("pinned %d field values over %d capture records", pinned, len(c.Records))
}
