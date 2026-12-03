package sim

import "github.com/a-jay85/IBL5/engine/internal/rng"

// shootFreeThrows resolves n free-throw attempts for the shooter, one
// independent roll each: made if FTP_value × fatigue ≥ rand_int(1,1000). Free
// throws use the shooter's live current-energy fatigue (player[+0x24]) — distinct
// from FG make, which uses base stamina. Under the committed fatigue curve both
// clamp to ≈1.0, so the split is inert today but faithful for a repaired curve.
// Returns the number made (always ≤ n). After each make/miss roll,
// freeThrowTextDraws makes JSB's two play-by-play draws for that attempt.
func shootFreeThrows(shooter onCourt, n int, r *rng.RNG) int {
	value := shotValueFT(shooter.FTP)
	fatigue := fatigueFactor(shooter.energy) // live energy (inert under current curve)
	made := 0
	for i := 0; i < n; i++ {
		if rollMake(value, fatigue, r) {
			made++
		}
		freeThrowTextDraws(r)
	}
	return made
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
