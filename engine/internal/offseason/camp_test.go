package offseason

import (
	"bytes"
	"strings"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/rng"
)

func TestConfidenceOneDrawPerSlot(t *testing.T) {
	ro := buildRoster(t)
	r := replay(t, 1601, raw(0.5))
	if err := confidencePass(ro, perGameValues(ro), r); err != nil {
		t.Fatal(err)
	}
	if got := len(r.Draws()); got != 1600 {
		t.Errorf("took %d draws, want 1600", got)
	}
}

func TestConfidenceClampsToRange(t *testing.T) {
	// The starter's value is about 15 a game, so 900 pays 0.6 of it. Loyalty 3
	// makes the roll run from 0 to 4: 0 is under the pay ratio, 1 is over it,
	// and 2 or more does nothing.
	const up, down, stay = 0, 0.25, 0.5
	for _, c := range []struct {
		from int
		unit float64
		want int
	}{{9, up, 9}, {8, up, 9}, {5, up, 6}, {1, down, 1}, {2, down, 1}, {5, stay, 5}, {0, stay, 5}} {
		p := starter(1, 1, 25, 28)
		p.confidence = c.from
		ro := buildRoster(t, p)
		if err := confidencePass(ro, perGameValues(ro), replay(t, 1600, raw(c.unit))); err != nil {
			t.Fatal(err)
		}
		if got := ro.at(1).num(offConfidence, widthConfidence); got != c.want {
			t.Errorf("confidence %d with a roll of %v became %d, want %d", c.from, 4*c.unit, got, c.want)
		}
	}
}

func TestConfidencePassHealsInjuries(t *testing.T) {
	for days, want := range map[int]int{0: 0, 105: 0, 110: 5} {
		ro := buildRoster(t, starter(1, 1, 25, 28))
		put(t, ro.at(1), offCounter, widthStat, days)
		if err := confidencePass(ro, perGameValues(ro), rng.New(1)); err != nil {
			t.Fatal(err)
		}
		if got := ro.at(1).num(offCounter, widthStat); got != want {
			t.Errorf("%d days out became %d, want %d", days, got, want)
		}
	}
}

func TestYearsPassSlotBounds(t *testing.T) {
	ro := buildRoster(t, starter(1, 1, 25, 28), starter(960, 2, 25, 28), starter(961, 3, 25, 28),
		starter(1440, 4, 25, 28), starter(1441, 5, 25, 28))
	if err := yearsPass(ro); err != nil {
		t.Fatal(err)
	}
	for slot, want := range map[int][2]int{1: {3, 5}, 960: {3, 5}, 961: {2, 5}, 1440: {2, 5}, 1441: {2, 4}} {
		bird, exp := ro.at(slot).num(offBird, widthPair), ro.at(slot).num(offExp, widthPair)
		if bird != want[0] || exp != want[1] {
			t.Errorf("slot %d has bird %d and exp %d, want %d and %d", slot, bird, exp, want[0], want[1])
		}
	}
}

func TestBirdOddCases(t *testing.T) {
	// The camp report's three odd players. 254 has no year-1 salary and still
	// gains a year. 112 and 1529 were dropped, so JSB had them in free agent
	// slots and they gained none.
	signed := starter(700, 254, 25, 28)
	signed.team, signed.cy, signed.total, signed.salary = 27, 2, 3, [6]int{0, 500, 500}
	expired := starter(1000, 112, 33, 28)
	expired.cy, expired.total = 1, 1
	longExpired := starter(1001, 1529, 34, 28)
	longExpired.cy, longExpired.total = 3, 3
	ro := buildRoster(t, signed, expired, longExpired)
	if err := dropUnsigned(ro); err != nil {
		t.Fatal(err)
	}
	if err := yearsPass(ro); err != nil {
		t.Fatal(err)
	}
	for slot, want := range map[int][2]int{700: {3, 27}, 1000: {2, 0}, 1001: {2, 0}} {
		rec := ro.at(slot)
		if bird, team := rec.num(offBird, widthPair), rec.num(offTid, widthPair); bird != want[0] || team != want[1] {
			t.Errorf("pid %d has bird %d on team %d, want %d on %d", rec.num(offPid, widthPid), bird, team, want[0], want[1])
		}
	}
}

