package calibrate

import (
	"strings"
	"testing"
)

func TestSummarizeFTASideHomeAwayRatioDividesByGames(t *testing.T) {
	got, err := SummarizeFTASide(FTASide{
		TeamGames: 9, PF: 10, HomeGames: 4, AwayGames: 5, HomeFTA: 100, AwayFTA: 50,
	})
	if err != nil {
		t.Fatalf("SummarizeFTASide: %v", err)
	}
	// (100/4) / (50/5) = 2.5
	if got.HomeAwayRatio != 2.5 {
		t.Errorf("HomeAwayRatio = %v, want 2.5", got.HomeAwayRatio)
	}
}

// sco = 20, eng = 21 gives dPF = 1/20 = ftaBand exactly; eng = 19 gives -ftaBand.
func TestSelectFTABranchExactBandBoundaries(t *testing.T) {
	sco := FTASummary{PFPerG: 20, FTAPerPF: 20}

	// dPF == +band, yield matched: near, not over-fouling.
	b, _, _ := SelectFTABranch(FTASummary{PFPerG: 21, FTAPerPF: 20}, sco)
	if b != "NONE" {
		t.Errorf("dPF=+band branch = %q, want NONE", b)
	}
	// dPF == -band, yield far below: PF still near, so YIELD not BOTH.
	b, _, _ = SelectFTABranch(FTASummary{PFPerG: 19, FTAPerPF: 10}, sco)
	if b != "YIELD" {
		t.Errorf("dPF=-band, low yield branch = %q, want YIELD", b)
	}
	// dPF far below, dYield == -band: yield near, so VOLUME not BOTH.
	b, _, _ = SelectFTABranch(FTASummary{PFPerG: 10, FTAPerPF: 19}, sco)
	if b != "VOLUME" {
		t.Errorf("low PF, dYield=-band branch = %q, want VOLUME", b)
	}
}

func TestParseMeasureLogLineStartingWithMarker(t *testing.T) {
	log := strings.Join([]string{
		"MEASURE fta_per_g engine=20.5 sco=21.5",
		"MEASURE home_margin gt=2 gap=1.5",
		"MEASURE home_margin gt=4 gap=2.5",
		"MEASURE home_away_fta_split ratio=1.25",
	}, "\n")
	got, err := ParseMeasureLog(strings.NewReader(log))
	if err != nil {
		t.Fatalf("ParseMeasureLog: %v", err)
	}
	if got.EngineFTAPerG != 20.5 || got.ScoFTAPerG != 21.5 || got.HomeAwayRatio != 1.25 {
		t.Errorf("snapshot = %+v", got)
	}
	if got.HomeMarginGap[2] != 1.5 || got.HomeMarginGap[4] != 2.5 {
		t.Errorf("HomeMarginGap = %v", got.HomeMarginGap)
	}
}
