package main

import (
	"bytes"
	"compress/gzip"
	"encoding/json"
	"fmt"
	"io"
	"maps"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/offseason"
)

// endSeasonFixture maps each file of a recorded phase folder to its committed
// copy. The bytes come from the JSB recording off-20261217-1114-end-season. That
// recording has no pre .sch or .frn, so those two come from the recording
// rec-20261216-1404, whose checkpoint save holds the same .plr and .lge.
var endSeasonFixture = map[string]string{
	"phase.json":                      "offseason-end-season.phase.json",
	"replay.json":                     "offseason-end-season-replay.json.gz",
	jsbDrawsName:                      "offseason-end-season.jsb_draws.json.gz",
	jsbCallersName:                    "offseason-end-season.jsb_callers.json.gz",
	filepath.Join("pre", "IBL5.plr"):  "offseason-end-season.pre.plr.gz",
	filepath.Join("pre", "IBL5.lge"):  "offseason-end-season.pre.lge.gz",
	filepath.Join("pre", "IBL5.sch"):  "offseason-end-season.pre.sch.gz",
	filepath.Join("pre", "IBL5.frn"):  "offseason-end-season.pre.frn.gz",
	filepath.Join("post", "IBL5.plr"): "offseason-end-season.post.plr.gz",
	filepath.Join("post", "IBL5.lge"): "offseason-end-season.post.lge.gz",
	// The IBL5.ret JSB's End Season wrote, from the same recording's save/ folder.
	// It sits under post/ so readSaveFile never hands it to EndSeason as input.
	// offseason-camp.pre.ret.gz is a different file: the 1826 Camp recording read it.
	filepath.Join("post", "IBL5.ret"): "offseason-end-season.save.ret.gz",
}

// materializeEndSeasonPhase is materializePhase for the End Season recording.
func materializeEndSeasonPhase(t *testing.T) string {
	t.Helper()
	return materializePhase(t, endSeasonFixture)
}

// materializePhase lays a committed recording out as the phase folder that
// -phase-dir reads, and returns that folder. The map goes from each file of the
// phase folder to its name under testdata.
func materializePhase(t *testing.T, fixtures map[string]string) string {
	t.Helper()
	dir := t.TempDir()
	for name, fixture := range fixtures {
		data, err := os.ReadFile(filepath.Join("testdata", fixture))
		if err != nil {
			t.Fatalf("fixture %s: %v", fixture, err)
		}
		if filepath.Ext(fixture) == ".gz" {
			zr, err := gzip.NewReader(bytes.NewReader(data))
			if err != nil {
				t.Fatalf("fixture %s: %v", fixture, err)
			}
			if data, err = io.ReadAll(zr); err != nil {
				t.Fatalf("fixture %s: %v", fixture, err)
			}
		}
		path := filepath.Join(dir, name)
		if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(path, data, 0o600); err != nil {
			t.Fatal(err)
		}
	}
	return dir
}

// endSeasonLoadRollSlots lists the 608-byte team rows of the recorded pre file
// whose 607-column read gives a height or weight of 0. JSB rolls both values in
// FUN_0057ce80 while it opens the file, before the recording starts, so no port
// can reach them.
var endSeasonLoadRollSlots = map[int]bool{
	1442: true, 1443: true, 1445: true, 1446: true, 1448: true, 1449: true, 1450: true, 1453: true,
	1459: true, 1461: true, 1462: true, 1464: true, 1466: true, 1467: true, 1468: true,
}

// endSeasonDiffGroup names the group one .plr diff entry is counted in. A row
// with no player is a team row when its slot is above 1440, the last player slot.
func endSeasonDiffGroup(d plrDiffEntry) string {
	switch d.Field {
	case "line":
		return "line outside the rows"
	case "bytes":
		return "bytes"
	}
	switch {
	case d.PID != 0 && d.Field == "freeAgentSigningFlag":
		return "signing-flag"
	case d.PID != 0:
		return "player"
	case d.Slot > 1440:
		return "team-row"
	default:
		return "blank-slot"
	}
}

