package validate

import (
	"bytes"
	"math"
	"reflect"
	"strings"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/backup"
	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/sim"
)

func nearlyEqual(a, b float64) bool {
	return math.Abs(a-b) <= 1e-9*(1+math.Abs(a)+math.Abs(b))
}

// gameMeansRuns bundles every simulateGameMeans return value.
type gameMeansRuns struct {
	vis, home     map[string]float64
	homeWin       float64
	origin        map[int]OriginFGA
	poss, cnt, or map[int]float64
	depth         map[int]ContinuationDepthRaw
	gate          map[int]GateContRaw
}

func runGameMeans(b bundle.Bundle, g bundle.Game, runs int, seed uint64) gameMeansRuns {
	var r gameMeansRuns
	r.vis, r.home, r.homeWin, r.origin, r.poss, r.cnt, r.or, r.depth, r.gate = simulateGameMeans(b, g, runs, seed, sim.Options{})
	return r
}

// TestSimulateGameMeansRunScaling pins how simulateGameMeans pools `runs`
// seeded runs: every per-game output times runs equals the sum of the same
// outputs from the single-run calls at seeds baseSeed+0..runs-1.
func TestSimulateGameMeansRunScaling(t *testing.T) {
	dir := t.TempDir()
	plr, sch, _ := corpusPaths(dir, "synth")
	writePlr(t, plr, starterSpecs())
	writeSch(t, sch, []schSpec{{vis: 7, home: 3, vScore: 1, hScore: 1}})
	b := assembleSynthBundle(t, plr, sch)
	g := b.Schedule[0]

	const runs = 3
	const base = uint64(5)
	total := runGameMeans(b, g, runs, base)
	singles := make([]gameMeansRuns, runs)
	for i := range singles {
		singles[i] = runGameMeans(b, g, 1, base+uint64(i))
	}
	fr := float64(runs)

	for _, name := range statNames {
		var sv, sh float64
		for _, s := range singles {
			sv += s.vis[name]
			sh += s.home[name]
		}
		if !nearlyEqual(total.vis[name]*fr, sv) || !nearlyEqual(total.home[name]*fr, sh) {
			t.Errorf("stat %s: pooled mean x runs = %v/%v, single-run sums = %v/%v", name, total.vis[name]*fr, total.home[name]*fr, sv, sh)
		}
	}
	var swin float64
	for _, s := range singles {
		swin += s.homeWin
	}
	if !nearlyEqual(total.homeWin*fr, swin) {
		t.Errorf("homeWin x runs = %v, single-run sum = %v", total.homeWin*fr, swin)
	}

	for _, id := range []int{7, 3} {
		sumMap := func(get func(gameMeansRuns) float64) float64 {
			var s float64
			for _, r := range singles {
				s += get(r)
			}
			return s
		}
		checks := map[string][2]float64{
			"poss": {total.poss[id] * fr, sumMap(func(r gameMeansRuns) float64 { return r.poss[id] })},
			"cnt":  {total.cnt[id] * fr, sumMap(func(r gameMeansRuns) float64 { return r.cnt[id] })},
			"orb":  {total.or[id] * fr, sumMap(func(r gameMeansRuns) float64 { return r.or[id] })},

			"origin.Initial":        {total.origin[id].Initial * fr, sumMap(func(r gameMeansRuns) float64 { return r.origin[id].Initial })},
			"origin.Oreb":           {total.origin[id].Oreb * fr, sumMap(func(r gameMeansRuns) float64 { return r.origin[id].Oreb })},
			"origin.Transition":     {total.origin[id].Transition * fr, sumMap(func(r gameMeansRuns) float64 { return r.origin[id].Transition })},
			"origin.InitialMade":    {total.origin[id].InitialMade * fr, sumMap(func(r gameMeansRuns) float64 { return r.origin[id].InitialMade })},
			"origin.OrebMade":       {total.origin[id].OrebMade * fr, sumMap(func(r gameMeansRuns) float64 { return r.origin[id].OrebMade })},
			"origin.TransitionMade": {total.origin[id].TransitionMade * fr, sumMap(func(r gameMeansRuns) float64 { return r.origin[id].TransitionMade })},

			"depth.N":      {total.depth[id].N * fr, sumMap(func(r gameMeansRuns) float64 { return r.depth[id].N })},
			"depth.SumK":   {total.depth[id].SumK * fr, sumMap(func(r gameMeansRuns) float64 { return r.depth[id].SumK })},
			"depth.SumK2":  {total.depth[id].SumK2 * fr, sumMap(func(r gameMeansRuns) float64 { return r.depth[id].SumK2 })},
			"depth.B0":     {total.depth[id].B0 * fr, sumMap(func(r gameMeansRuns) float64 { return r.depth[id].B0 })},
			"depth.B1":     {total.depth[id].B1 * fr, sumMap(func(r gameMeansRuns) float64 { return r.depth[id].B1 })},
			"depth.B2":     {total.depth[id].B2 * fr, sumMap(func(r gameMeansRuns) float64 { return r.depth[id].B2 })},
			"depth.B3Plus": {total.depth[id].B3Plus * fr, sumMap(func(r gameMeansRuns) float64 { return r.depth[id].B3Plus })},

			// Gate means are per-resolution (pooled), so weight by N.
			"gate.N":          {total.gate[id].N * fr, sumMap(func(r gameMeansRuns) float64 { return r.gate[id].N })},
			"gate.MeanG1":     {total.gate[id].N * fr * total.gate[id].MeanG1, sumMap(func(r gameMeansRuns) float64 { return r.gate[id].N * r.gate[id].MeanG1 })},
			"gate.MeanG2":     {total.gate[id].N * fr * total.gate[id].MeanG2, sumMap(func(r gameMeansRuns) float64 { return r.gate[id].N * r.gate[id].MeanG2 })},
			"gate.MeanProd":   {total.gate[id].N * fr * total.gate[id].MeanProd, sumMap(func(r gameMeansRuns) float64 { return r.gate[id].N * r.gate[id].MeanProd })},
			"gate.MeanOffStr": {total.gate[id].N * fr * total.gate[id].MeanOffStr, sumMap(func(r gameMeansRuns) float64 { return r.gate[id].N * r.gate[id].MeanOffStr })},
			"gate.MeanDefStr": {total.gate[id].N * fr * total.gate[id].MeanDefStr, sumMap(func(r gameMeansRuns) float64 { return r.gate[id].N * r.gate[id].MeanDefStr })},
		}
		for name, c := range checks {
			if !nearlyEqual(c[0], c[1]) {
				t.Errorf("team %d %s: pooled x runs = %v, single-run sum = %v", id, name, c[0], c[1])
			}
		}
	}
}

