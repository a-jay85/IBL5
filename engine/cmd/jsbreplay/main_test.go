package main

import (
	"bytes"
	"encoding/json"
	"os"
	"path/filepath"
	"reflect"
	"strings"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/backup"
	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/result"
	"github.com/a-jay85/IBL5/engine/internal/rng"
	"github.com/a-jay85/IBL5/engine/internal/sim"
)

func loadBundle(t *testing.T) bundle.Bundle {
	t.Helper()
	in, err := os.ReadFile(filepath.Join("..", "..", "internal", "sim", "testdata", "bundle.json"))
	if err != nil {
		t.Fatalf("read fixture: %v", err)
	}
	b, err := bundle.Decode(in)
	if err != nil {
		t.Fatalf("decode fixture: %v", err)
	}
	return b
}

// startPassValues are the 60 leading values every recorded game opens with: the
// draws of JSB's start-of-game record pass.
func startPassValues() []int {
	vals := make([]int, sim.GameStartPassDraws)
	for i := range vals {
		vals[i] = i * 541 % 32768
	}
	return vals
}

// withStartPass puts the start-of-game pass values in front of a game's own values.
func withStartPass(vals []int) []int {
	return append(startPassValues(), vals...)
}

func rawValues(seed uint64, n int) []int {
	src := rng.New(seed)
	vals := make([]int, n)
	for i := range vals {
		vals[i] = src.Raw()
	}
	return vals
}

func TestDayGamesReturnsAppendedRecords(t *testing.T) {
	g1 := backup.ScoGame{VisitorTeamID: 1, HomeTeamID: 2, VisitorScore: 90}
	g2 := backup.ScoGame{VisitorTeamID: 3, HomeTeamID: 4, VisitorScore: 80}
	g3 := backup.ScoGame{VisitorTeamID: 5, HomeTeamID: 6, VisitorScore: 70}

	got, err := dayGames([]backup.ScoGame{g1}, []backup.ScoGame{g1, g2, g3})
	if err != nil {
		t.Fatalf("dayGames: %v", err)
	}
	if want := []backup.ScoGame{g2, g3}; !reflect.DeepEqual(got, want) {
		t.Errorf("got %v, want %v", got, want)
	}

	t.Run("post shorter", func(t *testing.T) {
		_, err := dayGames([]backup.ScoGame{g1, g2}, []backup.ScoGame{g1})
		if err == nil || !strings.Contains(err.Error(), "sco not append-only") {
			t.Errorf("err = %v, want sco not append-only", err)
		}
	})
	t.Run("same length one record differs", func(t *testing.T) {
		changed := g2
		changed.VisitorScore++
		_, err := dayGames([]backup.ScoGame{g1, g2}, []backup.ScoGame{g1, changed})
		if err == nil || !strings.Contains(err.Error(), "sco not append-only") {
			t.Errorf("err = %v, want sco not append-only", err)
		}
	})
}

func TestReplayGameWritesDrawLog(t *testing.T) {
	b := loadBundle(t)
	values := withStartPass(rawValues(11, 200000))
	out, err := replayGame(b, b.Schedule[0], values, nil, newPractice(b.Players, nil), 0)
	if err != nil {
		t.Fatalf("replayGame: %v", err)
	}
	if out.Exhausted != nil || out.Result == nil {
		t.Fatalf("game exhausted with %d values", len(values))
	}
	var buf bytes.Buffer
	if err := writeDrawLines(&buf, 0, values, out); err != nil {
		t.Fatalf("writeDrawLines: %v", err)
	}
	lines := strings.Split(strings.TrimSpace(buf.String()), "\n")
	if len(lines) == 0 || len(lines) != len(out.Draws) {
		t.Fatalf("%d lines for %d draws", len(lines), len(out.Draws))
	}
	mapped := 0
	for i, l := range lines {
		var d drawLine
		if err := json.Unmarshal([]byte(l), &d); err != nil {
			t.Fatalf("line %d: %v", i, err)
		}
		if d.Caller == "" {
			t.Fatalf("line %d: empty caller", i)
		}
		if d.Fn != sim.DrawSites[d.Caller] {
			t.Fatalf("line %d: fn %q, want DrawSites[%q] = %q", i, d.Fn, d.Caller, sim.DrawSites[d.Caller])
		}
		if i >= len(startPassValues()) && d.Fn != "" {
			mapped++
		}
		if d.V != values[i] {
			t.Fatalf("line %d: v %d, want input %d", i, d.V, values[i])
		}
	}
	if mapped == 0 {
		t.Error("no game draw line carried a non-empty fn; the fn lookup is not wired")
	}
}

func TestReplayGameExhaustionIsExtraDraw(t *testing.T) {
	b := loadBundle(t)
	values := withStartPass(rawValues(11, 10))
	out, err := replayGame(b, b.Schedule[0], values, nil, newPractice(b.Players, nil), 0)
	if err != nil {
		t.Fatalf("replayGame: %v", err)
	}
	if out.Exhausted == nil || out.Result != nil {
		t.Fatalf("want an exhausted game, got %+v", out)
	}
	var buf bytes.Buffer
	if err := writeDrawLines(&buf, 4, values, out); err != nil {
		t.Fatalf("writeDrawLines: %v", err)
	}
	lines := strings.Split(strings.TrimSpace(buf.String()), "\n")
	if len(lines) != 71 {
		t.Fatalf("%d lines, want 70 draws + 1 exhausted marker", len(lines))
	}
	var last exhaustedLine
	if err := json.Unmarshal([]byte(lines[len(lines)-1]), &last); err != nil {
		t.Fatal(err)
	}
	if last.I != 70 || !last.Exhausted || last.Game != 4 {
		t.Errorf("last line = %+v, want game 4, i 70, exhausted", last)
	}
	if last.Caller == "sim.dayStartScaledPass" {
		t.Errorf("exhaustion landed inside the start pass, not in the game: %+v", last)
	}
	if _, ok := sim.DrawSites[last.Caller]; !ok {
		t.Errorf("caller %q is not a DrawSites key", last.Caller)
	}
	if last.Fn != sim.DrawSites[last.Caller] {
		t.Errorf("fn %q, want %q", last.Fn, sim.DrawSites[last.Caller])
	}
}

