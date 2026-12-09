package calibrate

import (
	"math"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/validate"
)

// A mean of exactly 1 is included in the relative-residual set (>= 1), so the
// proposed RelPct is the measured ratio rather than the 0.15 fallback.
func TestCalibrateStatMeanOfOneCountsTowardRelResid(t *testing.T) {
	sc := calibrateStat("pts", []observation{{stat: "pts", scoVal: 1.5, mean: 1}}, 0.95)
	if math.Abs(sc.ProposedRelPct-0.5) > 1e-12 {
		t.Errorf("RelPct = %v, want 0.5", sc.ProposedRelPct)
	}
}

// When every mean is below 1 the relative spread is unmeasurable: the 0.15
// fallback applies.
func TestCalibrateStatAllSmallMeansUseFallbackRelPct(t *testing.T) {
	sc := calibrateStat("pts", []observation{{stat: "pts", scoVal: 0.6, mean: 0.5}}, 0.95)
	if sc.ProposedRelPct != 0.15 {
		t.Errorf("RelPct = %v, want fallback 0.15", sc.ProposedRelPct)
	}
}

func TestCalibrateStatMeanEngineIsAverage(t *testing.T) {
	sc := calibrateStat("pts", []observation{
		{stat: "pts", scoVal: 10, mean: 10},
		{stat: "pts", scoVal: 20, mean: 20},
	}, 0.95)
	if sc.MeanEngine != 15 {
		t.Errorf("MeanEngine = %v, want 15", sc.MeanEngine)
	}
}

// A bucket exactly at the min rate passes (rate >= minRate).
func TestGateRateEqualToMinRatePasses(t *testing.T) {
	rows := []validate.StatRow{statRow("points", 0, 0, true), statRow("points", 0, 0, false)}
	res := Gate([]validate.Report{reportWith(bundle.GameTypeRegular, rows...)}, 0.5)
	if !res.Pass {
		t.Errorf("rate 0.5 at min-rate 0.5 should pass: %+v", res.Buckets)
	}
}

// Gate buckets come out ascending by game type regardless of report order.
func TestGateBucketsSortedByGameType(t *testing.T) {
	row := statRow("points", 0, 0, true)
	res := Gate([]validate.Report{
		reportWith(bundle.GameTypePlayoff, row),
		reportWith(bundle.GameTypeAllStarA, row),
		reportWith(bundle.GameTypeRegular, row),
	}, 0.5)
	want := []int{int(bundle.GameTypeRegular), int(bundle.GameTypePlayoff), int(bundle.GameTypeAllStarA)}
	if len(res.Buckets) != len(want) {
		t.Fatalf("buckets = %d, want %d", len(res.Buckets), len(want))
	}
	for i, w := range want {
		if res.Buckets[i].GameType != w {
			t.Errorf("bucket %d game type = %d, want %d", i, res.Buckets[i].GameType, w)
		}
	}
}

// Calibrate buckets come out ascending by game type regardless of report order.
func TestSortedGameTypesAscending(t *testing.T) {
	row := statRow("points", 0, 0, true)
	rep := Calibrate([]validate.Report{
		reportWith(bundle.GameTypePlayoff, row),
		reportWith(bundle.GameTypeAllStarA, row),
		reportWith(bundle.GameTypeRegular, row),
	}, 0.95)
	want := []int{int(bundle.GameTypeRegular), int(bundle.GameTypePlayoff), int(bundle.GameTypeAllStarA)}
	if len(rep.Buckets) != len(want) {
		t.Fatalf("buckets = %d, want %d", len(rep.Buckets), len(want))
	}
	for i, w := range want {
		if rep.Buckets[i].GameType != w {
			t.Errorf("bucket %d game type = %d, want %d", i, rep.Buckets[i].GameType, w)
		}
	}
}

// withinBand tolerance is max(AbsFloor, RelPct*|mean|).
func TestWithinBandUsesRelativeToleranceWhenLarger(t *testing.T) {
	b := validate.Band{RelPct: 0.5, AbsFloor: 1}
	if !withinBand(b, 14.9, 10) {
		t.Error("14.9 vs mean 10 should be within tol 5")
	}
	if withinBand(b, 15.1, 10) {
		t.Error("15.1 vs mean 10 should be outside tol 5")
	}
	if withinBand(b, 4.9, 10) {
		t.Error("4.9 vs mean 10 should be outside tol 5")
	}
	if !withinBand(validate.Band{RelPct: 0.01, AbsFloor: 3}, 12.5, 10) {
		t.Error("abs floor 3 should dominate tiny rel tolerance")
	}
}

func TestPercentileEdges(t *testing.T) {
	s := []float64{1, 2, 3, 4}
	if got := percentile(s, 1); got != 4 {
		t.Errorf("p=1 = %v, want 4", got)
	}
	if got := percentile(s, 2); got != 4 {
		t.Errorf("p=2 = %v, want 4", got)
	}
	if got := percentile(s, 0); got != 1 {
		t.Errorf("p=0 = %v, want 1", got)
	}
	if got := percentile(s, 0.5); got != 2 {
		t.Errorf("p=.5 = %v, want 2", got)
	}
}
