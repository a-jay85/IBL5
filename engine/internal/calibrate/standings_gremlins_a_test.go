package calibrate

import (
	"math"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/validate"
)

func gremAClose(a, b float64) bool { return math.Abs(a-b) < 1e-9 }

func gremARow(team int, stat string, sco, eng float64) validate.StatRow {
	return validate.StatRow{TeamID: team, Stat: stat, ScoVal: sco, EngineMean: eng}
}

func gremAGame(homePts, visPts float64) validate.GameReport {
	return validate.GameReport{
		HomeTeamID:    1,
		VisitorTeamID: 2,
		Rows: []validate.StatRow{
			gremARow(1, "points", homePts, 100), gremARow(2, "points", visPts, 90),
			gremARow(1, "fga", 80, 81), gremARow(2, "fga", 70, 71),
			gremARow(1, "fta", 20, 21), gremARow(2, "fta", 10, 11),
		},
		EnginePossPerG: map[int]float64{1: 95, 2: 85},
		ScoPossPerG:    map[int]float64{1: 96, 2: 86},
	}
}

func gremATeam(t *testing.T, sa SeasonAggregate, id int) TeamStanding {
	t.Helper()
	for _, ts := range sa.Teams {
		if ts.TeamID == id {
			return ts
		}
	}
	t.Fatalf("team %d missing", id)
	return TeamStanding{}
}

// Tied .sco points: neither side wins (kills > -> >= at 447 and 458).
func TestGremAScoWinsTieGivesNoWin(t *testing.T) {
	agg := CollectSeasonAggregates([]validate.Report{
		{GameType: bundle.GameTypeRegular, Games: []validate.GameReport{gremAGame(100, 100)}},
	})
	sa := agg.Seasons[0]
	if w := gremATeam(t, sa, 1).ScoWins; w != 0 {
		t.Errorf("home ScoWins on tie = %d, want 0", w)
	}
	if w := gremATeam(t, sa, 2).ScoWins; w != 0 {
		t.Errorf("visitor ScoWins on tie = %d, want 0", w)
	}
	agg = CollectSeasonAggregates([]validate.Report{
		{GameType: bundle.GameTypeRegular, Games: []validate.GameReport{gremAGame(101, 99)}},
	})
	if gremATeam(t, agg.Seasons[0], 1).ScoWins != 1 || gremATeam(t, agg.Seasons[0], 2).ScoWins != 0 {
		t.Errorf("home win not credited correctly")
	}
}

// Visitor per-game divisors must be +1 per game (kills ++ -> -- at 468/477/494).
func TestGremAVisitorPerGameDivisors(t *testing.T) {
	agg := CollectSeasonAggregates([]validate.Report{
		{GameType: bundle.GameTypeRegular, Games: []validate.GameReport{gremAGame(100, 90)}},
	})
	v := gremATeam(t, agg.Seasons[0], 2)
	cases := []struct {
		name      string
		got, want float64
	}{
		{"EngineFGAPerG", v.EngineFGAPerG, 71},
		{"ScoFGAPerG", v.ScoFGAPerG, 70},
		{"EngineFTAPerG", v.EngineFTAPerG, 11},
		{"ScoFTAPerG", v.ScoFTAPerG, 10},
		{"EnginePossPerG", v.EnginePossPerG, 85},
		{"ScoPossPerG", v.ScoPossPerG, 86},
	}
	for _, c := range cases {
		if !gremAClose(c.got, c.want) {
			t.Errorf("%s = %v, want %v", c.name, c.got, c.want)
		}
	}
}

func gremAOriginSeasons() []SeasonAggregate {
	mk := func(gt bundle.GameType, a, b float64) SeasonAggregate {
		return SeasonAggregate{
			GameType: int(gt), Label: "s",
			Teams: []TeamStanding{
				{TeamID: 1, EngineFGAInitialPerG: a, EngineFGAOrebPerG: b, EngineFGATransitionPerG: 1,
					EngineContDepthN: 2, EngineContDepthSumK: 2, EngineContDepthSumK2: 4, EngineContDepthB0: 1},
				{TeamID: 2, EngineFGAInitialPerG: a + 2, EngineFGAOrebPerG: b + 1, EngineFGATransitionPerG: 2,
					EngineContDepthN: 2, EngineContDepthSumK: 2, EngineContDepthSumK2: 4, EngineContDepthB0: 1},
			},
		}
	}
	// Input deliberately out of order.
	return []SeasonAggregate{mk(bundle.GameTypePlayoff, 10, 3), mk(bundle.GameTypeRegular, 20, 5)}
}