func TestReplayGameStartsWithGameStartPass(t *testing.T) {
	b := loadBundle(t)
	lead := startPassValues()
	values := withStartPass(rawValues(11, 200000))
	out, err := replayGame(b, b.Schedule[0], values, nil, newPractice(b.Players, nil), 0)
	if err != nil {
		t.Fatalf("replayGame: %v", err)
	}
	var buf bytes.Buffer
	if err := writeDrawLines(&buf, 0, values, out); err != nil {
		t.Fatalf("writeDrawLines: %v", err)
	}
	lines := strings.Split(strings.TrimSpace(buf.String()), "\n")
	if len(lines) <= len(lead) {
		t.Fatalf("%d lines, want more than the %d start-pass draws", len(lines), len(lead))
	}
	for i, l := range lines[:len(lead)+1] {
		var d drawLine
		if err := json.Unmarshal([]byte(l), &d); err != nil {
			t.Fatalf("line %d: %v", i, err)
		}
		if d.I != i {
			t.Fatalf("line %d: i = %d", i, d.I)
		}
		if i < len(lead) {
			if d.Caller != "sim.dayStartScaledPass" || d.Fn != "FUN_005c6100" || d.API != "raw" || d.V != lead[i] {
				t.Fatalf("line %d = %+v, want a raw start-pass draw FUN_005c6100 with value %d", i, d, lead[i])
			}
			continue
		}
		if d.Caller == "sim.dayStartScaledPass" {
			t.Fatalf("line %d: the game's own draws still carry the start-pass caller", i)
		}
	}
}

func TestReplayGameExhaustsInsideGameStartPass(t *testing.T) {
	b := loadBundle(t)
	values := startPassValues()[:sim.GameStartPassDraws-1]
	out, err := replayGame(b, b.Schedule[0], values, nil, newPractice(b.Players, nil), 0)
	if err != nil {
		t.Fatalf("replayGame: %v", err)
	}
	if out.Exhausted == nil {
		t.Fatalf("want an exhausted game, got %+v", out)
	}
	if out.Exhausted.Caller != "sim.dayStartScaledPass" {
		t.Errorf("exhaustion caller = %q, want sim.dayStartScaledPass", out.Exhausted.Caller)
	}
	if len(out.Draws) != 59 {
		t.Errorf("%d draws, want 59", len(out.Draws))
	}
}

// replayFixtureGame replays the fixture's first game on values and returns the
// outcome, failing when the game runs out of values.
func replayFixtureGame(t *testing.T, values []int) gameOut {
	t.Helper()
	b := loadBundle(t)
	out, err := replayGame(b, b.Schedule[0], values, nil, newPractice(b.Players, nil), 0)
	if err != nil {
		t.Fatalf("replayGame: %v", err)
	}
	return out
}

// tailPassDraws is the number of draws the three passes after the final play
// take.
const tailPassDraws = sim.PostGamePassDraws + sim.HomeGatePassDraws + sim.ConfidencePassDraws

// tailPassCaller names the function that must take draw i of a game's n draws:
// the post-game pass takes six, then the home-gate pass four, then the
// confidence pass the last 128. It is "" for a draw before all three.
func tailPassCaller(i, n int) string {
	switch {
	case i >= n-sim.ConfidencePassDraws:
		return "sim.randInt"
	case i >= n-sim.ConfidencePassDraws-sim.HomeGatePassDraws:
		return "sim.homeGateFactor"
	case i >= n-tailPassDraws:
		return "sim.postGameTeamAmount"
	}
	return ""
}

func TestReplayGameEndsWithTheTailPasses(t *testing.T) {
	values := withStartPass(rawValues(11, 200000))
	out := replayFixtureGame(t, values)
	if out.Exhausted != nil {
		t.Fatalf("game exhausted with %d values", len(values))
	}
	for i, d := range out.Draws {
		want := tailPassCaller(i, len(out.Draws))
		if want == "" {
			// The game itself calls sim.randInt too, so only the other two
			// names prove a pass ran early.
			if d.Caller == "sim.postGameTeamAmount" || d.Caller == "sim.homeGateFactor" {
				t.Fatalf("draw %d of %d belongs to a tail pass: %+v", i, len(out.Draws), d)
			}
			continue
		}
		if d.Caller != want || d.API != "raw" || d.Value != values[i] {
			t.Fatalf("draw %d = %+v, want a raw draw from %s with value %d", i, d, want, values[i])
		}
	}
}

func TestReplayGameExhaustsInsideTailPasses(t *testing.T) {
	values := withStartPass(rawValues(11, 200000))
	n := len(replayFixtureGame(t, values).Draws)

	exact := replayFixtureGame(t, values[:n])
	if exact.Exhausted != nil || exact.Result == nil {
		t.Fatalf("a list of exactly the game's %d draws exhausted the game", n)
	}

	// The first and last draw of each pass, counted from the end.
	const conf, gate = sim.ConfidencePassDraws, sim.ConfidencePassDraws + sim.HomeGatePassDraws
	for _, missing := range []int{1, conf, conf + 1, gate, gate + 1, tailPassDraws} {
		short := replayFixtureGame(t, values[:n-missing])
		if short.Exhausted == nil || short.Result != nil {
			t.Fatalf("%d values short: want an exhausted game, got %+v", missing, short.Exhausted)
		}
		if want := tailPassCaller(n-missing, n); short.Exhausted.Caller != want {
			t.Errorf("%d values short: exhaustion caller = %q, want %q", missing, short.Exhausted.Caller, want)
		}
	}
}

func TestBoxLineMapping(t *testing.T) {
	sg := backup.ScoGame{
		VisitorTeamID: 1, HomeTeamID: 2, VisitorScore: 50, HomeScore: 60,
		Boxes: []backup.ScoBox{
			{TeamID: 1, PlayerID: 20, Min: 30, TwoGM: 3, ThreeGM: 1},
			{TeamID: 1, PlayerID: 10, Min: 0, TwoGM: 9},
			{TeamID: 1, PlayerID: 0, Min: 240, TwoGM: 40},
		},
	}
	gr := result.GameResult{
		VisitorTeamID: 1, HomeTeamID: 2,
		PlayerBoxes: []result.PlayerBox{
			{PID: 20, GameMIN: 30, Game2GM: 3, Game3GM: 1},
			{PID: 10, GameMIN: 0, Game2GM: 9},
		},
		TeamBoxes: []result.TeamBox{
			{TeamID: 1, Q1: 10, Q2: 10, Q3: 10, Q4: 10, OT: []int{9}},
			{TeamID: 2, IsHome: true, Q1: 15, Q2: 15, Q3: 15, Q4: 15},
		},
	}
	jsb := fromSco(sg)
	eng := fromResult(gr, map[int]int{20: 1, 10: 1})

	jb, err := json.Marshal(jsb.Players)
	if err != nil {
		t.Fatal(err)
	}
	eb, err := json.Marshal(eng.Players)
	if err != nil {
		t.Fatal(err)
	}
	if string(jb) != string(eb) {
		t.Errorf("player lines differ:\n jsb %s\n eng %s", jb, eb)
	}
	if len(jsb.Players) != 1 || len(eng.Players) != 1 {
		t.Fatalf("DNP or team-total rows kept: jsb %d, eng %d", len(jsb.Players), len(eng.Players))
	}
	line := jsb.Players[0]
	if line.TwoM != 3 || line.Thr != 1 || line.Min != 30 {
		t.Errorf("line = %+v, want 2gm 3, 3gm 1, min 30", line)
	}
	if !strings.Contains(string(jb), `"2gm":3`) || !strings.Contains(string(jb), `"3gm":1`) {
		t.Errorf("json %s does not carry 2gm:3 and 3gm:1", jb)
	}
	if eng.VisitorScore != 49 || eng.HomeScore != 60 {
		t.Errorf("engine score %d-%d, want 49-60 (OT 9 included)", eng.VisitorScore, eng.HomeScore)
	}
}

