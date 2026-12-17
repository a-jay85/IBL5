package offseason

import "github.com/a-jay85/IBL5/engine/internal/rng"

// retireRoll ports the one roll per slot in FUN_0059fea0, at decompile line
// 187826.
func retireRoll(r *rng.RNG) float64 { return uniform(r.Raw(), 1.0) }

// retirePass makes the retirement rolls. JSB rolls for every slot from 0 to
// 1440 before it looks at the name, so empty slots roll too.
//
// TODO(gap retire-decision): nothing is written. JSB compares the roll to a
// threshold that starts at 0.0005, rises once the player is more than 5 years
// past peak, is multiplied by age-39 above 40, and shrinks with the full player
// value at +0x540 (00_MASTER_REFERENCE.md lines 4454-4500, decompile
// 187760-187874). The result goes to IBL5.ret, which End Season does not write, and
// the retiree's .plr record stays as it was.
func retirePass(r *rng.RNG) {
	for slot := 0; slot <= 1440; slot++ {
		_ = retireRoll(r)
	}
}
