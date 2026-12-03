package sim

import "github.com/a-jay85/IBL5/engine/internal/rng"

// madeShotTextDraw ports the RNG use of the routine JSB runs after each shot
// to write the shot's play-by-play line (parity row pl-0033). The routine
// takes a made flag and an and-one flag. Only when both are set does it draw,
// once, to pick the "basket counts" line; it draws nothing on any other call.
// The routine changes no game state beyond that value, and this engine writes
// no play-by-play text, so the port only consumes the draw to keep the stream
// in step with JSB. It returns the draw scaled to [0, 1) as raw × 1/32768 and
// whether it drew.
// Its draw comes from FUN_005c6100 and reads r.Raw(), so a replay logs api
// "raw" under the wrapper label the JSB draw log uses.
func madeShotTextDraw(r *rng.RNG, made, andOne bool) (float64, bool) {
	if !made || !andOne {
		return 0, false
	}
	return float64(r.Raw()) * (1.0 / (rng.RawMax + 1)), true
}