// Game types must be emitted ascending (kills < -> >= at 648, 703).
func TestGremAOriginAndDepthAscendingGameTypes(t *testing.T) {
	seasons := gremAOriginSeasons()
	od := collectOriginDecomp(seasons)
	if len(od) != 2 || od[0].GameType >= od[1].GameType {
		t.Errorf("origin decomp order = %+v, want ascending game type", od)
	}
	cd := collectContinuationDepth(seasons)
	if len(cd) != 2 || cd[0].GameType >= cd[1].GameType {
		t.Errorf("continuation depth order = %+v, want ascending game type", cd)
	}
}

func TestGremASortedFidGameTypesAscending(t *testing.T) {
	m := map[bundle.GameType]*fidAcc{
		bundle.GameTypeRegular: {}, bundle.GameTypePlayoff: {}, bundle.GameTypeAllStarA: {},
	}
	gts := sortedFidGameTypes(m)
	if len(gts) != 3 || gts[0] >= gts[1] || gts[1] >= gts[2] {
		t.Errorf("sortedFidGameTypes = %v, want ascending", gts)
	}
}

// Rows with exactly-zero FGA on either side are dropped (kills <= -> < at 863).
func TestGremAPairedPPSDropsZeroFGA(t *testing.T) {
	fa := &fidAcc{
		engPF:  []float64{100, 100, 100, 100},
		scoPF:  []float64{100, 100, 100, 100},
		engFGA: []float64{0, 50, 50, 80},
		scoFGA: []float64{50, 0, 50, 40},
	}
	eng, sco := pairedPPS(fa)
	if len(eng) != 2 || len(sco) != 2 {
		t.Fatalf("len = %d,%d want 2,2", len(eng), len(sco))
	}
	if !gremAClose(eng[0], 2) || !gremAClose(sco[0], 2) || !gremAClose(eng[1], 1.25) || !gremAClose(sco[1], 2.5) {
		t.Errorf("eng=%v sco=%v", eng, sco)
	}
}

func TestGremAPstdevPerGame(t *testing.T) {
	if got := pstdev([]float64{1, 3}); !gremAClose(got, 1) {
		t.Errorf("pstdev = %v, want 1", got)
	}
	if got := pstdev([]float64{2, 4, 4, 4, 5, 5, 7, 9}); !gremAClose(got, 2) {
		t.Errorf("pstdev = %v, want 2", got)
	}
	if got := perGame(10, 4); !gremAClose(got, 2.5) {
		t.Errorf("perGame = %v, want 2.5", got)
	}
}

func TestGremAPearsonExact(t *testing.T) {
	if got := pearson([]float64{1, 2, 3}, []float64{2, 4, 6}); !gremAClose(got, 1) {
		t.Errorf("perfect corr = %v, want 1", got)
	}
	// mx=7/3, my=2: sxy=1, sxx=14/3, syy=2 => r = 1/sqrt(28/3).
	want := 1 / math.Sqrt(28.0/3)
	if got := pearson([]float64{1, 2, 4}, []float64{1, 3, 2}); !gremAClose(got, want) {
		t.Errorf("pearson = %v, want %v", got, want)
	}
	if got := pearson([]float64{1, 2, 3}, []float64{1, 2}); got != 0 {
		t.Errorf("length mismatch = %v, want 0", got)
	}
	if got := pearson(nil, nil); got != 0 {
		t.Errorf("empty = %v, want 0", got)
	}
}

// A row with pf exactly 0 is dropped (kills <= -> < at 1007).
func TestGremADecomposeLogVarianceDropsZeroPF(t *testing.T) {
	base := []decompRow{
		{season: "a", pf: 100, fga: 80},
		{season: "a", pf: 110, fga: 90},
	}
	vPF, vFGA, vPPS, cov := decomposeLogVariance(base)
	withZero := append([]decompRow{{season: "a", pf: 0, fga: 85}}, base...)
	wPF, wFGA, wPPS, wCov := decomposeLogVariance(withZero)
	for i, p := range [][2]float64{{vPF, wPF}, {vFGA, wFGA}, {vPPS, wPPS}, {cov, wCov}} {
		if math.IsNaN(p[1]) || !gremAClose(p[0], p[1]) {
			t.Errorf("term %d: with zero-pf row = %v, want %v", i, p[1], p[0])
		}
	}
	if vPF <= 0 {
		t.Errorf("baseline varPF = %v, want > 0", vPF)
	}
}
