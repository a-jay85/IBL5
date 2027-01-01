package sim

import (
	"encoding/json"
	"fmt"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
)

// recoveryMultiple is how fast a benched player recovers energy relative to the
// rate an on-court player drains it: 3 energy per second on the bench against
// 1 per second on the floor.
const recoveryMultiple = 3

// Sizes of JSB's player record blocks. Each franchise owns 30 consecutive
// league records, and a game lists up to 30 players for each of its two teams.
const (
	franchiseRecords = 30
	energyRecordLast = 2 * franchiseRecords
)

// EnergyRecords holds the live energy of league player records 1 to 60, the
// players of franchises 1 and 2. JSB's bench-recovery cap reads these records
// by mistake (teamState.settlePlayer), in every game, whoever is playing. A
// record keeps its energy until its own team's next game starts, so one value
// must span every game of a run. The zero value is ready to use.
type EnergyRecords struct {
	energy [energyRecordLast + 1]float64 // indexed by record number; 0 unused

	// capTrace, when non-nil, receives every cap check: the record read, the
	// energy found there and the ceiling it is held against. Only package
	// tests set it.
	capTrace func(record int, read, ceiling float64)
}

// set stores the energy of one league record. A record outside 1 to 60 is
// never read, so it is not kept.
func (r *EnergyRecords) set(record int, energy float64) {
	if r != nil && record >= 1 && record <= energyRecordLast {
		r.energy[record] = energy
	}
}

// energyRecordsFormat tags the JSON form of EnergyRecords.
const energyRecordsFormat = "jsb-energy-records/1"

// energyRecordsJSON is the JSON form of EnergyRecords: one energy for each of
// records 1 to 60, in order.
type energyRecordsJSON struct {
	Format string    `json:"format"`
	Energy []float64 `json:"energy"`
}

// MarshalJSON writes the energies so a run that plays one day per process can
// hand them to the next day. Every energy reads back exactly.
func (r *EnergyRecords) MarshalJSON() ([]byte, error) {
	return json.Marshal(energyRecordsJSON{Format: energyRecordsFormat, Energy: r.energy[1:]})
}

// UnmarshalJSON replaces the energies with the ones MarshalJSON wrote. On an
// error it leaves them as they were.
func (r *EnergyRecords) UnmarshalJSON(data []byte) error {
	var in energyRecordsJSON
	if err := json.Unmarshal(data, &in); err != nil {
		return err
	}
	if in.Format != energyRecordsFormat {
		return fmt.Errorf("energy records format %q, want %q", in.Format, energyRecordsFormat)
	}
	if len(in.Energy) != energyRecordLast {
		return fmt.Errorf("%d energy records, want %d", len(in.Energy), energyRecordLast)
	}
	copy(r.energy[1:], in.Energy)
	return nil
}

// capHit reports whether the energy in a league record exceeds ceiling. With
// no records, or a record outside 1 to 60, there is nothing to exceed it.
func (r *EnergyRecords) capHit(record int, ceiling float64) bool {
	if r == nil || record < 1 || record > energyRecordLast {
		return false
	}
	if r.capTrace != nil {
		r.capTrace(record, r.energy[record], ceiling)
	}
	return r.energy[record] > ceiling
}

// seedTipOffEnergy gives each rostered player the tip-off energy of his season
// record, the one the settings pass has not cut. JSB stores that energy as the
// live energy (+0x24, asm 4d4837) and as the ceiling (+0xDFC), then its settings
// pass (FUN_004e4e90) lowers only the ceiling. A player with a costly setting so
// tips off above his own ceiling. Call it before startGame.
func (t *teamState) seedTipOffEnergy(season []bundle.Player) {
	for _, p := range season {
		if _, ok := t.energy[p.PID]; ok && p.TeamID == t.teamID {
			t.energy[p.PID] = float64(p.Stamina)
		}
	}
	for i := range t.players {
		t.refreshOnCourt(&t.players[i])
	}
}

