package offseason

import (
	"archive/zip"
	"bytes"
	"io"
	"os"
	"strconv"
	"strings"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// The archive tests read real league saves that are not in git. Each variable
// names one zip, and an unset or empty one skips the test.
const (
	envPre      = "OFFSEASON_ES_PRE_ZIP"
	envPost     = "OFFSEASON_ES_POST_ZIP"
	envInSeason = "OFFSEASON_INSEASON_ZIP"
)

func zipEnv(t *testing.T, name string) string {
	t.Helper()
	p := os.Getenv(name)
	if p == "" { // zipEnv skip
		t.Skipf("%s is not set", name)
	}
	return p
}

// zipFile reads the first file in the zip whose name ends in ext.
func zipFile(t *testing.T, path, ext string) []byte {
	t.Helper()
	zr, err := zip.OpenReader(path)
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = zr.Close() }()
	for _, f := range zr.File {
		if !strings.HasSuffix(strings.ToLower(f.Name), ext) {
			continue
		}
		rc, err := f.Open()
		if err != nil {
			t.Fatal(err)
		}
		defer func() { _ = rc.Close() }()
		data, err := io.ReadAll(rc)
		if err != nil {
			t.Fatal(err)
		}
		return data
	}
	t.Fatalf("%s holds no %s file", path, ext)
	return nil
}

func TestArchiveRosterRoundTrip(t *testing.T) {
	plr := zipFile(t, zipEnv(t, envPre), ".plr")
	ro := mustParse(t, plr)
	// Parsing re-reads each row that is one byte longer than a record. Every other
	// row comes back as it was, and so does the old file past the end of the rows.
	saved := ro.bytes()
	in, out := bytes.Split(plr, []byte("\r\n")), bytes.Split(saved, []byte("\r\n"))
	if len(in) <= maxSlot || len(out) <= maxSlot {
		t.Fatalf("%d lines in and %d out, want more than %d", len(in), len(out), maxSlot)
	}
	end := 0
	for i, l := range in[:maxSlot+1] {
		end += len(out[i]) + 2
		if len(l) == recordLen+1 {
			if len(out[i]) != recordLen {
				t.Errorf("line %d is %d bytes after the re-read, want %d", i+1, len(out[i]), recordLen)
			}
		} else if !bytes.Equal(out[i], l) {
			t.Errorf("line %d changed on an untouched round trip", i+1)
		}
	}
	if len(saved) != len(plr) || !bytes.Equal(saved[end:], plr[end:]) {
		t.Errorf("%d bytes in and %d out, or the bytes after the rows changed", len(plr), len(saved))
	}
	parsed := bytes.Clone(ro.bytes())
	for slot := range ro.slot {
		rec := ro.at(slot)
		if rec == nil {
			continue
		}
		for _, f := range checkedFields {
			for k := 0; k < f.count; k++ {
				off := f.off + k*f.width
				before := string(rec[off : off+f.width])
				put(t, rec, off, f.width, rec.num(off, f.width))
				if after := string(rec[off : off+f.width]); after != before {
					t.Errorf("slot %d field %d went from %q to %q", slot, off, before, after)
				}
			}
		}
	}
	if !bytes.Equal(ro.bytes(), parsed) {
		t.Error("the real .plr changed after each field was read and written back")
	}
}

// longSlots returns the slots whose saved row is one byte longer than a record.
func longSlots(t *testing.T, plr []byte) map[int]bool {
	t.Helper()
	slots := map[int]bool{}
	for _, l := range bytes.Split(plr, []byte("\r\n")) {
		if len(l) != recordLen+1 {
			continue
		}
		slot, err := record(l).get(0, offName)
		if err != nil {
			t.Fatal(err)
		}
		slots[slot] = true
	}
	return slots
}

// endSeasonMask lists the bytes that draws, or the Finals games played between
// the two saves, set.
var endSeasonMask = [][2]int{{52, 127}, {132, 143}, {210, 267}, {291, 321}, {355, 436}, {438, 511}, {550, 554}}

func masked(off int) bool {
	for _, m := range endSeasonMask {
		if off >= m[0] && off <= m[1] {
			return true
		}
	}
	return false
}