func TestZeroSeasonStatsLeavesNeighbours(t *testing.T) {
	ro := buildRoster(t, starter(1, 1, 25, 28))
	rec := ro.at(1)
	put(t, rec, offCounter, widthStat, 1234)
	put(t, rec, offTalent, widthPair, 45)
	want := bytes.Clone(rec)
	for _, b := range []struct {
		from, to int
		zero     string
	}{
		{144, 268, strings.Repeat("   0", 31)},
		{337, 341, "0000"},
		{341, 365, strings.Repeat(" 0", 12)}, // season highs, then playoff highs
		{549, 550, "0"},
	} {
		for off := b.from; off < b.to; off++ {
			rec[off] = '7'
		}
		copy(want[b.from:b.to], b.zero)
	}
	// Career highs start right after the playoff highs, and Camp keeps them.
	for off := 365; off < 437; off++ {
		rec[off], want[off] = '7', '7'
	}
	if err := zeroSeasonStats(ro); err != nil {
		t.Fatal(err)
	}
	for off := range want {
		if rec[off] != want[off] {
			t.Errorf("byte %d is %q, want %q", off, rec[off], want[off])
		}
	}
}

func TestCampStartsSeasonClean(t *testing.T) {
	in := campSave(t)
	p := starter(1500, 13, 25, 28) // past the slots End Season copies
	p.groups = [groupCount]int{4, 7, 5, 3, 8, 8, 5, 5}
	q := starter(1, 10, 25, 28)
	q.groups = p.groups
	ro := buildRoster(t, q, p)
	for _, slot := range []int{1, 1500} {
		for i := 0; i < 12; i++ {
			put(t, ro.at(slot), offSeasonHighs+i*widthPair, widthPair, 10+i)
		}
	}
	out, err := Camp(Files{PLR: ro.bytes(), LGE: in.LGE}, rng.New(1))
	if err != nil {
		t.Fatal(err)
	}
	got := mustParse(t, out.PLR)
	for _, slot := range []int{1, 1500} {
		rec := got.at(slot)
		if highs := string(rec[341:365]); highs != strings.Repeat(" 0", 12) {
			t.Errorf("slot %d: bytes 341-364 = %q, want 12 zeros", slot, highs)
		}
		if saved := string(rec[591:607]); saved != " 4 5 8 5 7 3 8 5" {
			t.Errorf("slot %d: bytes 591-606 = %q, want the current group ratings", slot, saved)
		}
	}
}

func TestExpireContractsNoYearsLeft(t *testing.T) {
	for _, c := range []struct{ cy, total, wantCY, wantTotal int }{
		{4, 3, 0, 0}, {1, 0, 0, 0}, {3, 3, 3, 3}, {1, 3, 1, 3},
	} {
		p := starter(1, 1, 25, 28)
		p.cy, p.total = c.cy, c.total
		ro := buildRoster(t, p)
		if err := expireContracts(ro); err != nil {
			t.Fatal(err)
		}
		cy, total := ro.at(1).num(offContractYear, widthPair), ro.at(1).num(offTotalYears, widthPair)
		if cy != c.wantCY || total != c.wantTotal {
			t.Errorf("contract %d/%d became %d/%d, want %d/%d", c.cy, c.total, cy, total, c.wantCY, c.wantTotal)
		}
	}
}

