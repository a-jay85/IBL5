package sim

import (
	"sort"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

const (
	// practiceOdds is the size of the between-games injury die. A player gets
	// hurt when the roll is at most their injury rating.
	practiceOdds = 11667
	// practiceOddsPlayoffs is the die in the playoffs. No captured roll uses it.
	practiceOddsPlayoffs = 5833
	// practiceLastRecord is the last league record number a team owns. JSB
	// rolls for no player past it.
	practiceLastRecord = tradeTeams * tradeRosterSlots
)

// PracticeInjury is one player hurt between games.
type PracticeInjury struct {
	PID int
	// Severity is JSB's 1 to 160 injury size, and Games is how many games the
	// player will miss.
	Severity, Games int
}

// practiceInjuryRoll ports FUN_0057e510 (parity row pl-0048), JSB's
// between-games injury roll on one player. The first draw says whether the
// player gets hurt. A hurt player takes two more: how badly, and for how many
// games. roll is the first draw as JSB compares it, and a severity of 0 means
// the player is fine.
func practiceInjuryRoll(r *rng.RNG, rating int, playoffs bool) (roll, severity, games int) {
	odds := practiceOdds
	if playoffs {
		odds = practiceOddsPlayoffs
	}
	const unit = 1.0 / (rng.RawMax + 1)
	roll = int(float64(r.Raw()) * unit * float64(odds))
	if roll+1 > rating {
		return roll, 0, 0
	}
	severity = severityFromU(float64(r.Raw())*unit, float64(rating))
	games = gamesMissedFromU(severity, float64(r.Raw())*unit)
	return roll, severity, games
}

// practiceInjuryText picks the words for a between-games injury, for its
// draws. It differs from injuryText in two ways. A row with a weight above 10
// can be picked here, at its weight less 10. And JSB picks words for every
// severity, 1 included.
func practiceInjuryText(r *rng.RNG, table []injuryTextRow, severity int) string {
	for {
		row := table[randInt(r, len(table))-1]
		keep := randInt(r, injuryTextMaxWeight)
		weight := row.weight
		if weight > injuryTextMaxWeight {
			weight -= injuryTextMaxWeight
		}
		if row.minLength <= severity && severity <= row.maxLength && keep <= weight {
			return row.text
		}
	}
}

// PracticeInjuryPass ports FUN_00443630 (parity row pl-0049), which rolls a
// between-games injury for every healthy player on a team, in league record
// order. It returns who got hurt. JSB runs it once a league date, right after
// its computer trades (TradePass).
//
// ratings is each player's injury rating by PID; a player without one is never
// hurt but still takes a draw. healed is how many games JSB has healed the
// hurt players by since players was read, as in TradePass.
//
// Every captured roll is a regular-season one, so the pass rolls that die.
// Season.PlayGame calls it after a league date's last game, in the replay tool and the normal sim alike. A hurt player's
// injury stat cut changes his entry in players in place.
func PracticeInjuryPass(players []bundle.Player, ratings map[int]int, healed int, r *rng.RNG) []PracticeInjury {
	healthy := make([]int, 0, len(players))
	for i, p := range players {
		if p.Ordinal >= 1 && p.Ordinal <= practiceLastRecord && p.Name != "" && p.InjuryGames <= healed {
			healthy = append(healthy, i)
		}
	}
	sort.Slice(healthy, func(i, j int) bool { return players[healthy[i]].Ordinal < players[healthy[j]].Ordinal })

	var hurt []PracticeInjury
	for _, i := range healthy {
		p := &players[i]
		_, severity, games := practiceInjuryRoll(r, ratings[p.PID], false)
		if severity == 0 {
			continue
		}
		size := min(severity, injuryTextMaxLength)
		injuryStatLossDraws(r, size, p)
		practiceInjuryText(r, injuryTextTable, size)
		hurt = append(hurt, PracticeInjury{PID: p.PID, Severity: severity, Games: games})
	}
	return hurt
}
