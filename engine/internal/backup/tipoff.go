package backup

import "math"

// JSB seeds each player's tip-off energy (player struct +0xDFC) once per game:
//
//	dfc = trunc(max(480.0, MIN / GP * 20.0 * (1.0 + 0.02 * X)))
//
// in float64, with MIN and GP the .plr real-life minutes and games (offsets 56
// and 52) and X the team coaching-struct field +0x140. A VM trace matched 96 of
// 96 day-1 players. Evidence: ~/claude-plans/_reports/2026-12-02-engine-tipoff-dfc-evidence.md,
// section "Follow-up 2026-12-02 afternoon".

// tipoffEnergyPerMPG is JSB's tip-off energy per real-life minute per game.
const tipoffEnergyPerMPG = 20.0

// tipoffCoachingStep scales coaching field X into the multiplier 1 + 0.02X.
const tipoffCoachingStep = 0.02

// tipoffEnergyFloor is the lowest tip-off energy for a player with GP > 0.
const tipoffEnergyFloor = 480.0

// defaultCoachingX is coaching-struct field +0x140. JSB's coaching-struct
// initializer sets it to 3 and IBL writes no .FRN franchise files, so every IBL
// team runs with 3 (multiplier 21.2). The engine uses this default and reads
// no file for it.
const defaultCoachingX = 3

// tipoffEnergy returns JSB's +0xDFC tip-off energy for a player with gp
// real-life games and minutes real-life minutes. It keeps JSB's order of
// operations so the truncation lands on the same integer.
func tipoffEnergy(gp, minutes int) int {
	if gp <= 0 {
		return 0 // empty slot: JSB yields 0 when GP is 0
	}
	x := float64(defaultCoachingX)
	factor := 1.0 + float64(tipoffCoachingStep*x)
	v := float64(minutes) / float64(gp) * tipoffEnergyPerMPG * factor
	return int(math.Trunc(math.Max(tipoffEnergyFloor, v)))
}
