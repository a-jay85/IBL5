package main

import (
	"bytes"
	"encoding/json"
	"fmt"
	"maps"
	"os"
	"path/filepath"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/offseason"
)

// campFixture maps each file of a recorded phase folder to its committed copy.
// The bytes come from the JSB recording off-20261217-1826-camp. That recording
// kept only the .plr and .lge from before the phase. The .frn comes from the save
// the recording started from, and the .ret from the JSB folder it ran in.
var campFixture = map[string]string{
	"phase.json":                      "offseason-camp.phase.json",
	"replay.json":                     "offseason-camp-replay.json.gz",
	jsbDrawsName:                      "offseason-camp.jsb_draws.json.gz",
	jsbCallersName:                    "offseason-camp.jsb_callers.json.gz",
	filepath.Join("pre", "IBL5.plr"):  "offseason-camp.pre.plr.gz",
	filepath.Join("pre", "IBL5.lge"):  "offseason-camp.pre.lge.gz",
	filepath.Join("pre", "IBL5.frn"):  "offseason-camp.pre.frn.gz",
	filepath.Join("pre", "IBL5.ret"):  "offseason-camp.pre.ret.gz",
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
var wantCampDiffGroups = map[string]int{}

// TestOffseasonCampJunkRatings pins the ratings left out of the compare: one for
// each of the empty slots 841 to 960, and nothing else.
func TestOffseasonCampJunkRatings(t *testing.T) {
	res := runOffseasonPhase(t, "camp", materializeCampPhase(t))
	slots := map[int]bool{}
	for _, d := range res.diff.JunkRatings {
		if d.PID != 0 || d.Field != "ratingTVR" || d.Slot < 841 || d.Slot > 960 {
			t.Errorf("left out of the compare: %+v", d)
		}
		slots[d.Slot] = true
	}
	if len(slots) != 120 || len(res.diff.JunkRatings) != 120 {
		t.Errorf("%d ratings left out over %d slots, want 120 of each", len(res.diff.JunkRatings), len(slots))
	}
}

// TestOffseasonCampFixtureReplay replays the recorded Training Camp and compares
// the engine's draws with JSB's. The pin was match:false matched_draws:11268
// before loop B read JSB's roster order and the port made the new prospects.
func TestOffseasonCampFixtureReplay(t *testing.T) {
	res := runOffseasonPhase(t, "camp", materializeCampPhase(t))
	got := fmt.Sprintf("match:%t draws_match:%t matched_draws:%d total_draws:%d",
		res.report.Match, res.diff.DrawsMatch, res.report.MatchedDraws, res.report.TotalDraws)
	if want := "match:true draws_match:true matched_draws:26629 total_draws:26629"; got != want {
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

// Addresses in JSB's loop B, from the recorded caller log. Loop B makes one slot
// roll for each of the 1440 player slots, then 14 stat rolls when it holds one.
const (
	campLoopBDraws  = 11268
	campSlotRollPC  = 0x463797
	campFirstStatPC = 0x4637d4
	campLastStatPC  = 0x4639ba
)

// rawCallers reads the recorded return addresses, one per draw.
func rawCallers(t *testing.T, dir string) []*int64 {
	t.Helper()
	data, err := os.ReadFile(filepath.Join(dir, jsbCallersName))
	if err != nil {
		t.Fatal(err)
	}
	var log struct {
		Games [][]*int64 `json:"games"`
	}
	if err := json.Unmarshal(data, &log); err != nil {
		t.Fatal(err)
	}
	if len(log.Games) != 1 {
		t.Fatalf("caller log has %d lists, want 1", len(log.Games))
	}
	return log.Games[0]
}

// campDraws reads the draw log the replay wrote, one line per draw.
func campDraws(t *testing.T, res offseasonResult) []drawLine {
	t.Helper()
	data, err := os.ReadFile(filepath.Join(res.out, "engine_draws.jsonl"))
	if err != nil {
		t.Fatal(err)
	}
	var lines []drawLine
	for _, l := range bytes.Split(bytes.TrimSpace(data), []byte("\n")) {
		var d drawLine
		if err := json.Unmarshal(l, &d); err != nil {
			t.Fatal(err)
		}
		lines = append(lines, d)
	}
	return lines
}

// TestOffseasonCampLoopBSiteOrder compares loop B draw by draw on the call site,
// so it fails when JSB and the engine disagree on which slots hold a player. The
// fixture replay sees one JSB routine for the whole loop and cannot tell.
func TestOffseasonCampLoopBSiteOrder(t *testing.T) {
	dir := materializeCampPhase(t)
	callers := rawCallers(t, dir)
	draws := campDraws(t, runOffseasonPhase(t, "camp", dir))
	if len(callers) < campLoopBDraws || len(draws) < campLoopBDraws {
		t.Fatalf("%d recorded and %d engine draws, want %d", len(callers), len(draws), campLoopBDraws)
	}
	const slotSite, statSite = "offseason.slotRoll", "offseason.statRoll"
	counts := map[string]int{}
	slot, misses := 0, 0
	for i, pc := range callers[:campLoopBDraws] {
		var want string
		switch {
		case pc == nil:
			t.Fatalf("draw %d has no recorded call site", i)
		case *pc == campSlotRollPC:
			want = slotSite
			slot++
		case *pc >= campFirstStatPC && *pc <= campLastStatPC:
			want = statSite
		default:
			t.Fatalf("draw %d comes from %#x, which is not in loop B", i, *pc)
		}
		counts[want]++
		if got := draws[i].Caller; got != want {
			t.Errorf("draw %d, slot %d: engine %s, JSB %s", i, slot, got, want)
			if misses++; misses == 5 {
				t.FailNow()
			}
		}
	}
	if counts[slotSite] != 1440 || counts[statSite] != 9828 {
		t.Errorf("loop B draws = %v, want 1440 slot rolls and 9828 stat rolls", counts)
	}
}

// campConfidenceStart is the first draw of the confidence rolls, right after the
// last draw for the new prospects.
const campConfidenceStart = 25029

// wantCampProspectDraws counts the draws JSB takes in each routine while it makes
// the 96 prospects of the next draft.
var wantCampProspectDraws = map[string]int{
	"FUN_00496e60": 2361, // names, ages, traits and potential
	"FUN_0049ce40": 9655, // the players their stats come from
	"FUN_0044e640": 1031, // group ratings and the rolls for the peak age
	"FUN_0057ce80": 714,  // height and weight
}

// TestOffseasonCampProspectDraws checks that the prospects are made between loop B
// and the confidence rolls, with JSB's count of draws in each routine.
func TestOffseasonCampProspectDraws(t *testing.T) {
	draws := campDraws(t, runOffseasonPhase(t, "camp", materializeCampPhase(t)))
	if len(draws) < campConfidenceStart {
		t.Fatalf("%d engine draws, want more than %d", len(draws), campConfidenceStart)
	}
	got := map[string]int{}
	for i, d := range draws {
		fn := offseason.DrawSites[d.Caller]
		switch {
		case i < campLoopBDraws:
			if fn != "FUN_00461b30" {
				t.Fatalf("draw %d is %s in %s, want loop B", i, d.Caller, fn)
			}
		case i < campConfidenceStart:
			if wantCampProspectDraws[fn] == 0 {
				t.Fatalf("draw %d is %s in %s, want a prospect routine", i, d.Caller, fn)
			}
			got[fn]++
		case fn != "FUN_00414b10":
			t.Fatalf("draw %d is %s in %s, want a confidence roll", i, d.Caller, fn)
		}
	}
	if !maps.Equal(got, wantCampProspectDraws) {
		t.Errorf("prospect draws = %v, want %v", got, wantCampProspectDraws)
	}
}
