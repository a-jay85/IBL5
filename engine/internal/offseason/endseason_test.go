package offseason

import (
	"bytes"
	"compress/gzip"
	"errors"
	"io"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// replay returns a source of exactly n raw values, all v.
func replay(t *testing.T, n, v int) *rng.RNG {
	t.Helper()
	vals := make([]int, n)
	for i := range vals {
		vals[i] = v
	}
	return replayOf(t, vals...)
}

func replayOf(t *testing.T, vals ...int) *rng.RNG {
	t.Helper()
	r, err := rng.NewReplay(vals)
	if err != nil {
		t.Fatal(err)
	}
	return r
}

// raw gives the raw value whose unit roll is x.
func raw(x float64) int { return int(x * (rng.RawMax + 1)) }

// wantExhausted runs f and fails unless it runs out of draws.
func wantExhausted(t *testing.T, f func()) {
	t.Helper()
	defer func() {
		t.Helper()
		if _, ok := recover().(*rng.ExhaustedError); !ok {
			t.Error("want a panic with *rng.ExhaustedError")
		}
	}()
	f()
}

const testTeams = 28

func buildLGE() []byte {
	lge := bytes.Repeat([]byte(" "), 12100)
	copy(lge[lgeTeamCountOff:], "28")
	lge[lgePhaseOff], lge[lgePhaseCopyOff] = '0', '0'
	return lge
}

// starter is a full-time player with a believable stat line.
func starter(slot, pid, age, peak int) player {
	return player{
		slot: slot, pid: pid, age: age, peak: peak, team: 1, name: "Player",
		stats:  [statCount]int{70, 2400, 500, 1100, 250, 320, 80, 240, 90, 420, 300, 90, 180, 50, 200},
		season: [statCount]int{72, 2450, 510, 1110, 251, 321, 81, 241, 91, 421, 301, 91, 181, 51, 201},
		groups: [groupCount]int{5, 5, 5, 5, 5, 5, 5, 5},
		talent: 3, skill: 3, intangibles: 3, loyalty: 3, exp: 4, bird: 2,
		cy: 1, total: 3, salary: [6]int{900, 950, 1000}, confidence: 5,
	}
}

func TestRetireDrawsOncePerSlot(t *testing.T) {
	r := replay(t, 1441, 0)
	retirePass(buildRoster(t), nil, r)
	if got := len(r.Draws()); got != 1441 {
		t.Errorf("retirePass took %d draws, want 1441", got)
	}
	wantExhausted(t, func() { retirePass(buildRoster(t), nil, replay(t, 1440, 0)) })
}

func TestConditioningGateSkipsNonZero(t *testing.T) {
	plr := buildPLR(t, starter(1, 10, 25, 28))
	for _, c := range []struct{ counter, draws, left int }{{100, 0, 0}, {195, 1, 0}, {200, 0, 5}} {
		ro := mustParse(t, plr)
		put(t, ro.at(1), offCounter, widthStat, c.counter)
		r := replay(t, c.draws, 0)
		if err := endSeasonConditioning(ro, 82, 195, r); err != nil {
			t.Fatal(err)
		}
		if got := len(r.Draws()); got != c.draws {
			t.Errorf("counter %d took %d draws, want %d", c.counter, got, c.draws)
		}
		if got := ro.at(1).num(offCounter, widthStat); got != c.left {
			t.Errorf("counter %d became %d, want %d", c.counter, got, c.left)
		}
	}
}

func TestEndSeasonLongInjuryIsUndetermined(t *testing.T) {
	for _, c := range []struct {
		counter int
		fails   bool
	}{{194, false}, {195, true}, {279, true}, {280, false}} {
		ro := buildRoster(t, starter(1, 10, 25, 28))
		put(t, ro.at(1), offCounter, widthStat, c.counter)
		out, err := EndSeason(Files{PLR: ro.bytes(), LGE: buildLGE()}, rng.New(1))
		// The stand-in takes 195 days off, whatever the real count is.
		if c.counter == 280 && err == nil {
			if got := mustParse(t, out.PLR).at(1).num(offCounter, widthStat); got != 85 {
				t.Errorf("counter 280 was saved as %d, want 85", got)
			}
		}
		var want *UndeterminedDrawsError
		if errors.As(err, &want) != c.fails {
			t.Errorf("counter %d: err = %v, want undetermined draws %v", c.counter, err, c.fails)
		}
	}
}

func TestTeamPassDrawCountFollowsGates(t *testing.T) {
	noGames, noPay := starter(1, 10, 25, 28), starter(1, 10, 25, 28)
	noGames.season = [statCount]int{}
	noPay.salary = [6]int{}
	cases := []struct {
		name string
		p    player
		want int
	}{
		{"payroll and games", starter(1, 10, 25, 28), teamPassRolls},
		{"no games", noGames, 0},
		{"no payroll", noPay, 0},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			r := rng.New(1)
			r = replay(t, teamPassRolls*testTeams, r.Raw())
			if err := teamPass(buildRoster(t, c.p), buildLGE(), nil, r); err != nil {
				t.Fatal(err)
			}
			if got := len(r.Draws()); got != c.want {
				t.Errorf("took %d draws, want %d", got, c.want)
			}
		})
	}
	if err := teamPass(buildRoster(t), nil, nil, rng.New(1)); err == nil {
		t.Error("an empty .lge gave no error")
	}
}

