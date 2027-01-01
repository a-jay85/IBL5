package offseason

import (
	"bytes"
	"encoding/json"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
)

// pl0052NameSite names the one capture site these tests assert.
const pl0052NameSite = "name_check"

// pl0052Fields is the part of a name_check record the tests read. The same two
// keys sit in the record's in and out.
type pl0052Fields struct {
	Slot    *int `json:"slot"`
	Compare *int `json:"name_compare"`
}

// pl0052Check is one name_check record: the slot and compare JSB read, and the
// pair it ended with.
type pl0052Check struct{ in, out nameCheck }

// pl0052Checks returns the capture's name_check records in order. The port takes
// no random source, so a draw at any site would put it out of step with JSB.
// This fails on one. It reads nothing from the out of the other sites.
func pl0052Checks(t *testing.T) []pl0052Check {
	t.Helper()
	decode := func(i int, raw json.RawMessage) nameCheck {
		var f pl0052Fields
		if err := json.Unmarshal(raw, &f); err != nil {
			t.Fatalf("record %d: %v", i, err)
		}
		if f.Slot == nil || f.Compare == nil {
			t.Fatalf("record %d: no slot or name_compare", i)
		}
		return nameCheck{slot: *f.Slot, compare: *f.Compare}
	}
	var checks []pl0052Check
	for i, rec := range jsbtrace.MustLoad(t, "pl-0052.jsonl").Records {
		var in struct {
			Site string `json:"site"`
			Rand []int  `json:"rand"`
		}
		if err := json.Unmarshal(rec.In, &in); err != nil {
			t.Fatalf("record %d: decode in: %v", i, err)
		}
		if in.Rand == nil || len(in.Rand) != 0 {
			t.Fatalf("record %d at %s: rand = %v, want an empty list", i, in.Site, in.Rand)
		}
		if in.Site == pl0052NameSite {
			checks = append(checks, pl0052Check{in: decode(i, rec.In), out: decode(i, rec.Out)})
		}
	}
	if len(checks) == 0 {
		t.Fatal("capture holds no name_check records")
	}
	return checks
}

// comparePl0052 asserts that the port made the same checks as JSB, in the same
// order, with none left over on either side.
func comparePl0052(t *testing.T, got []nameCheck, checks []pl0052Check) {
	t.Helper()
	if len(got) != len(checks) {
		t.Errorf("port made %d name checks, capture holds %d", len(got), len(checks))
	}
	for i := 0; i < min(len(got), len(checks)); i++ {
		if got[i] != checks[i].out {
			t.Errorf("check %d = %+v, capture %+v", i, got[i], checks[i].out)
		}
	}
}

// TestTracePinnedPl0052NameCheck blanks or names each slot as the capture's in
// says, then asserts every name_check record exactly. The capture must hold both
// a blank slot and a named one.
func TestTracePinnedPl0052NameCheck(t *testing.T) {
	checks := pl0052Checks(t)
	row := loadEndSeasonFixtureRoster(t, "pre").at(1)
	ro := &roster{}
	seen := map[int]int{}
	for _, c := range checks {
		seen[c.in.compare]++
		rec := record(bytes.Clone(row))
		name := ""
		if c.in.compare != 0 {
			name = "Player"
		}
		setTeamName(rec, name)
		ro.slot[c.in.slot] = &rec
	}
	if seen[0] == 0 || seen[1] == 0 {
		t.Fatalf("name_compare counts = %v, want both 0 and 1", seen)
	}
	got, err := setTeamCareerGames(ro)
	if err != nil {
		t.Fatal(err)
	}
	comparePl0052(t, got, checks)
}

// TestTracePinnedPl0052RecordedSave runs the port on the End Season fixture, the
// save JSB held when the capture was taken. The names come from that .plr and not
// from the capture, so this also pins how the port reads a blank name.
func TestTracePinnedPl0052RecordedSave(t *testing.T) {
	got, err := setTeamCareerGames(loadEndSeasonFixtureRoster(t, "pre"))
	if err != nil {
		t.Fatal(err)
	}
	comparePl0052(t, got, pl0052Checks(t))
}
