package main

import (
	"bufio"
	"bytes"
	"compress/gzip"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"reflect"
	"slices"
	"strings"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/backup"
)

// recordingGoldens lists the JSB recordings the engine replays draw for draw, with
// the Sim Day presses and games each one holds.
var recordingGoldens = []struct {
	name           string
	file           string // under testdata; a .gz file is unpacked on load
	presses, games int
	// loads lists the press before which JSB read the league files, in order, from
	// press 1. JSB simmed every press from memory until the next load, so a press
	// replays from the .plr, .sch and .plb of the press that started its load, and a
	// load after press 1 starts from cleared energy records. Empty: every press
	// replays from its own files.
	loads []int
	// zeroMinPoints lists the points scored by players with 0 recorded minutes, keyed
	// by press, game within the press, and team. The box shape drops those players'
	// lines. Every other team's lines sum to its score.
	zeroMinPoints map[[3]int]int
}{
	{name: "rec-20261210-0439", file: "rec-20261210-0439.golden.json", presses: 7, games: 19},
	// 28 league dates, Jan 4 to Jan 31.
	{name: "rec-20261210-2324", file: "rec-20261210-2324.golden.json.gz", presses: 52, games: 194, loads: []int{1}},
	// 29 league dates, Nov 2 to Nov 30, from opening day.
	{name: "rec-20261211-0559", file: "rec-20261211-0559.golden.json.gz", presses: 58, games: 196, loads: []int{1}},
	// 146 league dates, Nov 2 to Mar 31, from opening day. JSB reloaded the league
	// four times after crash-resumes.
	{name: "rec-20261213-0731", file: "rec-20261213-0731.golden.json.gz", presses: 550, games: 1008, loads: []int{1, 74, 95, 372, 385}},
	// 29 league dates, Nov 2 to Nov 30, from opening day of the 2007-08 season. JSB
	// reloaded the league once after a crash-resume.
	{name: "rec-20261216-0539", file: "rec-20261216-0539.golden.json.gz", presses: 56, games: 203, loads: []int{1, 15}},
	// 28 playoff dates, every game of one postseason, from the first round to the
	// finals. The recording starts after the regular season.
	{name: "rec-20261216-1404", file: "rec-20261216-1404.golden.json.gz", presses: 43, games: 86, loads: []int{1}},
	// 29 league dates, Nov 2 to Nov 30, from opening day. JSB reloaded the league
	// once, before press 18. The league production average counts the stats on
	// empty roster rows here (#4861).
	{name: "rec-20261217-2308", file: "rec-20261217-2308.golden.json.gz", presses: 53, games: 196, loads: []int{1, 18}},
	// 31 league dates, Dec 1 to Dec 31. A seventh foul on one team makes JSB refill
	// the other team's lineup here (#4870).
	{name: "rec-20261218-1259", file: "rec-20261218-1259.golden.json.gz", presses: 60, games: 212, loads: []int{1}},
	// 25 league dates, Feb 5 to Mar 1, one game per Sim Day press. JSB reloaded the
	// league once, before the last press. The block step reads a defender's season
	// three-point rate here, not the rate the game settings lower (#4868).
	{name: "rec-20261218-0653", file: "rec-20261218-0653.golden.json.gz", presses: 169, games: 169, loads: []int{1, 169}},
	// 31 league dates, Jan 1 to Jan 31. Players with offense, defense or
	// ball-handling settings tip off at their uncut season energy here (#4871).
	{name: "rec-20261218-1438", file: "rec-20261218-1438.golden.json.gz", presses: 65, games: 215, loads: []int{1}},
	// 31 league dates, Mar 1 to Mar 31, one game per Sim Day press. After a foul-limit
	// refill of the home lineup, visiting shooters still face the replaced players'
	// defense ratings here (#4876).
	{name: "rec-20261218-1927", file: "rec-20261218-1927.golden.json.gz", presses: 217, games: 217, loads: []int{1}},
	// 31 league dates, Dec 1 to Dec 31. JSB reloaded the league once, before press
	// 45. The closing refill picks players from the league records in record order in
	// press 37, game 3 (#5368). In press 43 a team 9 player makes two free throws with
	// 0 recorded minutes.
	{name: "rec-20261231-2339", file: "rec-20261231-2339.golden.json.gz", presses: 57, games: 212, loads: []int{1, 45},
		zeroMinPoints: map[[3]int]int{{43, 0, 9}: 2}},
	// 24 playoff dates, every game of one postseason, from the first round to the
	// finals: 15 series. The recording starts after the regular season.
	{name: "rec-20270101-1702", file: "rec-20270101-1702.golden.json.gz", presses: 33, games: 76, loads: []int{1}},
}