func TestRunCountGamesOnEmptySco(t *testing.T) {
	dir := t.TempDir()
	sco := filepath.Join(dir, "empty.sco")
	if err := os.WriteFile(sco, make([]byte, 1_000_000), 0o644); err != nil {
		t.Fatal(err)
	}
	var out, errb bytes.Buffer
	if code := run([]string{"-count-games", "-sco-pre", sco, "-sco-post", sco}, &out, &errb); code != 0 {
		t.Fatalf("code = %d, stderr %q", code, errb.String())
	}
	if got := strings.TrimSpace(out.String()); got != `{"games":0}` {
		t.Errorf("stdout = %q, want {\"games\":0}", got)
	}
}

func TestRunRejectsUnknownFlag(t *testing.T) {
	var out, errb bytes.Buffer
	if code := run([]string{"-bogus"}, &out, &errb); code != 2 {
		t.Errorf("code = %d, want 2", code)
	}
}

func TestRunRequiresReplayFlag(t *testing.T) {
	var out, errb bytes.Buffer
	args := []string{"-plr", "a.plr", "-sco-pre", "a.sco", "-sco-post", "b.sco", "-out", "o"}
	if code := run(args, &out, &errb); code != 2 {
		t.Errorf("code = %d, want 2", code)
	}
	if !strings.Contains(errb.String(), "-replay") {
		t.Errorf("stderr %q does not name -replay", errb.String())
	}
}

func TestRunRejectsWrongReplayFormat(t *testing.T) {
	dir := t.TempDir()
	rp := filepath.Join(dir, "replay.json")
	if err := os.WriteFile(rp, []byte(`{"format":"jsb-replay/2","games":[]}`), 0o644); err != nil {
		t.Fatal(err)
	}
	var out, errb bytes.Buffer
	args := []string{"-plr", "a.plr", "-sco-pre", "a.sco", "-sco-post", "b.sco", "-replay", rp, "-out", dir}
	if code := run(args, &out, &errb); code != 3 {
		t.Errorf("code = %d, want 3 (stderr %q)", code, errb.String())
	}
	if !strings.Contains(errb.String(), "replay format") {
		t.Errorf("stderr %q does not name the format error", errb.String())
	}
}

func TestWriteDayWritesAllOutputs(t *testing.T) {
	b := loadBundle(t)
	g0 := b.Schedule[0]
	day := []backup.ScoGame{
		{VisitorTeamID: g0.VisitorTeamID, HomeTeamID: g0.HomeTeamID, VisitorScore: 90, HomeScore: 88,
			Boxes: []backup.ScoBox{{TeamID: g0.VisitorTeamID, PlayerID: 7, Min: 30}}},
		{VisitorTeamID: g0.VisitorTeamID, HomeTeamID: g0.HomeTeamID},
	}
	games := [][]int{withStartPass(rawValues(11, 200000)), withStartPass(rawValues(11, 10))}
	// The second game reuses the same pairing, so it needs a second schedule
	// entry; matchSchedule must not hand game 0's entry out twice.
	b.Schedule = append(b.Schedule[:1:1], g0)
	out := filepath.Join(t.TempDir(), "out")
	if err := writeDay(b, day, games, &sim.EnergyRecords{}, nil, newPractice(b.Players, nil), out); err != nil {
		t.Fatalf("writeDay: %v", err)
	}

	draws, err := os.ReadFile(filepath.Join(out, "engine_draws.jsonl"))
	if err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(string(draws), `"game":1,"i":70,"exhausted":true`) {
		t.Errorf("draw log has no exhausted marker for game 1")
	}
	if !strings.Contains(string(draws), `"game":0,"i":59,"api":"raw"`) ||
		!strings.Contains(string(draws), `"fn":"FUN_005c6100"`) {
		t.Errorf("draw log does not open game 0 with the 60 start-pass draws")
	}

	var jsb []gameBox
	data, err := os.ReadFile(filepath.Join(out, "jsb_box.json"))
	if err != nil {
		t.Fatal(err)
	}
	if err := json.Unmarshal(data, &jsb); err != nil {
		t.Fatal(err)
	}
	if len(jsb) != 2 || jsb[0].VisitorScore != 90 || len(jsb[0].Players) != 1 {
		t.Errorf("jsb_box = %+v", jsb)
	}

	var eng []*gameBox
	data, err = os.ReadFile(filepath.Join(out, "engine_box.json"))
	if err != nil {
		t.Fatal(err)
	}
	if err := json.Unmarshal(data, &eng); err != nil {
		t.Fatal(err)
	}
	if len(eng) != 2 || eng[0] == nil || eng[1] != nil {
		t.Fatalf("engine_box = %+v, want one played game then null", eng)
	}
	if eng[0].VisitorScore+eng[0].HomeScore == 0 || len(eng[0].Players) == 0 {
		t.Errorf("engine game 0 has no score or players: %+v", eng[0])
	}
}

func TestWriteDayRejectsUnscheduledGame(t *testing.T) {
	b := loadBundle(t)
	day := []backup.ScoGame{{VisitorTeamID: -1, HomeTeamID: -2}}
	err := writeDay(b, day, [][]int{{1}}, &sim.EnergyRecords{}, nil, newPractice(b.Players, nil), t.TempDir())
	if err == nil || !strings.Contains(err.Error(), "game 0 not in schedule") {
		t.Errorf("err = %v, want game 0 not in schedule", err)
	}
}

// onePairBundle holds one regular-season .sch entry, 1 at 2.
func onePairBundle() bundle.Bundle {
	return bundle.Bundle{Schedule: []bundle.Game{{VisitorTeamID: 1, HomeTeamID: 2, Date: "11-02", GameType: bundle.GameTypeRegular}}}
}

// sharedPairDay is a playoff game and a regular game of the same pair, the
// shape the real 07-08 playoff save has.
func sharedPairDay() []backup.ScoGame {
	return []backup.ScoGame{
		{VisitorTeamID: 1, HomeTeamID: 2, Date: "10-03", GameType: int(bundle.GameTypePlayoff)},
		{VisitorTeamID: 1, HomeTeamID: 2, Date: "11-02"},
	}
}

func TestMatchScheduleSkipsPlayoffGame(t *testing.T) {
	idx, err := matchSchedule(onePairBundle(), sharedPairDay())
	if err != nil {
		t.Fatalf("matchSchedule: %v", err)
	}
	if want := []int{-1, 0}; !reflect.DeepEqual(idx, want) {
		t.Errorf("idx = %v, want %v", idx, want)
	}
}