// wantEndSeasonDiffGroups pins how many .plr fields still differ from JSB in each
// group. A group with no differences is left out. Lower a pin when a port closes
// differences; never raise one. No row differs. The height and weight that JSB
// rolls while it opens the file are listed in LoadRolled instead.
var wantEndSeasonDiffGroups = map[string]int{
	// The engine does not write the lines after the last row the way JSB does. See the follow-up to a-jay85/IBL5-backlog#2504.
	"line outside the rows": 1,
}

// TestOffseasonEndSeasonLoadRolledRows checks that the fields left out of the
// compare are the height and weight of the 15 rolled rows, and nothing else.
func TestOffseasonEndSeasonLoadRolledRows(t *testing.T) {
	res := runOffseasonDir(t, materializeEndSeasonPhase(t))
	got := map[string]bool{}
	for _, d := range res.diff.LoadRolled {
		if d.PID != 0 || !endSeasonLoadRollSlots[d.Slot] || (d.Field != "heightInches" && d.Field != "weight") {
			t.Errorf("left out of the compare: %+v", d)
		}
		got[fmt.Sprintf("%d %s", d.Slot, d.Field)] = true
	}
	if want := 2 * len(endSeasonLoadRollSlots); len(got) != want || len(res.diff.LoadRolled) != want {
		t.Errorf("%d fields left out (%d distinct), want %d", len(res.diff.LoadRolled), len(got), want)
	}
}

// TestOffseasonEndSeasonFixtureReplay replays the recorded End Season and compares
// the engine's draws with JSB's.
func TestOffseasonEndSeasonFixtureReplay(t *testing.T) {
	res := runOffseasonDir(t, materializeEndSeasonPhase(t))
	got := fmt.Sprintf("match:%t draws_match:%t matched_draws:%d total_draws:%d",
		res.report.Match, res.diff.DrawsMatch, res.report.MatchedDraws, res.report.TotalDraws)
	if want := "match:true draws_match:true matched_draws:64365 total_draws:64365"; got != want {
		t.Errorf("report = %s, want %s: %+v", got, want, res.report)
	}

	// Before seasonEndRolls was ported the report was match:false with
	// matched_draws:64115. Every draw from there on is one of its rolls.
	const firstSeasonEndRoll = 64115
	data, err := os.ReadFile(filepath.Join(res.out, "engine_draws.jsonl"))
	if err != nil {
		t.Fatal(err)
	}
	rolls := 0
	for i, text := range strings.Split(strings.TrimSpace(string(data)), "\n") {
		var line drawLine
		if err := json.Unmarshal([]byte(text), &line); err != nil {
			t.Fatalf("draw %d: %v", i, err)
		}
		isRoll := line.Caller == "offseason.seasonEndRolls"
		if isRoll != (i >= firstSeasonEndRoll) {
			t.Fatalf("draw %d is made by %s; seasonEndRolls must make draw %d and every later one, and none before",
				i, line.Caller, firstSeasonEndRoll)
		}
		if isRoll {
			rolls++
		}
	}
	if rolls != 250 {
		t.Errorf("seasonEndRolls made %d draws, want 250", rolls)
	}
}

// TestOffseasonEndSeasonDiffRatchet counts the .plr fields that differ from JSB's
// save, by group.
func TestOffseasonEndSeasonDiffRatchet(t *testing.T) {
	res := runOffseasonDir(t, materializeEndSeasonPhase(t))
	entries := map[string][]plrDiffEntry{}
	for _, d := range res.diff.Players {
		group := endSeasonDiffGroup(d)
		entries[group] = append(entries[group], d)
	}
	got := map[string]int{}
	for group, list := range entries {
		got[group] = len(list)
	}
	if maps.Equal(got, wantEndSeasonDiffGroups) {
		return
	}
	t.Errorf("diff groups = %v, want %v", got, wantEndSeasonDiffGroups)
	for group, list := range entries {
		if len(list) == wantEndSeasonDiffGroups[group] {
			continue
		}
		for _, d := range list[:min(5, len(list))] {
			t.Logf("%s: %+v", group, d)
		}
	}
}