// loadPoint returns the press whose files JSB had loaded when it simmed day, and
// whether day is a load after press 1. With no loads, every press is its own load
// point but never a reload.
func loadPoint(loads []int, day int) (press int, reload bool) {
	if len(loads) == 0 {
		return day, false
	}
	press = 1
	for _, start := range loads {
		if start <= day {
			press = start
		}
	}
	return press, press == day && day > 1
}

// recordingDirEnv names the directory of one recording in the private jsb-native
// repo: <jsb-native>/parity/recordings/<recording>. A path list names several.
// Whole-day recordings stay there (ADR-0286), so IBL5 commits only what JSB
// produced: the box scores from its .sco, and the count and wrapper order of its
// draws.
//
//	JSB_RECORDING_DIR=... go test ./cmd/jsbreplay -run RecordingGolden
const recordingDirEnv = "JSB_RECORDING_DIR"

// recordingGolden holds JSB's values only. The engine never writes it, so there
// is no -update flag: a mismatch means the engine left JSB.
type recordingGolden struct {
	Recording string `json:"recording"`
	Days      []struct {
		Day   int `json:"day"`
		Games []struct {
			Draws     int     `json:"draws"`
			FnsSHA256 string  `json:"fns_sha256"` // of the draw wrapper names, newline-joined
			Box       gameBox `json:"box"`
		} `json:"games"`
	} `json:"days"`
}

func loadRecordingGolden(t *testing.T, file string) recordingGolden {
	t.Helper()
	path := filepath.Join("testdata", file)
	var data []byte
	if strings.HasSuffix(file, ".gz") {
		data = gunzip(t, path)
	} else {
		var err error
		if data, err = os.ReadFile(path); err != nil {
			t.Fatal(err)
		}
	}
	var g recordingGolden
	if err := json.Unmarshal(data, &g); err != nil {
		t.Fatal(err)
	}
	return g
}

// TestRecordingGoldenAddsUp checks the committed JSB values without the
// recordings: every press and game is there, and each team's player lines plus its
// zeroMinPoints sum to the score JSB wrote.
func TestRecordingGoldenAddsUp(t *testing.T) {
	for _, rec := range recordingGoldens {
		t.Run(rec.name, func(t *testing.T) {
			g := loadRecordingGolden(t, rec.file)
			if g.Recording != rec.name || len(g.Days) != rec.presses {
				t.Fatalf("recording %q with %d days, want %q with %d", g.Recording, len(g.Days), rec.name, rec.presses)
			}
			games := 0
			for i, d := range g.Days {
				games += len(d.Games)
				if d.Day != i+1 || len(d.Games) == 0 {
					t.Errorf("entry %d: day %d with %d games", i, d.Day, len(d.Games))
				}
				for k, game := range d.Games {
					points := map[int]int{}
					for _, p := range game.Box.Players {
						points[p.Team] += 2*p.TwoM + 3*p.Thr + p.FTM
					}
					for _, team := range []int{game.Box.Visitor, game.Box.Home} {
						points[team] += rec.zeroMinPoints[[3]int{d.Day, k, team}]
					}
					if v, h := points[game.Box.Visitor], points[game.Box.Home]; v != game.Box.VisitorScore || h != game.Box.HomeScore {
						t.Errorf("day %d game %d: player lines and zeroMinPoints sum to %d-%d, box says %d-%d",
							d.Day, k, v, h, game.Box.VisitorScore, game.Box.HomeScore)
					}
					if game.Draws == 0 || len(game.FnsSHA256) != 2*sha256.Size {
						t.Errorf("day %d game %d: draws %d, fns_sha256 %q", d.Day, k, game.Draws, game.FnsSHA256)
					}
				}
			}
			if games != rec.games {
				t.Errorf("%d games, want %d", games, rec.games)
			}
		})
	}
}