func TestReplayGamesMarksPlayoffFromScoMatchup(t *testing.T) {
	b := onePairBundle()
	out, err := replayGames(b, sharedPairDay())
	if err != nil {
		t.Fatalf("replayGames: %v", err)
	}
	if out[0].GameType != bundle.GameTypePlayoff || out[0].Date != "10-03" {
		t.Errorf("playoff game = %+v, want GameType 4 on 10-03", out[0])
	}
	want := b.Schedule[0]
	if out[1].VisitorTeamID != want.VisitorTeamID || out[1].HomeTeamID != want.HomeTeamID ||
		out[1].Date != want.Date || out[1].GameType != want.GameType {
		t.Errorf("regular game = %+v, want the schedule entry %+v", out[1], want)
	}
}

func TestReplayGamesUsesScoMatchupNotSchedule(t *testing.T) {
	day := []backup.ScoGame{{VisitorTeamID: 2, HomeTeamID: 1, Date: "10-03", GameType: int(bundle.GameTypePlayoff)}}
	out, err := replayGames(onePairBundle(), day)
	if err != nil {
		t.Fatalf("replayGames: %v", err)
	}
	if out[0].VisitorTeamID != 2 || out[0].HomeTeamID != 1 {
		t.Errorf("teams = %d/%d, want 2/1", out[0].VisitorTeamID, out[0].HomeTeamID)
	}
}

func TestReplayGamesRegularMissStillErrors(t *testing.T) {
	day := []backup.ScoGame{
		{VisitorTeamID: 1, HomeTeamID: 2, Date: "10-03", GameType: int(bundle.GameTypePlayoff)},
		{VisitorTeamID: 7, HomeTeamID: 8, Date: "11-02"},
	}
	_, err := replayGames(onePairBundle(), day)
	if err == nil || !strings.Contains(err.Error(), "game 1 not in schedule") {
		t.Errorf("err = %v, want game 1 not in schedule", err)
	}
}

func TestTradeHealsSkipsPlayoffGame(t *testing.T) {
	sched := []backup.SchGame{{VisitorTeamID: 1, HomeTeamID: 2, Month: 11, Day: 2}}
	day := []backup.ScoGame{
		{VisitorTeamID: 1, HomeTeamID: 2, Date: "11-02", GameType: int(bundle.GameTypePlayoff)},
		{VisitorTeamID: 1, HomeTeamID: 2, Date: "11-02"},
	}
	if got, want := tradeHeals(sched, day), []int{0, 1}; !reflect.DeepEqual(got, want) {
		t.Errorf("tradeHeals = %v, want %v", got, want)
	}
}

// The playoff pair is the reverse of the only .sch entry, so no entry fits it.
func TestWriteDayReplaysPlayoffGame(t *testing.T) {
	b := loadBundle(t)
	g0 := b.Schedule[0]
	b.Schedule = b.Schedule[:1:1]
	day := []backup.ScoGame{{VisitorTeamID: g0.HomeTeamID, HomeTeamID: g0.VisitorTeamID, VisitorScore: 90, HomeScore: 88,
		GameType: int(bundle.GameTypePlayoff)}}
	games := [][]int{withStartPass(rawValues(11, 200000))}
	out := filepath.Join(t.TempDir(), "out")
	if err := writeDay(b, day, games, &sim.EnergyRecords{}, nil, newPractice(b.Players, nil), out); err != nil {
		t.Fatalf("writeDay: %v", err)
	}
	data, err := os.ReadFile(filepath.Join(out, "engine_box.json"))
	if err != nil {
		t.Fatal(err)
	}
	var eng []*gameBox
	if err := json.Unmarshal(data, &eng); err != nil {
		t.Fatal(err)
	}
	if len(eng) != 1 || eng[0] == nil {
		t.Fatalf("engine_box = %+v, want one played game", eng)
	}
	if eng[0].VisitorScore+eng[0].HomeScore == 0 {
		t.Errorf("engine game 0 has no score: %+v", eng[0])
	}
}

func TestWriteDayFailsOnUnwritableOutDir(t *testing.T) {
	b := loadBundle(t)
	g0 := b.Schedule[0]
	day := []backup.ScoGame{{VisitorTeamID: g0.VisitorTeamID, HomeTeamID: g0.HomeTeamID}}
	file := filepath.Join(t.TempDir(), "file")
	if err := os.WriteFile(file, nil, 0o644); err != nil {
		t.Fatal(err)
	}
	if err := writeDay(b, day, [][]int{rawValues(11, 10)}, &sim.EnergyRecords{}, nil, newPractice(b.Players, nil), filepath.Join(file, "out")); err == nil {
		t.Error("writeDay into a path under a file succeeded")
	}
}

func TestWriteJSONReportsWriteError(t *testing.T) {
	err := writeJSON(filepath.Join(t.TempDir(), "missing", "x.json"), []int{1})
	if err == nil || !strings.Contains(err.Error(), "write") {
		t.Errorf("err = %v, want a write error", err)
	}
	if err := writeJSON(filepath.Join(t.TempDir(), "x.json"), func() {}); err == nil || !strings.Contains(err.Error(), "marshal") {
		t.Errorf("err = %v, want a marshal error", err)
	}
}

func TestSortLinesOrdersByTeamThenPID(t *testing.T) {
	got := sortLines([]boxLine{{Team: 2, PID: 1}, {Team: 1, PID: 9}, {Team: 1, PID: 3}})
	want := []boxLine{{Team: 1, PID: 3}, {Team: 1, PID: 9}, {Team: 2, PID: 1}}
	if !reflect.DeepEqual(got, want) {
		t.Errorf("got %v, want %v", got, want)
	}
}

func TestReplayDayInputErrors(t *testing.T) {
	dir := t.TempDir()
	sco := filepath.Join(dir, "empty.sco")
	if err := os.WriteFile(sco, make([]byte, 1_000_000), 0o644); err != nil {
		t.Fatal(err)
	}
	write := func(name, body string) string {
		p := filepath.Join(dir, name)
		if err := os.WriteFile(p, []byte(body), 0o644); err != nil {
			t.Fatal(err)
		}
		return p
	}
	empty := write("empty.json", `{"format":"jsb-replay/1","games":[]}`)
	one := write("one.json", `{"format":"jsb-replay/1","games":[[1]]}`)
	bad := write("bad.json", `{`)
	badRecords := filepath.Join(dir, "bad-records")
	if err := os.Mkdir(badRecords, 0o755); err != nil {
		t.Fatal(err)
	}
	write(filepath.Join("bad-records", energyRecordsFile), `{"format":"jsb-energy-records/1","energy":[1]}`)
	withBadRecords := write(filepath.Join("bad-records", "replay.json"), `{"format":"jsb-replay/1","games":[]}`)
	cases := []struct {
		name, replay, scoPost, want string
	}{
		{"bad energy records", withBadRecords, sco, "1 energy records, want 60"},
		{"missing replay", filepath.Join(dir, "nope.json"), sco, "open"},
		{"unparsable replay", bad, sco, "parse"},
		{"missing sco", empty, filepath.Join(dir, "nope.sco"), "open"},
		{"game count mismatch", one, sco, "replay has 1 games, sco day has 0"},
		{"missing plr", empty, sco, "open"},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			err := replayDay(filepath.Join(dir, "nope.plr"), "", "", sco, c.scoPost, c.replay, dir)
			if err == nil || !strings.Contains(err.Error(), c.want) {
				t.Errorf("err = %v, want %q", err, c.want)
			}
		})
	}
}

