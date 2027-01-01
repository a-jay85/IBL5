package sim

import (
	"errors"
	"math"
	"slices"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/result"
)

// The live substitution sweep. The game loop builds the sub ladder once per
// game from both rosters, then every sweep call site runs runSubSweep. It
// reads the ladder and each team's live energy, fouls and injuries, runs
// subSweep, and puts the picked players on the floor.

// ladderModeLive is the starter-pick mode word. Every pl-0007 record logs 1.
const ladderModeLive = 1

// Ladder record entries the sweep reads, per JSB's record layout. The
// starter's minutes are the first target, the first alternate's the second.
// The second and third alternates' flags are the two slot modes.
const (
	ladderEntryStarter = 0
	ladderEntryBackup  = 1
	ladderEntryAlt1    = 2
	ladderEntryAlt2    = 3
	ladderEntryAlt3    = 4
	ladderEntryFinal   = 9
)

// benchScanMaxInjury is the longest injury, in games, a player can carry and
// still be picked by the bench scan.
const benchScanMaxInjury = 3

// ladderPosText turns a trimmed roster position into the two-character text
// the ladder matches. The .plr stores center as " C".
func ladderPosText(pos string) string {
	if pos == "C" {
		return " C"
	}
	return pos
}

// ladderComposite is the first-pass composite D58: the GM's game-plan minutes
// when set, else real-life minutes per game. It matches pl-0007's dd58 on
// every player.
func ladderComposite(dcMinutes, rlMIN, rlGP int) float64 {
	if dcMinutes > 0 {
		return float64(dcMinutes)
	}
	if rlGP > 0 {
		return float64(rlMIN) / float64(rlGP)
	}
	return 0
}

// ladderInputFor builds the ladder input from the visitor's and home team's
// eligible rosters, in roster order.
//
// Rating is JSB's player valuation. It picks the slot starter among players
// tied at the lowest depth (seatLadderStarters). A bundle built without a .plr
// carries 0 for everyone, and a tie then goes to the first in roster order.
func ladderInputFor(teams [2]*teamState) *ladderInput {
	in := &ladderInput{Mode: ladderModeLive}
	for t, ts := range teams {
		for _, p := range ts.roster {
			in.Teams[t] = append(in.Teams[t], ladderPlayer{
				PID:       p.PID,
				Named:     p.Name != "",
				Pos:       ladderPosText(p.Pos),
				Depth:     [5]int{p.DCPGDepth, p.DCSGDepth, p.DCSFDepth, p.DCPFDepth, p.DCCDepth},
				Rating:    p.Valuation,
				Composite: ladderComposite(p.DCMinutes, p.RealLifeMIN, p.RealLifeGP),
			})
		}
	}
	return in
}

// seatLadderStarters puts each team's five ladder starters on the floor for the
// tip-off, as JSB does. newTeamState seats selectStarters' picks first, and
// those break a tie in depth by the coach's minutes, which JSB does not.
//
// A team the ladder can't fill at all five slots keeps the picks it has. A
// short roster or a bundle with no player names gets there.
func (gs *gameState) seatLadderStarters() {
	for t, ts := range gs.sweepTeams {
		next := make([]onCourt, 0, 5)
		for s := 1; s <= 5; s++ {
			p, ok := ts.playerByPID[gs.subLadder.at(t+1, s)[ladderEntryStarter].Cand]
			if !ok {
				break
			}
			oc := onCourt{Player: p, slot: s}
			ts.refreshOnCourt(&oc)
			next = append(next, oc)
		}
		if len(next) < 5 {
			continue
		}
		for _, old := range ts.players {
			ts.byPID[old.PID].Pos = bestDepthPos(old.Player)
		}
		for _, oc := range next {
			ts.byPID[oc.PID].Pos = slotName(oc.slot)
		}
		ts.players = next
	}
}

