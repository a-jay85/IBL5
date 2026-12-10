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

	// foulRateAtZero and foulRatePerRating turn a 0-100 foul rating into DF0,
	// fouls less a tenth of turnovers per 48 minutes. A high rating fouls less.
	// They are the minute-weighted fit over the 331 players of the website's
	// current season with 200 minutes (correlation -0.79).
	foulRateAtZero    = 8.02
	foulRatePerRating = -0.0714

	// astPer48AtZero and astRatingPer48 turn an AST rating into assists per 48
	// minutes. They are the minute-weighted fit of def_ast48 on r_ast over the
	// 657 players of testdata/bundle_reallife.json (correlation 0.9993).
	astPer48AtZero = 0.1496
	astRatingPer48 = 0.17174

	// energyPerStamina and tipOffEnergyFloor are backup.tipoffEnergy's factor
	// and floor. The database stamina rating is the player's real-life minutes
	// per game (median ratio 1.0 over the same 657 players), so it takes the
	// minutes-per-game place in that formula.
	energyPerStamina  = 20.0 * 1.06
	tipOffEnergyFloor = 480.0
)

// standInSlot maps a position to its lineup slot, 1 (PG) to 5 (C).
var standInSlot = map[string]int{"PG": slotPG, "SG": slotSG, "SF": slotSF, "PF": slotPF, "C": slotC}

// isRatingOnly reports whether b carries none of the league real-life tables.
// backup.ToBundle sets them, and the website's bundle has no such key.
func isRatingOnly(b bundle.Bundle) bool {
	return b.LeagueBlk48 == 0 && b.LeagueRate48 == nil
}

// withRatingStandIns returns b with the block, foul and assist rates, injury
// rating, minutes target, position and tip-off energy filled in from the
// ratings of a rating-only bundle. Any other bundle comes back as it is. The caller's players are not changed, so running the
// same bundle twice gives the same result.
func withRatingStandIns(b bundle.Bundle) bundle.Bundle {
	if !isRatingOnly(b) {
		return b
	}
	b.LeagueBlk48 = ratingOnlyLeagueBlk48
	// The league assist rate of each position, as backup.computeLeagueAST48ByPos
	// pools it. Stamina stands in for each player's minutes.
	var ast, minutes [6]float64
	players := make([]bundle.Player, len(b.Players))
	for i, p := range b.Players {
		if p.DE8 == 0 {
			p.DE8 = float64(p.BLK) * blkRatingPer48
		}
		if p.DF0 == 0 {
			p.DF0 = foulRateAtZero + float64(p.Foul)*foulRatePerRating
		}
		if p.DefAST48 == 0 {
			p.DefAST48 = astPer48AtZero + float64(p.AST)*astRatingPer48
		}
		if p.Pos == "" {
			p.Pos = bestDepthPos(p)
		}
		slot := standInSlot[p.Pos] // 0 for any other text, which nothing reads
		ast[slot] += float64(p.DefAST48 * float64(p.Stamina))
		minutes[slot] += float64(p.Stamina)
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
	for s := slotPG; s <= slotC; s++ {
		if minutes[s] > 0 {
			b.LeagueAST48ByPos[s] = ast[s] / minutes[s]
		}
	}
	return b
}