// corpusSpecs builds a corpus with a roster, a schedule and a .sco whose games
// are listed in order, optionally with a valid .plb.
func writeMutationCorpus(t *testing.T, dir string, sch []schSpec, sco []scoGameSpec, withPlb bool) {
	t.Helper()
	plr, schPath, scoPath := corpusPaths(dir, "synth")
	writePlr(t, plr, starterSpecs())
	writeSch(t, schPath, sch)
	writeSco(t, scoPath, sco)
	if withPlb {
		writePlb(t, dir+"/synth.plb")
	}
}

func scoGame(vis, home, vScore, hScore int) scoGameSpec {
	return scoGameSpec{
		visTID: vis, homeTID: home, visScore: vScore, homeScore: hScore,
		visBoxes:  []scoBoxSpec{{pid: 1, name: "VIS"}},
		homeBoxes: []scoBoxSpec{{pid: 2, name: "HOME"}},
	}
}

func TestValidateCorpusSeedsAdvancePerGame(t *testing.T) {
	dir := t.TempDir()
	const runs = 3
	const base = uint64(11)
	writeMutationCorpus(t, dir,
		[]schSpec{{vis: 7, home: 3, vScore: 50, hScore: 40}, {vis: 7, home: 3, vScore: 60, hScore: 45, slotInDate: 1}},
		[]scoGameSpec{scoGame(7, 3, 77, 77), scoGame(7, 3, 50, 40), scoGame(7, 3, 60, 45)},
		true)

	rep, err := ValidateCorpus(dir, runs, base, bundle.GameTypeRegular)
	if err != nil {
		t.Fatalf("ValidateCorpus: %v", err)
	}
	if len(rep.Unmatched) != 1 || len(rep.Games) != 2 {
		t.Fatalf("unmatched=%d games=%d, want 1 and 2", len(rep.Unmatched), len(rep.Games))
	}
	if len(rep.MissingPlb) != 0 {
		t.Errorf("MissingPlb = %v, want none (a .plb is present)", rep.MissingPlb)
	}
	triples, err := findTriples(dir)
	if err != nil || len(triples) != 1 {
		t.Fatalf("findTriples: %v (%d)", err, len(triples))
	}
	b, sched, scoGames, err := readTriple(triples[0], bundle.GameTypeRegular)
	if err != nil {
		t.Fatalf("readTriple: %v", err)
	}
	consumed := make([]bool, len(sched))
	gameIndex := 0
	var want []GameReport
	for _, sg := range scoGames {
		idx := matchSchedule(sched, consumed, sg)
		if idx < 0 {
			gameIndex++
			continue
		}
		consumed[idx] = true
		want = append(want, validateGame(b, b.Schedule[idx], sg, runs, base+uint64(gameIndex*runs), bundle.GameTypeRegular, sim.Options{}))
		gameIndex++
	}
	if !reflect.DeepEqual(rep.Games, want) {
		t.Error("game reports are not seeded at baseSeed + gameIndex*runs with gameIndex counting every .sco game")
	}
}

