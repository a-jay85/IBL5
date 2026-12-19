package offseason

import "fmt"

// The .sch holds 12 months of 31 days, October first. Each day has 16 game slots
// of 10 bytes, and a slot starts with the 4 digits of its two teams. The playoff
// bracket follows at byte 72000. Its game rows start at byte 72046, one row a day,
// each row 8 series slots of 12 bytes.
const (
	schLen            = 80000
	schMonthDays      = 31
	schDayGames       = 16
	schGameLen        = 10
	schTeamsWidth     = 4
	schPlayoffOff     = 72046
	schPlayoffDays    = 28
	schPlayoffSeries  = 8
	schSeriesLen      = 12
	schSeriesTeam     = 2
	schSeriesScoreEnd = 5
	yearDays          = 366
)

// schMonthLengths is the month table FUN_0044b9f0 builds at line 37057, October
// first.
var schMonthLengths = [12]int{31, 30, 31, 31, 28, 31, 30, 31, 30, 31, 31, 30}

// scheduleDays ports FUN_0044b9f0 (line 37039). It gives the days left in the year
// once the season is over: 366, less each regular season day with a game, less 3
// for each playoff day before the first one nobody played.
//
// Real saves pin it. The 98-99 finals save gives 183, and pid 2722's counter of 293
// goes to 110 there and to 15 after Camp takes 95 more.
func scheduleDays(sch []byte) (int, error) {
	if len(sch) != schLen {
		return 0, fmt.Errorf("offseason: .sch is %d bytes, want %d", len(sch), schLen)
	}
	return yearDays - regularSeasonDays(sch) - 3*playoffDays(sch), nil
}

// regularSeasonDays counts the days with a scheduled game. JSB's day loop runs one
// day past each month's length (line 37074), which is how it sees February 29. A
// 31-day month has no such day in the file.
func regularSeasonDays(sch []byte) int {
	days := 0
	for month, length := range schMonthLengths {
		for day := 0; day < min(length+1, schMonthDays); day++ {
			off := (month*schMonthDays + day) * schDayGames * schGameLen
			for game := 0; game < schDayGames; game++ {
				slot := sch[off+game*schGameLen:]
				if cAtoi(slot[:schTeamsWidth]) > 0 {
					days++
					break
				}
			}
		}
	}
	return days
}

// playoffDays gives the first playoff day after day 0 with no played game. JSB
// keeps 0 when every day was played, and it never looks at day 0 (lines 37093-37115).
func playoffDays(sch []byte) int {
	for day := 1; day < schPlayoffDays; day++ {
		if !playoffDayPlayed(sch, day) {
			return day
		}
	}
	return 0
}

// playoffDayPlayed says whether any series slot of the day names a team and holds a
// score for it.
func playoffDayPlayed(sch []byte, day int) bool {
	for series := 0; series < schPlayoffSeries; series++ {
		slot := sch[schPlayoffOff+(day*schPlayoffSeries+series)*schSeriesLen:]
		if cAtoi(slot[:schSeriesTeam]) > 0 && cAtoi(slot[schSeriesTeam:schSeriesScoreEnd]) > 0 {
			return true
		}
	}
	return false
}
