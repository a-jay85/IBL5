package sim

// Blowout flag: the substitution sweep sets a sticky game flag once the score
// margin is out of reach. The flag only ever turns on; the sweep never clears
// it. Later lineup choices in the sweep read it to rest the starters.
//
// Row pl-0035 pins this rule on every capture record. The rest of the sweep
// (the per-slot lineup choice) is not ported, because the capture holds none
// of the player fields that choice reads. See engine/docs/jsb-trace-capture.md.

const (
	// blowoutEarlyMargin is the margin a team must lead by, strictly, to set
	// the flag in periods 1 to 3.
	blowoutEarlyMargin = 48
	// blowoutQ4Base is the margin floor in period 4. Each full minute left on
	// the clock adds two points to it.
	blowoutQ4Base = 14
)

// gameElapsedSeconds is the game time played so far: 720 seconds per regulation
// period and 300 per overtime period, with clock holding the seconds left in
// the current period.
func gameElapsedSeconds(period, clock int) int {
	if period > 4 {
		return 4*720 + (period-4)*300 - clock
	}
	return period*720 - clock
}

// blowoutFlag returns the flag after one substitution sweep. prior is the flag
// on entry. In periods 1 to 3 the flag sets when the margin is above 48. In
// period 4 it sets when the margin is above 14 plus two per full minute left in
// regulation. Overtime never sets it.
func blowoutFlag(period, clock, score1, score2 int, prior bool) bool {
	if prior {
		return true
	}
	margin := score1 - score2
	if margin < 0 {
		margin = -margin
	}
	switch {
	case period < 4:
		return margin > blowoutEarlyMargin
	case period == 4:
		minutesLeft := (4*720 - gameElapsedSeconds(period, clock)) / 60
		return margin > minutesLeft*2+blowoutQ4Base
	default:
		return false
	}
}
