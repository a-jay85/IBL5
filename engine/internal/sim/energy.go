package sim

// recoveryMultiple is how fast a benched player recovers energy relative to the
// rate an on-court player drains it. JSB's drain is linear seconds-on-court; the
// off-court recovery runs at 3× so a rotation player who sits a few possessions
// returns fresher than when they left (00_MASTER_REFERENCE.md energy model).
const recoveryMultiple = 3

// refreshOnCourt syncs an on-court entry's live energy/fatigue from the team's
// energy map. fatigue = fatigueFactor(energy); under the committed curve this is
// 1.0 for any energy ≥ 0 and clamps to 1.0 for negative energy too, so it is
// behaviorally inert today but correct the moment the curve is repaired.
func (t *teamState) refreshOnCourt(oc *onCourt) {
	e := int(t.energy[oc.PID])
	oc.energy = e
	oc.fatigue = fatigueFactor(e)
}

// updateEnergy settles energy and minutes up to (period, clock). It charges
// the elapsed seconds since the last settle to both teams through
// drainAndRecover and records the new settle time. JSB settles lazily, at the
// start of each substitution sweep, so between sweeps every player's energy
// holds still: the pl-0014 capture shows identical energies on consecutive
// steal rolls across a change of possession. The period-end sweep passes the
// next period's start, so a last step that runs the clock below 0 charges no
// extra seconds.
func (gs *gameState) updateEnergy(period, clock int) {
	elapsed := gameElapsedSeconds(period, clock)
	delta := elapsed - gs.energyElapsed
	for _, t := range gs.sweepTeams {
		if t != nil {
			t.drainAndRecover(delta)
		}
	}
	gs.energyElapsed = elapsed
}

// drainAndRecover applies `step` seconds of energy change and minutes.
// Every on-court player loses `step` energy (unfloored — energy may go negative)
// and accrues `step` seconds of playing time; every other eligible (bench)
// player recovers `step × recoveryMultiple` energy with no ceiling: JSB's pl-0014
// capture shows bench energy far above tip-off (idx 542 at 4072, tip-off 593).
// On-court entries' live energy/fatigue are then refreshed.
//
// updateEnergy calls this for both teams at each sweep.
func (t *teamState) drainAndRecover(step int) {
	onCourt := make(map[int]bool, len(t.players))
	for i := range t.players {
		pid := t.players[i].PID
		onCourt[pid] = true
		t.energy[pid] -= float64(step)
		t.minutes[pid] += float64(step)
	}
	for pid := range t.energy {
		if onCourt[pid] {
			continue
		}
		e := t.energy[pid] + float64(step*recoveryMultiple)
		t.energy[pid] = e
	}
	for i := range t.players {
		t.refreshOnCourt(&t.players[i])
	}
}

// restoreFull resets every eligible player to their tip-off energy (Stamina, +0xDFC) regardless
// of on/off court — the halftime full-energy restore, applied at the start of
// period 3.
func (t *teamState) restoreFull() {
	for pid := range t.energy {
		t.energy[pid] = float64(t.playerByPID[pid].Stamina)
	}
	for i := range t.players {
		t.refreshOnCourt(&t.players[i])
	}
}
