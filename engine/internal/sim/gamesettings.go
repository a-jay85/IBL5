package sim

import (
	"slices"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// SettingsDraw is what the game settings pass rolled for one player.
type SettingsDraw struct {
	Ball     float64 // uniform on [0, Confidence); scales the ball-handling setting
	OffBoard float64 // factor on the offensive-rebound rate, 1 without a focus
	DefBoard float64 // factor on the defensive-rebound rate, 1 without a focus
}

const (
	boardFocusSpan = 0.1 // largest share a rebound focus adds or takes away
	settingStep    = 5.0 // percent each step of oi, di or bh is worth
)

// boardFocusFactor is the rebound factor of an of or df setting. Setting 1 takes
// away up to 10 percent and 3 adds up to 10 percent, on one FUN_005c6100 draw.
// Any other setting takes no draw.
func boardFocusFactor(focus int, r *rng.RNG) float64 {
	if focus != 1 && focus != 3 {
		return 1
	}
	u := scaledDraw(float64(r.Raw())/float64(rng.RawMax+1), boardFocusSpan)
	if focus == 1 {
		return 1 - u
	}
	return 1 + u
}

// settingPercent is (100 + 5 x steps) percent as a factor.
func settingPercent(steps int) float64 {
	return (100 + float64(steps)*settingStep) * 0.01
}

// applyGameSettings changes one player's game rates by his depth-chart
// settings, as FUN_004e4e90 (asm 4e4e90-4e5210) does before each game. A
// ball-handling step trades shots for passes, turnovers and energy. The size of
// the trade is the player's own draw. An offense step raises his
// shots and turnovers and lowers his assists. A defense step raises his steals,
// blocks and fouls. Both cost energy. The two-point attempt rate (+0xD88) stays
// as it was. The energy cut moves Stamina, the ceiling and the halftime energy,
// but not the energy a player tips off with (seedTipOffEnergy). With every setting at 0 the player comes back unchanged.
func applyGameSettings(p bundle.Player, d SettingsDraw) bundle.Player {
	off, offInv := settingPercent(p.DCOi), settingPercent(-p.DCOi)
	def, defInv := settingPercent(p.DCDi), settingPercent(-p.DCDi)
	ball := (float64(d.Ball*float64(p.DCBh)) + 100) * 0.01
	shots := 2.0 - ball

	p.DB8 *= d.OffBoard
	p.DC0 *= d.DefBoard

	if p.RealLifeMIN > 0 {
		p.DB0 = float64(shots*per48Min(p.RealLife3GA, p.RealLifeMIN)) * off
	}
	p.D90 = float64(shots*p.D90) * off
	p.D78 = float64(shots*p.D78) * off
	p.DE0 = float64(p.DE0*ball) * off

	if off > 1 {
		p.DefAST48 *= offInv
	} else if off < 1 {
		p.DefAST48 *= off
	}
	p.DefAST48 *= ball

	p.DD0 *= def
	p.DE8 *= def
	p.DF0 *= def

	energy := settingPercent(-p.DCBh)
	if off > 0 {
		energy *= offInv
	}
	if def > 0 {
		energy *= defInv
	}
	p.Stamina = int(float64(p.Stamina) * energy)
	return p
}

// withGameSettings returns players with each drawn player's settings applied.
// The caller's players are not changed, so a season record never picks up one
// game's settings.
func withGameSettings(players []bundle.Player, draws map[int]SettingsDraw) []bundle.Player {
	if len(draws) == 0 {
		return players
	}
	out := slices.Clone(players)
	for i := range out {
		if d, ok := draws[out[i].PID]; ok {
			out[i] = applyGameSettings(out[i], d)
		}
	}
	return out
}
