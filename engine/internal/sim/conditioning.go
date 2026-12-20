package sim

import "github.com/a-jay85/IBL5/engine/internal/rng"

const (
	fullCondition = 100
	drawUnit      = 1.0 / (rng.RawMax + 1)
)

// ConditioningRoll ports FUN_00443d20's roll for one player whose injury has
// just healed. games is his real-life games played (record +0x144) and
// seasonGames is the league's season length. A first draw under
// games/seasonGames brings him back at full condition, 100. Otherwise a second
// draw picks 91 to 100.
func ConditioningRoll(games, seasonGames int, r *rng.RNG) int {
	if healsFully(r.Raw(), games, seasonGames) {
		return fullCondition
	}
	return partCondition(r.Raw())
}

// PlayoffConditioningRoll is the same roll after a playoff date's last game.
// FUN_004d8570 makes it itself, at 0x4db245 and 0x4db278.
func PlayoffConditioningRoll(games, seasonGames int, r *rng.RNG) int {
	if healsFully(r.Raw(), games, seasonGames) {
		return fullCondition
	}
	return partCondition(r.Raw())
}

func healsFully(draw, games, seasonGames int) bool {
	return float64(draw)*drawUnit < float64(games)/float64(max(seasonGames, 1))
}

func partCondition(draw int) int { return int(float64(draw)*drawUnit*10) + 91 }
