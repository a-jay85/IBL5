package sim

import "github.com/a-jay85/IBL5/engine/internal/rng"

// The confidence step walks 64 rows after a game: 30 roster slots for the first
// team, 30 for the second, then four rows that belong to neither roster.
const (
	confidenceTeamSlots = 30
	confidenceSlots     = 2*confidenceTeamSlots + 4
)

// Confidence stays between these two numbers.
const (
	confidenceMin = 1
	confidenceMax = 9
)

const (
	// confidenceMinutesCut is the minutes average that a drop stops at: a player
	// at or over it never loses confidence for playing less than expected.
	confidenceMinutesCut = 36.0
	// confidenceRiseRoll is the second roll a rise needs to beat.
	confidenceRiseRoll = 9
	// confidenceDropRoll is the second roll a drop needs to stay under.
	confidenceDropRoll = 3
)

// confidencePlayer holds the numbers on one row that the step reads (parity row
// pl-0044). The four ratings run from 1 to 5. Their names are neutral because
// the capture does not say what each one measures.
type confidencePlayer struct {
	Confidence int
	Games      int // games this season, the one just played included
	Minutes    int // minutes this season, the same
	// BaseGames and BaseMinutes are an earlier line the step takes the player's
	// usual minutes a game from.
	BaseGames, BaseMinutes int

	ResultRating int // a higher one makes the game's result move confidence more often
	Rating1      int // raises both bounds of the second roll
	Rating2      int // raises both bounds of the second roll
	Rating3      int // raises the rise bound and lowers the drop bound
}

// confidenceGame holds the numbers the step takes from outside the row.
type confidenceGame struct {
	FirstScore, SecondScore int // the team in slots 1 to 30, then the team in 31 to 60
	SeasonGames             int
}

// confidenceBranch says which bound the second roll used.
type confidenceBranch string

const (
	confidenceBranchHigh confidenceBranch = "high" // the player can gain confidence
	confidenceBranchLow  confidenceBranch = "low"  // the player can lose it
	confidenceBranchNone confidenceBranch = ""     // no second roll
)

// confidenceChange is one row's result.
type confidenceChange struct {
	Average     float64 // minutes a game this season
	Expected    float64 // the minutes a game the step compares it with
	ResultRoll  int
	Branch      confidenceBranch
	MinutesRoll int // 0 when Branch is confidenceBranchNone
	AfterResult int // confidence after the game's result
	After       int // confidence after the minutes check too
}

// confidenceResult is +1 when the slot's team won, -1 when it lost, and 0 for a
// tie or a row on neither roster.
func confidenceResult(slot int, g confidenceGame) int {
	mine, theirs := g.FirstScore, g.SecondScore
	switch {
	case slot > 2*confidenceTeamSlots:
		return 0
	case slot > confidenceTeamSlots:
		mine, theirs = theirs, mine
	}
	switch {
	case mine > theirs:
		return 1
	case mine < theirs:
		return -1
	}
	return 0
}

// clampConfidence moves confidence by step and keeps it in range.
func clampConfidence(confidence, step int) int {
	switch {
	case step > 0 && confidence < confidenceMax:
		return confidence + 1
	case step < 0 && confidence > confidenceMin:
		return confidence - 1
	}
	return confidence
}

// adjustConfidence ports the confidence step JSB runs on one row after a
// regular-season game (parity row pl-0044). The first roll decides if the
// game's result moves confidence. The second decides if the player's minutes
// do. A player over the expected minutes can rise; one under them can drop.
// An empty row divides zero by zero. JSB sends that not-a-number down the drop
// path, and the comparisons here do the same, so they must not be negated.
func adjustConfidence(p confidencePlayer, slot int, g confidenceGame, r *rng.RNG) confidenceChange {
	var c confidenceChange
	c.Average = float64(p.Minutes) / float64(p.Games)
	seasonShare := float64(p.Games) / float64(g.SeasonGames)
	c.Expected = seasonShare * (float64(p.BaseMinutes) / float64(p.BaseGames))

	c.ResultRoll = randInt(r, g.SeasonGames)
	c.AfterResult = p.Confidence
	if c.ResultRoll <= p.ResultRating {
		c.AfterResult = clampConfidence(p.Confidence, confidenceResult(slot, g))
	}

	c.After = c.AfterResult
	if c.Expected <= c.Average || confidenceMinutesCut <= c.Average {
		if c.Expected < c.Average {
			c.Branch = confidenceBranchHigh
			c.MinutesRoll = randInt(r, 3+p.Rating1+p.Rating2+p.Rating3)
			if c.MinutesRoll > confidenceRiseRoll {
				c.After = clampConfidence(c.AfterResult, 1)
			}
		}
		return c
	}
	c.Branch = confidenceBranchLow
	c.MinutesRoll = randInt(r, 8+p.Rating1+p.Rating2-p.Rating3)
	if c.MinutesRoll < confidenceDropRoll {
		c.After = clampConfidence(c.AfterResult, -1)
	}
	return c
}

// confidencePass runs adjustConfidence on every row in slot order. Nothing else
// draws between two rows.
func confidencePass(rows [confidenceSlots]confidencePlayer, g confidenceGame, r *rng.RNG) [confidenceSlots]confidenceChange {
	var out [confidenceSlots]confidenceChange
	for i, p := range rows {
		out[i] = adjustConfidence(p, i+1, g, r)
	}
	return out
}

// ConfidencePassDraws is the number of draws ConfidencePass takes on empty rows:
// two for each row.
const ConfidencePassDraws = 2 * confidenceSlots

// confidenceSeasonGames is the season length JSB's step reads. Every pl-0044
// record holds it.
const confidenceSeasonGames = 82

// ConfidenceRow is one player's row in ConfidencePass.
type ConfidenceRow = confidencePlayer

// ConfidencePass runs confidencePass once on r at the end of a replayed game,
// right after HomeGatePass, and returns both teams' new confidence in row order.
// The first team is JSB's slots 1 to 30. A slot past a team's last player, and
// each of the four spare rows, is empty. Season.PlayGame calls it after every regular-season
// game, in the replay tool and the normal sim alike.
func ConfidencePass(first, second []ConfidenceRow, firstScore, secondScore int, r *rng.RNG) (firstAfter, secondAfter []int) {
	var rows [confidenceSlots]confidencePlayer
	first = first[:min(len(first), confidenceTeamSlots)]
	second = second[:min(len(second), confidenceTeamSlots)]
	copy(rows[:], first)
	copy(rows[confidenceTeamSlots:], second)
	out := confidencePass(rows, confidenceGame{FirstScore: firstScore, SecondScore: secondScore, SeasonGames: confidenceSeasonGames}, r)
	for i := range first {
		firstAfter = append(firstAfter, out[i].After)
	}
	for i := range second {
		secondAfter = append(secondAfter, out[confidenceTeamSlots+i].After)
	}
	return firstAfter, secondAfter
}