// sweepCandFor reads one ladder candidate's live state. The sweep only tests
// energy below zero, so energy is floored to keep its sign. TakenIdx is the
// PID: the sweep uses it only as a key.
func (t *teamState) sweepCandFor(pid int) sweepCand {
	if pid == 0 {
		return sweepCand{}
	}
	c := sweepCand{
		PID:      pid,
		Energy:   int(math.Floor(t.energy[pid])),
		Fouls:    t.fouls[pid],
		TakenIdx: pid,
	}
	if t.injured[pid] {
		c.Injury = 1
	}
	return c
}

// subSweepInputFor builds the sweep input from the ladder and the live game.
// Both teams are on auto-sub: every pl-0035 record logs both flags set.
func (gs *gameState) subSweepInputFor(period, clock int) subSweepInput {
	v, h := gs.sweepTeams[0], gs.sweepTeams[1]
	in := subSweepInput{
		Period: period, Clock: clock,
		Score1: v.score, Score2: h.score,
		Garbage: gs.garbage,
		AutoSub: [2]bool{true, true},
	}
	for t, ts := range gs.sweepTeams {
		for s := 1; s <= 5; s++ {
			rec := gs.subLadder.at(t+1, s)
			in.Slots[t][s-1] = sweepSlot{
				Starter:       ts.sweepCandFor(rec[ladderEntryStarter].Cand),
				Backup:        ts.sweepCandFor(rec[ladderEntryBackup].Cand),
				Alt1:          ts.sweepCandFor(rec[ladderEntryAlt1].Cand),
				Alt2:          ts.sweepCandFor(rec[ladderEntryAlt2].Cand),
				Alt3:          ts.sweepCandFor(rec[ladderEntryAlt3].Cand),
				Final:         ts.sweepCandFor(rec[ladderEntryFinal].Cand),
				StarterTarget: rec[ladderEntryStarter].Min,
				Alt2Target:    rec[ladderEntryAlt1].Min,
				ModeStarter:   ladderFlagWord(rec[ladderEntryAlt2].Flag),
				ModeAlternate: ladderFlagWord(rec[ladderEntryAlt3].Flag),
			}
		}
	}
	return in
}

func ladderFlagWord(f bool) int {
	if f {
		return 1
	}
	return 0
}

// runSubSweep runs one substitution sweep at the given period and clock. It
// first settles energy and minutes up to that time (updateEnergy). Past that
// it does nothing before the ladder is built. The blowout flag carries over to
// the next sweep. Each team's picks go on the floor slot by slot.
//
// A slot the sweep left empty goes to the bench scan. When that finds nobody
// for some slot, benchRefill picks the team's five again. A team's picks then go
// through the position swap when the blowout flag is set, or when the sweep
// left slot 5 empty. JSB clears its empty-slot mark before each slot, so only
// slot 5's reaches the swap test.
func (gs *gameState) runSubSweep(period, clock int) {
	if gs.subSweepTrace != nil {
		gs.subSweepTrace(period, clock)
	}
	gs.updateEnergy(period, clock)
	if gs.subLadder == nil || gs.sweepTeams[0] == nil || gs.sweepTeams[1] == nil {
		return
	}
	res, err := subSweep(gs.rng, gs.subSweepInputFor(period, clock))
	if err != nil && !errors.Is(err, errSubSweepBenchScan) && !errors.Is(err, errSubSweepSwap) {
		panic(err) // subSweep returns only the two tail errors
	}
	gs.garbage = res.Garbage
	refillBoth := false
	for t, ts := range gs.sweepTeams {
		lastEmpty := res.Picks[t][4] == 0
		unfilled := false
		for slot := range res.Picks[t] {
			if res.Picks[t][slot] == 0 {
				res.Picks[t][slot] = ts.benchScan(res.Picks[t], gs.subLadder.at(t+1, slot+1))
				unfilled = unfilled || res.Picks[t][slot] == 0
			}
		}
		if unfilled {
			picks, short := ts.benchRefill(res.Picks[t], lastEmpty)
			res.Picks[t] = picks
			refillBoth = refillBoth || short
		}
		if res.Garbage || lastEmpty {
			res.Picks[t] = ts.swapPicks(res.Picks[t])
		}
	}
	refillAcrossFoulLimit(gs.sweepTeams, &res.Picks, refillBoth)
	for t, ts := range gs.sweepTeams {
		ts.applySweepPicks(res.Picks[t], period, clock, gs.emit)
	}
}