func TestAgeUpSkipsEmptySlots(t *testing.T) {
	ro := buildRoster(t, starter(1, 10, 25, 28), starter(1440, 11, 30, 28), starter(1441, 12, 31, 28),
		player{slot: 1320, age: 22}, player{slot: 1321, age: 22})
	if err := ageUp(ro); err != nil {
		t.Fatal(err)
	}
	for slot, want := range map[int]int{1: 26, 1440: 31, 1441: 31, 1320: 23, 1321: 22} {
		if got := ro.at(slot).num(offAge, widthAge); got != want {
			t.Errorf("slot %d is age %d, want %d", slot, got, want)
		}
	}
	if ro.at(2) != nil {
		t.Error("a slot with no record gained one")
	}

	// Two offseasons add exactly two years.
	const age = 25
	if err := ageUp(ro); err != nil {
		t.Fatal(err)
	}
	if got := ro.at(1).num(offAge, widthAge); got != age+2 {
		t.Errorf("after two offseasons slot 1 is age %d, want %d", got, age+2)
	}
}

func TestAddCareerStats(t *testing.T) {
	ro := buildRoster(t, starter(1, 10, 25, 28))
	rec := ro.at(1)
	put(t, rec, offCareerGP, widthStat, 100)
	put(t, rec, offCareerStats+13*widthCareer, widthCareer, 1000)
	if err := addCareerStats(ro); err != nil {
		t.Fatal(err)
	}
	if gp, pf := rec.num(offCareerGP, widthStat), rec.num(offCareerStats+13*widthCareer, widthCareer); gp != 172 || pf != 1201 {
		t.Errorf("career games %d and fouls %d, want 172 and 1201", gp, pf)
	}
}

func TestCopyGroupRatingsOrder(t *testing.T) {
	p := starter(1, 10, 25, 28)
	p.groups = [groupCount]int{4, 7, 5, 3, 8, 8, 5, 5} // a real 06-07_35 player
	ro := buildRoster(t, p)
	if err := copyGroupRatings(ro); err != nil {
		t.Fatal(err)
	}
	if got := strings.Join(strings.Fields(string(ro.at(1)[offSavedGroups:])), " "); got != "4 5 8 5 7 3 8 5" {
		t.Errorf("bytes 591-606 hold %q, want 4 5 8 5 7 3 8 5", got)
	}
}

func TestSetLgePhaseRejectsShortLge(t *testing.T) {
	short := buildLGE()[:12004]
	before := bytes.Clone(short)
	if err := setLgePhase(short, '3'); err == nil || !bytes.Equal(short, before) {
		t.Errorf("a 12004-byte .lge gave err %v, changed %v", err, !bytes.Equal(short, before))
	}
	full := buildLGE()
	want := bytes.Clone(full)
	want[12002], want[12004] = '3', '3'
	if err := setLgePhase(full, '3'); err != nil || !bytes.Equal(full, want) {
		t.Errorf("a full .lge gave err %v, want only bytes 12002 and 12004 changed", err)
	}
	full[12004] = 'x'
	if err := setLgePhase(full, '0'); err == nil || full[12002] != '3' {
		t.Error("a letter at byte 12004 was accepted or byte 12002 changed")
	}
}

func TestEndSeasonNormalSaveNoError(t *testing.T) {
	in := Files{PLR: buildPLR(t, starter(1, 10, 25, 28), starter(2, 11, 33, 28), player{slot: 900, age: 22}), LGE: buildLGE()}
	plr, lge := bytes.Clone(in.PLR), bytes.Clone(in.LGE)
	out, err := EndSeason(in, rng.New(7))
	if err != nil {
		t.Fatal(err)
	}
	if len(out.PLR) != len(in.PLR) || len(out.LGE) != len(in.LGE) || out.LGE[12002] != '3' {
		t.Errorf("got a %d-byte .plr and a %d-byte .lge, want %d and %d with phase 3",
			len(out.PLR), len(out.LGE), len(in.PLR), len(in.LGE))
	}
	if !bytes.Equal(in.PLR, plr) || !bytes.Equal(in.LGE, lge) {
		t.Error("EndSeason changed its input")
	}
}