// TestLoadPoint checks which files each press replays from, and where the energy
// records restart, for no loads, one load and several.
func TestLoadPoint(t *testing.T) {
	segs := []int{1, 74, 95, 372, 385}
	for _, c := range []struct {
		loads  []int
		day    int
		press  int
		reload bool
	}{
		{nil, 1, 1, false},
		{nil, 9, 9, false},
		{[]int{1}, 1, 1, false},
		{[]int{1}, 58, 1, false},
		{segs, 1, 1, false},
		{segs, 73, 1, false},
		{segs, 74, 74, true},
		{segs, 75, 74, false},
		{segs, 94, 74, false},
		{segs, 95, 95, true},
		{segs, 371, 95, false},
		{segs, 372, 372, true},
		{segs, 384, 372, false},
		{segs, 385, 385, true},
		{segs, 550, 385, false},
	} {
		if press, reload := loadPoint(c.loads, c.day); press != c.press || reload != c.reload {
			t.Errorf("loadPoint(%v, %d) = %d, %v, want %d, %v", c.loads, c.day, press, reload, c.press, c.reload)
		}
	}
}

// gunzip returns the unpacked bytes of src.
func gunzip(t *testing.T, src string) []byte {
	t.Helper()
	data, err := os.ReadFile(src)
	if err != nil {
		t.Fatal(err)
	}
	zr, err := gzip.NewReader(bytes.NewReader(data))
	if err != nil {
		t.Fatalf("%s: %v", src, err)
	}
	raw, err := io.ReadAll(zr)
	if err != nil {
		t.Fatalf("%s: %v", src, err)
	}
	return raw
}

// writeInput writes raw to dir/name and returns the new path.
func writeInput(t *testing.T, dir, name string, raw []byte) string {
	t.Helper()
	dst := filepath.Join(dir, name)
	if err := os.WriteFile(dst, raw, 0o644); err != nil {
		t.Fatal(err)
	}
	return dst
}

// snapshotSco returns the .sco of one snapshot. A snapshot after day 1 can hold
// it as an XOR delta against prev, the .sco of the snapshot before.
func snapshotSco(t *testing.T, snap string, prev []byte) []byte {
	t.Helper()
	whole := filepath.Join(snap, "IBL5.sco.gz")
	if _, err := os.Stat(whole); err == nil {
		return gunzip(t, whole)
	}
	raw := gunzip(t, filepath.Join(snap, "IBL5.sco.xor.gz"))
	if len(raw) != len(prev) {
		t.Fatalf("%s: delta of %d bytes against a .sco of %d", snap, len(raw), len(prev))
	}
	for i := range raw {
		raw[i] ^= prev[i]
	}
	return raw
}

// drawSum returns the fns_sha256 of one game's draw wrapper names.
func drawSum(fns []string) string {
	sum := sha256.Sum256([]byte(strings.Join(fns, "\n")))
	return hex.EncodeToString(sum[:])
}

// jsbDraws returns the draw wrapper names of each game JSB played in one press.
func jsbDraws(t *testing.T, path string) [][]string {
	t.Helper()
	var games [][][]any // game, draw, [wrapper name, caller address]
	if err := json.Unmarshal(gunzip(t, path), &games); err != nil {
		t.Fatalf("%s: %v", path, err)
	}
	fns := make([][]string, len(games))
	for k, draws := range games {
		for i, d := range draws {
			var fn string
			if len(d) > 0 {
				fn, _ = d[0].(string)
			}
			if fn == "" {
				t.Fatalf("%s: game %d draw %d names no wrapper", path, k, i)
			}
			fns[k] = append(fns[k], fn)
		}
	}
	return fns
}