// refillAcrossFoulLimit closes the sweep (0x4e0295 to 0x4e04a8). JSB checks one
// team's lineup (0x4e02be, the > 6 compare at 0x4e02ef) and refills the other
// team's. The visitor is refilled first, so the home team's test reads the
// visitor's refilled lineup. An empty slot in the checked lineup refills the
// other team too (decompile 95670-95676).
//
// refillBoth is set when benchRefill ran short for either team. JSB sets its two
// marks in the third bench pass (decompile 95589 and 95626) and never clears
// them between teams, so one short team refills both.
//
// The same loop copies the checked lineup into the other team's table of guards
// (0x4e02d2), which only the net advantage reads (0x4d9002). The home lineup is
// copied before its own refill, so the visitors go on facing the ratings of the
// home players the refill took off. The visitor lineup is copied after its
// refill, so the home team faces the real one.
func refillAcrossFoulLimit(teams [2]*teamState, picks *[2][5]int, refillBoth bool) {
	for t, ts := range teams {
		other := 1 - t
		ts.staleGuards = [5]int{}
		if refillBoth || slices.Contains(picks[other][:], 0) || teams[other].picksPastFoulLimit(picks[other]) {
			if t == 1 {
				ts.staleGuards = picks[t]
			}
			picks[t] = ts.rosterOrderPicks()
		}
	}
}

// picksPastFoulLimit reports whether any pick has more than six fouls. The
// sweep bars a player only at exactly six, so a seventh foul makes him eligible
// again and he can be picked.
func (t *teamState) picksPastFoulLimit(picks [5]int) bool {
	for _, pid := range picks {
		if pid != 0 && t.fouls[pid] > subSweepFoulOut {
			return true
		}
	}
	return false
}

// refillRecords is how many league records the closing refill reads.
const refillRecords = 15

// buildRefillPool lists the players the closing refill can pick. JSB reads raw
// league records there (0x4e03bc to 0x4e03e6), not the game roster, and starts
// one record early. Team N gets the last record of team N-1, then its own first
// 14. Nothing checks who dressed, so a player who came in hurt can be put on the
// floor. The last record of a team held no player in any recorded league file,
// so no one dressed for the other team has been seen here.
//
// A player off the game roster has no rates and no energy in JSB: the league
// load zeroes them and the game setup fills them only for the roster. A player
// who dressed earlier in the same JSB process may keep old rates. The engine
// cannot see that, so he gets zeros too.
//
// A stand-in record number says nothing about JSB's record order, so it leaves
// the pool empty.
func (t *teamState) buildRefillPool(allPlayers []bundle.Player) {
	first := (t.teamID - 1) * franchiseRecords
	for _, p := range allPlayers {
		if p.StandInOrdinal || p.Ordinal <= 0 || p.Ordinal < first || p.Ordinal >= first+refillRecords {
			continue
		}
		if dressed, ok := t.playerByPID[p.PID]; ok {
			p = dressed
		} else {
			p = withoutRates(p)
			if t.undressed == nil {
				t.undressed = make(map[int]bool)
			}
			t.undressed[p.PID] = true
		}
		t.refillPool = append(t.refillPool, p)
	}
	for _, p := range t.refillPool {
		t.playerByPID[p.PID] = p
	}
	slices.SortStableFunc(t.refillPool, func(a, b bundle.Player) int { return a.Ordinal - b.Ordinal })
}

