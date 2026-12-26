package main

import (
	"bytes"
	"encoding/json"
	"fmt"
	"maps"
	"os"
	"path/filepath"
	"slices"
	"strconv"
	"strings"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/offseason"
	"github.com/a-jay85/IBL5/engine/internal/rng"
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
	switch d.Field {
	case "line":
		return "line outside the rows"
	case "bytes":
		return "bytes"
	}
	switch {
	case d.PID != 0:
		return d.Field
	case d.Slot > 1440:
		return "team-row"
	default:
		return "blank-slot"
	}
}

// A byte difference has no PID or slot, so it must not count as a blank slot.
func TestDiffGroupsNameByteEntries(t *testing.T) {
	d := plrDiffEntry{Line: 2, Field: "bytes"}
	if got := campDiffGroup(d); got != "bytes" {
		t.Errorf("campDiffGroup = %q, want bytes", got)
	}
	if got := endSeasonDiffGroup(d); got != "bytes" {
		t.Errorf("endSeasonDiffGroup = %q, want bytes", got)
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

// Slot limits in the .plr: 28 teams of 30 slots, 4 blocks no team owns, then the
// free agents.
const (
	campLastTeamSlot   = 840
	campFirstFreeAgent = 961
	campLastPlayerSlot = 1440
)

// campSlots reads the rows of a .plr by slot, from 0 to 1440.
func campSlots(t *testing.T, plr []byte) map[int][]byte {
	t.Helper()
	slots := map[int][]byte{}
	for _, line := range bytes.Split(plr, []byte("\r\n")) {
		if len(line) < plrRecordLen {
			continue
		}
		if slot := campNum(line, 0, 4); slot <= campLastPlayerSlot {
			slots[slot] = line
		}
	}
	return slots
}

// campNum reads a number of the row. A blank one is 0.
func campNum(row []byte, off, width int) int {
	n, err := strconv.Atoi(strings.TrimSpace(string(row[off : off+width])))
	if err != nil {
		return 0
	}
	return n
}

func campPid(row []byte) int { return campNum(row, 38, 6) }

// playCamp plays the recorded Camp on JSB's own random values. It returns the rows
// of the save before it, JSB's save after it, and the engine's save after it.
func playCamp(t *testing.T) (pre, jsb, engine map[int][]byte) {
	t.Helper()
	dir := materializeCampPhase(t)
	in, err := loadPhaseFiles(dir)
	if err != nil {
		t.Fatal(err)
	}
	rf, err := readReplay(filepath.Join(dir, "replay.json"))
	if err != nil {
		t.Fatal(err)
	}
	res, err := runPhase(offseason.Camp, in, rf.Games[0])
	if err != nil || res.exhausted != nil {
		t.Fatalf("camp: err %v, exhausted %v", err, res.exhausted)
	}
	post, err := os.ReadFile(filepath.Join(dir, "post", "IBL5.plr"))
	if err != nil {
		t.Fatal(err)
	}
	return campSlots(t, in.PLR), campSlots(t, post), campSlots(t, res.post.PLR)
}

// TestCampDroppedPlayerMovesToFreeAgentSlot checks who moves to a free agent slot.
// In the recording no team holds more than 15 players, so nobody crosses slot 960:
// a team player gains a bird year and a free agent does not. Then the same save
// gets a team of 17. JSB releases the last two of its new order before it adds bird
// years (FUN_004603a0, decompile 45751-45813), so they gain none.
func TestCampDroppedPlayerMovesToFreeAgentSlot(t *testing.T) {
	const bird = 288
	pre, jsb, engine := playCamp(t)
	before := map[int]int{}
	for slot, row := range pre {
		before[campPid(row)] = slot
	}
	teamPlayers, agents := 0, 0
	for slot, row := range jsb {
		pid := campPid(row)
		if pid == 0 {
			continue
		}
		if got := campPid(engine[slot]); got != pid {
			t.Errorf("slot %d holds pid %d, JSB has %d", slot, got, pid)
		}
		was := before[pid]
		gained := campNum(row, bird, 2) - campNum(pre[was], bird, 2)
		if got := campNum(engine[slot], bird, 2) - campNum(pre[was], bird, 2); got != gained {
			t.Errorf("pid %d gains %d bird years, JSB adds %d", pid, got, gained)
		}
		want := 0
		if slot <= campLastTeamSlot {
			teamPlayers++
			want = 1
		} else {
			agents++
		}
		if gained != want || (was >= campFirstFreeAgent) != (slot >= campFirstFreeAgent) {
			t.Errorf("JSB moved pid %d from slot %d to %d and added %d bird years", pid, was, slot, gained)
		}
	}
	if teamPlayers != 370 || agents != 332 {
		t.Errorf("%d team players and %d free agents, want 370 and 332", teamPlayers, agents)
	}

	checkCampRelease(t, jsb)
}

// checkCampRelease puts two free agents on team 2, which has 15 players, and plays
// Camp. JSB's save after the recorded Camp says which free agents survive it.
func checkCampRelease(t *testing.T, jsb map[int][]byte) {
	t.Helper()
	const bird, team = 288, 44
	in, err := loadPhaseFiles(materializeCampPhase(t))
	if err != nil {
		t.Fatal(err)
	}
	in.PLR = bytes.Clone(in.PLR)
	rows := campSlots(t, in.PLR) // the rows share in.PLR's bytes
	survives := map[int]bool{}
	for _, row := range jsb {
		survives[campPid(row)] = true
	}
	var empty []int
	roster := map[int]int{} // bird years by pid
	for slot := 31; slot <= 60; slot++ {
		if pid := campPid(rows[slot]); pid != 0 {
			roster[pid] = campNum(rows[slot], bird, 2)
		} else {
			empty = append(empty, slot)
		}
	}
	for slot := campFirstFreeAgent; len(roster) < 17; slot++ {
		pid := campPid(rows[slot])
		if pid == 0 || !survives[pid] {
			continue
		}
		to, from := rows[empty[0]], rows[slot]
		empty = empty[1:]
		blank := bytes.Clone(to[4:plrRecordLen])
		copy(to[4:plrRecordLen], from[4:plrRecordLen])
		copy(from[4:plrRecordLen], blank)
		copy(to[team:team+2], " 2")
		roster[pid] = campNum(to, bird, 2)
	}

	out, err := offseason.Camp(in, rng.New(1))
	if err != nil {
		t.Fatal(err)
	}
	kept, released := 0, 0
	for slot, row := range campSlots(t, out.PLR) {
		years, ours := roster[campPid(row)]
		if !ours {
			continue
		}
		got, tid := campNum(row, bird, 2), campNum(row, team, 2)
		if slot >= 31 && slot <= 45 {
			kept++
			if got != years+1 || tid != 2 {
				t.Errorf("kept pid %d has %d bird years on team %d, want %d on team 2", campPid(row), got, tid, years+1)
			}
			continue
		}
		released++
		if slot < campFirstFreeAgent || got != years || tid != 0 {
			t.Errorf("released pid %d is in slot %d with %d bird years on team %d, want a free agent slot, %d years and team 0",
				campPid(row), slot, got, tid, years)
		}
	}
	if kept != 15 || released != 2 {
		t.Errorf("team 2 keeps %d and releases %d, want 15 and 2", kept, released)
	}
}

// TestCampRookieRatingsPass compares the stat line and ratings of every player in
// his first two seasons with JSB's. Loop A of FUN_00461b30 only adds up the league
// totals that scale them, so a wrong total shows up here.
func TestCampRookieRatingsPass(t *testing.T) {
	const exp, statLine, statLineEnd, ratings, ratingsEnd = 286, 52, 112, 555, 591
	pre, jsb, engine := playCamp(t)
	before := map[int][]byte{}
	for _, row := range pre {
		before[campPid(row)] = row
	}
	checked, changed := 0, 0
	for slot, row := range jsb {
		pid := campPid(row)
		if pid == 0 || campNum(row, exp, 2) > 2 {
			continue
		}
		checked++
		for name, span := range map[string][2]int{"stat line": {statLine, statLineEnd}, "ratings": {ratings, ratingsEnd}} {
			want, got := row[span[0]:span[1]], engine[slot][span[0]:span[1]]
			if !bytes.Equal(got, want) {
				t.Errorf("pid %d %s = %q, JSB has %q", pid, name, got, want)
			}
			if !bytes.Equal(want, before[pid][span[0]:span[1]]) {
				changed++
			}
		}
	}
	if checked < 100 || changed < 100 {
		t.Errorf("%d young players checked and %d spans changed by Camp, want at least 100 of each", checked, changed)
	}
}

// TestCampEmptyBlockTurnover pins the junk turnover rating of slots 841 to 960. In
// this recording it follows the games saved in the slot: -1270 for 0 and -740 for
// 1. Real saves after a Camp hold 99 there whatever the games are, so the number is
// not taken from the save, and the engine keeps 99.
func TestCampEmptyBlockTurnover(t *testing.T) {
	const games, turnover = 52, 585
	junk := map[int]int{0: -1270, 1: -740}
	_, jsb, engine := playCamp(t)
	counts := map[int]int{}
	for slot := campLastTeamSlot + 1; slot < campFirstFreeAgent; slot++ {
		gp := campNum(jsb[slot], games, 4)
		counts[gp]++
		// The number is too long for its 3 bytes, and the row is longer by the rest.
		if got := campNum(jsb[slot], turnover, 3+len(jsb[slot])-plrRecordLen); got != junk[gp] {
			t.Errorf("JSB's slot %d with %d games has turnover rating %d, want %d", slot, gp, got, junk[gp])
		}
		if got := campNum(engine[slot], turnover, 3); got != 99 {
			t.Errorf("the engine's slot %d has turnover rating %d, want 99", slot, got)
		}
	}
	if counts[0] != 63 || counts[1] != 57 {
		t.Errorf("empty slots by games = %v, want 63 with 0 and 57 with 1", counts)
	}
}

// TestCampAlignsJunkRatingWidth checks when the old bytes under JSB's junk ratings
// leave the compare: 63 numbers of 5 digits and signs and 57 of 4, in 3-byte columns.
func TestCampAlignsJunkRatingWidth(t *testing.T) {
	const engEnd, jsbEnd = 975009, 975192
	dir := materializeCampPhase(t)
	in, err := loadPhaseFiles(dir)
	if err != nil {
		t.Fatal(err)
	}
	rf, err := readReplay(filepath.Join(dir, "replay.json"))
	if err != nil {
		t.Fatal(err)
	}
	res, err := runPhase(offseason.Camp, in, rf.Games[0])
	if err != nil || res.exhausted != nil {
		t.Fatalf("camp: err %v, exhausted %v", err, res.exhausted)
	}
	jsb, err := os.ReadFile(filepath.Join(dir, "post", "IBL5.plr"))
	if err != nil {
		t.Fatal(err)
	}
	eng := res.post.PLR
	align := func(jsb, eng []byte) []byte {
		t.Helper()
		out, err := alignJunkWidth(in.PLR, jsb, eng)
		if err != nil {
			t.Fatal(err)
		}
		return out
	}

	t.Run("recording", func(t *testing.T) {
		got := align(jsb, eng)
		if len(got) != len(eng)-183 || !bytes.Equal(got[engEnd:], jsb[jsbEnd:]) {
			t.Errorf("%d of %d bytes left, want 183 fewer and JSB's bytes after the rows", len(got), len(eng))
		}
	})
	t.Run("not the old bytes", func(t *testing.T) {
		bad := bytes.Clone(eng)
		bad[engEnd] = 'x'
		if got := align(jsb, bad); !bytes.Equal(got, bad) {
			t.Error("bytes that are not in the old file left the compare")
		}
	})
	t.Run("unexplained width", func(t *testing.T) {
		// The last row loses a byte, so the junk ratings no longer explain the gap.
		short := slices.Concat(jsb[:jsbEnd-3], jsb[jsbEnd-2:])
		if got := align(short, eng); !bytes.Equal(got, eng) {
			t.Error("a gap of 182 bytes was taken for the 183 of the junk ratings")
		}
	})
	t.Run("short file", func(t *testing.T) {
		few := eng[:1000*(plrRecordLen+2)]
		if got := align(jsb, few); !bytes.Equal(got, few) {
			t.Error("a file of 1000 rows was cut")
		}
	})
}
