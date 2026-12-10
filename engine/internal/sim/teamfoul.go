package sim

import (
	"github.com/a-jay85/IBL5/engine/internal/result"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// JSB 5.60 team-foul bonus (J27, a-jay85/IBL5-backlog#265). Decompile refs:
// FUN_004d8570 in jsb560_decompiled.c: shooting draw 93469-93480, team-foul
// increment 93515, FT guard 93647, per-period reset 94467-94468.
// Write-up: engine/docs/j27-team-foul-bonus-port.md.

// shootingFoulDrawCut is _DAT_00669ef0: a foul is a shooting foul when the
// uniform draw is strictly above it.
const shootingFoulDrawCut = 0.5

// teamFoulBonusThreshold: a non-shooting foul earns free throws once the
// fouling team's period count, incremented BEFORE the test, exceeds it. The
// 5th team foul of a period is therefore the first bonus foul.
const teamFoulBonusThreshold = 4

// isShootingFoul ports the 93469-93480 draw. forced is the 5.60 late-game
// flag (local_15e); it clears shooting after the draw has been consumed.
func isShootingFoul(draw float64, andOne, threePt, forced bool) bool {
	shooting := draw > shootingFoulDrawCut || andOne || threePt
	if forced { // 5.60 forced flag (local_15e) overrides to non-shooting
		shooting = false
	}
	return shooting
}

// shootingFoulDraw makes the uniform draw isShootingFoul tests. Its one draw
// comes from FUN_005c6100 and reads r.Raw(), so a replay logs api "raw" under
// the wrapper label the JSB draw log uses. The draw is scaled to [0, 1) as
// raw × 1/32768.
func shootingFoulDraw(r *rng.RNG) float64 {
	return float64(r.Raw()) * (1.0 / (rng.RawMax + 1))
}

// foulAwardsFreeThrows ports the 93647 guard. No one-and-one, no double bonus.
func foulAwardsFreeThrows(shooting bool, teamFouls int, andOne, threePt bool) bool {
	return shooting || teamFouls > teamFoulBonusThreshold || andOne || threePt
}

// foulSiteFor names the engine site of a foul charged by resolveFoulShot, from
// the same flags that drive the 93469-93480 draw. forced marks the pass-1
// late-game foul, threePt the fouled missed 3, andOne a foul on a made FG.
// Everything else came from the foul-weight bucket: a shooting foul there is a
// 2pt shooting foul, and a non-shooting one is charged whether or not the
// bonus awards free throws.
func foulSiteFor(shooting, andOne, threePt, forced bool) result.FoulSite {
	switch {
	case forced:
		return result.FoulSiteLateGame
	case threePt:
		return result.FoulSiteShootingThree
	case andOne:
		return result.FoulSiteAndOne
	case shooting:
		return result.FoulSiteShootingTwo
	default:
		return result.FoulSiteNonShooting
	}
}

// resolveFoul charges one defensive foul on a trip with no fouled 3-point
// attempt. Every existing caller keeps this signature; see resolveFoulShot.
func (gs *gameState) resolveFoul(offense, defense *teamState, shooter, defender onCourt, n int, andOne, forced bool, periodIdx int) bool {
	return gs.resolveFoulShot(offense, defense, shooter, defender, n, andOne, false, forced, periodIdx)
}

// resolveFoulShot charges one defensive foul under the team-foul bonus. It
// returns true when free throws were shot (possession then changes as before)
// and false for a below-bonus non-shooting foul: PF charged, no FTs, and the
// caller keeps the ball with the offense. threePt is JSB's local_110 (set at
// 94148 for a fouled missed 3): it forces shooting at 93469-93480 and clears
// the 93647 guard, so a fouled 3 always shoots.
func (gs *gameState) resolveFoulShot(offense, defense *teamState, shooter, defender onCourt, n int, andOne, threePt, forced bool, periodIdx int) bool {
	return gs.resolveFoulAt(offense, defense, shooter, defender, n, andOne, threePt, forced, periodIdx, result.FoulSiteUnknown)
}

// resolveFoulAt is resolveFoulShot with an explicit site tag. A caller that
// knows its JSB site (the made-2pt and-one roll) passes it; FoulSiteUnknown
// derives the site from the draw flags. A non-shooting foul that shoots in the
// bonus is retagged FoulSiteNonShootingBonus. Tags never touch the RNG, so the
// draw count and order match resolveFoulShot exactly. selectDefender names the
// defender charged with the foul; the defender argument stands only when the
// picked slot is empty.
func (gs *gameState) resolveFoulAt(offense, defense *teamState, shooter, defender onCourt, n int, andOne, threePt, forced bool, periodIdx int, tag result.FoulSite) bool {
	gs.ftMissRebound = false
	draw := shootingFoulDraw(gs.rng) // consumed on every foul, forced or not
	// The defender pick runs right after the foul-type draw on every foul and
	// names the defender charged with it.
	slot := selectDefender(foulDefenderInputsFor(defense, gs.period, gs.clock), gs.rng)
	if p, ok := defense.playerAtSlot(slot); ok {
		defender = p
	}
	// JSB adds the foul to the defender's count before the substitution
	// sweep, so the sweep's foul-trouble tests see it. The sweep runs right
	// after the defender pick, before any free throw.
	tallyFoul(defense, defender)
	gs.runSubSweep(gs.period, gs.clock)
	shooting := isShootingFoul(draw, andOne, threePt, forced)
	site := tag
	if site == result.FoulSiteUnknown {
		site = foulSiteFor(shooting, andOne, threePt, forced)
	}
	defense.teamFouls++
	if foulAwardsFreeThrows(shooting, defense.teamFouls, andOne, threePt) {
		if site == result.FoulSiteNonShooting {
			site = result.FoulSiteNonShootingBonus
		}
		gs.freeThrows(offense, defense, shooter, defender, n, periodIdx, site)
		return true
	}
	gs.emitFoul(defense, defender, site) // below the bonus: PF only, no FTs
	return false
}
