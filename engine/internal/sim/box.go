package sim

import (
	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/result"
)

// slotName maps a lineup slot to its position string.
func slotName(slot int) string {
	switch slot {
	case slotPG:
		return "PG"
	case slotSG:
		return "SG"
	case slotSF:
		return "SF"
	case slotPF:
		return "PF"
	case slotC:
		return "C"
	}
	return ""
}

// bestDepthPos returns the position string of a player's lowest positive
// depth-chart slot — used for the Pos field of non-starters (DNP/bench).
func bestDepthPos(p bundle.Player) string {
	best, bestDepth := "", 0
	for slot := slotPG; slot <= slotC; slot++ {
		d := slotDepth(p, slot)
		if d <= 0 {
			continue
		}
		if best == "" || d < bestDepth {
			best, bestDepth = slotName(slot), d
		}
	}
	return best
}

// newTeamState builds a team's live state: its starters, a box-score row for
// every rostered player in bundle order (DNP rows carry GameMIN == 0 with all
// stats zero), a PID index over those rows (roster-metadata lookups; stats are
// event-derived by aggregateBoxes), the eligible-roster candidate pool for
// substitutions, and the live energy/minutes maps (seeded to each eligible
// player's tip-off energy (Stamina, +0xDFC) / 0 seconds). GameMIN is now accumulated
// on-court time finalized at game end (see finalizeMinutes) — every player,
// starter or bench, begins at 0; only seconds actually spent on court count.
func newTeamState(allPlayers []bundle.Player, teamID int, isHome bool) *teamState {
	starters := selectStarters(allPlayers, teamID)
	starterSlot := make(map[int]int, len(starters))
	for _, s := range starters {
		starterSlot[s.PID] = s.slot
	}

	t := &teamState{
		teamID:      teamID,
		isHome:      isHome,
		players:     starters,
		byPID:       make(map[int]*result.PlayerBox),
		playerByPID: make(map[int]bundle.Player),
		energy:      make(map[int]float64),
		minutes:     make(map[int]float64),
		injured:     make(map[int]bool),
		fouls:       make(map[int]int),
		quarters:    make([]int, 0, 4),
	}
	for _, p := range allPlayers {
		if p.TeamID != teamID {
			continue
		}
		box := &result.PlayerBox{PID: p.PID}
		if slot, ok := starterSlot[p.PID]; ok {
			box.Pos = slotName(slot)
		} else {
			box.Pos = bestDepthPos(p) // DNP/bench
		}
		t.boxes = append(t.boxes, box)
		t.byPID[p.PID] = box

	}

	// Eligible players (can play) form the substitution candidate pool and
	// get live energy/minutes tracking seeded at their tip-off energy (Stamina, +0xDFC) / 0.
	t.roster = GameRoster(allPlayers, teamID)
	for _, p := range t.roster {
		t.playerByPID[p.PID] = p
		t.energy[p.PID] = float64(p.Stamina)
		t.minutes[p.PID] = 0
	}

	t.buildRefillPool(allPlayers)

	// Starters' live energy/fatigue come from the seeded map (energy = Stamina at
	// tip-off; fatigueFactor is 1.0 at every energy).
	for i := range t.players {
		t.refreshOnCourt(&t.players[i])
	}
	return t
}

const (
	// gameRosterMax is the most players a team dresses (FUN_004f0560's counters
	// stop at 0xd and 0x2b).
	gameRosterMax = 12
	// gameRosterMinMIN is the fewest real-life minutes a dressed player has
	// (FUN_004f0560 wants more than 0x47).
	gameRosterMinMIN = 72
)

// dressed reports whether a player can make the game roster. JSB's game loader
// (FUN_004f0560) leaves out anyone the GM sat, anyone who comes in hurt and
// anyone short of gameRosterMinMIN real-life minutes. A bundle player with no
// real-life line at all still dresses, since a bundle may not carry the line.
func dressed(p bundle.Player) bool {
	return p.DCCanPlayInGame != 0 && p.InjuryGames == 0 &&
		(p.RealLifeMIN <= 0 || p.RealLifeMIN >= gameRosterMinMIN)
}

// teamSlots is how many .plr records a franchise owns.
const teamSlots = 30

// inTeamSlots reports whether a player's .plr record is one of his own team's
// thirty. FUN_004f0560 walks only records 30(N-1)+1 to 30N for team N, so a
// player whose record sits past those never dresses. A bundle player with no
// record number passes.
func inTeamSlots(p bundle.Player) bool {
	return p.Ordinal <= 0 || (p.Ordinal-1)/teamSlots+1 == p.TeamID
}

// GameRoster returns a team's game roster: its first gameRosterMax players who
// can dress, in the order given. FUN_004f0560 walks the team's records in
// order and skips everyone after the twelfth, whatever his active flag says.
func GameRoster(players []bundle.Player, teamID int) []bundle.Player {
	roster := make([]bundle.Player, 0, gameRosterMax)
	for _, p := range players {
		if len(roster) == gameRosterMax {
			break
		}
		if p.TeamID == teamID && inTeamSlots(p) && dressed(p) {
			roster = append(roster, p)
		}
	}
	return roster
}

// finalizeMinutes converts each eligible player's accumulated on-court seconds
// into GameMIN: whole minutes, with the leftover seconds dropped as JSB drops
// them (a rounded value ran one minute over on 40 of 85 rows of the recorded
// day). DNP players never accrued, so they stay at 0.
func (t *teamState) finalizeMinutes() {
	for _, box := range t.boxes {
		secs := int(t.minutes[box.PID])
		box.GameMIN = secs / 60
		if secs > 0 && box.GameMIN == 0 {
			box.GameMIN = 1 // JSB gives anyone who got on the floor at least 1
		}
	}
}

// box returns the box-score row for a PID (nil if not on the team). After PR5 the
// row carries only roster metadata (PID/Pos/GameMIN); its stat counters are
// derived from the event stream by aggregateBoxes. Tests still assert through it.
func (t *teamState) box(pid int) *result.PlayerBox { return t.byPID[pid] }