// withoutRates returns the player with every per-game rate at zero. JSB's league
// load clears the rates (+0xD3C to +0xDF4), the teammate term (+0x350) and the
// energy (+0xDFC). The ratings read from the .plr and the injury rating (+0xDF8)
// stay, so they stay here too.
//
// A zero count over real minutes makes a zero rate, so no rating stand-in fills
// it back in. That needs at least one minute. FGP is the stand-in for D60 and
// D64, so it goes too.
func withoutRates(p bundle.Player) bundle.Player {
	p.D60, p.D64, p.D68, p.D80 = 0, 0, 0, 0
	p.D70, p.D78, p.D90, p.DB0, p.DB8 = 0, 0, 0, 0, 0
	p.DC0, p.DD0, p.DD8, p.DE0, p.DE8, p.DF0 = 0, 0, 0, 0, 0, 0
	p.DefAST48, p.NonMatchedTerm, p.Stamina = 0, 0, 0
	p.Composites = true

	p.RealLifeFGA, p.RealLife3GA, p.RealLifeFTA = 0, 0, 0
	p.RealLifeORB, p.RealLifeSTL, p.RealLifeTVR = 0, 0, 0
	p.RealLifeMIN = max(p.RealLifeMIN, 1)
	p.FGP = 0
	return p
}

// rosterOrderPicks ports the refill that closes the sweep (0x4e0328 to
// 0x4e0496): the first five named players in record order who are short of six
// fouls, one per slot. It reads no injury, depth or energy, and draws nothing.
// A slot with nobody left stays 0. A bundle without real record numbers uses the
// game roster instead of the records.
func (t *teamState) rosterOrderPicks() [5]int {
	var picks [5]int
	n := 0
	pool := t.refillPool
	if len(pool) == 0 {
		pool = t.roster
	}
	for _, p := range pool {
		if n == len(picks) {
			break
		}
		if p.Name == "" || t.fouls[p.PID] >= subSweepFoulOut {
			continue
		}
		picks[n] = p.PID
		n++
	}
	return picks
}

// benchScan ports the first two passes of the sweep's bench scan (0x4dfcf6 to
// 0x4dffa5), which fills a slot no ladder candidate could take. It draws
// nothing. The first pass takes the last player in roster order who is on the
// slot's ladder, not picked yet, and short of six fouls. The second drops the
// ladder test. It returns 0 when neither finds anyone. benchRefill ports the
// third pass, which then refills all five slots (decompile 95583-95632).
//
// A player hurt for more than benchScanMaxInjury games is passed over (the
// +0x138 compare at 0x4dfdf9 and 0x4dff28). A lighter injury leaves him
// eligible, so a thin bench can send a hurt player back in.
func (t *teamState) benchScan(picks [5]int, rec *[ladderEntries]ladderEntry) int {
	onLadder := map[int]bool{}
	for _, e := range rec {
		onLadder[e.Cand] = true
	}
	taken := map[int]bool{}
	for _, pid := range picks {
		taken[pid] = true
	}
	ladderPick, anyPick := 0, 0
	for _, p := range t.roster {
		if p.Name == "" || taken[p.PID] || t.fouls[p.PID] >= subSweepFoulOut || t.injuredGames[p.PID] > benchScanMaxInjury {
			continue
		}
		anyPick = p.PID
		if onLadder[p.PID] {
			ladderPick = p.PID
		}
	}
	if ladderPick != 0 {
		return ladderPick
	}
	return anyPick
}

