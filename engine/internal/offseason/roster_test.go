package offseason

import (
	"bytes"
	"fmt"
	"slices"
	"strings"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// player describes one built record. Zero fields stay 0 in the line.
type player struct {
	slot, pid, age, peak, team int
	name                       string
	stats                      [statCount]int // GP MIN FGM FGA FTM FTA 3GM 3GA ORB REB AST STL TO BLK PF
	groups                     [groupCount]int
	season                     [statCount]int // season line from byte 148
	talent, skill, intangibles int
	loyalty, exp, bird         int
	cy, total                  int
	salary                     [6]int
	confidence                 int
	pos                        string // blank means PG
}

func put(t *testing.T, rec record, off, width, v int) {
	t.Helper()
	if err := rec.set(off, width, v); err != nil {
		t.Fatal(err)
	}
}

func buildRecord(t *testing.T, p player) record {
	t.Helper()
	rec := record(strings.Repeat(" ", recordLen))
	put(t, rec, 0, 4, p.slot)
	copy(rec[offName:], fmt.Sprintf("%32s", p.name))
	for _, f := range checkedFields {
		for k := 0; k < f.count; k++ {
			put(t, rec, f.off+k*f.width, f.width, 0)
		}
	}
	for i := 0; i < 12; i++ {
		put(t, rec, offRatings+i*widthRating, widthRating, 50+i)
	}
	put(t, rec, offAge, widthAge, p.age)
	put(t, rec, offPid, widthPid, p.pid)
	put(t, rec, offPeak, widthStat, p.peak)
	put(t, rec, offTid, widthPair, p.team)
	put(t, rec, offTeam, widthPair, p.team)
	for i := range p.stats {
		put(t, rec, offStatLine+i*widthStat, widthStat, p.stats[i])
		put(t, rec, seasonGPOff+i*widthStat, widthStat, p.season[i])
	}
	for i, v := range p.groups {
		put(t, rec, offGroupRatings+i*widthPair, widthPair, v)
	}
	put(t, rec, offTalent, widthPair, p.talent)
	put(t, rec, offSkill, widthPair, p.skill)
	put(t, rec, offIntangibles, widthPair, p.intangibles)
	put(t, rec, offLoyalty, widthPair, p.loyalty)
	put(t, rec, offExp, widthPair, p.exp)
	put(t, rec, offBird, widthPair, p.bird)
	put(t, rec, offContractYear, widthPair, p.cy)
	put(t, rec, offTotalYears, widthPair, p.total)
	for i, v := range p.salary {
		put(t, rec, offSalary+i*widthStat, widthStat, v)
	}
	put(t, rec, offConfidence, widthConfidence, p.confidence)
	pos := p.pos
	if pos == "" {
		pos = "PG"
	}
	copy(rec[offPos:], fmt.Sprintf("%2s", pos))
	return rec
}

const (
	testHeader  = "IBL5 header"
	testTrailer = "23748"
)

// buildPLR makes a .plr with a short header, one 607-byte record per player,
// and a short trailer.
func buildPLR(t *testing.T, players ...player) []byte {
	t.Helper()
	lines := [][]byte{[]byte(testHeader)}
	for _, p := range players {
		lines = append(lines, buildRecord(t, p))
	}
	lines = append(lines, []byte(testTrailer), nil)
	return bytes.Join(lines, []byte("\r\n"))
}

func mustParse(t *testing.T, plr []byte) *roster {
	t.Helper()
	ro, err := parseRoster(plr)
	if err != nil {
		t.Fatal(err)
	}
	return ro
}

func buildRoster(t *testing.T, players ...player) *roster {
	t.Helper()
	return mustParse(t, buildPLR(t, players...))
}

func TestRosterRoundTripIdentity(t *testing.T) {
	plr := buildPLR(t, player{slot: 1, name: "A"}, player{slot: 2}, player{slot: 961, name: "C"})
	if got := mustParse(t, plr).bytes(); !bytes.Equal(got, plr) {
		t.Fatalf("round trip changed the file: %d bytes in, %d out", len(plr), len(got))
	}
}

// jsbRowsEnd is where 1601 rows of 607 bytes and their line endings stop: 975009.
const jsbRowsEnd = (maxSlot + 1) * (recordLen + 2)

// JSB's own save is the check here: its End Season kept these bytes of the old file.
func TestEndSeasonKeepsJSBTrailingBytes(t *testing.T) {
	jsb := readEndSeasonFixture(t, "post.plr")
	out, err := EndSeason(Files{PLR: readEndSeasonFixture(t, "pre.plr"), LGE: readEndSeasonFixture(t, "pre.lge")}, rng.New(1))
	if err != nil {
		t.Fatal(err)
	}
	if len(out.PLR) != len(jsb) || !bytes.Equal(out.PLR[jsbRowsEnd:], jsb[jsbRowsEnd:]) {
		t.Errorf("the engine saves %d bytes, JSB %d, or the bytes after slot %d differ", len(out.PLR), len(jsb), maxSlot)
	}
}

func TestRosterKeepsOldBytesAfterRows(t *testing.T) {
	for _, path := range []string{
		"testdata/endseason-probe.pre.plr.gz",
		"testdata/endseason-probe.post.plr.gz",
		"../../cmd/jsbreplay/testdata/offseason-end-season.pre.plr.gz",
		"../../cmd/jsbreplay/testdata/offseason-end-season.post.plr.gz",
		"../../cmd/jsbreplay/testdata/offseason-camp.pre.plr.gz",
	} {
		in := readGzip(t, path)
		got := mustParse(t, in).bytes()
		if len(got) != 998791 || !bytes.Equal(got[jsbRowsEnd:], in[jsbRowsEnd:]) {
			t.Errorf("%s: %d bytes come back, want 998791 with the old bytes after slot %d", path, len(got), maxSlot)
		}
	}
}

func TestRosterLongerRowsCoverOldBytes(t *testing.T) {
	in := readEndSeasonFixture(t, "post.plr")
	grow := func(plr []byte) []byte {
		ro := mustParse(t, plr)
		ro.lines[1444].data = append(bytes.Clone(ro.lines[1444].data), "99"...)
		return ro.bytes()
	}
	if got := grow(in); len(got) != len(in) || !bytes.Equal(got[jsbRowsEnd+2:], in[jsbRowsEnd+2:]) {
		t.Errorf("a longer row moved the old bytes: %d bytes out, %d in", len(got), len(in))
	}
	// The rows end past the old file, so none of it is left.
	if got := grow(in[:jsbRowsEnd+1]); len(got) != jsbRowsEnd+2 {
		t.Errorf("%d bytes, want the %d bytes of the rows alone", len(got), jsbRowsEnd+2)
	}
}

func TestParseRosterIgnoresLinesAfterLastSlot(t *testing.T) {
	post := readEndSeasonFixture(t, "post.plr")
	lastRow := post[jsbRowsEnd-recordLen-2 : jsbRowsEnd-2]
	for name, old := range map[string][]byte{"part of a row": bytes.Repeat([]byte("x"), 300), "a whole row": lastRow} {
		plr := slices.Concat(post[:jsbRowsEnd], old, []byte("\r\n"))
		ro, err := parseRoster(plr)
		if err != nil {
			t.Errorf("%s: %v", name, err)
			continue
		}
		if !bytes.Equal(ro.at(maxSlot), lastRow) || !bytes.Equal(ro.bytes(), plr) {
			t.Errorf("%s after slot %d changed the file", name, maxSlot)
		}
	}
}

func TestParseRosterRejectsShortLastSlot(t *testing.T) {
	post := readEndSeasonFixture(t, "post.plr")
	plr := slices.Concat(post[:jsbRowsEnd-recordLen-2], bytes.Repeat([]byte("x"), 300), []byte("\r\n"), post[jsbRowsEnd:])
	if _, err := parseRoster(plr); err == nil || !strings.Contains(err.Error(), "line 1601 is 300 bytes") {
		t.Errorf("err = %v, want the short row on line 1601", err)
	}
}

func TestRosterRejectsMalformedLine(t *testing.T) {
	cases := []struct {
		name string
		plr  string
		want string
	}{
		{"short record", testHeader + "\r\n" + strings.Repeat("x", 300), "line 2 is 300 bytes"},
		{"bad slot number", strings.Repeat("x", recordLen), "line 1 has no slot number"},
		{"repeated slot", string(buildPLR(t, player{slot: 3}, player{slot: 3})), "line 3 repeats slot 3"},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			_, err := parseRoster([]byte(c.plr))
			if err == nil || !strings.Contains(err.Error(), c.want) {
				t.Fatalf("err = %v, want it to hold %q", err, c.want)
			}
		})
	}
}

func TestRosterRejectsNonNumericField(t *testing.T) {
	plr := buildPLR(t, player{slot: 1, name: "A"})
	plr[len(testHeader)+2+offAge] = 'x'
	if _, err := parseRoster(plr); err == nil || !strings.Contains(err.Error(), "field at 36") {
		t.Fatalf("err = %v, want it to name the field at 36", err)
	}
}

func TestFieldSetKeepsPadding(t *testing.T) {
	cases := []struct {
		in    string
		width int
		v     int
		want  string
		fails bool
	}{
		{"0039", 4, 7, "0007", false},
		{"  39", 4, 7, "   7", false},
		{"0", 1, 5, "5", false},
		{"   1", 4, 12345, "   1", true},
	}
	for _, c := range cases {
		rec := record(c.in)
		err := rec.set(0, c.width, c.v)
		if (err != nil) != c.fails || string(rec) != c.want {
			t.Errorf("set(%d) on %q = %q, %v; want %q, error %v", c.v, c.in, string(rec), err, c.want, c.fails)
		}
	}
}
