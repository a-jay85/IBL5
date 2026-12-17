package main

import (
	"bytes"
	"slices"
	"strings"
	"testing"
)

// plrRecord builds a space-filled record and writes each value, space-padded on
// the right to the field width, into the named field.
func plrRecord(t *testing.T, values map[string]string) []byte {
	t.Helper()
	rec := bytes.Repeat([]byte(" "), plrRecordLen)
	set := 0
	for _, f := range plrFields {
		v, ok := values[f.Name]
		if !ok {
			continue
		}
		if len(v) > f.Width {
			t.Fatalf("value %q is wider than field %s (%d)", v, f.Name, f.Width)
		}
		copy(rec[f.Off:f.Off+f.Width], v)
		set++
	}
	if set != len(values) {
		t.Fatalf("set %d of %d fields; unknown name in %v", set, len(values), values)
	}
	return rec
}

func plrFile(recs ...[]byte) []byte {
	return append(bytes.Join(recs, []byte("\r\n")), '\r', '\n')
}

func checkPlrDiff(t *testing.T, jsb, eng []byte, want []plrDiffEntry) {
	t.Helper()
	got, err := diffPLR(jsb, eng)
	if err != nil {
		t.Fatalf("diffPLR: %v", err)
	}
	if !slices.Equal(got, want) {
		t.Errorf("diffPLR = %+v, want %+v", got, want)
	}
}

func TestPlrFieldsTileRecord(t *testing.T) {
	var covered [plrRecordLen]int
	names := make(map[string]bool)
	for _, f := range plrCompared() {
		if f.Width <= 0 {
			t.Fatalf("%s: width %d", f.Name, f.Width)
		}
		if f.Off < 0 || f.Off+f.Width > plrRecordLen {
			t.Fatalf("%s: range %d+%d is outside the record", f.Name, f.Off, f.Width)
		}
		if names[f.Name] {
			t.Errorf("duplicate name %s", f.Name)
		}
		names[f.Name] = true
		for i := f.Off; i < f.Off+f.Width; i++ {
			covered[i]++
		}
	}
	for i, n := range covered {
		if n != 1 {
			t.Errorf("byte %d covered %d times", i, n)
		}
	}
}

func TestDiffPLRReportsChangedField(t *testing.T) {
	jsb := plrRecord(t, map[string]string{"ordinal": "1", "pid": "1", "name": "Smith", "age": "25"})
	eng := plrRecord(t, map[string]string{"ordinal": "1", "pid": "1", "name": "Smith", "age": "26"})
	checkPlrDiff(t, plrFile(jsb), plrFile(eng), []plrDiffEntry{{PID: 1, Field: "age", JSB: "25", Engine: "26"}})
}

func TestDiffPLRIgnoresBytesAfterNUL(t *testing.T) {
	jsb := plrRecord(t, map[string]string{"ordinal": "1", "pid": "1", "name": "Smith\x00garbage"})
	eng := plrRecord(t, map[string]string{"ordinal": "1", "pid": "1", "name": "Smith\x00other"})
	checkPlrDiff(t, plrFile(jsb), plrFile(eng), []plrDiffEntry{})
}

func TestDiffPLRComparesParsedInts(t *testing.T) {
	rec := func(age string) []byte {
		return plrFile(plrRecord(t, map[string]string{"ordinal": "1", "pid": "1", "age": age}))
	}
	checkPlrDiff(t, rec(" 7"), rec("07"), []plrDiffEntry{})
	checkPlrDiff(t, rec("7"), rec("8"), []plrDiffEntry{{PID: 1, Field: "age", JSB: "7", Engine: "8"}})
}

func TestDiffPLRMissingAndAddedPlayers(t *testing.T) {
	rec := func(pid string) []byte {
		return plrRecord(t, map[string]string{"ordinal": pid, "pid": pid})
	}
	checkPlrDiff(t, plrFile(rec("1"), rec("2")), plrFile(rec("1"), rec("3")), []plrDiffEntry{
		{PID: 2, Field: "player", JSB: "present", Engine: "absent"},
		{PID: 3, Field: "player", JSB: "absent", Engine: "present"},
	})
}

