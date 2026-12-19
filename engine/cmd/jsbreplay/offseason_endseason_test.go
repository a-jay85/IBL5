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
// differences; never raise one. It is empty, so the replay is clean. The height and
// weight that JSB rolls while it opens the file are listed in LoadRolled instead.
var wantEndSeasonDiffGroups = map[string]int{}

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
