package offseason

import (
	"math"

	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// The converters here turn one raw draw into the value JSB uses. None of them
// draws: each draw is made by a small named function, so the RNG log can say
// which JSB line it ports.

func unitOf(raw int) float64 { return float64(raw) * (1.0 / (rng.RawMax + 1)) }

// uniform is JSB's roll between 0 and x.
func uniform(raw int, x float64) float64 { return unitOf(raw) * x }

// intOf is JSB's whole-number roll from 1 to bound.
func intOf(raw, bound int) int {
	return int(float64(unitOf(raw)*float64(bound))) + 1
}

// ftol is the C runtime's float to int step. It cuts toward zero and keeps the
// low 32 bits. A value that is not a number, or is out of range, gives 0.
func ftol(x float64) int {
	if math.IsNaN(x) || math.Abs(x) >= 1<<63 {
		return 0
	}
	return int(int32(int64(x)))
}

// ltn is the x87 "less than" test, which also holds when either side is not a
// number.
func ltn(x, y float64) bool { return !(x >= y) }
