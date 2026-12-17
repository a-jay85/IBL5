package offseason

import (
	"bytes"
	"strconv"
	"strings"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/plrlayout"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

func TestCAtoiLikeC(t *testing.T) {
	cases := []struct {
		in   string
		want int
	}{
		{"0-", 0}, {"2 3", 2}, {"06", 6}, {" 7 ", 7}, {"-", 0}, {"   ", 0},
		{"-1", -1}, {"+5", 5}, {"- 1", 0},
	}
	for _, c := range cases {
		if got := cAtoi([]byte(c.in)); got != c.want {
			t.Errorf("cAtoi(%q) = %d, want %d", c.in, got, c.want)
		}
	}
}

// loadRollSlots lists the 608-byte rows of the recorded pre file whose
// 607-column read gives a height or weight of 0. JSB rolls both while it
// opens the file, so the recording cannot show the values.
var loadRollSlots = map[int]bool{
	1442: true, 1443: true, 1445: true, 1446: true, 1448: true, 1449: true, 1450: true, 1453: true,
	1459: true, 1461: true, 1462: true, 1464: true, 1466: true, 1467: true, 1468: true,
}

// teamRowNumber reads a number column of a saved row. A blank column reads 0.
// It uses strconv so the check does not lean on cAtoi.
func teamRowNumber(t *testing.T, rec []byte, off, width int) int {
	t.Helper()
	text := strings.TrimSpace(string(rec[off : off+width]))
	if text == "" {
		return 0
	}
	n, err := strconv.Atoi(text)
	if err != nil {
		t.Fatalf("column at %d: %v", off, err)
	}
	return n
}

func TestRereadAt607MatchesJSBSave(t *testing.T) {
	pre := readEndSeasonFixture(t, "pre.plr")
	out, err := EndSeason(Files{PLR: pre, LGE: readEndSeasonFixture(t, "pre.lge")}, rng.New(1))
	if err != nil {
		t.Fatal(err)
	}
	got, err := parseRoster(out.PLR)
	if err != nil {
		t.Fatal(err)
	}
	want := loadEndSeasonFixtureRoster(t, "post")
	compared := 0
	for _, line := range bytes.Split(pre, []byte("\r\n")) {
		if len(line) != recordLen+1 {
			continue
		}
		slot, err := record(line).get(0, offName)
		if err != nil {
			t.Fatal(err)
		}
		gotRow, wantRow := got.at(slot), want.at(slot)
		if gotRow == nil || wantRow == nil {
			t.Fatalf("slot %d is not indexed", slot)
		}
		compared++
		isNumber := make([]bool, recordLen)
		for _, f := range plrlayout.Fields {
			if f.Kind != plrlayout.KindInt {
				continue
			}
			for i := f.Off; i < f.Off+f.Width; i++ {
				isNumber[i] = true
			}
			if loadRollSlots[slot] && (f.Off == offHeight || f.Off == offWeight) {
				continue
			}
			g, w := teamRowNumber(t, gotRow, f.Off, f.Width), teamRowNumber(t, wantRow, f.Off, f.Width)
			if g != w {
				t.Errorf("slot %d column %s = %d, want %d", slot, f.Name, g, w)
			}
			if gb, wb := gotRow[f.Off:f.Off+f.Width], wantRow[f.Off:f.Off+f.Width]; !bytes.Equal(gb, wb) {
				t.Errorf("slot %d column %s bytes = %q, want %q", slot, f.Name, gb, wb)
			}
		}
		for i := range isNumber {
			if !isNumber[i] && gotRow[i] != wantRow[i] {
				t.Errorf("slot %d byte %d = %q, want %q", slot, i, gotRow[i], wantRow[i])
				break
			}
		}
		reread, err := rereadAt607(line)
		if err != nil {
			t.Fatal(err)
		}
		height := teamRowNumber(t, reread, offHeight, offWeight-offHeight)
		weight := teamRowNumber(t, reread, offWeight, widthWeight)
		if zero := height == 0 || weight == 0; zero != loadRollSlots[slot] {
			t.Errorf("slot %d height %d weight %d, roll list says %v", slot, height, weight, loadRollSlots[slot])
		}
	}
	if compared != 16 {
		t.Fatalf("compared %d long rows, want 16", compared)
	}
}

// A post-Camp empty slot is long because of a -740 rating at 585. Bytes
// 544-549 sit ahead of it, so they must not move.
func TestRereadAt607KeepsBytesAheadOfLateOverflow(t *testing.T) {
	base := []byte(loadEndSeasonFixtureRoster(t, "pre").at(1444))
	copy(base[355:358], " 0 ")
	copy(base[544:556], "071000782000")
	row := append(append(bytes.Clone(base[:585]), "-740"...), base[588:]...)
	out, err := rereadAt607(row)
	if err != nil {
		t.Fatal(err)
	}
	for _, off := range []int{544, 546, 548} {
		got, want := teamRowNumber(t, out, off, widthPair), teamRowNumber(t, base, off, widthPair)
		if got != want {
			t.Errorf("column at %d = %d, want %d", off, got, want)
		}
	}
}

func TestParseRosterIndexesLongTeamRow(t *testing.T) {
	pre := readEndSeasonFixture(t, "pre.plr")
	ro, err := parseRoster(pre)
	if err != nil {
		t.Fatal(err)
	}
	if got := len(ro.at(1442)); got != recordLen {
		t.Errorf("slot 1442 is %d bytes, want %d", got, recordLen)
	}
	for i, l := range bytes.Split(ro.bytes(), []byte("\r\n")) {
		if len(l) == recordLen+1 {
			t.Errorf("line %d is still %d bytes", i+1, len(l))
		}
	}

	// Negative path: a row two bytes long is left alone.
	orig := []byte(loadEndSeasonFixtureRoster(t, "pre").at(1444))
	if bytes.Count(pre, orig) != 1 {
		t.Fatalf("slot 1444 line appears %d times in the fixture, want 1", bytes.Count(pre, orig))
	}
	long := append(bytes.Clone(orig), '9', '9')
	ro, err = parseRoster(bytes.Replace(pre, orig, long, 1))
	if err != nil {
		t.Fatal(err)
	}
	if ro.at(1444) != nil {
		t.Errorf("a %d-byte row is indexed at slot 1444", len(long))
	}
	if !bytes.Contains(ro.bytes(), append(bytes.Clone(long), '\r', '\n')) {
		t.Errorf("the %d-byte row did not round-trip unchanged", len(long))
	}
}
