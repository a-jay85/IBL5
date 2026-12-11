package calibrate

import (
	"errors"
	"io"
	"math"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/result"
	"github.com/a-jay85/IBL5/engine/internal/sim"
)

func TestCfgFromMaskSetsExactlyTheMaskBits(t *testing.T) {
	for mask := 0; mask < 16; mask++ {
		c := cfgFromMask(mask, sim.FreezeMeans{})
		got := [4]bool{c.ORB, c.TVR, c.Foul, c.Make}
		for a := 0; a < 4; a++ {
			want := mask&(1<<uint(a)) != 0
			if got[a] != want {
				t.Errorf("mask %d arm %d = %v, want %v", mask, a, got[a], want)
			}
		}
	}
}

func TestMaskNamesListsFrozenArms(t *testing.T) {
	cases := map[int][]string{
		0:  nil,
		1:  {"ORB"},
		2:  {"TVR"},
		4:  {"Foul"},
		8:  {"Make"},
		5:  {"ORB", "Foul"},
		10: {"TVR", "Make"},
		15: {"ORB", "TVR", "Foul", "Make"},
	}
	for mask, want := range cases {
		got := maskNames(mask)
		if strings.Join(got, ",") != strings.Join(want, ",") {
			t.Errorf("maskNames(%d) = %v, want %v", mask, got, want)
		}
	}
}

func TestSafeDivDivides(t *testing.T) {
	if got := safeDiv(6, 3); got != 2 {
		t.Errorf("safeDiv(6,3) = %v, want 2", got)
	}
	if got := safeDiv(5, 0); got != 0 {
		t.Errorf("safeDiv(5,0) = %v, want 0", got)
	}
}

// latticeRows builds a deterministic, mask-dependent set of per-team rows over
// two seasons so every config decomposes to nonzero Var and Cov.
func latticeRows() [16][]decompRow {
	var rows [16][]decompRow
	for mask := 0; mask < 16; mask++ {
		m := float64(mask)
		rows[mask] = []decompRow{
			{season: "A", pf: 100 + 3*m, fga: 80 + m},
			{season: "A", pf: 90 - 2*m, fga: 85 + 2*m},
			{season: "A", pf: 110 + m, fga: 78 - m/2},
			{season: "B", pf: 95 + m*m/4, fga: 82 + 3*m},
			{season: "B", pf: 105 - m, fga: 75 + m},
		}
	}
	return rows
}

func TestBuildFreezeReportIdentitiesAndArms(t *testing.T) {
	rows := latticeRows()
	rep := buildFreezeReport(rows, nil, 2, 7)

	if rep.NumSeasons != 2 || rep.Runs != 7 {
		t.Errorf("NumSeasons/Runs = %d/%d, want 2/7", rep.NumSeasons, rep.Runs)
	}
	var varFGA, covPF, covPPS [16]float64
	for mask := 0; mask < 16; mask++ {
		vpf, vfga, vpps, cov := decomposeLogVariance(rows[mask])
		c := rep.Configs[mask]
		if c.Mask != mask || c.VarLnPF != vpf || c.VarLnFGA != vfga || c.VarLnPPS != vpps || c.CovLnFGALnPPS != cov {
			t.Fatalf("mask %d config mismatch: %+v", mask, c)
		}
		if c.CovLnFGALnPF != vfga+cov {
			t.Errorf("mask %d CovLnFGALnPF = %v, want %v", mask, c.CovLnFGALnPF, vfga+cov)
		}
		if c.NumRows != 5 {
			t.Errorf("mask %d NumRows = %d, want 5", mask, c.NumRows)
		}
		varFGA[mask], covPF[mask], covPPS[mask] = vfga, vfga+cov, cov
	}
	if vfga0 := rep.Configs[0].VarLnFGA; vfga0 == 0 || rep.Configs[0].CovLnFGALnPPS == 0 {
		t.Fatalf("degenerate fixture: baseline var/cov are zero")
	}

	absBase := math.Abs(covPPS[0])
	if absBase == 1 {
		t.Fatal("fixture needs |baseline cov| != 1 to pin the division")
	}
	if len(rep.Arms) != numArms {
		t.Fatalf("Arms = %d, want %d", len(rep.Arms), numArms)
	}
	for a := 0; a < numArms; a++ {
		arm := rep.Arms[a]
		if arm.Arm != armNames[a] {
			t.Errorf("arm %d name = %q, want %q", a, arm.Arm, armNames[a])
		}
		if arm.DVarLnFGA != shapleyValue(varFGA, a) {
			t.Errorf("arm %s DVarLnFGA = %v", arm.Arm, arm.DVarLnFGA)
		}
		if arm.DCovLnFGALnPF != shapleyValue(covPF, a) {
			t.Errorf("arm %s DCovLnFGALnPF = %v", arm.Arm, arm.DCovLnFGALnPF)
		}
		dpps := shapleyValue(covPPS, a)
		if arm.DCovLnFGALnPPS != dpps {
			t.Errorf("arm %s DCovLnFGALnPPS = %v", arm.Arm, arm.DCovLnFGALnPPS)
		}
		if dpps != 0 && math.Abs(arm.CovPPSCollapseFrac-dpps/absBase) > 1e-12 {
			t.Errorf("arm %s CovPPSCollapseFrac = %v, want %v", arm.Arm, arm.CovPPSCollapseFrac, dpps/absBase)
		}
	}
	if rep.BaselineCovLnFGALnPPS != covPPS[0] || rep.AllFrozenCovLnFGALnPPS != covPPS[15] {
		t.Errorf("baseline/all-frozen = %v/%v", rep.BaselineCovLnFGALnPPS, rep.AllFrozenCovLnFGALnPPS)
	}
	if rep.ResidualFracOfBaseline != covPPS[15]/covPPS[0] {
		t.Errorf("ResidualFracOfBaseline = %v", rep.ResidualFracOfBaseline)
	}
}