// energyRecordsJSON is an energy records file whose record n holds start+n.
func energyRecordsJSON(t *testing.T, start float64) []byte {
	t.Helper()
	energy := make([]float64, 60)
	for i := range energy {
		energy[i] = start + float64(i+1)
	}
	data, err := json.Marshal(map[string]any{"format": "jsb-energy-records/1", "energy": energy})
	if err != nil {
		t.Fatal(err)
	}
	return data
}

// TestWriteDayCarriesEnergyRecords plays one day from records the day before
// left. Team 2 plays and team 1 sits out. So the file the day writes keeps
// records 1 to 30 exactly and holds team 2's new energies in records 31 to 60.
func TestWriteDayCarriesEnergyRecords(t *testing.T) {
	const start = 1e6 + 0.1
	b := loadBundle(t)
	g0 := b.Schedule[0]
	old := g0.HomeTeamID
	g0.HomeTeamID = 2
	b.Schedule = []bundle.Game{g0}
	record := 30
	for i := range b.Players {
		if p := &b.Players[i]; p.TeamID == old {
			record++
			p.TeamID, p.Ordinal = 2, record
		}
	}
	for i := range b.Teams {
		if b.Teams[i].TeamID == old {
			b.Teams[i].TeamID = 2
		}
	}
	day := []backup.ScoGame{{VisitorTeamID: g0.VisitorTeamID, HomeTeamID: g0.HomeTeamID}}

	dir := t.TempDir()
	path := filepath.Join(dir, energyRecordsFile)
	if err := os.WriteFile(path, energyRecordsJSON(t, start), 0o644); err != nil {
		t.Fatal(err)
	}
	records, err := readEnergyRecords(path)
	if err != nil {
		t.Fatalf("readEnergyRecords: %v", err)
	}
	out := filepath.Join(dir, "out")
	if err := writeDay(b, day, [][]int{withStartPass(rawValues(11, 200000))}, records, nil, newPractice(b.Players, nil), out); err != nil {
		t.Fatalf("writeDay: %v", err)
	}
	data, err := os.ReadFile(filepath.Join(out, energyRecordsFile))
	if err != nil {
		t.Fatal(err)
	}
	var left struct {
		Format string    `json:"format"`
		Energy []float64 `json:"energy"`
	}
	if err := json.Unmarshal(data, &left); err != nil {
		t.Fatal(err)
	}
	if left.Format != "jsb-energy-records/1" || len(left.Energy) != 60 {
		t.Fatalf("energy records file = %s", data)
	}
	played := false
	for i, got := range left.Energy {
		n := i + 1
		if want := start + float64(n); n <= 30 && got != want {
			t.Errorf("record %d = %v, want %v: team 1 sat out", n, got, want)
		}
		if n > 30 && got >= start {
			t.Errorf("record %d = %v: team 2 played, so it must not keep yesterday's energy", n, got)
		}
		played = played || (n > 30 && got != 0)
	}
	if !played {
		t.Error("team 2 played but left every record at 0")
	}
}

func TestReadEnergyRecords(t *testing.T) {
	dir := t.TempDir()
	got, err := readEnergyRecords(filepath.Join(dir, "none.json"))
	if err != nil || !reflect.DeepEqual(got, &sim.EnergyRecords{}) {
		t.Errorf("no file: %+v, %v; want cleared records", got, err)
	}
	if _, err := readEnergyRecords(dir); err == nil || !strings.Contains(err.Error(), "open") {
		t.Errorf("a directory: err = %v, want an open error", err)
	}
	for body, want := range map[string]string{
		`{`: "parse",
		`{"format":"jsb-energy-records/2","energy":[]}`: "energy records format",
		`{"format":"jsb-energy-records/1"}`:             "0 energy records, want 60",
		`{"format":"jsb-energy-records/1","energy":4}`:  "parse",
	} {
		path := filepath.Join(dir, energyRecordsFile)
		if err := os.WriteFile(path, []byte(body), 0o644); err != nil {
			t.Fatal(err)
		}
		if _, err := readEnergyRecords(path); err == nil || !strings.Contains(err.Error(), want) {
			t.Errorf("%s: err = %v, want %q", body, err, want)
		}
	}
}

func TestTradeHealsMarksEachDatesLastGame(t *testing.T) {
	sched := []backup.SchGame{
		{VisitorTeamID: 1, HomeTeamID: 2, Month: 11, Day: 1, Played: true},
		{VisitorTeamID: 3, HomeTeamID: 4, Month: 11, Day: 2},
		{VisitorTeamID: 5, HomeTeamID: 6, Month: 11, Day: 2},
		{VisitorTeamID: 1, HomeTeamID: 2, Month: 11, Day: 3},
		{VisitorTeamID: 7, HomeTeamID: 8, Month: 11, Day: 4},
		{VisitorTeamID: 5, HomeTeamID: 6, Month: 11, Day: 4},
	}
	game := func(visitor, home int) backup.ScoGame {
		return backup.ScoGame{VisitorTeamID: visitor, HomeTeamID: home}
	}
	day := []backup.ScoGame{
		game(3, 4), game(5, 6), game(1, 2), game(7, 8), game(5, 6), game(9, 10), game(1, 2),
	}
	want := []int{0, 1, 2, 0, 3, 0, 0}
	if got := tradeHeals(sched, day); !reflect.DeepEqual(got, want) {
		t.Errorf("heals = %v, want %v", got, want)
	}
}

// Two teams meet again at the same place, so the date picks the entry.
func TestRepeatMatchupUsesItsDate(t *testing.T) {
	sched := []backup.SchGame{
		{VisitorTeamID: 1, HomeTeamID: 2, Month: 11, Day: 2},
		{VisitorTeamID: 3, HomeTeamID: 4, Month: 11, Day: 3},
		{VisitorTeamID: 1, HomeTeamID: 2, Month: 1, Day: 24},
	}
	b := bundle.Bundle{Schedule: []bundle.Game{
		{VisitorTeamID: 1, HomeTeamID: 2, Date: "11-02"},
		{VisitorTeamID: 3, HomeTeamID: 4, Date: "11-03"},
		{VisitorTeamID: 1, HomeTeamID: 2, Date: "01-24"},
	}}
	for date, want := range map[string]int{"11-02": 0, "01-24": 2, "05-05": 0} {
		day := []backup.ScoGame{{VisitorTeamID: 1, HomeTeamID: 2, Date: date}}
		idx, err := matchSchedule(b, day)
		if err != nil || idx[0] != want {
			t.Errorf("%s: schedule entry %v (err %v), want %d", date, idx, err, want)
		}
		if got := tradeHeals(sched, day); got[0] != want+1 {
			t.Errorf("%s: heals %d, want %d", date, got[0], want+1)
		}
	}
}

