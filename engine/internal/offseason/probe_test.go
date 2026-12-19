package offseason

import (
	"bytes"
	"compress/gzip"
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
// recording, and the .plr it wrote. The .sch and .frn come from the checkpoint save
// of rec-20261216-1404, which holds the same .plr and .lge.
func loadProbe(t *testing.T) (Files, []byte) {
	t.Helper()
	pre := func(ext string) []byte { return readSaveFixture(t, "endseason-probe.pre."+ext) }
	in := Files{PLR: pre("plr"), LGE: pre("lge"), SCH: pre("sch"), FRN: pre("frn")}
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
