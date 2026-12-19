package sim

import (
	"slices"
	"sort"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

const (
	// tradeTeams is the number of teams that JSB picks trade partners from.
	tradeTeams = 28
	// tradeTries is how many trades JSB tries to build on one league date.
	tradeTries = 2
	// tradeSlots is the size of a team's trade list, and the die JSB rolls to
	// pick a player off it.
	tradeSlots = 15
	// tradeMinList is the shortest trade list a team may have. Below it, JSB
	// gives up on the try before it picks any player.
	tradeMinList = 8
	// tradeRosterSlots is the number of league record numbers a team owns.
	tradeRosterSlots = 30
)

// tradeStep names one of the trade maker's rolls.
type tradeStep string

const (
	tradeFirstTeam   tradeStep = "first team"
	tradeSecondTeam  tradeStep = "second team"
	tradeSecondCount tradeStep = "second team's players" // 1 stands; a 2 rolls again
	tradeSecondMore  tradeStep = "second team's players, again"
	tradeFirstCount  tradeStep = "first team's players"
	tradeFirstMore   tradeStep = "first team's players, again"
	tradeSecondAsk   tradeStep = "second team's draft pick, yes or no"
	tradeSecondPick  tradeStep = "second team's draft pick"
	tradeFirstAsk    tradeStep = "first team's draft pick, yes or no"
	tradeFirstPick   tradeStep = "first team's draft pick"
	tradeSecondSlot  tradeStep = "second team's player"
	tradeFirstSlot   tradeStep = "first team's player"
)

// tradeRoll is one roll: the size of the die and the number it gave, 1 to N.
type tradeRoll struct {
	Step      tradeStep
	N, Result int
}

// tradeLeague holds what the trade maker reads about the league.
type tradeLeague struct {
	Teams int
	// Flags holds one number a team. The capture does not name it.
	Flags []int
	// Picks gives how many draft picks a team owns.
	Picks func(team int) int
	// List gives a team's trade list, at most tradeSlots long. Each entry says
	// whether the player can be traded now.
	List func(team int) []bool
}

// tradeResult is what the trade maker leaves behind.
type tradeResult struct {
	Rolls []tradeRoll
	// FirstTeam and SecondTeam are the last try's teams, and the two flags say
	// whether each team's number in tradeLeague.Flags is set.
	FirstTeam, SecondTeam int
	FirstFlag, SecondFlag bool
}

// makeTrades ports the rolls of JSB's computer trade maker (parity row
// pl-0047). Each try picks two teams, then how many players and which draft
// pick each one gives up, then the players.
//
// JSB goes on to weigh each offer, without a roll, and stops trying once it has
// made a trade. No captured try makes one, so the port does not weigh offers
// and never makes a trade.
func makeTrades(tries int, lg tradeLeague, r *rng.RNG) tradeResult {
	var res tradeResult
	roll := func(step tradeStep, n int) int {
		v := randInt(r, n)
		res.Rolls = append(res.Rolls, tradeRoll{step, n, v})
		return v
	}
	players := func(step, more tradeStep) int {
		n := roll(step, 2)
		if n == 2 {
			n = roll(more, 4)
		}
		return n
	}
	for range tries {
		first, second := 0, 0
		for first == second {
			first, second = roll(tradeFirstTeam, lg.Teams), roll(tradeSecondTeam, lg.Teams)
		}
		res.FirstTeam, res.SecondTeam = first, second
		res.FirstFlag, res.SecondFlag = lg.Flags[first-1] != 0, lg.Flags[second-1] != 0
		if res.FirstFlag && res.SecondFlag {
			lg.Flags[first-1], lg.Flags[second-1] = 1, 1
		}

		secondGives := players(tradeSecondCount, tradeSecondMore)
		firstGives := players(tradeFirstCount, tradeFirstMore)
		if roll(tradeSecondAsk, 4) == 1 {
			roll(tradeSecondPick, lg.Picks(second))
		}
		if roll(tradeFirstAsk, 4) == 1 {
			roll(tradeFirstPick, lg.Picks(first))
		}

		firstList, secondList := lg.List(first), lg.List(second)
		if len(firstList) < tradeMinList || len(secondList) < tradeMinList {
			continue
		}
		pickTradePlayers(secondGives, secondList, func() int { return roll(tradeSecondSlot, tradeSlots) })
		pickTradePlayers(firstGives, firstList, func() int { return roll(tradeFirstSlot, tradeSlots) })
	}
	return res
}

// pickTradePlayers rolls until it has picked n different players off list. A
// slot past the end, a player who cannot be traded and a player already picked
// all roll again. When fewer than n players can be traded, JSB would roll
// forever; this stops at the last one.
func pickTradePlayers(n int, list []bool, roll func() int) {
	open := 0
	for _, ok := range list {
		if ok {
			open++
		}
	}
	var picked [tradeSlots + 1]bool
	for left := min(n, open); left > 0; {
		slot := roll()
		if slot > len(list) || !list[slot-1] || picked[slot] {
			continue
		}
		picked[slot] = true
		left--
	}
}

// tradeLists builds every team's trade list: its first 15 active players who
// have real-life minutes, in league record order. A hurt player keeps a place on the list
// but cannot be traded. When no player at all has real-life minutes, the bundle
// does not carry the line (the website's does not), and nobody is left out for
// it. healed is how many games JSB has healed the hurt
// players by since players was read.
func tradeLists(players []bundle.Player, healed int) map[int][]bool {
	hasMinutes := slices.ContainsFunc(players, func(p bundle.Player) bool { return p.RealLifeMIN != 0 })
	byRecord := make([]bundle.Player, 0, len(players))
	for _, p := range players {
		if p.Ordinal >= 1 && p.Ordinal <= tradeTeams*tradeRosterSlots &&
			p.Name != "" && (p.RealLifeMIN != 0 || !hasMinutes) && p.DCCanPlayInGame != 0 {
			byRecord = append(byRecord, p)
		}
	}
	sort.Slice(byRecord, func(i, j int) bool { return byRecord[i].Ordinal < byRecord[j].Ordinal })
	lists := make(map[int][]bool, tradeTeams)
	for _, p := range byRecord {
		team := (p.Ordinal-1)/tradeRosterSlots + 1
		if len(lists[team]) < tradeSlots {
			lists[team] = append(lists[team], p.InjuryGames <= healed)
		}
	}
	return lists
}

// TradePass runs makeTrades on r for its draws. JSB makes trades once a league
// date, after the date's last game. JSB heals each hurt player by one game
// right before it trades, so healed counts that heal too: pass 1 when players
// was read on the date itself. A player hurt since then counts as
// healthy. The teams' flags and draft picks do not change which draws happen.
// Season.PlayGame calls it on a league date, in the replay tool and the normal sim alike.
func TradePass(players []bundle.Player, healed int, r *rng.RNG) {
	lists := tradeLists(players, healed)
	makeTrades(tradeTries, tradeLeague{
		Teams: tradeTeams,
		Flags: make([]int, tradeTeams),
		Picks: func(int) int { return 1 },
		List:  func(team int) []bool { return lists[team] },
	}, r)
}
