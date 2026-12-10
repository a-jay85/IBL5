package sim

// foulThreshold is the personal-foul count at which a player is pulled for foul
// trouble in the given period/clock phase. It ramps through the game (a Q1 foul
// is treated more cautiously per remaining minutes) and is read as clock-
// remaining in Q4: the final five minutes (clock ≤ 300) and all overtime hold
// players until the hard 6th-foul limit.
//
// Q1→2, Q2→3, Q3→4, Q4 early (clock>300)→5, Q4 late (clock≤300)/OT→6.
func foulThreshold(period, clock int) int {
	switch period {
	case 1:
		return 2
	case 2:
		return 3
	case 3:
		return 4
	case 4:
		if clock > 300 {
			return 5
		}
		return 6
	default: // overtime
		return 6
	}
}

// foulPickThreshold is the personal-foul count at which the foul-defender pick
// scales a defender's rate down (FUN_004e4450): one foul below foulThreshold in
// every phase.
//
// Q1→1, Q2→2, Q3→3, Q4 early (clock>300)→4, Q4 late (clock≤300)/OT→5.
func foulPickThreshold(period, clock int) int {
	return foulThreshold(period, clock) - 1
}