// leagueBundle is the fixture bundle with its players on league records, so
// the between-games injury rolls see them.
func leagueBundle(t *testing.T) bundle.Bundle {
	t.Helper()
	b := loadBundle(t)
	for i := range b.Players {
		b.Players[i].Ordinal = i + 1
		b.Players[i].Name = "x"
	}
	return b
}

func TestReplayGameEndsADateWithPracticeInjuries(t *testing.T) {
	b := leagueBundle(t)
	values := withStartPass(rawValues(11, 200000))
	replay := func(heal int) gameOut {
		out, err := replayGame(b, b.Schedule[0], values, nil, newPractice(b.Players, nil), heal)
		if err != nil || out.Exhausted != nil {
			t.Fatalf("heal %d: err %v, exhausted %+v", heal, err, out.Exhausted)
		}
		return out
	}

	for _, d := range replay(0).Draws {
		if d.Caller == "sim.practiceInjuryRoll" {
			t.Fatal("a game that does not end a league date rolled for practice injuries")
		}
	}
	out := replay(1)
	out1 := 0 // players out more than the one game the heal gives back
	for _, in := range out.Result.Injuries {
		if in.GamesMissed > 1 {
			out1++
		}
	}
	rolls := 0
	for i := len(out.Draws) - 1; i >= 0 && out.Draws[i].Caller == "sim.practiceInjuryRoll"; i-- {
		rolls++
	}
	// No fixture player has an injury rating, so no one gets hurt and each
	// healthy player takes one roll.
	if want := len(b.Players) - out1; rolls != want {
		t.Errorf("the date ends with %d practice rolls, want %d", rolls, want)
	}
}

func TestPracticeKeepsRatingsAndInjuries(t *testing.T) {
	pr := newPractice([]bundle.Player{
		{PID: 1, TeamID: 1, DCCanPlayInGame: 1, DF8: 2},
		{PID: 2, TeamID: 1, DF8: 3},
		{PID: 3, TeamID: 2, DCCanPlayInGame: 1, DF8: 4, InjuryGames: 5},
		{PID: 4, TeamID: 3, DCCanPlayInGame: 1, DF8: 5},
	}, map[int]int{1: 20, 2: 20, 3: 20, 4: 20})
	pr.healed = 2
	pr.addGame(result.GameResult{
		VisitorTeamID: 1, HomeTeamID: 2,
		Injuries: []result.Injury{{PID: 1, GamesMissed: 4}},
	}, pr.players)
	// Only PID 1 was on a game roster: 2 sat out, 3 is hurt, 4 did not play.
	if want := map[int]int{1: 2, 2: 20, 3: 20, 4: 20}; !reflect.DeepEqual(pr.ratings, want) {
		t.Errorf("ratings = %v, want %v", pr.ratings, want)
	}
	// 4 games from now is 6 from the save, 2 healed games back.
	var games []int
	for _, p := range pr.players {
		games = append(games, p.InjuryGames)
	}
	if want := []int{6, 0, 5, 0}; !reflect.DeepEqual(games, want) {
		t.Errorf("games left from the save = %v, want %v", games, want)
	}
}

// TestPracticeKeepsTheRatingOfAnUndressedPlayer fills one team with a man more
// than JSB dresses. He sits, so he keeps the rating he had.
func TestPracticeKeepsTheRatingOfAnUndressedPlayer(t *testing.T) {
	const dressed = 12
	var players []bundle.Player
	ratings, want := map[int]int{}, map[int]int{}
	for pid := 1; pid <= dressed+1; pid++ {
		players = append(players, bundle.Player{PID: pid, TeamID: 1, Ordinal: pid, DCCanPlayInGame: 1, DF8: 5})
		ratings[pid], want[pid] = 8, 5
	}
	want[dressed+1] = 8
	pr := newPractice(players, ratings)
	pr.addGame(result.GameResult{VisitorTeamID: 2, HomeTeamID: 1}, players)
	if !reflect.DeepEqual(pr.ratings, want) {
		t.Errorf("ratings = %v, want %v", pr.ratings, want)
	}
}

// TestPracticeCarriesToTheNextDay hands one day's practice state to the next
// through the energy records file, as two runs on the same .plr do.
func TestPracticeCarriesToTheNextDay(t *testing.T) {
	plr := []bundle.Player{
		{PID: 1, Name: "x", Ordinal: 1},
		{PID: 2, Name: "x", Ordinal: 2, InjuryGames: 9},
		{PID: 3, Name: "x", Ordinal: 3},
	}
	pr := newPractice(plr, map[int]int{1: 20, 2: 20, 3: 20})
	pr.healed = 2
	pr.players[2].InjuryGames = 6
	pr.ratings[1] = 4

	path := filepath.Join(t.TempDir(), energyRecordsFile)
	if err := writeCarried(path, &sim.EnergyRecords{}, pr.state()); err != nil {
		t.Fatalf("writeCarried: %v", err)
	}
	st, err := readPracticeState(path)
	if err != nil {
		t.Fatalf("readPracticeState: %v", err)
	}
	next := newPractice(plr, map[int]int{1: 20, 2: 20, 3: 20})
	next.restore(st)
	if !reflect.DeepEqual(next, pr) {
		t.Errorf("next day starts with %+v, want %+v", next, pr)
	}
	if _, err := readEnergyRecords(path); err != nil {
		t.Errorf("readEnergyRecords on the same file: %v", err)
	}

	// Only the healthy player takes a roll the next day: 2 and 3 are still out.
	rep, err := rng.NewReplay([]int{rng.RawMax})
	if err != nil {
		t.Fatal(err)
	}
	next.run(3, rep)
	if n := len(rep.Draws()); n != 1 {
		t.Errorf("%d rolls the next day, want 1", n)
	}
}

