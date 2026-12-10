package sim

import (
	"encoding/json"
	"fmt"
	"math"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
)

// pl0001Comp is one captured composite block, keyed by hex record offset.
type pl0001Comp struct {
	Ints map[string]int64   `json:"ints"`
	Dbls map[string]float64 `json:"dbls"`
}

// pl0001In is one capture input: the call's stack arguments, the source block
// and the raw draws.
type pl0001In struct {
	Args []int64    `json:"args"`
	Src  pl0001Comp `json:"src_comp"`
	Rand []int      `json:"rand"`
}

// pl0001Out is one capture output: the returned pointer and the dest block.
type pl0001Out struct {
	Ret  *int64     `json:"ret"`
	Dest pl0001Comp `json:"dest_comp"`
}

func pl0001Key(off int) string { return fmt.Sprintf("0x%x", off) }

// pl0001View is the 8-byte double view the capture reads at +0xD80: the +0xD80
// int in the low word and the +0xD84 word in the high word.
func pl0001View(c *playerComposites) uint64 {
	return uint64(c.w84)<<32 | uint64(uint32(c.ints[3]))
}

// pl0001CheckKeys fails unless the block holds exactly the captured key set, so
// a new key in a later capture cannot slip past the compare.
func pl0001CheckKeys(t *testing.T, i int, side string, c pl0001Comp) {
	t.Helper()
	if len(c.Ints) != len(compositeIntOffsets) || len(c.Dbls) != len(compositeDblOffsets)+2 {
		t.Fatalf("record %d: %s has %d ints and %d doubles, want %d and %d", i, side, len(c.Ints), len(c.Dbls), len(compositeIntOffsets), len(compositeDblOffsets)+2)
	}
	for _, off := range compositeIntOffsets {
		if _, ok := c.Ints[pl0001Key(off)]; !ok {
			t.Fatalf("record %d: %s lacks int %s", i, side, pl0001Key(off))
		}
	}
	for _, off := range append(compositeDblOffsets[:], 0xd80, 0xdf8) {
		if _, ok := c.Dbls[pl0001Key(off)]; !ok {
			t.Fatalf("record %d: %s lacks double %s", i, side, pl0001Key(off))
		}
	}
}

// TestTracePinnedPl0001CompositeCopy replays every capture record through
// copyPlayerComposites and asserts the dest block matches the capture bit for
// bit on every captured key.
//
// The capture reads +0xD80 twice: as the int, and as an 8-byte double whose high
// word is the +0xD84 word. The routine does not copy that word, so its value on
// the dest side is whatever the dest held before the call. The capture does not
// record the dest's earlier state. The test therefore seeds the dest's +0xD84
// word from the captured output's high word and fills every other dest field
// with junk. A port that copied the +0xD84 word too would fail on every record
// where the source and dest words differ, and the test requires such records.
func TestTracePinnedPl0001CompositeCopy(t *testing.T) {
	// One capture run, split over two files to stay under the 8 MiB file cap.
	var records []jsbtrace.Record
	for _, name := range []string{"pl-0001.jsonl", "pl-0001-part2.jsonl"} {
		c := jsbtrace.MustLoad(t, name)
		if c.Header.Function != "FUN_00405970" {
			t.Fatalf("%s: capture function = %q, want FUN_00405970", name, c.Header.Function)
		}
		if len(c.Records) == 0 {
			t.Fatalf("%s holds no records", name)
		}
		records = append(records, c.Records...)
	}
	w84Kept, nonZero := 0, 0
	for i, rec := range records {
		var in pl0001In
		var out pl0001Out
		if err := json.Unmarshal(rec.In, &in); err != nil {
			t.Fatalf("record %d: decode in: %v", i, err)
		}
		if err := json.Unmarshal(rec.Out, &out); err != nil {
			t.Fatalf("record %d: decode out: %v", i, err)
		}
		if len(in.Rand) != 0 {
			t.Fatalf("record %d: capture holds %d draws, the routine takes none", i, len(in.Rand))
		}
		if out.Ret == nil || len(in.Args) == 0 || *out.Ret != in.Args[0] {
			t.Fatalf("record %d: return %v is not the dest argument %v", i, out.Ret, in.Args)
		}
		pl0001CheckKeys(t, i, "src", in.Src)
		pl0001CheckKeys(t, i, "dest", out.Dest)

		var src playerComposites
		for j, off := range compositeIntOffsets {
			v := in.Src.Ints[pl0001Key(off)]
			if v < math.MinInt32 || v > math.MaxInt32 {
				t.Fatalf("record %d: src int %s = %d overflows int32", i, pl0001Key(off), v)
			}
			src.ints[j] = int32(v)
		}
		srcView := math.Float64bits(in.Src.Dbls["0xd80"])
		if uint32(srcView) != uint32(src.ints[3]) {
			t.Fatalf("record %d: src +0xD80 double view low word %d != int %d", i, uint32(srcView), src.ints[3])
		}
		src.w84 = uint32(srcView >> 32)
		for j, off := range compositeDblOffsets {
			src.dbls[j] = in.Src.Dbls[pl0001Key(off)]
			if src.dbls[j] != 0 {
				nonZero++
			}
		}
		src.wDF8 = math.Float64bits(in.Src.Dbls["0xdf8"])

		wantView := math.Float64bits(out.Dest.Dbls["0xd80"])
		dst := playerComposites{w84: uint32(wantView >> 32), wDF8: 0x5a5a5a5a5a5a5a5a}
		for j := range dst.ints {
			dst.ints[j] = -12345
		}
		for j := range dst.dbls {
			dst.dbls[j] = -987.25
		}
		if dst.w84 != src.w84 {
			w84Kept++
		}

		if got := copyPlayerComposites(&dst, &src); got != &dst {
			t.Fatalf("record %d: copyPlayerComposites returned %p, want the dest %p", i, got, &dst)
		}

		for j, off := range compositeIntOffsets {
			if want := out.Dest.Ints[pl0001Key(off)]; int64(dst.ints[j]) != want {
				t.Fatalf("record %d: dest int %s = %d, capture = %d", i, pl0001Key(off), dst.ints[j], want)
			}
		}
		for j, off := range compositeDblOffsets {
			want := out.Dest.Dbls[pl0001Key(off)]
			if math.Float64bits(dst.dbls[j]) != math.Float64bits(want) {
				t.Fatalf("record %d: dest double %s = %v, capture = %v", i, pl0001Key(off), dst.dbls[j], want)
			}
		}
		if got := pl0001View(&dst); got != wantView {
			t.Fatalf("record %d: dest +0xD80 view = %#x, capture = %#x", i, got, wantView)
		}
		if want := math.Float64bits(out.Dest.Dbls["0xdf8"]); dst.wDF8 != want {
			t.Fatalf("record %d: dest +0xDF8 = %#x, capture = %#x", i, dst.wDF8, want)
		}
	}
	// Without records where the dest kept a +0xD84 word that differs from the
	// source, a port that copied the word would also pass.
	if w84Kept == 0 {
		t.Error("capture never shows the dest keeping a +0xD84 word that differs from the source")
	}
	if nonZero == 0 {
		t.Error("capture never copies a non-zero double")
	}
	t.Logf("pinned %d capture records; %d kept a differing +0xD84 word", len(records), w84Kept)
}
