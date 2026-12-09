package sim

import "github.com/a-jay85/IBL5/engine/internal/rng"

// shootFreeThrows resolves n free-throw attempts for the shooter, one
// independent roll each: made if FTP_value × fatigue ≥ rand_int(1,1000). Free
// throws use the shooter's live current-energy fatigue (player[+0x24]), distinct
// from FG make, which uses base stamina. The fatigue caps at 1.0 and has no
// floor, so only a shooter with negative energy shoots below their value.
// Returns the number made (always ≤ n). After each make/miss roll,
// freeThrowTextDraws makes JSB's two play-by-play draws for that attempt.
func shootFreeThrows(shooter onCourt, n int, r *rng.RNG) int {
	made, _ := shootFreeThrowsLast(shooter, n, r)
	return made
}

// shootFreeThrowsLast is shootFreeThrows that also reports whether the last
// attempt missed. JSB rebounds only off a missed last attempt, so a miss then
// a make on two shots reports false. With n = 0 it reports false.
func shootFreeThrowsLast(shooter onCourt, n int, r *rng.RNG) (made int, lastMissed bool) {
	value := shotValueFT(shooter.FTP)
	for i := 0; i < n; i++ {
		ok := freeThrowMade(value, shooter.energy, r)
		if ok {
			made++
		}
		lastMissed = !ok
		freeThrowTextDraws(r)
	}
	return made, lastMissed
}

// freeThrowMade resolves one free-throw attempt (parity row pl-0040). It takes
// the attempt's per-mille make value and the shooter's live current energy,
// scales the value by stealFatigue(energy), and makes one randInt(1000) draw.
// The attempt is made when the scaled value is at least the draw. It takes no
// other draw and changes no state.
// The fatigue is (energy × 1/30 + 100) × 0.01 capped at 1.0, with no floor on
// energy. The shared fatigueFactor floors energy at 0, which turns a miss into
// a make for a shooter below 0 energy; the pl-0040 capture pins that case.
func freeThrowMade(value float64, energy int, r *rng.RNG) bool {
	return rollMake(value, stealFatigue(energy), r)
}

// freeThrowTextDraws ports the RNG use of the routine JSB runs right after each
// free-throw make/miss roll to write that attempt's play-by-play line (parity
// row pl-0022). It makes two raw draws on entry, with no condition, each scaled
// to [0, 1) as raw × 1/32768, and stores them in order. The routine changes no
// game state beyond those two values, and this engine writes no play-by-play
// text, so the port only consumes the draws and returns them to keep the
// stream in step with JSB.
// Both draws come from FUN_005c6100 and read r.Raw(), so a replay logs api
// "raw" under the wrapper label the JSB draw log uses.
func freeThrowTextDraws(r *rng.RNG) [2]float64 {
	var u [2]float64
	for i := range u {
		u[i] = float64(r.Raw()) * (1.0 / (rng.RawMax + 1))
	}
	return u
}