func TestValidateUnscheduledSeedsAdvancePerGame(t *testing.T) {
	dir := t.TempDir()
	const runs = 3
	const base = uint64(11)
	writeMutationCorpus(t, dir,
		[]schSpec{{vis: 7, home: 3, vScore: 50, hScore: 40}},
		[]scoGameSpec{scoGame(7, 3, 50, 40), scoGame(7, 3, 77, 77), scoGame(3, 7, 66, 66)},
		true)

	rep, err := ValidateUnscheduled(dir, runs, base, bundle.GameTypePlayoff)
	if err != nil {
		t.Fatalf("ValidateUnscheduled: %v", err)
	}
	if len(rep.Games) != 2 {
		t.Fatalf("games = %d, want 2", len(rep.Games))
	}
	if len(rep.MissingPlb) != 0 {
		t.Errorf("MissingPlb = %v, want none (a .plb is present)", rep.MissingPlb)
	}
	triples, err := findTriples(dir)
	if err != nil || len(triples) != 1 {
		t.Fatalf("findTriples: %v (%d)", err, len(triples))
	}
	b, _, scoGames, err := readTriple(triples[0], bundle.GameTypePlayoff)
	if err != nil {
		t.Fatalf("readTriple: %v", err)
	}
	var want []GameReport
	for i, sg := range scoGames[1:] {
		g := bundle.Game{VisitorTeamID: sg.VisitorTeamID, HomeTeamID: sg.HomeTeamID, Date: sg.Date, GameType: bundle.GameTypePlayoff}
		want = append(want, validateGame(b, g, sg, runs, base+uint64(i*runs), bundle.GameTypePlayoff, sim.Options{}))
	}
	if !reflect.DeepEqual(rep.Games, want) {
		t.Error("unscheduled game reports are not seeded at baseSeed + gameIndex*runs over simulated games")
	}
}

func TestValidateUnscheduledMissingPlbReported(t *testing.T) {
	dir := t.TempDir()
	writeMutationCorpus(t, dir,
		[]schSpec{{vis: 7, home: 3, vScore: 50, hScore: 40}},
		[]scoGameSpec{scoGame(7, 3, 50, 40)}, false)
	rep, err := ValidateUnscheduled(dir, 1, 1, bundle.GameTypePlayoff)
	if err != nil {
		t.Fatalf("ValidateUnscheduled: %v", err)
	}
	if !reflect.DeepEqual(rep.MissingPlb, []string{"synth"}) {
		t.Errorf("MissingPlb = %v, want [synth]", rep.MissingPlb)
	}
}

func TestValidateCorpusZeroRunsIsAnError(t *testing.T) {
	dir := t.TempDir()
	writeMutationCorpus(t, dir,
		[]schSpec{{vis: 7, home: 3, vScore: 50, hScore: 40}},
		[]scoGameSpec{scoGame(7, 3, 50, 40)}, false)
	if _, err := ValidateCorpus(dir, 0, 1, bundle.GameTypeRegular); err == nil {
		t.Error("ValidateCorpus with runs=0 should be an error")
	}
}

func TestReadPlbMissingFileIsWrappedError(t *testing.T) {
	_, err := readPlb(t.TempDir() + "/absent.plb")
	if err == nil || !strings.Contains(err.Error(), "validate: open") {
		t.Errorf("readPlb error = %v, want a 'validate: open' error", err)
	}
}