func TestSimSeasonStatsSumsPerTeamAcrossRuns(t *testing.T) {
	b := synthBundle(t)
	const runs, seed = 3, uint64(11)
	got, err := simSeasonStats(b, sim.Options{}, runs, seed, nil)
	if err != nil {
		t.Fatalf("simSeasonStats: %v", err)
	}
	want := map[int]*pfFga{}
	for r := 0; r < runs; r++ {
		res, err := sim.SimulateWith(b, seed+uint64(r), sim.Options{})
		if err != nil {
			t.Fatal(err)
		}
		for _, g := range res.Games {
			for _, tb := range g.TeamBoxes {
				s := want[tb.TeamID]
				if s == nil {
					s = &pfFga{}
					want[tb.TeamID] = s
				}
				s.pf += float64(tb.Q1 + tb.Q2 + tb.Q3 + tb.Q4)
				for _, ot := range tb.OT {
					s.pf += float64(ot)
				}
				s.fga += float64(tb.Game2GA + tb.Game3GA)
				s.n++
			}
		}
	}
	if len(got) != 2 || len(want) != 2 {
		t.Fatalf("teams got %d want %d", len(got), len(want))
	}
	for id, w := range want {
		g := got[id]
		if g == nil || *g != *w {
			t.Errorf("team %d stats = %+v, want %+v", id, g, w)
		}
		if w.n != 18 {
			t.Errorf("team %d n = %v, want 6 games x 3 runs = 18", id, w.n)
		}
	}
}

func TestSimSeasonStatsErrorsOnInvalidOptions(t *testing.T) {
	// Freezing ORB with unset league means is rejected by the sim.
	opts := sim.Options{Freeze: sim.FreezeConfig{ORB: true}}
	got, err := simSeasonStats(synthBundle(t), opts, 1, 1, nil)
	if err == nil || got != nil {
		t.Errorf("simSeasonStats = %v, %v, want nil stats and an error", got, err)
	}
}

func TestTeamPFAndFGASumComponents(t *testing.T) {
	tb := result.TeamBox{Q1: 1, Q2: 10, Q3: 100, Q4: 1000, OT: []int{10000, 100000}, Game2GA: 7, Game3GA: 30}
	if got := teamPF(tb); got != 111111 {
		t.Errorf("teamPF = %v, want 111111", got)
	}
	if got := teamFGA(tb); got != 37 {
		t.Errorf("teamFGA = %v, want 37", got)
	}
}

func TestAppendDecompRowsPerGameMeans(t *testing.T) {
	var dst []decompRow
	appendDecompRows(&dst, "S", map[int]*pfFga{
		1: {pf: 400, fga: 120, n: 4},
		2: {pf: 50, fga: 50, n: 0}, // dropped
	})
	if len(dst) != 1 {
		t.Fatalf("rows = %d, want 1", len(dst))
	}
	if dst[0] != (decompRow{season: "S", pf: 100, fga: 30}) {
		t.Errorf("row = %+v, want pf 100 fga 30", dst[0])
	}
}

