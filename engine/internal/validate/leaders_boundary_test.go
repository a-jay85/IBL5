package validate

import (
	"math"
	"reflect"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/backup"
)

// boundaryBReport builds four 5-player teams whose scoring-average rank order
// yields rho exactly 0 (team 1), 0.5 (team 2), 1 (team 3) and -1 (team 4).
func boundaryBReport() BReport {
	orders := map[int][]int{
		1: {4, 3, 2, 1, 5},
		2: {3, 2, 1, 5, 4},
		3: {1, 2, 3, 4, 5},
		4: {5, 4, 3, 2, 1},
	}
	var players []backup.PlrPlayer
	var boxes []backup.ScoBox
	for team := 1; team <= 4; team++ {
		for r := 1; r <= 5; r++ {
			pid := team*10 + r
			players = append(players, plrOf(pid, team, r, 50, 2, 30, 5, 70))
			boxes = append(boxes, backup.ScoBox{TeamID: team, PlayerID: pid, FTM: orders[team][r-1], Min: 20})
		}
	}
	return CheckB(players, []backup.ScoGame{{Boxes: boxes}}, 5)
}

func TestBReportRhoExactlyZeroIsNotNegative(t *testing.T) {
	rep := boundaryBReport()
	want := []BNegative{{TeamID: 4, Rho: -1, N: 5}}
	if !reflect.DeepEqual(rep.NegativeTeams, want) {
		t.Errorf("NegativeTeams=%v want %v", rep.NegativeTeams, want)
	}
}

func TestBReportRhoExactlyHalfIsNotAboveHalf(t *testing.T) {
	rep := boundaryBReport()
	if rep.FractionAboveHalf != 0.25 {
		t.Errorf("FractionAboveHalf=%v want 0.25", rep.FractionAboveHalf)
	}
}

func TestBReportSummaryStatsExact(t *testing.T) {
	rep := boundaryBReport()
	if rep.TeamSeasons != 4 {
		t.Errorf("TeamSeasons=%d want 4", rep.TeamSeasons)
	}
	if want := []float64{0, 0.5, 1, -1}; !reflect.DeepEqual(rep.Correlations, want) {
		t.Errorf("Correlations=%v want %v", rep.Correlations, want)
	}
	if rep.Mean != 0.125 {
		t.Errorf("Mean=%v want 0.125", rep.Mean)
	}
	if want := math.Sqrt(0.546875); rep.StdDev != want {
		t.Errorf("StdDev=%v want %v", rep.StdDev, want)
	}
}