func TestEndSeasonRejectsMalformedPLR(t *testing.T) {
	out, err := EndSeason(Files{PLR: bytes.Repeat([]byte("x"), 300), LGE: buildLGE()}, rng.New(1))
	if err == nil || out.PLR != nil || out.LGE != nil {
		t.Errorf("a 300-byte record gave err %v and %d bytes, want an error and nothing", err, len(out.PLR))
	}
}

// The ratings come from the stat line a player had before development changed it.
func TestEndSeasonRatesTheOldStatLine(t *testing.T) {
	in := Files{PLR: buildPLR(t, starter(1, 10, 25, 28), starter(700, 11, 33, 28)), LGE: buildLGE()}
	out, err := EndSeason(in, rng.New(3))
	if err != nil {
		t.Fatal(err)
	}
	before, after := mustParse(t, in.PLR), mustParse(t, out.PLR)
	for _, slot := range []int{1, 700} {
		old, now := before.at(slot), after.at(slot)
		calcRatings(old)
		if got, want := now.ratings(), old.ratings(); got != want {
			t.Errorf("slot %d ratings = %v, want %v", slot, got, want)
		}
		if now.stats() == old.stats() {
			t.Errorf("slot %d kept its old stat line, so this test shows nothing", slot)
		}
	}
}

// Slot 1321 is the first empty record whose changes JSB does not save, and slot
// 1441 is the first team row.
func TestClearSigningFlagsStopsAtSavedSlots(t *testing.T) {
	blank, unsaved, team := player{slot: 1320}, player{slot: 1321}, starter(1441, 0, 25, 28)
	ro := buildRoster(t, starter(1, 10, 25, 28), starter(1440, 11, 25, 28), blank, unsaved, team)
	slots := []struct{ slot, want int }{{1, 0}, {1320, 0}, {1321, 1}, {1440, 0}, {1441, 1}}
	for _, c := range slots {
		put(t, ro.at(c.slot), offSigningFlag, 1, 1)
	}
	if err := clearSigningFlags(ro); err != nil {
		t.Fatal(err)
	}
	for _, c := range slots {
		if got := ro.at(c.slot).num(offSigningFlag, 1); got != c.want {
			t.Errorf("slot %d has signing flag %d, want %d", c.slot, got, c.want)
		}
	}
}

func TestConditioningClearsInjuryText(t *testing.T) {
	plr := buildPLR(t, starter(1, 10, 25, 28))
	low, high := raw(0), raw(0.999)
	for _, c := range []struct {
		name    string
		counter int
		vals    []int
		kept    bool
	}{
		{"healthy", 0, nil, false},
		{"healed early", 100, nil, false},
		{"still out", 300, nil, false},
		{"heals on the day, full condition", 195, []int{low}, false},
		{"heals on the day, rolls 91", 195, []int{high, low}, true},
		{"heals on the day, rolls 100", 195, []int{high, high}, false},
	} {
		t.Run(c.name, func(t *testing.T) {
			rec := mustParse(t, plr)
			p := rec.at(1)
			put(t, p, offCounter, widthStat, c.counter)
			injury := "SPRAINED ANKLE" + strings.Repeat(" ", widthInjury-14)
			copy(p[offInjury:], injury)
			next := p[offInjury+widthInjury]
			if err := endSeasonConditioning(rec, 82, 195, replayOf(t, c.vals...)); err != nil {
				t.Fatal(err)
			}
			want := strings.Repeat(" ", widthInjury)
			if c.kept {
				want = injury
			}
			if got := string(p[offInjury : offInjury+widthInjury]); got != want {
				t.Errorf("injury text = %q, want %q", got, want)
			}
			if p[offInjury+widthInjury] != next {
				t.Error("the byte after the injury text changed")
			}
		})
	}
}

// readEndSeasonFixture returns one End Season fixture that package jsbreplay
// commits, such as "pre.plr", "post.plr" or "pre.lge".
func readEndSeasonFixture(t *testing.T, name string) []byte {
	t.Helper()
	path := filepath.Join("..", "..", "cmd", "jsbreplay", "testdata", "offseason-end-season."+name+".gz")
	raw, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	zr, err := gzip.NewReader(bytes.NewReader(raw))
	if err != nil {
		t.Fatal(err)
	}
	data, err := io.ReadAll(zr)
	if err != nil {
		t.Fatal(err)
	}
	return data
}