func TestAppendMechRowsFiltersAndDivides(t *testing.T) {
	stats := map[int]*pfFga{
		1: {pf: 200, fga: 120, n: 4},
		3: {pf: 10, fga: 10, n: 0},
		4: {pf: 10, fga: 10, n: 1},
		5: {pf: 10, fga: 10, n: 1},
	}
	mech := map[int]*mechAcc{
		1: {poss: 6, tov: 3, orebCont: 1.5, foulOnly: 2, miss: 3, fga: 12},
		2: {poss: 6, fga: 12}, // no stats entry
		3: {poss: 6, fga: 12}, // n == 0
		4: {poss: 0, fga: 12}, // no possessions
		5: {poss: 6, fga: 0},  // no attempts
	}
	var dst []mechRateRow
	appendMechRows(&dst, "S", stats, mech)
	if len(dst) != 1 {
		t.Fatalf("rows = %d, want 1: %+v", len(dst), dst)
	}
	want := mechRateRow{season: "S", tovRate: 0.5, orebRate: 0.25, foulRate: 2.0 / 6.0, missRate: 0.25, pf: 50, fga: 30}
	if dst[0] != want {
		t.Errorf("row = %+v, want %+v", dst[0], want)
	}
}

func TestCovWithinSeasonDemeansPerSeason(t *testing.T) {
	seasons := []string{"A", "A", "B", "B", "B"}
	rate := []float64{1, 3, 0, 3, 6}
	a := []float64{2, 6, 1, 1, 4}
	b := []float64{10, 20, 0, 0, 0}
	covA, covB := covWithinSeason(5,
		func(i int) string { return seasons[i] },
		func(i int) float64 { return rate[i] },
		func(i int) float64 { return a[i] },
		func(i int) float64 { return b[i] },
	)
	if math.Abs(covA-2.6) > 1e-12 || math.Abs(covB-2.0) > 1e-12 {
		t.Errorf("covWithinSeason = (%v, %v), want (2.6, 2.0)", covA, covB)
	}
}

func TestMechRateCorrPinsLogDefinition(t *testing.T) {
	rows := []mechRateRow{
		{season: "A", missRate: 0.2, pf: 100, fga: 80},
		{season: "A", missRate: 0.4, pf: 120, fga: 70},
		{season: "A", missRate: 0.9, pf: 90, fga: 95},
	}
	var rates, lnFGA, lnPPS []float64
	for _, r := range rows {
		f := math.Log(r.fga)
		rates = append(rates, r.missRate)
		lnFGA = append(lnFGA, f)
		lnPPS = append(lnPPS, math.Log(r.pf)-f)
	}
	cov := func(x, y []float64) float64 {
		var mx, my, s float64
		for i := range x {
			mx += x[i]
			my += y[i]
		}
		n := float64(len(x))
		mx, my = mx/n, my/n
		for i := range x {
			s += (x[i] - mx) * (y[i] - my)
		}
		return s / n
	}
	for _, m := range mechRateCorr(rows) {
		if m.Mech != "miss" {
			continue
		}
		if math.Abs(m.CovWithLnFGA-cov(rates, lnFGA)) > 1e-12 || math.Abs(m.CovWithLnPPS-cov(rates, lnPPS)) > 1e-12 {
			t.Errorf("miss cov = (%v, %v), want (%v, %v)", m.CovWithLnFGA, m.CovWithLnPPS, cov(rates, lnFGA), cov(rates, lnPPS))
		}
	}
}

func TestLoadSeasonBundleHappyPathReadsPlbMinutes(t *testing.T) {
	zipPath := filepath.Join(t.TempDir(), "ok_reg-sim.zip")
	plb := strings.Repeat(strings.Repeat(" ", 360)+"\r\n", 2) + "30" + strings.Repeat(" ", 360-2) + "\r\n"
	makeZip(t, zipPath, map[string]string{
		"IBL5.plr": synthPlrBytes(50, 44),
		"IBL5.sch": synthSchBytes(),
		"IBL5.sco": "sco",
		"IBL5.plb": plb,
	})
	b, skip := loadSeasonBundle(zipPath)
	if skip != nil {
		t.Fatalf("loadSeasonBundle: %+v", skip)
	}
	if len(b.Players) != 10 || len(b.Schedule) != 6 {
		t.Fatalf("players/schedule = %d/%d, want 10/6", len(b.Players), len(b.Schedule))
	}
	for _, p := range b.Players {
		want := 0
		if p.PID == 101 { // ordinal 61 -> plb team line 2 slot 0
			want = 30
		}
		if p.DCMinutes != want {
			t.Errorf("pid %d DCMinutes = %d, want %d", p.PID, p.DCMinutes, want)
		}
	}
}

func TestLoadSeasonBundleAssembleErrorIsSkip(t *testing.T) {
	zipPath := filepath.Join(t.TempDir(), "nosched_reg-sim.zip")
	makeZip(t, zipPath, map[string]string{
		"IBL5.plr": synthPlrBytes(50, 44),
		"IBL5.sch": strings.Repeat("0   0     ", 8000),
		"IBL5.sco": "sco",
	})
	_, skip := loadSeasonBundle(zipPath)
	if skip == nil || !strings.HasPrefix(skip.Reason, "assemble: ") {
		t.Errorf("skip = %+v, want an assemble: reason", skip)
	}
}