func TestArchiveEndSeason(t *testing.T) {
	pre, post := zipEnv(t, envPre), zipEnv(t, envPost)
	in := Files{PLR: zipFile(t, pre, ".plr"), LGE: zipFile(t, pre, ".lge")}
	out, err := EndSeason(in, rng.New(1))
	if err != nil {
		t.Fatal(err)
	}
	if !bytes.Equal(out.LGE, zipFile(t, post, ".lge")) {
		t.Error("the .lge differs from the real one")
	}
	before, got, want := mustParse(t, in.PLR), mustParse(t, out.PLR), mustParse(t, zipFile(t, post, ".plr"))
	// JSB's post save still holds some team rows at the long width. parseRoster
	// would re-read those a second time, so they are no oracle for the output.
	stillLong := longSlots(t, zipFile(t, post, ".plr"))
	for slot := range stillLong {
		if slot <= lastPlayerSlot {
			t.Errorf("slot %d: a player row is long in the post save", slot)
		}
	}
	players, career, renamed := 0, 0, 0
	for slot := 0; slot <= maxSlot; slot++ {
		b, g, w := before.at(slot), got.at(slot), want.at(slot)
		if (g == nil) != (w == nil) {
			t.Errorf("slot %d: has a record %v, want %v", slot, g != nil, w != nil)
		}
		if g == nil || w == nil || stillLong[slot] {
			continue
		}
		// Three names differ between the saves. End Season writes no names, so
		// those edits came from outside it.
		nameEdited := !bytes.Equal(b[offName:offAge], w[offName:offAge])
		if nameEdited {
			renamed++
		}
		for off := range g {
			if masked(off) || (nameEdited && off >= offName && off < offAge) {
				continue
			}
			if g[off] != w[off] {
				t.Errorf("slot %d byte %d is %q, want %q", slot, off, g[off], w[off])
			}
		}
		if !b.named() || slot > lastPlayerSlot {
			continue
		}
		players++
		if g.num(offAge, widthAge) != b.num(offAge, widthAge)+1 {
			t.Errorf("slot %d did not age by 1", slot)
		}
		if bytes.Equal(g[offCareerGP:512], w[offCareerGP:512]) {
			career++
		}
	}
	if players != 657 || career != 657 || renamed != 3 {
		t.Errorf("%d players, %d with the real career totals, %d renamed; want 657, 657 and 3", players, career, renamed)
	}
}

func TestArchiveEngMatchesLeagueEng(t *testing.T) {
	want := map[string]int{
		"2ga": ibl5Eng.twoGA, "fta": ibl5Eng.fta, "3ga": ibl5Eng.threeGA, "orb": ibl5Eng.orb, "drb": ibl5Eng.drb,
		"ast": ibl5Eng.ast, "stl": ibl5Eng.stl, "to": ibl5Eng.to, "blk": ibl5Eng.blk,
	}
	seen := 0
	for _, l := range strings.Split(string(zipFile(t, zipEnv(t, envPre), ".eng")), "\r\n") {
		name, value, ok := strings.Cut(l, ",")
		if !ok {
			continue
		}
		got, err := strconv.Atoi(strings.TrimSpace(value))
		if err != nil {
			t.Fatal(err)
		}
		if w, known := want[name]; !known || w != got {
			t.Errorf("%s is %d in the save and %d here", name, got, w)
		}
		seen++
	}
	if seen != len(want) {
		t.Errorf("read %d values from the .eng file, want %d", seen, len(want))
	}
}

func TestArchiveAvgMatchesLeagueAvg(t *testing.T) {
	fields := strings.Fields(string(zipFile(t, zipEnv(t, envPre), ".avg")))
	a := ibl5Avg
	// Keys are positions in the file, counted from 0.
	for i, want := range map[int]float64{
		1: a.mpg, 5: a.fga, 6: a.fgPct, 8: a.threeGA, 9: a.threePct, 11: a.fta, 12: a.ftPct,
		13: a.orb, 14: a.drb, 15: a.ast, 16: a.stl, 17: a.to, 18: a.blk, 19: a.pf,
	} {
		got, err := strconv.ParseFloat(fields[i], 64)
		if err != nil {
			t.Fatal(err)
		}
		if got != want {
			t.Errorf("value %d is %v in the save and %v here", i, got, want)
		}
	}
}

func TestArchiveCalcRatings0607_34(t *testing.T) {
	ro := mustParse(t, zipFile(t, zipEnv(t, envInSeason), ".plr"))
	players, exact := 0, 0
	for slot := 1; slot <= lastPlayerSlot; slot++ {
		rec := record(bytes.Clone(ro.at(slot)))
		if !rec.named() {
			continue
		}
		players++
		saved := rec.ratings()
		calcRatings(rec)
		if rec.ratings() == saved {
			exact++
		}
	}
	// The other four hold ratings their stat lines do not give, such as 52 for 82.
	if players != 657 || exact < 653 {
		t.Errorf("%d of %d players match all 12 ratings, want at least 653 of 657", exact, players)
	}
}

func TestArchiveCamp(t *testing.T) {
	out, err := EndSeason(Files{PLR: zipFile(t, zipEnv(t, envPre), ".plr"), LGE: zipFile(t, zipEnv(t, envPre), ".lge")}, rng.New(1))
	if err != nil {
		t.Fatal(err)
	}
	if len(out.RET) != retFileLen {
		t.Fatalf("End Season gave a %d-byte IBL5.ret, want %d", len(out.RET), retFileLen)
	}
	after, err := Camp(out, rng.New(2))
	if err != nil {
		t.Fatalf("Camp on a real save after End Season: %v", err)
	}
	// The real saves made after a camp look like this, but for one player whose
	// saved groups are older.
	ro := mustParse(t, after.PLR)
	for slot := 1; slot <= maxSlot; slot++ {
		rec := ro.at(slot)
		if !rec.named() {
			continue
		}
		if digits := strings.Trim(string(rec[337:365]), " 0"); digits != "" {
			t.Errorf("slot %d keeps %q from last season in bytes 337-364", slot, rec[337:365])
		}
		for i, src := range savedGroupOrder {
			if s, g := rec.num(offSavedGroups+i*widthPair, widthPair), rec.num(offGroupRatings+src*widthPair, widthPair); s != g {
				t.Errorf("slot %d saved group %d is %d, want %d", slot, i, s, g)
			}
		}
	}
}