func TestWriteReportNoExcludedResultLine(t *testing.T) {
	var buf bytes.Buffer
	WriteReport(&buf, Report{Pass: true, Games: []GameReport{{Pass: true}}})
	if got, want := buf.String(), "RESULT: PASS (1 games, 0 unmatched)\n"; !strings.HasSuffix(got, want) {
		t.Errorf("report = %q, want suffix %q", got, want)
	}
}

func TestToleranceForPicksLargerOfFloorAndRelative(t *testing.T) {
	b := Band{RelPct: 0.1, AbsFloor: 2}
	if got := toleranceFor(b, 100); got != 10 {
		t.Errorf("toleranceFor(mean 100) = %v, want 10", got)
	}
	if got := toleranceFor(b, -100); got != 10 {
		t.Errorf("toleranceFor(mean -100) = %v, want 10", got)
	}
	if got := toleranceFor(b, 10); got != 2 {
		t.Errorf("toleranceFor(mean 10) = %v, want 2", got)
	}
}

func TestScoPointsWeights(t *testing.T) {
	if got := ScoPoints(backup.ScoBox{TwoGM: 5, ThreeGM: 7, FTM: 11}); got != 42 {
		t.Errorf("ScoPoints = %d, want 42", got)
	}
}

func TestScoringProxyWeights(t *testing.T) {
	p := plrOf(1, 1, 3, 5, 7, 11, 13, 17)
	if got := scoringProxy(p); got != 328 {
		t.Errorf("scoringProxy = %v, want 328", got)
	}
}

func TestRankAveragesTies(t *testing.T) {
	if got, want := rank([]float64{30, 10, 20}), []float64{3, 1, 2}; !reflect.DeepEqual(got, want) {
		t.Errorf("rank = %v, want %v", got, want)
	}
	if got, want := rank([]float64{10, 20, 20, 30}), []float64{1, 2.5, 2.5, 4}; !reflect.DeepEqual(got, want) {
		t.Errorf("rank with ties = %v, want %v", got, want)
	}
	if got, want := rank([]float64{9}), []float64{1}; !reflect.DeepEqual(got, want) {
		t.Errorf("rank single = %v, want %v", got, want)
	}
}

func TestCheckATeamIDForRowsMissingPlayersOrTotal(t *testing.T) {
	// Team 7: players only, nonzero stats, no total row. Team 9: total row only.
	players := boxFull(7, 1, [13]int{1})
	total := boxFull(9, 0, [13]int{2})
	rep := CheckA([]backup.ScoGame{gameOf(players, total)})
	var got7, got9 int
	for _, m := range rep.Mismatches {
		switch m.TeamID {
		case 7:
			got7++
		case 9:
			got9++
		default:
			t.Errorf("mismatch carries team %d, want 7 or 9", m.TeamID)
		}
	}
	if got7 != 1 || got9 != 1 {
		t.Errorf("mismatches by team: 7=%d 9=%d, want 1 each", got7, got9)
	}
}

func TestCheckAEmptyTeamWithoutTotalIsSilent(t *testing.T) {
	rep := CheckA([]backup.ScoGame{gameOf(boxFull(7, 1, [13]int{}))})
	if len(rep.Mismatches) != 0 || rep.GamesPassed != 1 {
		t.Errorf("mismatches=%v passed=%d, want none and 1", rep.Mismatches, rep.GamesPassed)
	}
}

func TestCheckBMaxPlayerAvgExcludesTeamRowAndZeroMinutes(t *testing.T) {
	players := []backup.PlrPlayer{plrOf(1, 10, 1, 50, 2, 30, 5, 70)}
	boxes := []backup.ScoBox{
		{TeamID: 10, PlayerID: 1, FTM: 10, Min: 20},
		{TeamID: 10, PlayerID: 1, FTM: 20, Min: 20},
		{TeamID: 10, PlayerID: 1, FTM: 500, Min: 0},  // zero-minute row never counts
		{TeamID: 10, PlayerID: 0, FTM: 900, Min: 20}, // team-total row never counts
	}
	rep := CheckB(players, []backup.ScoGame{{Boxes: boxes}}, 5)
	if rep.MaxPlayerAvg != 15 {
		t.Errorf("MaxPlayerAvg = %v, want 15", rep.MaxPlayerAvg)
	}
}
