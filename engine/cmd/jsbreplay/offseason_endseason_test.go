package main

import (
	"bytes"
	"compress/gzip"
	"io"
	"maps"
	"os"
	"path/filepath"
	"testing"
)

// endSeasonFixture maps each file of a recorded phase folder to its committed
// copy. The bytes come from the JSB recording off-20261217-1114-end-season.
var endSeasonFixture = map[string]string{
	"phase.json":                      "offseason-end-season.phase.json",
	"replay.json":                     "offseason-end-season-replay.json.gz",
	jsbDrawsName:                      "offseason-end-season.jsb_draws.json.gz",
	jsbCallersName:                    "offseason-end-season.jsb_callers.json.gz",
	filepath.Join("pre", "IBL5.plr"):  "offseason-end-season.pre.plr.gz",
	filepath.Join("pre", "IBL5.lge"):  "offseason-end-season.pre.lge.gz",
	filepath.Join("post", "IBL5.plr"): "offseason-end-season.post.plr.gz",
	filepath.Join("post", "IBL5.lge"): "offseason-end-season.post.lge.gz",
}

// materializeEndSeasonPhase lays the committed recording out as the phase folder
// that -phase-dir reads, and returns that folder.
func materializeEndSeasonPhase(t *testing.T) string {
	t.Helper()
	dir := t.TempDir()
	for name, fixture := range endSeasonFixture {
		data, err := os.ReadFile(filepath.Join("testdata", fixture))
		if err != nil {
			t.Fatalf("End Season fixture %s: %v", fixture, err)
		}
		if filepath.Ext(fixture) == ".gz" {
			zr, err := gzip.NewReader(bytes.NewReader(data))
			if err != nil {
				t.Fatalf("End Season fixture %s: %v", fixture, err)
			}
			if data, err = io.ReadAll(zr); err != nil {
				t.Fatalf("End Season fixture %s: %v", fixture, err)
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
// differences; never raise one.
var wantEndSeasonDiffGroups = map[string]int{
	"team-row":     690,
	"blank-slot":   465,
	"signing-flag": 58,
	"player":       10,
}

// TestOffseasonEndSeasonFixtureReplay replays the recorded End Season and compares
// the engine's draws with JSB's.
func TestOffseasonEndSeasonFixtureReplay(t *testing.T) {
	res := runOffseasonDir(t, materializeEndSeasonPhase(t))
	got := res.report
	if got.Match || got.MatchedDraws != 64115 || got.TotalDraws != 64365 {
		t.Errorf("draws = match %t, %d of %d matched, want match false, 64115 of 64365: %+v",
			got.Match, got.MatchedDraws, got.TotalDraws, got)
	}
	if res.diff.DrawsMatch != got.Match {
		t.Errorf("plr_diff.json draws_match = %t, want %t", res.diff.DrawsMatch, got.Match)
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
