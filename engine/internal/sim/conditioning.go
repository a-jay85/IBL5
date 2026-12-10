package sim

import "github.com/a-jay85/IBL5/engine/internal/rng"

const fullCondition = 100

// ConditioningRoll ports FUN_00443d20's roll for one player whose injury has
// just healed. games is his season games played and leagueMax is the most any
// player in the league has. A first draw under games/leagueMax brings him back
// at full condition, 100. Otherwise a second draw picks 91 to 100.
func ConditioningRoll(games, leagueMax int, r *rng.RNG) int {
	const unit = 1.0 / (rng.RawMax + 1)
	if float64(r.Raw())*unit < float64(games)/float64(max(leagueMax, 1)) {
		return fullCondition
	}
	return int(float64(r.Raw())*unit*10) + 91
}