// benchRefill ports the third pass of the sweep's bench scan (0x4dffcd to
// 0x4e014c, decompile 95583-95632). It runs after the first two passes left a
// slot of picks with nobody, and it picks all five slots again. It draws nothing.
//
// Each slot takes the last named player in roster order who is not taken yet.
// The players in picks stay taken, so the pass looks past them. A slot with no
// player left repeats the player before it, because JSB never clears that
// variable between slots. It starts at slot 5's pick from the first two passes.
//
// The pass keeps the foul and injury limits only when the team has five named
// players who pass both. JSB recounts them for each empty slot and zeroes the
// count for each filled one, so the count that reaches the test is slot 5's, and
// it is 0 unless the sweep left slot 5 empty (lastEmpty). short is true when the
// limits were dropped or a slot stayed at 0. Either one makes the closing refill
// replace both lineups.
func (t *teamState) benchRefill(picks [5]int, lastEmpty bool) (refilled [5]int, short bool) {
	fit := func(pid int) bool {
		return t.fouls[pid] < subSweepFoulOut && t.injuredGames[pid] <= benchScanMaxInjury
	}
	taken := map[int]bool{}
	for _, pid := range picks {
		taken[pid] = true
	}
	healthy, cand := 0, 0
	if lastEmpty {
		cand = picks[4]
		for _, p := range t.roster {
			if p.Name != "" && fit(p.PID) {
				healthy++
			}
		}
	}
	limits := healthy >= len(picks)
	short = !limits
	for slot := range refilled {
		for _, p := range t.roster {
			if p.Name == "" || taken[p.PID] || (limits && !fit(p.PID)) {
				continue
			}
			cand = p.PID
		}
		refilled[slot] = cand
		taken[cand] = true
		short = short || cand == 0
	}
	return refilled, short
}

// swapPicks runs the position swap on one team's picks. A team with an empty
// slot keeps its picks.
func (t *teamState) swapPicks(picks [5]int) [5]int {
	var ps [5]bundle.Player
	for i, pid := range picks {
		p, ok := t.playerByPID[pid]
		if pid == 0 || !ok {
			return picks
		}
		ps[i] = p
	}
	sweepPositionSwap(&ps)
	for i := range ps {
		picks[i] = ps[i].PID
	}
	return picks
}

// fillMovedSlots gives each slot that has no pick, and whose player moved to
// another slot, a player now on the floor whom no slot holds. Without it the
// moved player would stand in two slots.
func (t *teamState) fillMovedSlots(picks [5]int) [5]int {
	picked := make(map[int]bool, 5)
	for _, pid := range picks {
		picked[pid] = true
	}
	var moved []int
	held := make(map[int]bool, 5)
	for _, p := range t.players {
		switch pick := picks[p.slot-1]; {
		case pick != 0:
			held[pick] = true
		case picked[p.PID]:
			moved = append(moved, p.slot)
		default:
			held[p.PID] = true
		}
	}
	for _, slot := range moved {
		for _, p := range t.players {
			if !held[p.PID] && !picked[p.PID] {
				held[p.PID] = true
				picks[slot-1] = p.PID
				break
			}
		}
	}
	return picks
}

// applySweepPicks puts each slot's pick on the floor. A pick of 0 keeps the
// slot's current player. A substitution emits the player leaving, then the
// player coming in.
func (t *teamState) applySweepPicks(picks [5]int, period, clock int, emit func(result.Event)) {
	picks = t.fillMovedSlots(picks)
	cur := make(map[int]onCourt, len(t.players))
	for _, p := range t.players {
		cur[p.slot] = p
	}
	next := make([]onCourt, 0, 5)
	for s := 1; s <= 5; s++ {
		old, had := cur[s]
		pid := picks[s-1]
		p, ok := t.playerByPID[pid]
		if pid == 0 || !ok || (had && old.PID == pid) {
			if had {
				next = append(next, old)
			}
			continue
		}
		in := onCourt{Player: p, slot: s}
		t.refreshOnCourt(&in)
		if had {
			emit(result.Event{Kind: result.EventSubstitution, Period: period, Clock: clock, TeamID: t.teamID, PlayerID: old.PID})
		}
		emit(result.Event{Kind: result.EventSubstitution, Period: period, Clock: clock, TeamID: t.teamID, PlayerID: in.PID})
		next = append(next, in)
	}
	t.players = next
	t.sweeps++
}
