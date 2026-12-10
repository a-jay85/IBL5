package sim

import (
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// ladderComposite takes the game-plan minutes when set, else real-life
// minutes per game, else 0.
func TestLadderComposite(t *testing.T) {
	cases := []struct {
		dc, min, gp int
		want        float64
	}{
		{30, 2000, 80, 30},
		{0, 2000, 80, 25},
		{0, 2000, 0, 0},
	}
	for _, c := range cases {
		if got := ladderComposite(c.dc, c.min, c.gp); got != c.want {
			t.Errorf("ladderComposite(%d, %d, %d) = %v, want %v", c.dc, c.min, c.gp, got, c.want)
		}
	}
}

// tiedGuards is rotationBundle with team 7's backup shooting guard moved to
// depth 1 and given the whole game's minutes. selectStarters breaks that tie on
// minutes and JSB's ladder on roster order. It returns the two PIDs.
func tiedGuards() (b bundle.Bundle, first, second int) {
	b = rotationBundle()
	for i := range b.Players {
		p := &b.Players[i]
		if p.TeamID != 7 || p.Pos != "SG" {
			continue
		}
		if first == 0 {
			first, p.DCMinutes = p.PID, 10
			continue
		}
		second, p.DCSGDepth, p.DCMinutes = p.PID, 1, 40
	}
	return b, first, second
}

func onFloor(tm *teamState, pid int) bool {
	for _, oc := range tm.players {
		if oc.PID == pid {
			return true
		}
	}
	return false
}

// TestSeatLadderStarters: the ladder's pick takes the floor over the one
// selectStarters made, with the slot, live energy and box position of a starter.
func TestSeatLadderStarters(t *testing.T) {
	b, first, second := tiedGuards()
	// Both guards can fill in at other spots, so a benched one's box shows it.
	for i := range b.Players {
		if p := &b.Players[i]; p.PID == first || p.PID == second {
			p.DCPGDepth = 1
		}
	}
	gs := &gameState{sweepTeams: [2]*teamState{newTeamState(b.Players, 7, false), newTeamState(b.Players, 3, true)}}
	gs.buildSubLadder(ladderInputFor(gs.sweepTeams))
	tm := gs.sweepTeams[0]
	want := make([]int, 0, 5)
	for s := 1; s <= 5; s++ {
		want = append(want, gs.subLadder.at(1, s)[ladderEntryStarter].Cand)
	}
	gs.seatLadderStarters()

	for k, oc := range tm.players {
		if oc.PID != want[k] || oc.slot != k+1 {
			t.Errorf("floor spot %d: player %d at slot %d, want %d at %d", k, oc.PID, oc.slot, want[k], k+1)
		}
		if oc.energy != oc.Stamina {
			t.Errorf("player %d tips off at energy %v, want %d", oc.PID, oc.energy, oc.Stamina)
		}
		if got := tm.byPID[oc.PID].Pos; got != slotName(k+1) {
			t.Errorf("player %d box position %q, want %q", oc.PID, got, slotName(k+1))
		}
	}
	for _, p := range tm.roster {
		if onFloor(tm, p.PID) {
			continue
		}
		if got := tm.byPID[p.PID].Pos; got != bestDepthPos(p) {
			t.Errorf("benched player %d box position %q, want %q", p.PID, got, bestDepthPos(p))
		}
	}
}

// TestSeatLadderStartersShortLadder: a team whose ladder can't fill five slots
// keeps selectStarters' five. Players without a name get no ladder spot.
func TestSeatLadderStartersShortLadder(t *testing.T) {
	b, _, second := tiedGuards()
	for i := range b.Players {
		b.Players[i].Name = ""
	}
	gs := &gameState{sweepTeams: [2]*teamState{newTeamState(b.Players, 7, false), newTeamState(b.Players, 3, true)}}
	gs.buildSubLadder(ladderInputFor(gs.sweepTeams))
	gs.seatLadderStarters()
	for side, tm := range gs.sweepTeams {
		if len(tm.players) != 5 {
			t.Errorf("side %d has %d players on the floor, want 5", side+1, len(tm.players))
		}
	}
	if !onFloor(gs.sweepTeams[0], second) {
		t.Errorf("player %d lost their seat", second)
	}
}

// TestLadderStartersTipOff: a live game starts the ladder's five. The ball
// handler's inputs list the offense's floor, and team 7 is team 1 there.
func TestLadderStartersTipOff(t *testing.T) {
	b, first, second := tiedGuards()
	var floor map[int]bool
	opts := Options{ballHandlerTrace: func(in ballHandlerInputs, _ ballHandlerResult) {
		if in.OffTeam != 1 || floor != nil {
			return
		}
		floor = map[int]bool{}
		for _, p := range in.Players {
			floor[p.ID] = true
		}
	}}
	simGameWith(b, b.Schedule[0], rng.New(7), opts)
	if !floor[first] || floor[second] {
		t.Errorf("team 7 opens with %v, want player %d on the floor and %d off it", floor, first, second)
	}
}