func TestLoadSeasonBundleMkdirTempFailure(t *testing.T) {
	t.Setenv("TMPDIR", filepath.Join(t.TempDir(), "does-not-exist"))
	_, skip := loadSeasonBundle(filepath.Join(t.TempDir(), "x.zip"))
	if skip == nil || !strings.HasPrefix(skip.Reason, "mkdir temp: ") {
		t.Errorf("skip = %+v, want mkdir temp: reason", skip)
	}
}

func TestReadBackupErrorPaths(t *testing.T) {
	if _, err := readBackup(filepath.Join(t.TempDir(), "missing"), func(r io.Reader) ([]int, error) { return nil, nil }); err == nil || !strings.Contains(err.Error(), "open ") {
		t.Errorf("missing file err = %v, want open error", err)
	}
	f := filepath.Join(t.TempDir(), "f")
	makeFile(t, f, "x")
	if _, err := readBackup(f, func(r io.Reader) ([]int, error) { return nil, errors.New("bad") }); err == nil || !strings.Contains(err.Error(), "parse ") {
		t.Errorf("parse err = %v, want parse error", err)
	}
	got, err := readBackup(f, func(r io.Reader) ([]int, error) { return []int{1, 2}, nil })
	if err != nil || len(got) != 2 {
		t.Errorf("happy path = %v, %v", got, err)
	}
}

func makeFile(t *testing.T, path, body string) {
	t.Helper()
	if err := os.WriteFile(path, []byte(body), 0o600); err != nil {
		t.Fatal(err)
	}
}

func synthSeasons(n int) []season {
	var out []season
	for i := 0; i < n; i++ {
		name := string(rune('A' + i))
		out = append(out, season{name: name, regularCandidates: []string{name + "_reg-sim.zip"}, finalsZip: name + "_reg-sim.zip"})
	}
	return out
}

func TestCollectFreezeAttributionStrideAndFloor(t *testing.T) {
	b := synthBundle(t)
	loadFn := func(string) (bundle.Bundle, *Skip) { return b, nil }
	count := func(games int) CountScoFunc {
		return func(string) (int, int, error) { return games, 28, nil }
	}

	// Stride 2 over 3 seasons keeps seasons 0 and 2.
	rep, _ := collectFreezeAttribution(synthSeasons(3), Options{Runs: 1, SampleStride: 2}, 1, loadFn, count(1148))
	if rep.NumSeasons != 2 {
		t.Errorf("stride 2: NumSeasons = %d, want 2", rep.NumSeasons)
	}
	// Stride 0 is treated as 1.
	rep, _ = collectFreezeAttribution(synthSeasons(2), Options{Runs: 1, SampleStride: 0}, 1, loadFn, count(1148))
	if rep.NumSeasons != 2 {
		t.Errorf("stride 0: NumSeasons = %d, want 2", rep.NumSeasons)
	}
	// Every frozen config receives rows.
	for mask, c := range rep.Configs {
		if c.NumRows == 0 {
			t.Errorf("mask %d has no rows", mask)
		}
	}

	// proxy medGP = 2*games/teams: exactly the floor passes, below it skips.
	rep, _ = collectFreezeAttribution(synthSeasons(1), Options{Runs: 1, SampleStride: 1}, 1, loadFn, count(980))
	if rep.NumSeasons != 1 {
		t.Errorf("proxy medGP == floor: NumSeasons = %d, want 1", rep.NumSeasons)
	}
	rep, skips := collectFreezeAttribution(synthSeasons(1), Options{Runs: 1, SampleStride: 1}, 1, loadFn, count(490))
	if rep.NumSeasons != 0 || len(skips) == 0 {
		t.Errorf("proxy medGP below floor: NumSeasons = %d skips = %v, want 0 and a skip", rep.NumSeasons, skips)
	}
}

// An empty bundle simulates under the baseline (no freeze) but the first frozen
// config is rejected for unset means: the season is skipped, not counted.
func TestCollectFreezeAttributionFrozenSimErrorIsSkip(t *testing.T) {
	loadFn := func(string) (bundle.Bundle, *Skip) { return bundle.Bundle{}, nil }
	count := func(string) (int, int, error) { return 1148, 28, nil }
	rep, skips := collectFreezeAttribution(synthSeasons(1), Options{Runs: 1, SampleStride: 1}, 1, loadFn, count)
	if rep.NumSeasons != 0 {
		t.Errorf("NumSeasons = %d, want 0", rep.NumSeasons)
	}
	if len(skips) != 1 || !strings.HasPrefix(skips[0].Reason, "frozen sim mask 1: ") {
		t.Errorf("skips = %v, want one frozen sim mask 1 skip", skips)
	}
}
