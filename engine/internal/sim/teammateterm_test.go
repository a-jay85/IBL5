package sim

import (
	"math"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
)

// TestTeammateTermFactors pins the per-game factor on the three games capture
// pl-0016 holds: the Exp × Intangibles gaps 71, 138 and 119 give 1 ± gap/12000.
func TestTeammateTermFactors(t *testing.T) {
	for _, gap := range []int{71, 138, 119} {
		a := []bundle.Player{{Exp: gap, Intangibles: 1}, {Exp: 4, Intangibles: 3}}
		b := []bundle.Player{{Exp: 3, Intangibles: 4}}
		fa, fb := teammateTermFactors(a, b, bundle.GameTypeRegular)
		if x := float64(gap) / 12000; math.Abs(fa-1-x) > 1e-12 || math.Abs(fb-1+x) > 1e-12 {
			t.Errorf("gap %d: factors = %v, %v, want 1 ± %v", gap, fa, fb, x)
		}
		pa, _ := teammateTermFactors(a, b, bundle.GameTypePlayoff)
		if x := float64(gap) / 8000; math.Abs(pa-1-x) > 1e-12 {
			t.Errorf("gap %d playoff: factor = %v, want 1 + %v", gap, pa, x)
		}
	}
}