func TestDiffPLRComparesBlankSlots(t *testing.T) {
	rec := func(age string) []byte {
		return plrFile(plrRecord(t, map[string]string{"ordinal": "1320", "pid": "0", "age": age}))
	}
	checkPlrDiff(t, rec("30"), rec("31"), []plrDiffEntry{{Slot: 1320, Field: "age", JSB: "30", Engine: "31"}})
}

// A real .plr ends with one long line that has no ordinal and no pid.
func TestDiffPLRSkipsTrailerLine(t *testing.T) {
	rec := func(age string) []byte {
		return plrFile(
			plrRecord(t, map[string]string{"ordinal": "0", "pid": "0", "age": age}),
			bytes.Repeat([]byte(" "), 23746),
		)
	}
	checkPlrDiff(t, rec("30"), rec("30"), []plrDiffEntry{})
	checkPlrDiff(t, rec("30"), rec("31"), []plrDiffEntry{{Field: "age", JSB: "30", Engine: "31"}})
}

func TestDiffPLRRefusesRepeatedRows(t *testing.T) {
	cases := []struct{ name, pid1, pid2, ord1, ord2, want string }{
		{"pid", "7", "7", "1", "2", "duplicate pid 7"},
		{"slot", "0", "0", "1320", "1320", "duplicate slot 1320"},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			first := plrRecord(t, map[string]string{"ordinal": c.ord1, "pid": c.pid1})
			second := plrRecord(t, map[string]string{"ordinal": c.ord2, "pid": c.pid2})
			good, bad := plrFile(first), plrFile(first, second)
			for side, files := range map[string][2][]byte{"jsb": {bad, good}, "engine": {good, bad}} {
				_, err := diffPLR(files[0], files[1])
				if err == nil || !strings.Contains(err.Error(), side+": plr: "+c.want) {
					t.Errorf("%s side: error %v does not name %q", side, err, c.want)
				}
			}
		})
	}
}

// wideRecord builds a slot row whose named column holds a number too long for it,
// which pushes every later column to the right.
func wideRecord(t *testing.T, values map[string]string, column, long string) []byte {
	t.Helper()
	rec := plrRecord(t, values)
	for _, f := range plrFields {
		if f.Name == column {
			return slices.Concat(rec[:f.Off], []byte(long), rec[f.Off+f.Width:])
		}
	}
	t.Fatalf("no column %s", column)
	return nil
}

// The long numbers are the ones real End Season and Camp files hold. Columns
// before and after the long one must still line up.
func TestDiffPLRComparesWideSlots(t *testing.T) {
	cases := []struct {
		name, column, long string
		width              int
	}{
		{"team_high_608", "seasonPlayoffHighPTS", "110", 608},
		{"turnover_608", "ratingTVR", "-740", 608},
		{"turnover_609", "ratingTVR", "-1270", 609},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			values := map[string]string{"ordinal": "841", "pid": "0", "age": "30", "ratingBLK": "  5", "ratingTD": " 1"}
			wide := wideRecord(t, values, c.column, c.long)
			if len(wide) != c.width {
				t.Fatalf("row is %d bytes, want %d", len(wide), c.width)
			}
			values[c.column] = "9"
			plain := plrRecord(t, values)
			checkPlrDiff(t, plrFile(wide), plrFile(wide), []plrDiffEntry{})
			checkPlrDiff(t, plrFile(wide), plrFile(plain), []plrDiffEntry{{Slot: 841, Field: c.column, JSB: c.long, Engine: "9"}})
			checkPlrDiff(t, plrFile(plain), plrFile(wide), []plrDiffEntry{{Slot: 841, Field: c.column, JSB: "9", Engine: c.long}})

			other := plrRecord(t, map[string]string{"ordinal": "1", "pid": "0"})
			checkPlrDiff(t, plrFile(other, wide), plrFile(other), []plrDiffEntry{{Slot: 841, Field: "row", JSB: "present", Engine: "absent"}})
		})
	}
}

// A wide row with no long number in a known column is compared whole.
func TestDiffPLRComparesUnreadableWideSlotWhole(t *testing.T) {
	plain := plrRecord(t, map[string]string{"ordinal": "841", "pid": "0"})
	wide := append(slices.Clone(plain), 'x')
	checkPlrDiff(t, plrFile(wide), plrFile(wide), []plrDiffEntry{})
	checkPlrDiff(t, plrFile(wide), plrFile(plain), []plrDiffEntry{{Slot: 841, Field: "row", JSB: string(wide), Engine: string(plain)}})
}