// startGame ties the team to the run's energy records at game start. JSB
// clears all 30 records of each team in the game, then gives every player on
// the game roster their tip-off energy. Records of teams that are not playing
// keep what their last game left.
func (t *teamState) startGame(records *EnergyRecords) {
	t.records = records
	first := (t.teamID-1)*franchiseRecords + 1
	for n := first; n < first+franchiseRecords; n++ {
		records.set(n, 0)
	}
	for _, p := range t.roster {
		t.setEnergy(p, t.energy[p.PID])
	}
}

// setEnergy stores a player's energy, in the team's map and in the player's
// league record.
func (t *teamState) setEnergy(p bundle.Player, energy float64) {
	t.energy[p.PID] = energy
	t.records.set(p.Ordinal, energy)
}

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
// start of each substitution sweep and once more when the game ends, so
// between sweeps every player's energy holds still: the pl-0014 capture shows
// identical energies on consecutive steal rolls across a change of possession.
// The period-end sweep passes the next period's clock. After an ordinary last
// step that is the period's start, so a step that runs the clock below 0 charges
// no extra seconds. After a mid-trip roll it is lower, and the sweep charges the
// seconds the trip spent in the new period.
//
// The visitor settles first: JSB walks its 60-player list in order, and a cap
// check can read a record the same settle already changed.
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

// drainAndRecover applies `step` seconds of energy change and minutes to the
// team's roster, in list order. Every on-court player also accrues `step`
// seconds of playing time. On-court entries' live energy/fatigue are then
// refreshed.
//
// updateEnergy calls this for both teams at each sweep.
func (t *teamState) drainAndRecover(step int) {
	onCourt := make(map[int]bool, len(t.players))
	for i := range t.players {
		pid := t.players[i].PID
		onCourt[pid] = true
		if !t.undressed[pid] {
			t.minutes[pid] += float64(step)
		}
	}
	for i := range t.roster {
		t.settlePlayer(i, onCourt[t.roster[i].PID], step)
	}
	for i := range t.players {
		t.refreshOnCourt(&t.players[i])
	}
}

// settlePlayer applies `step` seconds to the player at index i of the roster.
// On the floor they lose `step` energy, unfloored, so energy may go negative.
// On the bench they gain `step × recoveryMultiple`.
//
// JSB means to cap bench recovery at the player's own tip-off energy, but it
// tests the wrong player. It uses the player's place in the game's 60-player
// list as a league record number, so place 1 to 30 (the visitor) tests a
// franchise 1 record and 31 to 60 (the home team) a franchise 2 record. When
// that record's energy is above the benched player's own tip-off energy, the
// player's energy becomes their tip-off energy, even from below. Otherwise
// recovery has no cap. TestTracePinnedPl0045Settle pins all of it.
func (t *teamState) settlePlayer(i int, onCourt bool, step int) {
	p := t.roster[i]
	if onCourt {
		t.setEnergy(p, t.energy[p.PID]-float64(step))
		return
	}
	t.setEnergy(p, t.energy[p.PID]+float64(step*recoveryMultiple))
	if ceiling := float64(p.Stamina); t.records.capHit(t.listPlace(i), ceiling) {
		t.setEnergy(p, ceiling)
	}
}

// listPlace returns the place, 1 to 60, of roster index i in JSB's game list:
// the visitor's roster from place 1 and the home team's from place 31. It
// returns 0 for a roster index past the 30 a team's half of the list holds.
func (t *teamState) listPlace(i int) int {
	if i >= franchiseRecords {
		return 0
	}
	if t.isHome {
		return franchiseRecords + i + 1
	}
	return i + 1
}

// restoreFull resets every eligible player to their tip-off energy (Stamina, +0xDFC) regardless
// of on/off court — the halftime full-energy restore, applied at the start of
// period 3.
func (t *teamState) restoreFull() {
	for _, p := range t.roster {
		t.setEnergy(p, float64(p.Stamina))
	}
	for i := range t.players {
		t.refreshOnCourt(&t.players[i])
	}
}