// readBoxes reads a box file replayDay wrote.
func readBoxes(t *testing.T, path string) []gameBox {
	t.Helper()
	data, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	var boxes []gameBox
	if err := json.Unmarshal(data, &boxes); err != nil {
		t.Fatal(err)
	}
	return boxes
}

// engineDraws returns the draw count and the fns_sha256 of each game in an
// engine_draws.jsonl. A draw past the recorded values fails the test.
func engineDraws(t *testing.T, path string, games int) (counts []int, sums []string) {
	t.Helper()
	data, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	fns := make([][]string, games)
	sc := bufio.NewScanner(bytes.NewReader(data))
	sc.Buffer(nil, 1<<24)
	for sc.Scan() {
		var line struct {
			Game      int    `json:"game"`
			I         int    `json:"i"`
			API       string `json:"api"`
			Fn        string `json:"fn"`
			Caller    string `json:"caller"`
			Exhausted bool   `json:"exhausted"`
		}
		if err := json.Unmarshal(sc.Bytes(), &line); err != nil {
			t.Fatal(err)
		}
		if line.Game < 0 || line.Game >= games {
			t.Fatalf("draw log names game %d of %d", line.Game, games)
		}
		if line.Exhausted || line.API != "raw" {
			t.Errorf("game %d draw %d: exhausted=%v api=%q caller=%s", line.Game, line.I, line.Exhausted, line.API, line.Caller)
		}
		fns[line.Game] = append(fns[line.Game], line.Fn)
	}
	if err := sc.Err(); err != nil {
		t.Fatal(err)
	}
	for _, f := range fns {
		counts = append(counts, len(f))
		sums = append(sums, drawSum(f))
	}
	return counts, sums
}

// TestRecordingGoldenReplay replays every press of each recording that
// JSB_RECORDING_DIR names, and requires JSB's exact box scores and draw sequence
// for every game. It also checks the golden against the recording's own files, so
// a wrong golden value never reads as an engine miss.
//
// The first check needs no recording, so it runs in CI too: a regular-season game
// replays its own .sch entry, without which no recording can match JSB.
func TestRecordingGoldenReplay(t *testing.T) {
	b := onePairBundle()
	got, err := replayGames(b, []backup.ScoGame{{VisitorTeamID: 1, HomeTeamID: 2, Date: "11-02"}})
	if err != nil || !reflect.DeepEqual(got, b.Schedule) {
		t.Fatalf("replayGames = %+v, %v, want the .sch entry %+v", got, err, b.Schedule)
	}
	dirs := filepath.SplitList(os.Getenv(recordingDirEnv))
	if len(dirs) == 0 {
		t.Skipf("set %s to a recording under jsb-native's parity/recordings to run", recordingDirEnv)
	}
	for _, dir := range dirs {
		base := filepath.Base(filepath.Clean(dir))
		t.Run(base, func(t *testing.T) {
			for _, rec := range recordingGoldens {
				if rec.name == base {
					replayRecording(t, dir, loadRecordingGolden(t, rec.file), rec.loads)
					return
				}
			}
			t.Fatalf("%s names %q, which has no golden", recordingDirEnv, base)
		})
	}
}

// Every recorded league runs with each offense focus and intensity at 0, and JSB
// then rolls no die for the handler's game plan. TestRecordingGoldenReplay needs a
// recording to see an extra roll, so this test looks for one in a fixture game.
func TestRecordingGoldenZeroOffenseSettingsTakeNoPlanDraw(t *testing.T) {
	planDraws := func(focus, intensity int) (plan, shotType int) {
		b := loadBundle(t)
		for i := range b.Players {
			b.Players[i].DCOf, b.Players[i].DCOi = focus, intensity
		}
		out, err := replayGame(b, b.Schedule[0], withStartPass(rawValues(11, 200000)), nil, newPractice(b.Players, nil), 0, false)
		if err != nil || out.Result == nil {
			t.Fatalf("replayGame: result %v, err %v", out.Result, err)
		}
		for _, d := range out.Draws {
			if slices.Contains(d.Chain, "sim.offenseGamePlan") {
				plan++
			}
			if slices.Contains(d.Chain, "sim.selectShotType") {
				shotType++
			}
		}
		return plan, shotType
	}
	if plan, shotType := planDraws(0, 0); plan != 0 || shotType == 0 {
		t.Errorf("settings at 0: %d game-plan draws and %d shot-type draws, want none and some", plan, shotType)
	}
	if plan, _ := planDraws(0, -1); plan == 0 {
		t.Error("intensity -1 took no game-plan draw, so the check above proves nothing")
	}
}

