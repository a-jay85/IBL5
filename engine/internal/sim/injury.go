package sim

import (
	"math"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/result"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// injuryProbability is the chance maybeInjure fires. No live path calls
// maybeInjure, so changing this value changes no game: live injuries come from
// the selector's code 5 (resolveInjury), gated on the player's DF8.
const injuryProbability = 0.007

// injurySeverityCap is the faithful-but-dead upper severity clamp. The formula's
// real maximum is 79 (the ×81 band at E=5, u≈0.4307), so 160 is never reached
// from a real draw; it is ported for fidelity and as a defensive bound, mirroring
// the documented-dead fatigueFactor / dc_bh patterns elsewhere in the engine.
const injurySeverityCap = 160

// energyDurationScale is _DAT_0066d358 = 2.25 exact: games-missed ≈ severity ×
// this, minus sub-game jitter.
const energyDurationScale = 2.25

// clampInt confines v to [lo, hi].
func clampInt(v, lo, hi int) int {
	if v < lo {
		return lo
	}
	if v > hi {
		return hi
	}
	return v
}

// clampFloat confines v to [lo, hi].
func clampFloat(v, lo, hi float64) float64 {
	if v < lo {
		return lo
	}
	if v > hi {
		return hi
	}
	return v
}

// energyParam is the JSB per-player injury energy parameter (+0xDF8), clamped to
// [2, 5]: (48 − min(dc_minutes, 28)) × 0.03 × ((skill+1) + (talent+1)) × 0.125 +
// 1.0. High-minute, low-skill/talent players floor at 2; low-minute, high-rated
// players cap at 5. (This same value doubles as the play-outcome turnover
// def-value in outcome.go — see memory reference_jsb_injury_formula.)
func energyParam(p bundle.Player) float64 {
	minutes := math.Min(float64(p.DCMinutes), 28)
	raw := (48-minutes)*0.03*float64((p.Skill+1)+(p.Talent+1))*0.125 + 1.0
	return clampFloat(raw, 2, 5)
}

// JSB's severity band edges. The band widths are the doubles at 0x66d380, 0x66d378,
// 0x66d370 and 0x66d368, exactly 2/9, 4/27, 4/81 and 8/729; the edges are their
// running sums. Rounding them to three places moves the top edge by 0.0007, which
// turns a real career-altering roll (14097 of 32768) into a one-game knock.
const (
	injuryBandEdge3  = 2.0 / 9
	injuryBandEdge9  = injuryBandEdge3 + 4.0/27
	injuryBandEdge27 = injuryBandEdge9 + 4.0/81
	injuryBandEdge81 = injuryBandEdge27 + 8.0/729
)

// severityBandMultiplier returns the JSB severity band multiplier for a draw u.
// The rarest, highest band (×81) sits in the narrow slice below injuryBandEdge81,
// producing the corpus's ~1% career-altering injuries.
func severityBandMultiplier(u float64) int {
	switch {
	case u < injuryBandEdge3:
		return 3
	case u < injuryBandEdge9:
		return 9
	case u < injuryBandEdge27:
		return 27
	case u < injuryBandEdge81:
		return 81
	default:
		return 1
	}
}

// severityFromU derives an injury severity in [1, injurySeverityCap] from a draw
// u and the player's energy param E: floor(u × sqrt(E) × bandMult) + 1. The upper
// clamp is unreachable from real draws (max ≈ 79); see injurySeverityCap.
func severityFromU(u, E float64) int {
	raw := u * math.Sqrt(E)
	sev := int(math.Floor(raw*float64(severityBandMultiplier(u)))) + 1
	return clampInt(sev, 1, injurySeverityCap)
}

// gamesMissedFromU derives the games-missed duration from a severity and a second
// draw u2: max(floor(severity × 2.25 − u2), 1). Near-deterministic given severity
// (±1 jitter); always ≥ 1 for any severity ≥ 1.
func gamesMissedFromU(severity int, u2 float64) int {
	gm := int(math.Floor(float64(severity)*energyDurationScale - u2))
	if gm < 1 {
		return 1
	}
	return gm
}

// maybeInjure runs an injury check for the ball-handler. No live path calls it:
// the JSB draw log shows no injury draw on the code-4 turnover path, so
// resolveTurnoverPath dropped its call, and live injuries come from the
// selector's code 5 (resolveInjury). It does its RNG draws in FIXED ORDER:
// exactly 1 draw when no injury, exactly 3 when one fires. The next
// substitution sweep passes over the marked-injured player.
func (gs *gameState) maybeInjure(team *teamState, bh onCourt) {
	if gs.rng.Float64() >= injuryProbability {
		return // no injury: exactly 1 draw consumed
	}
	E := energyParam(bh.Player)
	sev := severityFromU(gs.rng.Float64(), E)
	gm := gamesMissedFromU(sev, gs.rng.Float64())
	team.markInjured(bh.PID, gm)
	gs.emit(result.Event{
		Kind: result.EventInjury, Period: gs.period, Clock: gs.clock,
		TeamID: team.teamID, PlayerID: bh.PID, Severity: sev, GamesMissed: gm,
	})
}

// markInjured records that pid got hurt in this game and misses games games.
func (t *teamState) markInjured(pid, games int) {
	t.injured[pid] = true
	if t.injuredGames == nil {
		t.injuredGames = map[int]int{}
	}
	t.injuredGames[pid] = games
}

// resolveInjury runs JSB's in-game injury event for ball handler bh, the code-5
// pick of the play-outcome selector. Draw order: the severity draw, the
// games-missed draw, the stat-loss draws, then the injury-text draws. The last
// two run only above severity 1, and an All-Star game skips the text. The
// handler then leaves through a substitution sweep one second later, and the
// offense keeps the ball. The event credits no turnover.
// The first two draws come from FUN_005c6100 and read r.Raw().
func (gs *gameState) resolveInjury(offense *teamState, bh onCourt) possOutcome {
	sev := severityFromU(float64(gs.rng.Raw())*(1.0/(rng.RawMax+1)), float64(bh.DF8))
	gm := gamesMissedFromU(sev, float64(gs.rng.Raw())*(1.0/(rng.RawMax+1)))
	if sev > 1 {
		injuryStatLossDraws(gs.rng, sev, gs.leaguePlayer(bh.PID))
		if gs.gameType != bundle.GameTypeAllStarA && gs.gameType != bundle.GameTypeAllStarB {
			injuryText(gs.rng, injuryTextTable, sev)
		}
	}
	offense.markInjured(bh.PID, gm)
	gs.emit(result.Event{
		Kind: result.EventInjury, Period: gs.period, Clock: gs.clock,
		TeamID: offense.teamID, PlayerID: bh.PID, Severity: sev, GamesMissed: gm,
	})
	gs.clock--
	gs.runSubSweep(gs.period, gs.clock)
	observePathEnd(outcomeOverride, pathEndInjury)
	return possRetained
}

// leaguePlayer is pid's record in the run's league, or nil when the league
// has none.
func (gs *gameState) leaguePlayer(pid int) *bundle.Player {
	for i := range gs.league {
		if gs.league[i].PID == pid {
			return &gs.league[i]
		}
	}
	return nil
}

// The stat-loss routine ignores an injury below statLossMinSeverity, and a
// player whose gate passes takes statLossDraws more draws: one for how much the
// season line shrinks and one for each of the eight play ratings.
const (
	statLossMinSeverity = 6
	statLossMaxSeverity = 99
	statLossDraws       = 9
)

// injuryStatLossDraws ports FUN_0057e1f0, which may cut an injured player's
// stats for good. An injury below severity 6 draws nothing. A longer one draws a
// gate, which passes at most (severity/100)² of the time (severity capped at
// 99), and nine more draws follow a pass.
//
// The first of the nine sets keep = 1 − severity/100 × 0.2 × u. Each of the 13
// real-life season counts becomes int(count × keep), and the three makes (FGM,
// FTM, 3GM) are also scaled by 0.98. Each of the other eight draws goes to one
// play rating, the four offense ratings first, and takes 1 off it when keep < u
// and the rating is above 1.
//
// p is the injured player's league record, which the cut changes in place; the
// next day's composites read it. A nil p takes the draws and changes nothing.
// It returns how many draws it took.
func injuryStatLossDraws(r *rng.RNG, severity int, p *bundle.Player) int {
	if severity < statLossMinSeverity {
		return 0
	}
	if p == nil {
		p = &bundle.Player{}
	}
	const unit = 1.0 / (rng.RawMax + 1)
	share := float64(min(severity, statLossMaxSeverity)) * 0.01
	if float64(r.Raw())*unit > share*share {
		return 1
	}
	keep := 1.0 - float64(float64(share*0.2)*float64(float64(r.Raw())*unit))
	cutSeasonLine(p, keep)
	for _, rating := range [...]*int{&p.OO, &p.DriveOff, &p.PO, &p.TransOff, &p.OD, &p.DD, &p.PD, &p.TD} {
		if keep < float64(r.Raw())*unit && *rating > 1 {
			*rating--
		}
	}
	return 1 + statLossDraws
}

// statLossMakeShare is the extra scale on the three made-shot counts.
const statLossMakeShare = 0.98

// cutSeasonLine scales p's 13 real-life season counts by keep, truncating each
// product, and the three makes by keep × 0.98.
func cutSeasonLine(p *bundle.Player, keep float64) {
	for _, v := range [...]*int{&p.RealLifeFGM, &p.RealLifeFTM, &p.RealLife3GM} {
		*v = int(float64(float64(*v)*keep) * statLossMakeShare)
	}
	for _, v := range [...]*int{
		&p.RealLifeFGA, &p.RealLifeFTA, &p.RealLife3GA, &p.RealLifeORB, &p.RealLifeREB,
		&p.RealLifeAST, &p.RealLifeSTL, &p.RealLifeTVR, &p.RealLifeBLK, &p.RealLifePF,
	} {
		*v = int(float64(*v) * keep)
	}
}