func TestDropUnsignedRules(t *testing.T) {
	for _, c := range []struct{ cy, total, want int }{
		{0, 0, 0}, {1, 0, 0}, {1, 1, 0}, {3, 3, 0}, {1, 3, 9}, {2, 3, 9}, {0, 2, 9},
	} {
		p := starter(1, 1, 25, 28)
		p.team, p.cy, p.total = 9, c.cy, c.total
		ro := buildRoster(t, p)
		if err := dropUnsigned(ro); err != nil {
			t.Fatal(err)
		}
		tid, owner := ro.at(1).num(offTid, widthPair), ro.at(1).num(offTeam, widthPair)
		if tid != c.want || owner != c.want {
			t.Errorf("contract %d/%d left him on team %d, owned by %d, want %d", c.cy, c.total, tid, owner, c.want)
		}
	}
}

// removedInRealCamp lists the 27 players a real Training Camp dropped, from the
// camp report.
var removedInRealCamp = []int{
	9, 23, 25, 59, 62, 71, 75, 87, 113, 114, 139, 156, 158, 172, 179, 181, 229,
	253, 273, 286, 318, 321, 323, 326, 346, 665, 1803,
}

func TestRemoveByPIDDropsLines(t *testing.T) {
	kept := []player{starter(1, 10, 25, 28), starter(50, 11, 26, 28), starter(1200, 12, 27, 28)}
	all, pids := append([]player(nil), kept...), map[int]bool{}
	for i, pid := range removedInRealCamp {
		all = append(all, starter(100+i, pid, 35, 28))
		pids[pid] = true
	}
	ro := buildRoster(t, all...)
	removeByPID(ro, nil)
	if got := len(ro.bytes()); got != len(buildPLR(t, all...)) {
		t.Error("an empty list removed a line")
	}
	removeByPID(ro, pids)
	if !bytes.Equal(ro.bytes(), buildPLR(t, kept...)) {
		t.Errorf("want only the 3 kept records left, got %d bytes", len(ro.bytes()))
	}
}

func campSave(t *testing.T) Files {
	t.Helper()
	lge := buildLGE()
	lge[lgePhaseOff], lge[lgePhaseCopyOff] = '3', '3'
	dropped := starter(3, 12, 30, 28)
	dropped.cy, dropped.total = 0, 0
	return Files{PLR: buildPLR(t, starter(1, 10, 25, 28), starter(2, 11, 33, 28), dropped, player{slot: 900, age: 22}), LGE: lge}
}

func TestCampLgePhaseWrite(t *testing.T) {
	in := campSave(t)
	for i, off := range []int{3995, 10432, 10482, 12007} {
		in.LGE[off] = byte('1' + i)
	}
	want := bytes.Clone(in.LGE)
	want[12002], want[12004] = '0', '0'
	out, err := Camp(in, rng.New(1))
	if err != nil {
		t.Fatal(err)
	}
	if !bytes.Equal(out.LGE, want) {
		t.Error("want only bytes 12002 and 12004 changed, to 0")
	}
}

func TestCampNormalSaveNoError(t *testing.T) {
	in := campSave(t)
	plr := bytes.Clone(in.PLR)
	out, err := Camp(in, rng.New(1))
	if err != nil {
		t.Fatal(err)
	}
	if len(out.PLR) != len(in.PLR) || !bytes.Equal(in.PLR, plr) {
		t.Fatalf("got a %d-byte .plr, want %d and the input untouched", len(out.PLR), len(in.PLR))
	}
	ro := mustParse(t, out.PLR)
	if team := ro.at(3).num(offTid, widthPair); team != 0 {
		t.Errorf("the unsigned player is on team %d, want 0", team)
	}
	if gp := ro.at(1).num(seasonGPOff, widthStat); gp != 0 {
		t.Errorf("season games = %d, want 0", gp)
	}
}

func TestCampRejectsBadFiles(t *testing.T) {
	in := campSave(t)
	for name, bad := range map[string]Files{
		"short record": {PLR: bytes.Repeat([]byte("x"), 300), LGE: in.LGE},
		"short lge":    {PLR: in.PLR, LGE: in.LGE[:100]},
	} {
		if out, err := Camp(bad, rng.New(1)); err == nil || out.PLR != nil || out.LGE != nil {
			t.Errorf("%s: err = %v, want an error and no files", name, err)
		}
	}
}
