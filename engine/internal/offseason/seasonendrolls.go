package offseason

import "github.com/a-jay85/IBL5/engine/internal/rng"

// seasonEndRollRecords is the number of draft prospects JSB makes at the end of
// the season. Its loop runs over slots 1 to 0x60 whatever the save holds.
const seasonEndRollRecords = 96

// seasonEndRolls rolls a peak age for each of n new draft prospects and returns
// the ages. Each roll is the whole-number roll FUN_0044e640. A prospect takes
// 2 to 9 draws.
func seasonEndRolls(n int, r *rng.RNG) []int {
	// The rolls sit in the second loop of FUN_00496e60, which End Season calls
	// last, after development.
	ages := make([]int, 0, n)
	for i := 0; i < n; i++ {
		age := intOf(r.Raw(), 3) + 26
		if intOf(r.Raw(), 5) < 2 {
			age = intOf(r.Raw(), 5) + 25
			if intOf(r.Raw(), 5) < 2 {
				age = intOf(r.Raw(), 7) + 24
				// JSB rolls 1 to 1 here and tests it against 6, so the draw is
				// made and the test always passes.
				r.Raw()
				age = intOf(r.Raw(), 9) + 23
				if intOf(r.Raw(), 5) < 2 {
					age = intOf(r.Raw(), 11) + 22
				}
			}
		}
		ages = append(ages, age)
	}
	return ages
}