// longTeamRow builds a 608-byte row with no player. height and weight are the
// bytes JSB's loader reads at the 607-byte columns.
func longTeamRow(slot, height, weight string) []byte {
	row := bytes.Repeat([]byte(" "), plrRecordLen+1)
	copy(row, slot)
	copy(row[550:552], height)
	copy(row[552:555], weight)
	return row
}

func TestSplitLoadRolled(t *testing.T) {
	cases := []struct {
		name string
		pre  []byte
		diff plrDiffEntry
		left bool // left out of the compare
	}{
		{"height 0", longTeamRow("1442", "0-", "2 3"), plrDiffEntry{Slot: 1442, Field: "heightInches"}, true},
		{"weight 0", longTeamRow("1442", " 7", "  0"), plrDiffEntry{Slot: 1442, Field: "weight"}, true},
		{"last team row", longTeamRow("1504", " 0", "  0"), plrDiffEntry{Slot: 1504, Field: "weight"}, true},
		{"both read above 0", longTeamRow("1442", "07", "8 2"), plrDiffEntry{Slot: 1442, Field: "heightInches"}, false},
		{"normal width", longTeamRow("1442", " 0", "  0")[:plrRecordLen], plrDiffEntry{Slot: 1442, Field: "heightInches"}, false},
		{"another field", longTeamRow("1442", " 0", "  0"), plrDiffEntry{Slot: 1442, Field: "careerGP"}, false},
		{"whole row", longTeamRow("1442", " 0", "  0"), plrDiffEntry{Slot: 1442, Field: "row"}, false},
		{"another row", longTeamRow("1442", " 0", "  0"), plrDiffEntry{Slot: 1443, Field: "weight"}, false},
		{"player slot", longTeamRow("1440", " 0", "  0"), plrDiffEntry{Slot: 1440, Field: "weight"}, false},
		{"past the team rows", longTeamRow("1505", " 0", "  0"), plrDiffEntry{Slot: 1505, Field: "weight"}, false},
		{"player", longTeamRow("1442", " 0", "  0"), plrDiffEntry{PID: 9, Field: "weight"}, false},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			counted, left, err := splitLoadRolled(plrFile(c.pre), []plrDiffEntry{c.diff})
			if err != nil {
				t.Fatal(err)
			}
			if (len(left) == 1) != c.left || len(counted)+len(left) != 1 {
				t.Errorf("counted %v, left out %v, want left out %t", counted, left, c.left)
			}
		})
	}
}

func TestSplitJunkRatings(t *testing.T) {
	junk := plrDiffEntry{Slot: 841, Field: "ratingTVR", JSB: "-1270", Engine: "99"}
	with := func(change func(*plrDiffEntry)) plrDiffEntry {
		d := junk
		change(&d)
		return d
	}
	cases := []struct {
		name string
		diff plrDiffEntry
		left bool // left out of the compare
	}{
		{"first slot", junk, true},
		{"last slot, other number", with(func(d *plrDiffEntry) { d.Slot, d.JSB = 960, "-740" }), true},
		{"last team's slot", with(func(d *plrDiffEntry) { d.Slot = 840 }), false},
		{"first free agent slot", with(func(d *plrDiffEntry) { d.Slot = 961 }), false},
		{"player", with(func(d *plrDiffEntry) { d.PID, d.Slot = 9, 0 }), false},
		{"player with a slot", with(func(d *plrDiffEntry) { d.PID = 9 }), false},
		{"another field", with(func(d *plrDiffEntry) { d.Field = "ratingFTA" }), false},
		{"another JSB value", with(func(d *plrDiffEntry) { d.JSB = "45" }), false},
		{"another engine value", with(func(d *plrDiffEntry) { d.Engine = "98" }), false},
		{"whole row", with(func(d *plrDiffEntry) { d.Field = "row" }), false},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			counted, left := splitJunkRatings([]plrDiffEntry{c.diff})
			if (len(left) == 1) != c.left || len(counted)+len(left) != 1 {
				t.Errorf("counted %v, left out %v, want left out %t", counted, left, c.left)
			}
		})
	}
}
