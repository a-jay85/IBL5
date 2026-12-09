package calibrate

import (
	"math"
	"strings"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/validate"
)

func gremCNear(a, b float64) bool { return math.Abs(a-b) < 1e-9 }

// Ties are not home wins (strict >) and means divide by n (not multiply).
func TestGremCHomeMarginTiesAndMeans(t *testing.T) {
	out := CollectHomeMargins([]validate.Report{
		marginReport(1,
			ptsGame(1, 2, 100, 110, 100, 100), // engine tie, sco home win by 10
			ptsGame(1, 2, 110, 100, 100, 100), // engine home win by 10, sco tie
		),
	})
	if len(out) != 1 {
		t.Fatalf("len=%d", len(out))
	}
	g := out[0]
	if g.N != 2 || !gremCNear(g.EngineHomeWinShare, 0.5) || !gremCNear(g.ScoHomeWinShare, 0.5) {
		t.Fatalf("shares eng=%v sco=%v n=%d, want 0.5/0.5/2", g.EngineHomeWinShare, g.ScoHomeWinShare, g.N)
	}
	if !gremCNear(g.ScoHomeMargin, 5) || !gremCNear(g.EngineHomeMargin, 5) {
		t.Fatalf("margins eng=%v sco=%v, want 5/5", g.EngineHomeMargin, g.ScoHomeMargin)
	}
}

// A -0 variance must pass through the clamp untouched: sqrt(-0) is -0.
func TestGremCStdDevNegativeZeroVariance(t *testing.T) {
	negZero := math.Copysign(0, -1)
	got := stdDev(negZero, 0, 1)
	if got != 0 || !math.Signbit(got) {
		t.Fatalf("stdDev(-0,0,1)=%v signbit=%v, want -0", got, math.Signbit(got))
	}
	if got := stdDev(-1e-12, 0, 1); got != 0 || math.Signbit(got) {
		t.Fatalf("negative variance must clamp to +0, got %v", got)
	}
}

func TestGremCSelectMostCompleteZeroAndTie(t *testing.T) {
	best, games, teams, skips := selectMostComplete([]string{"a"}, countMap(map[string][2]int{"a": {0, 3}}))
	if best != "a" || games != 0 || teams != 3 || len(skips) != 0 {
		t.Fatalf("zero-game candidate: best=%q games=%d teams=%d", best, games, teams)
	}
	best, games, teams, _ = selectMostComplete([]string{"a", "b"}, countMap(map[string][2]int{"a": {5, 10}, "b": {5, 20}}))
	if best != "a" || games != 5 || teams != 10 {
		t.Fatalf("tie must keep first: best=%q games=%d teams=%d", best, games, teams)
	}
}

const gremCWalkTable = "## Archive walk against .sco\n" +
	"| row | PF | FTA | TOV | STL | home/away FTA |\n" +
	"|---|---|---|---|---|---|\n" +
	"| .sco | 20 | 20 | n/a | n/a | 1 |\n" +
	"| archive BEFORE | 18 | 18 | 1 | 1 | 1 |\n" +
	"| archive AFTER | 19 | 19 | 1 | 1 | 1 |"

// The table / heading is the last line with no trailing newline, so the loop
// bounds must stop at len(lines) rather than index past it.
func TestGremCTableUnderEndOfDocument(t *testing.T) {
	rows, err := ParseWalkTable(gremCWalkTable)
	if err != nil || len(rows) != 3 || rows[".sco"].PF != 20 {
		t.Fatalf("rows=%v err=%v", rows, err)
	}
	if _, err := ParseWalkTable("## Archive walk against .sco\nprose only, no table"); err == nil ||
		!strings.Contains(err.Error(), "no table") {
		t.Fatalf("want no-table error, got %v", err)
	}
	if _, err := ParseWalkTable("## Archive walk against .sco"); err == nil {
		t.Fatal("want error for heading-only doc")
	}
}

func TestGremCWalkDeltaMessageShowsFivePercent(t *testing.T) {
	err := CheckWalkDelta(map[string]WalkRow{
		".sco":           {PF: 20, FTA: 20},
		"archive BEFORE": {PF: 18, FTA: 18},
		"archive AFTER":  {PF: 16.9, FTA: 18},
	})
	if err == nil || !strings.Contains(err.Error(), "plus 5% of .sco") {
		t.Fatalf("err=%v, want message with 'plus 5%% of .sco'", err)
	}
}