// endSeasonRet runs End Season on the recorded pre files and returns the IBL5.ret
// it wrote. in carries any extra input, such as a junk RET.
func endSeasonRet(t *testing.T, in offseason.Files) []byte {
	t.Helper()
	dir := materializeEndSeasonPhase(t)
	var err error
	if in.PLR, err = os.ReadFile(filepath.Join(dir, "pre", "IBL5.plr")); err != nil {
		t.Fatal(err)
	}
	if in.LGE, err = os.ReadFile(filepath.Join(dir, "pre", "IBL5.lge")); err != nil {
		t.Fatal(err)
	}
	rf, err := readReplay(filepath.Join(dir, "replay.json"))
	if err != nil {
		t.Fatal(err)
	}
	res, err := runPhase(offseason.EndSeason, in, rf.Games[0])
	if err != nil {
		t.Fatal(err)
	}
	if res.exhausted != nil {
		t.Fatalf("End Season ran out of recorded draws: %v", res.exhausted)
	}
	return res.post.RET
}

// jsbRet reads the IBL5.ret JSB wrote at End Season, from the materialized phase.
func jsbRet(t *testing.T) []byte {
	t.Helper()
	want, err := os.ReadFile(filepath.Join(materializeEndSeasonPhase(t), "post", "IBL5.ret"))
	if err != nil {
		t.Fatal(err)
	}
	return want
}

// compareRet fails the test when got differs from JSB's file, and logs both
// files' 32 name lines so the diff names the missing or extra retirees.
func compareRet(t *testing.T, got, want []byte) {
	t.Helper()
	if bytes.Equal(got, want) {
		return
	}
	t.Errorf("IBL5.ret is %d bytes and differs from JSB's %d bytes", len(got), len(want))
	lines := func(b []byte) []string {
		all := strings.Split(strings.ReplaceAll(string(b), "\r", ""), "\n")
		return all[:min(32, len(all))]
	}
	t.Logf("engine lines: %q", lines(got))
	t.Logf("JSB lines:    %q", lines(want))
}

// TestOffseasonEndSeasonRetMatchesJSB compares the IBL5.ret End Season writes
// with the 16000-byte file JSB wrote at the same step.
func TestOffseasonEndSeasonRetMatchesJSB(t *testing.T) {
	compareRet(t, endSeasonRet(t, offseason.Files{}), jsbRet(t))
}

// TestOffseasonEndSeasonRetIgnoresInput checks that End Season replaces IBL5.ret
// and never passes its input through.
func TestOffseasonEndSeasonRetIgnoresInput(t *testing.T) {
	compareRet(t, endSeasonRet(t, offseason.Files{RET: bytes.Repeat([]byte("x"), 16000)}), jsbRet(t))
}

// campReport runs the recorded Camp with ret as its IBL5.ret and returns the
// report line the Camp replay test pins.
func campReport(t *testing.T, ret []byte) string {
	t.Helper()
	dir := materializeCampPhase(t)
	if err := os.WriteFile(filepath.Join(dir, "pre", "IBL5.ret"), ret, 0o600); err != nil {
		t.Fatal(err)
	}
	res := runOffseasonPhase(t, "camp", dir)
	return fmt.Sprintf("match:%t draws_match:%t matched_draws:%d total_draws:%d",
		res.report.Match, res.diff.DrawsMatch, res.report.MatchedDraws, res.report.TotalDraws)
}

// TestOffseasonEndSeasonRetFeedsCamp runs the recorded Camp on the IBL5.ret End
// Season computed and expects the report TestOffseasonCampFixtureReplay pins.
func TestOffseasonEndSeasonRetFeedsCamp(t *testing.T) {
	got := campReport(t, endSeasonRet(t, offseason.Files{}))
	if want := "match:true draws_match:true matched_draws:26629 total_draws:26629"; got != want {
		t.Errorf("Camp on the computed .ret: report = %s, want %s", got, want)
	}
	// Negative control: with no retirees named, Camp makes other draws, so the
	// feed is what the match depends on.
	blank := bytes.Repeat([]byte(" 0\r\n"), 32)
	blank = append(blank, bytes.Repeat([]byte{' '}, 16000-len(blank))...)
	if other := campReport(t, blank); other == got {
		t.Errorf("Camp on a blank .ret gives the same report %s; the retiree names must change its draws", other)
	}
}
