package sim

import (
	"math"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
)

// Stand-ins for a rating-only bundle: one built from the website database,
// which holds no real-life season lines. The block step, the injury gate and
// the energy model read season-derived inputs that such a bundle lacks.
const (
	// ratingOnlyLeagueBlk48 is the league BLK/48 of the game-install IBL5.plr
	// (backup.computeLeagueBlk48).
	ratingOnlyLeagueBlk48 = 1.7484

	// blkRatingPer48 turns a 0-99 BLK rating into blocks per 48 minutes. It is
	// the minute-weighted fit of real-life BLK/48 on r_blk over the 657 players
	// of testdata/bundle_reallife.json (correlation 0.9996).
	blkRatingPer48 = 0.0956

	// energyPerStamina and tipOffEnergyFloor are backup.tipoffEnergy's factor
	// and floor. The database stamina rating is the player's real-life minutes
	// per game (median ratio 1.0 over the same 657 players), so it takes the
	// minutes-per-game place in that formula.
	energyPerStamina  = 20.0 * 1.06
	tipOffEnergyFloor = 480.0
)

// isRatingOnly reports whether b carries none of the league real-life tables.
// backup.ToBundle sets them, and the website's bundle has no such key.
func isRatingOnly(b bundle.Bundle) bool {
	return b.LeagueBlk48 == 0 && b.LeagueRate48 == nil
}

// withRatingStandIns returns b with the block rate, injury rating, minutes
// target and tip-off energy filled in from the ratings of a rating-only bundle. Any other bundle
// comes back as it is. The caller's players are not changed, so running the
// same bundle twice gives the same result.
func withRatingStandIns(b bundle.Bundle) bundle.Bundle {
	if !isRatingOnly(b) {
		return b
	}
	b.LeagueBlk48 = ratingOnlyLeagueBlk48
	players := make([]bundle.Player, len(b.Players))
	for i, p := range b.Players {
		if p.DE8 == 0 {
			p.DE8 = float64(p.BLK) * blkRatingPer48
		}
		if p.DF8 == 0 {
			p.DF8 = int(energyParam(p))
		}
		// JSB plays a man with no minutes target at his real minutes per game.
		// Set after DF8, which reads the coach's own target.
		if p.DCMinutes == 0 {
			p.DCMinutes = p.Stamina
		}
		p.Stamina = int(math.Max(tipOffEnergyFloor, float64(p.Stamina)*energyPerStamina))
		players[i] = p
	}
	b.Players = players
	return b
}
