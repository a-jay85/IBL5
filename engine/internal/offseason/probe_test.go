package offseason

import (
	"bytes"
	"compress/gzip"
	"encoding/json"
	"errors"
	"io"
	"os"
	"path/filepath"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// readSaveFixture returns one gzipped save file of this package's testdata.
func readSaveFixture(t *testing.T, name string) []byte {
	t.Helper()
	return readGzip(t, filepath.Join("testdata", name+".gz"))
}

func readGzip(t *testing.T, path string) []byte {
	t.Helper()
	raw, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	zr, err := gzip.NewReader(bytes.NewReader(raw))
	if err != nil {
		t.Fatalf("%s: %v", path, err)
	}
	data, err := io.ReadAll(zr)
	if err != nil {
		t.Fatalf("%s: %v", path, err)
	}
	return data
}

// loadProbe returns the save files JSB's End Season started from in the probe
// recording, and the .plr it wrote. The .sch, .frn and .bud come from the checkpoint save
// of rec-20261216-1404, which holds the same .plr and .lge.
func loadProbe(t *testing.T) (Files, []byte) {
	t.Helper()
	pre := func(ext string) []byte { return readSaveFixture(t, "endseason-probe.pre."+ext) }
	in := Files{PLR: pre("plr"), LGE: pre("lge"), SCH: pre("sch"), FRN: pre("frn"), BUD: pre("bud")}
	return in, readSaveFixture(t, "endseason-probe.post.plr")
}

// namedCounters gives the injury counter of every named player, by pid.
func namedCounters(ro *roster) map[int]int {
	out := map[int]int{}
	for slot := 0; slot <= lastPlayerSlot; slot++ {
		if rec := ro.at(slot); rec.named() {
			out[rec.num(offPid, widthPid)] = rec.num(offCounter, widthStat)
		}
	}
	return out
}

// TestOffseasonDaysMatchesJSBCounters takes the day count from two real schedules.
// The probe has no injury longer than its offseason, so the 98-99 finals save proves
// the subtraction: JSB's next save, 99-00_01_post-training-camp.zip, holds pid 2722
// at 15, which is 293 less the 183 days and less the 95 Camp takes off.
func TestOffseasonDaysMatchesJSBCounters(t *testing.T) {
	in, post := loadProbe(t)
	probe, finals := mustParse(t, in.PLR), mustParse(t, readSaveFixture(t, "98-99_34_finals.plr"))
	for _, c := range []struct {
		name string
		ro   *roster
		sch  []byte
		days int
		want map[int]int
	}{
		{"probe", probe, in.SCH, 199, namedCounters(mustParse(t, post))},
		{"98-99 finals", finals, readSaveFixture(t, "98-99_34_finals.sch"), 183, map[int]int{2722: 110, 1753: 0}},
	} {
		t.Run(c.name, func(t *testing.T) {
			before := namedCounters(c.ro)
			days, err := offseasonDays(c.ro, c.sch)
			if err != nil {
				t.Fatal(err)
			}
			if days != c.days {
				t.Errorf("the offseason is %d days, want %d", days, c.days)
			}
			// No counter lands on the last day, so a draw would end the test.
			if err := endSeasonConditioning(c.ro, 82, days, replayOf(t)); err != nil {
				t.Fatal(err)
			}
			got := namedCounters(c.ro)
			for pid, want := range c.want {
				if got[pid] != want {
					t.Errorf("pid %d: counter %d became %d, want %d", pid, before[pid], got[pid], want)
				}
			}
		})
	}
}

func TestOffseasonDaysWithoutScheduleStillErrors(t *testing.T) {
	ro := buildRoster(t, starter(1, 10, 25, 28))
	put(t, ro.at(1), offCounter, widthStat, 200)
	_, err := offseasonDays(ro, nil)
	var want *UndeterminedDrawsError
	if !errors.As(err, &want) || want.Site != "FUN_00443d20" {
		t.Errorf("err = %v, want an UndeterminedDrawsError at FUN_00443d20", err)
	}
	if _, err := offseasonDays(ro, make([]byte, 12)); err == nil || errors.As(err, &want) {
		t.Errorf("a 12-byte schedule gave err = %v, want a length error", err)
	}
	in, _ := loadProbe(t)
	if days, err := offseasonDays(ro, in.SCH); err != nil || days != 199 {
		t.Errorf("with a schedule: %d days, err %v, want 199 and no error", days, err)
	}
}

// TestOffseasonDaysCounterBoundaries pins the rule of FUN_00443d20: only a counter
// that runs out on the last day rolls.
func TestOffseasonDaysCounterBoundaries(t *testing.T) {
	const days = 183
	for _, c := range []struct {
		counter, left int
		rolls         bool
	}{{days - 1, 0, false}, {days, 0, true}, {days + 1, 1, false}} {
		if got := rollsConditioning(c.counter, days); got != c.rolls {
			t.Errorf("rollsConditioning(%d, %d) = %v, want %v", c.counter, days, got, c.rolls)
		}
		ro := buildRoster(t, starter(1, 10, 25, 28))
		put(t, ro.at(1), offCounter, widthStat, c.counter)
		r := rng.New(1)
		r = replayOf(t, r.Raw(), r.Raw())
		if err := endSeasonConditioning(ro, 82, days, r); err != nil {
			t.Fatal(err)
		}
		if got := len(r.Draws()) > 0; got != c.rolls {
			t.Errorf("counter %d: drew = %v, want %v", c.counter, got, c.rolls)
		}
		if got := ro.at(1).num(offCounter, widthStat); got != c.left {
			t.Errorf("counter %d became %d, want %d", c.counter, got, c.left)
		}
	}
}

// probeDraws returns every draw JSB made in the probe's End Season.
func probeDraws(t *testing.T) []int {
	t.Helper()
	var file struct{ Games [][]int }
	if err := json.Unmarshal(readSaveFixture(t, "endseason-probe.replay.json"), &file); err != nil {
		t.Fatal(err)
	}
	if len(file.Games) != 1 {
		t.Fatalf("the replay file holds %d lists of draws, want 1", len(file.Games))
	}
	return file.Games[0]
}

// runProbe runs End Season on the probe with JSB's own draws. It returns the save
// the port wrote, the save JSB wrote, and the count of draws left over.
func runProbe(t *testing.T, in Files, post []byte) (got, want *roster, left int) {
	t.Helper()
	draws := probeDraws(t)
	r := replayOf(t, draws...)
	out, err := EndSeason(in, r)
	if err != nil {
		t.Fatal(err)
	}
	return mustParse(t, out.PLR), mustParse(t, post), len(draws) - len(r.Draws())
}

// teamPassDraws is how many draws the team pass makes on the probe.
func teamPassDraws(t *testing.T, in Files, bud []byte) int {
	t.Helper()
	r := replayOf(t, make([]int, 2*teamPassRolls*teamBlocks)...)
	if err := teamPass(mustParse(t, in.PLR), in.LGE, bud, r); err != nil {
		t.Fatal(err)
	}
	return len(r.Draws())
}

// TestTeamPassGatesOnFrnMoney empties one team's money in the probe's save. Backlog
// issue 2497 calls it a .frn field, and JSB keeps it in the .bud file.
func TestTeamPassGatesOnFrnMoney(t *testing.T) {
	in, _ := loadProbe(t)
	const teams = 28
	if got := teamPassDraws(t, in, in.BUD); got != teams*teamPassRolls {
		t.Errorf("the real save makes %d rolls, want %d for each of %d teams", got, teamPassRolls, teams)
	}
	for _, team := range []int{1, 14, teams} {
		bud := bytes.Clone(in.BUD)
		at := (team-1)*frnRecordLen + offBudMoney
		copy(bud[at:at+widthMoney], "0         ")
		if got := teamPassDraws(t, in, bud); got != (teams-1)*teamPassRolls {
			t.Errorf("with team %d out of money: %d rolls, want %d", team, got, (teams-1)*teamPassRolls)
		}
	}
	if err := teamPass(mustParse(t, in.PLR), in.LGE, in.BUD[:500], replayOf(t)); err == nil {
		t.Error("a cut-off .bud gave no error")
	}
}

// TestTeamPassWithoutFrnUsesStandIns gives no .bud. A team then rolls when it has
// pay and games.
func TestTeamPassWithoutFrnUsesStandIns(t *testing.T) {
	in, _ := loadProbe(t)
	if got, want := teamPassDraws(t, in, nil), 28*teamPassRolls; got != want {
		t.Errorf("%d rolls, want %d", got, want)
	}
}

// TestSeasonGamesProbe checks the season length, then every new stat line that comes
// from it. The probe's most real-life games is 82, so the 00-01 save, where it is 79
// and one player has played more this season, tells the rule from a count of season
// games.
func TestSeasonGamesProbe(t *testing.T) {
	in, post := loadProbe(t)
	if got := seasonGames(mustParse(t, in.PLR)); got != 82 {
		t.Errorf("the probe's season length is %d, want 82", got)
	}
	if got := seasonGames(mustParse(t, readSaveFixture(t, "00-01_28_reg-sim23.plr"))); got != 79 {
		t.Errorf("the 00-01 season length is %d, want 79", got)
	}

	got, want, left := runProbe(t, in, post)
	if left != 0 {
		t.Errorf("%d of JSB's draws were left over", left)
	}
	checked := 0
	for slot := 0; slot <= lastPlayerSlot; slot++ {
		g, w := got.at(slot), want.at(slot)
		if !w.named() {
			continue
		}
		checked++
		gs, ws := g.stats(), w.stats()
		if gs != ws {
			t.Errorf("slot %d: new stat line %v, want %v", slot, gs, ws)
		}
	}
	if checked < 600 {
		t.Errorf("only %d named players were compared", checked)
	}
}

// TestSeasonGamesFilter covers the players JSB leaves out of the season length.
func TestSeasonGamesFilter(t *testing.T) {
	with := func(slot, gp, minutes int) *roster {
		ro := buildRoster(t, starter(1, 10, 25, 28), starter(slot, 11, 25, 28))
		for s, v := range map[int][2]int{1: {60, 2000}, slot: {gp, minutes}} {
			put(t, ro.at(s), offStatLine+colGP*widthStat, widthStat, v[0])
			put(t, ro.at(s), offStatLine+colMIN*widthStat, widthStat, v[1])
		}
		return ro
	}
	for _, c := range []struct {
		name              string
		slot, gp, minutes int
		want              int
	}{
		{"last slot that counts", 960, 70, 2000, 70},
		{"first slot that does not", 961, 70, 2000, 60},
		{"two minutes a game", 2, 70, 140, 60},
		{"just over two minutes a game", 2, 70, 141, 70},
	} {
		if got := seasonGames(with(c.slot, c.gp, c.minutes)); got != c.want {
			t.Errorf("%s: %d, want %d", c.name, got, c.want)
		}
	}
	if got := seasonGames(buildRoster(t)); got != 1 {
		t.Errorf("an empty league gives %d, want 1", got)
	}
}

// TestRealLifeMINPid5281 covers a player whose value before and after development
// differ by one bit. His old 1470 minutes times the ratio must fall just short of
// 1470, and the cut to 1469 makes his new minutes 1519.
func TestRealLifeMINPid5281(t *testing.T) {
	in, post := loadProbe(t)
	got, want, _ := runProbe(t, in, post)
	const slot = 611
	if pid := want.at(slot).num(offPid, widthPid); pid != 5281 {
		t.Fatalf("slot %d holds pid %d, want 5281", slot, pid)
	}
	if m := got.at(slot).stats()[colMIN]; m != 1519 {
		t.Errorf("pid 5281 has %d real-life minutes, want 1519", m)
	}
	for s := 0; s <= lastPlayerSlot; s++ {
		g, w := got.at(s), want.at(s)
		if w.named() && g.stats()[colMIN] != w.stats()[colMIN] {
			t.Errorf("slot %d has %d real-life minutes, want %d", s, g.stats()[colMIN], w.stats()[colMIN])
		}
	}
}

// TestEndSeasonSigningFlagProbe checks byte 330 of every named player against JSB's
// End Season. FUN_00594ba0 clears it for all of them.
func TestEndSeasonSigningFlagProbe(t *testing.T) {
	in, post := loadProbe(t)
	before := mustParse(t, in.PLR)
	got, want, _ := runProbe(t, in, post)
	cleared := 0
	for slot := 0; slot <= lastPlayerSlot; slot++ {
		b, g, w := before.at(slot), got.at(slot), want.at(slot)
		if !w.named() {
			continue
		}
		if g[offSigningFlag] != w[offSigningFlag] {
			t.Errorf("slot %d: signing flag %q, want %q", slot, g[offSigningFlag], w[offSigningFlag])
		}
		if b[offSigningFlag] != w[offSigningFlag] {
			cleared++
		}
	}
	if cleared == 0 {
		t.Error("JSB cleared no flag, so the probe proves nothing")
	}
}