func TestReadPracticeState(t *testing.T) {
	dir := t.TempDir()
	path := filepath.Join(dir, energyRecordsFile)
	read := func(body string) (practiceState, error) {
		if err := os.WriteFile(path, []byte(body), 0o644); err != nil {
			t.Fatal(err)
		}
		return readPracticeState(path)
	}
	if st, err := readPracticeState(filepath.Join(dir, "none.json")); err != nil || !reflect.DeepEqual(st, practiceState{}) {
		t.Errorf("no file: %+v, %v; want nothing carried", st, err)
	}
	if st, err := read(`{"format":"jsb-energy-records/1"}`); err != nil || !reflect.DeepEqual(st, practiceState{}) {
		t.Errorf("no practice state: %+v, %v; want nothing carried", st, err)
	}
	if _, err := read(`{"practice":4}`); err == nil || !strings.Contains(err.Error(), "parse") {
		t.Errorf("bad state: err = %v, want a parse error", err)
	}
	if _, err := readPracticeState(dir); err == nil || !strings.Contains(err.Error(), "open") {
		t.Errorf("a directory: err = %v, want an open error", err)
	}
}

func TestPracticeRunSitsItsInjuriesOut(t *testing.T) {
	pr := newPractice([]bundle.Player{{PID: 7, Name: "x", Ordinal: 1}}, map[int]int{7: 20000})
	r := rng.New(48)
	pr.run(3, r) // a rating past the die always hurts
	if pr.healed != 3 || pr.players[0].InjuryGames <= 3 {
		t.Errorf("healed %d, games left from the save %d: want 3, and more than 3", pr.healed, pr.players[0].InjuryGames)
	}
}

func TestPracticeStateSitsHurtPlayersOut(t *testing.T) {
	players := []backup.PlrPlayer{
		{PID: 1},                 // hurt since the save, one game healed
		{PID: 2},                 // hurt since the save, healed up
		{PID: 3, InjuryGames: 5}, // hurt in the save
		{PID: 4},
	}
	practiceState{Healed: 1, Games: map[int]int{1: 4, 2: 1}}.sitOut(players)
	for i, want := range []int{3, 0, 4, 0} {
		if got := players[i].InjuryGames; got != want {
			t.Errorf("player %d has %d games to miss, want %d", players[i].PID, got, want)
		}
	}
}

// TestHealedPlayerComesBackBelowFullCondition checks that the roll of a player
// who heals reaches the next day's bundle, and that the next league date puts
// him back to 100. The two draws are JSB's for player 2981 after day 5 of
// recording rec-20261210-2324, whose day 7 rebound pick needs the 98.
func TestHealedPlayerComesBackBelowFullCondition(t *testing.T) {
	pr := newPractice([]bundle.Player{{PID: 2981, InjuryGames: 3}, {PID: 1}}, nil)
	r, err := rng.NewReplay([]int{27096, 25715})
	if err != nil {
		t.Fatal(err)
	}
	pr.healed = 3
	pr.realLifeGames = realLifeGames([]backup.PlrPlayer{{PID: 2981, RealLifeGP: 66}})
	pr.seasonGames = 80
	pr.condition(3, r)

	nextDay := func() (healed, other int) {
		dir := t.TempDir()
		path := filepath.Join(dir, energyRecordsFile)
		if err := writeCarried(path, &sim.EnergyRecords{}, pr.state()); err != nil {
			t.Fatal(err)
		}
		st, err := readPracticeState(path)
		if err != nil {
			t.Fatal(err)
		}
		players := []backup.PlrPlayer{{PID: 2981, Conditioning: 90}, {PID: 1, Conditioning: 90}}
		st.comeBack(players)
		pr.restore(st)
		return players[0].Conditioning, players[1].Conditioning
	}
	if healed, other := nextDay(); healed != 98 || other != 100 {
		t.Errorf("the day he heals leaves conditioning %d and %d, want 98 and 100", healed, other)
	}
	if healed, _ := nextDay(); healed != 98 {
		t.Errorf("a day that ends no league date leaves conditioning %d, want 98", healed)
	}
	pr.condition(4, r)
	if healed, other := nextDay(); healed != 100 || other != 100 {
		t.Errorf("the next league date leaves conditioning %d and %d, want 100 and 100", healed, other)
	}

	saved := []backup.PlrPlayer{{PID: 1, Conditioning: 90}}
	practiceState{}.comeBack(saved)
	if saved[0].Conditioning != 90 {
		t.Errorf("day 1 changed the save's conditioning to %d, want 90", saved[0].Conditioning)
	}
}

// TestConditioningRollReadsRealLifeGames checks the two players who heal after
// day 33 of recording rec-20261210-2324. JSB takes three draws there. Player
// 6882 has 40 season games and 25 real-life ones, and day 36's rebound pick
// needs 6882 below full condition.
func TestConditioningRollReadsRealLifeGames(t *testing.T) {
	players := []backup.PlrPlayer{{PID: 6882, RealLifeGP: 25, SeasonGP: 40}, {PID: 5269, RealLifeGP: 70, SeasonGP: 27}}
	pr := newPractice([]bundle.Player{{PID: 6882, InjuryGames: 19}, {PID: 5269, InjuryGames: 19}}, nil)
	pr.realLifeGames = realLifeGames(players)
	pr.seasonGames = 80
	r, err := rng.NewReplay([]int{16322, 27544, 16617})
	if err != nil {
		t.Fatal(err)
	}
	pr.condition(19, r)
	if a, b := pr.conditioning[6882], pr.conditioning[5269]; a != 99 || b != 100 {
		t.Errorf("conditioning %d and %d, want 99 and 100", a, b)
	}
	if n := len(r.Draws()); n != 3 {
		t.Errorf("%d draws, want 3", n)
	}
}

// TestReadLeagueGameMinutes reads the .plr's minutes per game, and names the
// file when a record is bad or the file is missing.
func TestReadLeagueGameMinutes(t *testing.T) {
	dir := t.TempDir()
	rec := []byte(strings.Repeat(" ", 607))
	copy(rec, "   1")
	copy(rec[52:], "  40")
	copy(rec[56:], "1000")
	good := filepath.Join(dir, "good.plr")
	if err := os.WriteFile(good, append(rec, "\r\n"...), 0o644); err != nil {
		t.Fatal(err)
	}
	if got, err := readLeagueGameMinutes(good); err != nil || got != 25 {
		t.Errorf("minutes per game = %v, %v, want 25", got, err)
	}
	copy(rec[56:], "XXXX")
	bad := filepath.Join(dir, "bad.plr")
	if err := os.WriteFile(bad, rec, 0o644); err != nil {
		t.Fatal(err)
	}
	for _, path := range []string{bad, filepath.Join(dir, "nope.plr")} {
		if _, err := readLeagueGameMinutes(path); err == nil {
			t.Errorf("%s: no error", path)
		}
	}
}

