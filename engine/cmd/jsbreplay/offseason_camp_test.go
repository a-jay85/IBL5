package main

import (
	"fmt"
	"maps"
	"path/filepath"
	"testing"
)

// campFixture maps each file of a recorded phase folder to its committed copy.
// The bytes come from the JSB recording off-20261217-1826-camp.
var campFixture = map[string]string{
	"phase.json":                      "offseason-camp.phase.json",
	"replay.json":                     "offseason-camp-replay.json.gz",
	jsbDrawsName:                      "offseason-camp.jsb_draws.json.gz",
	jsbCallersName:                    "offseason-camp.jsb_callers.json.gz",
	filepath.Join("pre", "IBL5.plr"):  "offseason-camp.pre.plr.gz",
	filepath.Join("pre", "IBL5.lge"):  "offseason-camp.pre.lge.gz",
	filepath.Join("post", "IBL5.plr"): "offseason-camp.post.plr.gz",
	filepath.Join("post", "IBL5.lge"): "offseason-camp.post.lge.gz",
}

// materializeCampPhase is materializePhase for the Training Camp recording.
func materializeCampPhase(t *testing.T) string {
	t.Helper()
	return materializePhase(t, campFixture)
}

// campDiffGroup names the group one .plr diff entry is counted in: the field for
// a player, and the kind of row for a row with no player.
func campDiffGroup(d plrDiffEntry) string {
	switch {
	case d.PID != 0:
		return d.Field
	case d.Slot > 1440:
		return "team-row"
	default:
		return "blank-slot"
	}
}

// wantCampDiffGroups pins how many .plr fields still differ from JSB in each
// group. A group with no differences is left out. Lower a pin when a port closes
// differences; never raise one.
var wantCampDiffGroups = map[string]int{
	"blank-slot":  6434,
	"ordinal":     604,
	"player":      19,
	"rating2GA":   77,
	"rating2GP":   205,
	"rating3GA":   67,
	"rating3GP":   269,
	"ratingAST":   97,
	"ratingBLK":   97,
	"ratingDRB":   129,
	"ratingFTA":   76,
	"ratingFTP":   319,
	"ratingORB":   96,
	"ratingSTL":   182,
	"ratingTVR":   118,
	"realLife3GA": 289,
	"realLife3GM": 241,
	"realLifeAST": 306,
	"realLifeBLK": 316,
	"realLifeDRB": 305,
	"realLifeFGA": 318,
	"realLifeFGM": 335,
	"realLifeFTA": 288,
	"realLifeFTM": 371,
	"realLifeGP":  301,
	"realLifeMIN": 294,
	"realLifeORB": 292,
	"realLifePF":  315,
	"realLifeSTL": 278,
	"realLifeTVR": 317,
	"team-row":    219,
	"teamid":      164,
	"unk_331":     164,
	"unk_544":     209,
}

// TestOffseasonCampFixtureReplay replays the recorded Training Camp and compares
// the engine's draws with JSB's.
func TestOffseasonCampFixtureReplay(t *testing.T) {
	res := runOffseasonPhase(t, "camp", materializeCampPhase(t))
	got := fmt.Sprintf("match:%t draws_match:%t matched_draws:%d total_draws:%d",
		res.report.Match, res.diff.DrawsMatch, res.report.MatchedDraws, res.report.TotalDraws)
	if want := "match:false draws_match:false matched_draws:11268 total_draws:26629"; got != want {
		t.Errorf("report = %s, want %s: %+v", got, want, res.report)
	}
}

// TestOffseasonCampDiffRatchet counts the .plr fields that differ from JSB's
// save, by group.
func TestOffseasonCampDiffRatchet(t *testing.T) {
	res := runOffseasonPhase(t, "camp", materializeCampPhase(t))
	entries := map[string][]plrDiffEntry{}
	for _, d := range res.diff.Players {
		group := campDiffGroup(d)
		entries[group] = append(entries[group], d)
	}
	got := map[string]int{}
	for group, list := range entries {
		got[group] = len(list)
	}
	if maps.Equal(got, wantCampDiffGroups) {
		return
	}
	t.Errorf("diff groups = %v, want %v", got, wantCampDiffGroups)
	for group, list := range entries {
		if len(list) == wantCampDiffGroups[group] {
			continue
		}
		for _, d := range list[:min(5, len(list))] {
			t.Logf("%s: %+v", group, d)
		}
	}
}
