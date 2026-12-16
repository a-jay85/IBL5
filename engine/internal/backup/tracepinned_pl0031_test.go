package backup

import (
	"encoding/json"
	"math"
	"strings"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
)

// pl0031BlockInputs is the part of a pl-0007 player record that DE8 reads:
// Confidence (+0x14), conditioning (+0x18), real-life MIN (+0x148) and BLK
// (+0x178).
type pl0031BlockInputs struct {
	Confidence, Conditioning, MIN, BLK int
}

// pl0031PlayerCapture is the pl-0007 capture the join reads. The 8567f51 copy
// logs both teams of seven games, 167 players, and every pl-0031 defender is
// among them. The later recapture logs three games and misses some.
const pl0031PlayerCapture = "pl-0007-8567f51.jsonl"

// pl0031BlockInputsByOrdinal joins the pl-0007 capture's player records by
// ordinal. Both captures come from the same league state, and the pl-0031
// records log no season line, so the block-rate inputs come from pl-0007. A
// player whose inputs differ between records fails the test.
func pl0031BlockInputsByOrdinal(t *testing.T) map[int]pl0031BlockInputs {
	t.Helper()
	c := jsbtrace.MustLoad(t, pl0031PlayerCapture)
	keys := []string{"i14", "i18", "i148", "i178"}
	got := map[int]pl0031BlockInputs{}
	for ri, rec := range c.Records {
		var in pl0007In
		if err := json.Unmarshal(rec.In, &in); err != nil {
			t.Fatalf("pl-0007 record %d: decode in: %v", ri, err)
		}
		for _, tm := range in.Teams {
			for _, p := range tm.Players {
				var v [4]int
				for i, k := range keys {
					x, ok := p.F[k]
					if !ok {
						t.Fatalf("pl-0007 record %d ordinal %d lacks %s; port blocked", ri, p.PID, k)
					}
					v[i] = int(x)
				}
				b := pl0031BlockInputs{Confidence: v[0], Conditioning: v[1], MIN: v[2], BLK: v[3]}
				if prev, seen := got[p.PID]; seen && prev != b {
					t.Fatalf("ordinal %d: pl-0007 block inputs %+v and %+v disagree", p.PID, prev, b)
				}
				got[p.PID] = b
			}
		}
	}
	return got
}

// TestTracePinnedPl0031DefenderBlockRate pins the live input of the defending
// lineup's block sum (FUN_004e3ba0, parity row pl-0031). For every pl-0031
// record and every defender, it builds the bundle player through
// toBundlePlayer from that defender's Confidence, conditioning, MIN and BLK,
// and asserts its DE8 equals the captured +0xDE8 bit for bit.
// TestTracePinnedPl0031BlockLineupSum (package sim) pins the sum over those
// values against each record's output.
func TestTracePinnedPl0031DefenderBlockRate(t *testing.T) {
	inputs := pl0031BlockInputsByOrdinal(t)
	c := jsbtrace.MustLoad(t, "pl-0031.jsonl")
	if len(c.Records) == 0 {
		t.Fatal("capture holds no records")
	}
	pinned, projected := 0, 0
	for ri, rec := range c.Records {
		var in struct {
			Lineup  []int                `json:"lineup"`
			Players []map[string]float64 `json:"players"`
		}
		if err := json.Unmarshal(rec.In, &in); err != nil {
			t.Fatalf("record %d: decode in: %v", ri, err)
		}
		if len(in.Lineup) != 5 || len(in.Players) != 5 {
			t.Fatalf("record %d: %d lineup slots and %d players, want 5 and 5; port blocked", ri, len(in.Lineup), len(in.Players))
		}
		for i, ord := range in.Lineup {
			want, ok := in.Players[i]["0xde8"]
			if !ok {
				t.Fatalf("record %d slot %d: capture player carries no 0xde8; port blocked", ri, i)
			}
			b, ok := inputs[ord]
			if !ok {
				t.Fatalf("record %d slot %d: ordinal %d has no pl-0007 record; port blocked", ri, i, ord)
			}
			p := PlrPlayer{Confidence: b.Confidence, Conditioning: b.Conditioning, RealLifeMIN: b.MIN, RealLifeBLK: b.BLK}
			got := toBundlePlayer(p, PlbSlot{}, 0, nonMatchedLeagueParams{}).DE8
			if math.Float64bits(got) != math.Float64bits(want) {
				t.Fatalf("record %d slot %d ordinal %d %+v: DE8 = %v, want %v", ri, i, ord, b, got, want)
			}
			if raw := float64(b.BLK) / float64(b.MIN) * 48.0; raw != want {
				projected++
			}
			pinned++
		}
	}
	// The raw BLK/MIN×48 the engine used before differs on many defenders. If
	// none differed, the capture could not tell the two apart.
	if projected == 0 {
		t.Fatal("no defender's DE8 differs from raw BLK/MIN×48; the capture does not pin the projection")
	}
	t.Logf("pinned %d defender block rates over %d records (%d differ from raw)", pinned, len(c.Records), projected)
}

// TestReadPlr_ConfidenceConditioning pins the .plr columns of Confidence
// (544, two wide) and conditioning (546, three wide) and carries them through
// toBundlePlayer into DE8.
func TestReadPlr_ConfidenceConditioning(t *testing.T) {
	buf := []byte(newPlrRecord(1, 100, 1, 25, "Center", "C", 70, 5, 5))
	plrField(buf, 56, itoaPad(2000, 4)) // RealLifeMIN
	plrField(buf, 104, itoaPad(259, 4)) // RealLifeBLK
	plrField(buf, 544, "09")            // Confidence
	plrField(buf, 546, "100")           // Conditioning
	plrField(buf, 549, "0")             // the next column, which must not read into conditioning
	parsed, err := ReadPlr(strings.NewReader(string(buf) + "\r\n"))
	if err != nil {
		t.Fatalf("ReadPlr: %v", err)
	}
	p := parsed[0]
	if p.Confidence != 9 || p.Conditioning != 100 {
		t.Fatalf("Confidence/Conditioning = %d/%d, want 9/100", p.Confidence, p.Conditioning)
	}
	// f = ((9+95)·0.01 + 100·0.01)·0.5 = 1.02; int(1.02×259) = 264.
	if got, want := toBundlePlayer(p, PlbSlot{}, 0, nonMatchedLeagueParams{}).DE8, 264.0/2000*48; got != want {
		t.Fatalf("DE8 = %v, want %v", got, want)
	}
}