func replayRecording(t *testing.T, rec string, g recordingGolden, loads []int) {
	t.Helper()
	snapDir := func(day int) string { return filepath.Join(rec, "snap", fmt.Sprintf("day%d", day)) }
	carried := "" // the energy records the press before left
	preSco := snapshotSco(t, snapDir(1), nil)
	for _, d := range g.Days {
		press, reload := loadPoint(loads, d.Day)
		load := snapDir(press)
		if reload {
			carried = "" // a fresh load starts from cleared records
		}
		dayDir := filepath.Join(rec, fmt.Sprintf("day%d", d.Day))
		postSco := snapshotSco(t, snapDir(d.Day+1), preSco)
		in, out := t.TempDir(), t.TempDir()
		plr := writeInput(t, in, "league.plr", gunzip(t, filepath.Join(load, "IBL5.plr.gz")))
		sch := writeInput(t, in, "league.sch", gunzip(t, filepath.Join(load, "IBL5.sch.gz")))
		plb := writeInput(t, in, "league.plb", gunzip(t, filepath.Join(load, "IBL5.plb.gz")))
		pre := writeInput(t, in, "pre.sco", preSco)
		post := writeInput(t, in, "post.sco", postSco)
		replay := writeInput(t, in, "replay.json", gunzip(t, filepath.Join(dayDir, "replay.json.gz")))
		preSco = postSco
		if carried != "" {
			data, err := os.ReadFile(carried)
			if err != nil {
				t.Fatal(err)
			}
			writeInput(t, in, energyRecordsFile, data)
		}
		if err := replayDay(plr, sch, plb, pre, post, replay, out); err != nil {
			t.Fatalf("day %d: %v", d.Day, err)
		}
		carried = filepath.Join(out, energyRecordsFile)

		jsbBoxes := readBoxes(t, filepath.Join(out, "jsb_box.json"))
		jsbFns := jsbDraws(t, filepath.Join(dayDir, "jsb_draws.json.gz"))
		boxes := readBoxes(t, filepath.Join(out, "engine_box.json"))
		if n := len(d.Games); len(jsbBoxes) != n || len(jsbFns) != n || len(boxes) != n {
			t.Fatalf("day %d: golden holds %d games, the recording %d boxes and %d draw lists, the engine %d",
				d.Day, n, len(jsbBoxes), len(jsbFns), len(boxes))
		}
		counts, sums := engineDraws(t, filepath.Join(out, "engine_draws.jsonl"), len(d.Games))
		for k, want := range d.Games {
			goldenOK := true
			if n, sum := len(jsbFns[k]), drawSum(jsbFns[k]); n != want.Draws || sum != want.FnsSHA256 {
				t.Errorf("day %d game %d: golden draws (%d, %s), recording (%d, %s)", d.Day, k, want.Draws, want.FnsSHA256, n, sum)
				goldenOK = false
			}
			if !reflect.DeepEqual(jsbBoxes[k], want.Box) {
				t.Errorf("day %d game %d: golden box differs from the recording\ngolden    %+v\nrecording %+v", d.Day, k, want.Box, jsbBoxes[k])
				goldenOK = false
			}
			if !goldenOK {
				continue // a wrong golden can't judge the engine
			}
			if counts[k] != want.Draws || sums[k] != want.FnsSHA256 {
				t.Errorf("day %d game %d: engine draws (%d, %s), JSB (%d, %s)", d.Day, k, counts[k], sums[k], want.Draws, want.FnsSHA256)
			}
			if !reflect.DeepEqual(boxes[k], want.Box) {
				t.Errorf("day %d game %d: box score differs\nengine %+v\nJSB    %+v", d.Day, k, boxes[k], want.Box)
			}
		}
	}
}