func loadEndSeasonFixtureRoster(t *testing.T, which string) *roster {
	t.Helper()
	ro, err := parseRoster(readEndSeasonFixture(t, which+".plr"))
	if err != nil {
		t.Fatalf("parse %s fixture: %v", which, err)
	}
	return ro
}

func setTeamName(rec record, name string) {
	field := rec[offName : offName+widthName]
	for i := range field {
		field[i] = ' '
	}
	copy(field, name)
}

func teamName(rec record) string {
	return string(bytes.TrimSpace(rec[offName : offName+widthName]))
}

func TestSetTeamCareerGamesNamedRowsOnly(t *testing.T) {
	ro := loadEndSeasonFixtureRoster(t, "pre")
	if _, err := setTeamCareerGames(ro); err != nil {
		t.Fatal(err)
	}
	for _, slot := range []int{1441, 1444, 1447, 1452, 1473} {
		if got := ro.at(slot).num(offCareerGP, widthStat); got != 1 {
			t.Errorf("named team row %d career games = %d, want 1", slot, got)
		}
	}
	for _, slot := range []int{1436, 1469, 1470, 1501, 1502, 1505} {
		if got := ro.at(slot).num(offCareerGP, widthStat); got != 0 {
			t.Errorf("blank row %d career games = %d, want 0", slot, got)
		}
	}
}

func TestSetTeamCareerGamesSlotBounds(t *testing.T) {
	ro := loadEndSeasonFixtureRoster(t, "pre")
	setTeamName(ro.at(1440), "Bounds")
	setTeamName(ro.at(1505), "Bounds")
	for _, slot := range []int{1440, 1504, 1505} {
		if err := ro.at(slot).set(offCareerGP, widthStat, 7); err != nil {
			t.Fatal(err)
		}
	}
	if _, err := setTeamCareerGames(ro); err != nil {
		t.Fatal(err)
	}
	for slot, want := range map[int]int{1440: 7, 1504: 1, 1505: 7} {
		if got := ro.at(slot).num(offCareerGP, widthStat); got != want {
			t.Errorf("row %d career games = %d, want %d", slot, got, want)
		}
	}
}

// TestEndSeasonNamesTeamRowsBeforeCareerGames checks that the career games go by
// the names copied from the block above, not by the names in the file.
func TestEndSeasonNamesTeamRowsBeforeCareerGames(t *testing.T) {
	ro := loadEndSeasonFixtureRoster(t, "pre")
	setTeamName(ro.at(1473), "")
	setTeamName(ro.at(1501), "Kings")
	for _, slot := range []int{1473, 1501} {
		if err := ro.at(slot).set(offCareerGP, widthStat, 7); err != nil {
			t.Fatal(err)
		}
	}
	out, err := EndSeason(Files{
		PLR: ro.bytes(),
		LGE: readEndSeasonFixture(t, "pre.lge"),
		SCH: readEndSeasonFixture(t, "pre.sch"),
	}, rng.New(1))
	if err != nil {
		t.Fatal(err)
	}
	saved, err := parseRoster(out.PLR)
	if err != nil {
		t.Fatal(err)
	}
	for slot, want := range map[int]int{1473: 1, 1501: 7} {
		if got := saved.at(slot).num(offCareerGP, widthStat); got != want {
			t.Errorf("row %d career games = %d, want %d", slot, got, want)
		}
	}
}

func TestNameTeamRowsFromBlockAbove(t *testing.T) {
	ro := loadEndSeasonFixtureRoster(t, "pre")
	setTeamName(ro.at(1476), "Sting")
	setTeamName(ro.at(1501), "Kings")
	nameTeamRowsFromBlockAbove(ro)
	for _, slot := range []int{1476, 1501} {
		if got, want := teamName(ro.at(slot)), teamName(ro.at(slot-teamRowBlock)); got != want {
			t.Errorf("row %d name = %q, want %q", slot, got, want)
		}
	}
	if got := teamName(ro.at(1501)); got != "" {
		t.Errorf("row 1501 name = %q, want the blank name of row 1469", got)
	}
}

func TestNameTeamRowsBlockEdges(t *testing.T) {
	ro := loadEndSeasonFixtureRoster(t, "pre")
	want := teamName(ro.at(1472))
	setTeamName(ro.at(1505), "Kings")
	nameTeamRowsFromBlockAbove(ro)
	if got := teamName(ro.at(1472)); got != want {
		t.Errorf("row 1472 name = %q, want %q", got, want)
	}
	if got := teamName(ro.at(1505)); got != "Kings" {
		t.Errorf("row 1505 name = %q, want Kings", got)
	}
}