// A hurt player and one held out of the game take no confidence row, so the
// next player gets their slot's rolls.
func TestConfidenceSkipsPlayersOffTheGameRoster(t *testing.T) {
	row := sim.ConfidenceRow{Confidence: 5, Games: 10, Minutes: 300, BaseGames: 80, BaseMinutes: 800, ResultRating: 5}
	c := confidence{
		1: {{pid: 1, row: row}, {pid: 2, row: row}, {pid: 3, row: row}},
		2: {{pid: 4, row: row}},
	}
	// The first slot's result roll is 1, which a rating of 5 covers. Every other
	// roll is the highest it can be.
	values := make([]int, sim.ConfidencePassDraws)
	for i := 1; i < len(values); i++ {
		values[i] = rng.RawMax
	}
	r, err := rng.NewReplay(values)
	if err != nil {
		t.Fatal(err)
	}
	c.addGame(result.GameResult{
		VisitorTeamID: 1, HomeTeamID: 2,
		TeamBoxes:   []result.TeamBox{{Q1: 20}, {IsHome: true, Q1: 10}},
		PlayerBoxes: []result.PlayerBox{{PID: 3, GameMIN: 30}},
	}, []bundle.Player{
		{PID: 1, TeamID: 1, DCCanPlayInGame: 1, InjuryGames: 4},
		{PID: 2, TeamID: 1},
		{PID: 3, TeamID: 1, DCCanPlayInGame: 1},
		{PID: 4, TeamID: 2, DCCanPlayInGame: 1},
	}, r)
	for pid, want := range map[int]int{1: 5, 2: 5, 3: 6, 4: 5} {
		if got := c.state()[pid].Confidence; got != want {
			t.Errorf("player %d has confidence %d, want %d", pid, got, want)
		}
	}
	if got := c.state()[3]; got.Games != 11 || got.Minutes != 330 {
		t.Errorf("player 3's season line is %d games and %d minutes, want 11 and 330", got.Games, got.Minutes)
	}
}

func TestTradesOpenEndsWithFebruary(t *testing.T) {
	for date, want := range map[string]bool{"11-02": true, "12-31": true, "01-15": true, "02-28": true, "03-01": false, "04-20": false} {
		if got := tradesOpen(date); got != want {
			t.Errorf("tradesOpen(%q) = %v, want %v", date, got, want)
		}
	}
}

// seriesGame is a playoff game the home team wins.
func seriesGame(visitor, home int, date string) backup.ScoGame {
	return backup.ScoGame{VisitorTeamID: visitor, HomeTeamID: home, Date: date, GameType: int(bundle.GameTypePlayoff)}
}

func TestOpeningSeriesIsEachRoundsFirst(t *testing.T) {
	games := []backup.ScoGame{
		{VisitorTeamID: 3, HomeTeamID: 4, Date: "06-20"}, // a regular game starts no series
		seriesGame(1, 2, "10-01"), seriesGame(3, 4, "10-01"),
		seriesGame(2, 1, "10-02"), seriesGame(4, 3, "10-02"),
		seriesGame(3, 1, "10-03"),
	}
	want := map[matchup]bool{{1, 2}: true, {1, 3}: true}
	if got := openingSeries(games); !reflect.DeepEqual(got, want) {
		t.Errorf("openers = %v, want %v", got, want)
	}
}

// A first-round date ends with its eighth game, until a series is over. The
// other series still plays, so the date then ends one game sooner.
func TestDateHealsEndsAPlayoffDate(t *testing.T) {
	round := func(date string, series int) []backup.ScoGame {
		var games []backup.ScoGame
		for i := range series {
			games = append(games, seriesGame(2*i+1, 2*i+2, date))
		}
		return games
	}
	first := round("10-01", playoffSeries)
	if got, want := dateHeals(nil, nil, first), []int{0, 0, 0, 0, 0, 0, 0, playoffDateHeal}; !reflect.DeepEqual(got, want) {
		t.Errorf("first date heals = %v, want %v", got, want)
	}
	// A date may span several days of the recording.
	if got, want := dateHeals(nil, first[:6], first[6:]), []int{0, playoffDateHeal}; !reflect.DeepEqual(got, want) {
		t.Errorf("split date heals = %v, want %v", got, want)
	}
	var pre []backup.ScoGame
	for _, date := range []string{"10-01", "10-02", "10-03", "10-04"} {
		pre = append(pre, round(date, playoffSeries)...)
	}
	// Every home team has 4 wins, so the next date opens round two, 4 series.
	day := []backup.ScoGame{
		seriesGame(2, 4, "10-05"), seriesGame(6, 8, "10-05"),
		seriesGame(10, 12, "10-05"), seriesGame(14, 16, "10-05"),
	}
	if got, want := dateHeals(nil, pre, day), []int{0, 0, 0, playoffDateHeal}; !reflect.DeepEqual(got, want) {
		t.Errorf("round two heals = %v, want %v", got, want)
	}
}

func TestPlayoffHealingCarriesToTheNextDay(t *testing.T) {
	st := practiceState{Healed: 1, PlayoffHealed: 3, Games: map[int]int{1: 6, 2: 4}}
	players := []backup.PlrPlayer{{PID: 1}, {PID: 2}}
	st.sitOut(players)
	if players[0].InjuryGames != 2 || players[1].InjuryGames != 0 {
		t.Errorf("games left = %d and %d, want 2 and 0", players[0].InjuryGames, players[1].InjuryGames)
	}
	back := []backup.PlrPlayer{{PID: 1, Conditioning: 90}}
	practiceState{PlayoffHealed: 3}.comeBack(back)
	if back[0].Conditioning != 100 {
		t.Errorf("a playoff date leaves conditioning %d, want 100", back[0].Conditioning)
	}
}

// A playoff game rolls no confidence. Its date's healing comes before the
// post-game passes, and a round's first series ends with the injury rolls.
func TestReplayPlayoffGameEnding(t *testing.T) {
	b := leagueBundle(t)
	values := withStartPass(rawValues(11, 200000))
	g := b.Schedule[0]
	g.GameType = bundle.GameTypePlayoff
	replay := func(heal int, opener bool) (*practice, map[string]int) {
		pr := newPractice(b.Players, nil)
		if opener {
			pr.openers = map[matchup]bool{newMatchup(g.VisitorTeamID, g.HomeTeamID): true}
		}
		out, err := replayGame(b, g, values, nil, pr, heal)
		if err != nil || out.Exhausted != nil {
			t.Fatalf("err %v, exhausted %+v", err, out.Exhausted)
		}
		callers := map[string]int{}
		for _, d := range out.Draws {
			callers[d.Caller]++
		}
		return pr, callers
	}
	pr, callers := replay(0, false)
	if pr.playoffHealed != 0 || callers["sim.practiceInjuryRoll"] != 0 {
		t.Errorf("a plain game healed %d and took %d injury rolls, want 0 and 0", pr.playoffHealed, callers["sim.practiceInjuryRoll"])
	}
	pr, callers = replay(playoffDateHeal, true)
	if pr.playoffHealed != playoffDateHeal || callers["sim.practiceInjuryRoll"] == 0 {
		t.Errorf("the date's last game healed %d and took %d injury rolls, want %d and some", pr.playoffHealed, callers["sim.practiceInjuryRoll"], playoffDateHeal)
	}
}
