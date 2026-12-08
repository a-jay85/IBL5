package sim

// Substitution sweep. JSB runs it right after the defender pick on every
// foul, after the steal roll on a plain turnover, twice on an offensive foul,
// and at every period end. The turnover path and the period end in this
// engine call it at the same points.
// It sets a sticky blowout flag once the score margin is out of reach, then
// walks the ten lineup slots and takes its draws. The flag only ever turns
// on; the sweep never clears it. Later lineup choices in the sweep read it to
// rest the starters.
//
// Row pl-0035 pins the flag here and the full per-slot choice in subsweep.go.
// Every call site runs the full sweep through runSubSweep (sublive.go).

// subSweepSlots is the number of lineup slots the sweep walks: five per team,
// with both teams on auto-sub, as every IBL team is. With subSweepSlotRolls
// and subSweepMidGame it gives the fewest draws a sweep can take.
const subSweepSlots = 2 * 5

// subSweepSlotRolls is the number of draws every slot takes on every sweep:
// one foul-trouble roll for each of its five candidates.
const subSweepSlotRolls = 5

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

// subSweepMidGame reports whether elapsed game seconds fall outside both the
// windows where a slot can keep its period starter (240 seconds or less, and
// 1380 to 1680) and the windows where it can take its backup (1200 to 1440,
// and 2580 on). In the mid-game window every slot takes at least a sixth
// draw, the minutes roll.
func subSweepMidGame(elapsed int) bool {
	if elapsed <= 240 || (elapsed >= 1380 && elapsed <= 1680) {
		return false
	}
	return (elapsed < 1200 || elapsed > 1440) && elapsed < 2580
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
