package sim

import (
	"encoding/json"
	"reflect"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
	"github.com/a-jay85/IBL5/engine/internal/result"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// pl0045GameStarts counts the records that open a game.
func pl0045GameStarts(recs []pl0045Record) int {
	n := 0
	for _, rec := range recs {
		if rec.gameStart {
			n++
		}
	}
	return n
}

// Store sites in the capture, one for each way the routine writes an energy.
const (
	pl0045FloorStore = 5080240
	pl0045BenchStore = 5080254
	pl0045CapStore   = 5080269
)

// pl0045Write is one energy store: the player's place in the game list, their
// league record and PID, whether they were on the floor, and the energy before
// and after.
type pl0045Write struct {
	site, place, record, pid, side, onCourt int
	before, after, ceiling                  float64
}

func (w *pl0045Write) UnmarshalJSON(b []byte) error {
	var addr float64
	return pl0045Row(b, &w.site, &addr, &w.place, &w.record, &w.pid, &w.side, &w.onCourt, &w.before, &w.after, &w.ceiling)
}

// pl0045Cmp is one cap check: the list place, the energy read, the benched
// player's ceiling and the benched player's own record.
type pl0045Cmp struct {
	place         int
	read, ceiling float64
	record        int
}

func (c *pl0045Cmp) UnmarshalJSON(b []byte) error {
	return pl0045Row(b, &c.place, &c.read, &c.ceiling, &c.record)
}

// pl0045Between is one player whose energy the halftime restore changed.
type pl0045Between struct {
	place, record, pid int
	before, ceiling    float64
}

func (r *pl0045Between) UnmarshalJSON(b []byte) error {
	return pl0045Row(b, &r.place, &r.record, &r.pid, &r.before, &r.ceiling)
}

// pl0045Row decodes a JSON array of exactly len(dst) values.
func pl0045Row(b []byte, dst ...any) error {
	var raw []json.RawMessage
	if err := json.Unmarshal(b, &raw); err != nil {
		return err
	}
	if len(raw) != len(dst) {
		return &json.UnmarshalTypeError{Value: string(b), Type: reflect.TypeOf(dst)}
	}
	for i := range raw {
		if err := json.Unmarshal(raw[i], dst[i]); err != nil {
			return err
		}
	}
	return nil
}

type pl0045Record struct {
	period, clock, lastSettle int
	writes                    []pl0045Write
	cmps                      []pl0045Cmp
	between                   []pl0045Between
	gameStart                 bool
}

// loadPl0045 decodes every record and fails when a field the test reads is
// missing.
func loadPl0045(t *testing.T) []pl0045Record {
	t.Helper()
	c := jsbtrace.MustLoad(t, "pl-0045.jsonl")
	recs := make([]pl0045Record, len(c.Records))
	for i, rec := range c.Records {
		var in struct {
			Period     *int `json:"period"`
			Clock      *int `json:"clock"`
			LastSettle *int `json:"last_settle"`
		}
		var out struct {
			Writes   []pl0045Write     `json:"writes"`
			Cmps     []pl0045Cmp       `json:"cmps"`
			Between  []pl0045Between   `json:"between"`
			Mismatch []json.RawMessage `json:"mismatch"`
			Resets   []json.RawMessage `json:"resets"`
		}
		if err := json.Unmarshal(rec.In, &in); err != nil {
			t.Fatalf("record %d: decode in: %v", i, err)
		}
		if err := json.Unmarshal(rec.Out, &out); err != nil {
			t.Fatalf("record %d: decode out: %v", i, err)
		}
		if in.Period == nil || in.Clock == nil || in.LastSettle == nil || len(out.Writes) == 0 || len(out.Cmps) == 0 ||
			out.Between == nil || out.Mismatch == nil || out.Resets == nil {
			t.Fatalf("record %d: a field the test reads is missing: in %s, out %s", i, rec.In, rec.Out)
		}
		if len(out.Mismatch) != 0 {
			t.Fatalf("record %d: the capture flags its own mismatch: %s", i, rec.Out)
		}
		recs[i] = pl0045Record{
			period: *in.Period, clock: *in.Clock, lastSettle: *in.LastSettle,
			writes: out.Writes, cmps: out.Cmps, between: out.Between, gameStart: len(out.Resets) != 0,
		}
	}
	return recs
}

// team builds one side's team from a record's stores. The capture lists every
// player of both teams in each record, in list order.
func (rec pl0045Record) team(t *testing.T, i, side int) *teamState {
	t.Helper()
	var players []bundle.Player
	for _, w := range rec.writes {
		if w.side != side || w.site == pl0045CapStore {
			continue
		}
		players = append(players, bundle.Player{
			PID: w.pid, TeamID: (w.record-1)/franchiseRecords + 1, Ordinal: w.record,
			Stamina: int(w.ceiling), DCCanPlayInGame: 1,
		})
	}
	if len(players) < 5 {
		t.Fatalf("record %d: side %d lists %d players", i, side, len(players))
	}
	return newTeamState(players, players[0].TeamID, side == 2)
}

// TestTracePinnedPl0045Settle replays every energy settle in the capture
// through gameState.updateEnergy, the call the live game makes. Each game
// starts through startGame and passes halftime through restoreFull. Energies
// and league records carry from one settle to the next and from one game to the
// next, so every energy before and after a settle, and every value a cap check
// reads, comes out of the engine and must equal the capture's exactly.
func TestTracePinnedPl0045Settle(t *testing.T) {
	pl0045Replay(t, func(r *EnergyRecords) *EnergyRecords { return r })
}

// TestTracePinnedPl0045RecordsJSON replays the capture as if each game ran in
// its own process: before every tip-off it writes the league records out as
// JSON and reads them back into a fresh value. cmd/jsbreplay hands one day's
// records to the next this way. The cap checks must still read JSB's energies.
func TestTracePinnedPl0045RecordsJSON(t *testing.T) {
	pl0045Replay(t, func(r *EnergyRecords) *EnergyRecords {
		data, err := json.Marshal(r)
		if err != nil {
			t.Fatal(err)
		}
		fresh := &EnergyRecords{capTrace: r.capTrace}
		if err := json.Unmarshal(data, fresh); err != nil {
			t.Fatal(err)
		}
		return fresh
	})
}

// pl0045Replay is the replay both tests above run. handOff returns the records
// each game starts from, given the ones the game before left.
func pl0045Replay(t *testing.T, handOff func(*EnergyRecords) *EnergyRecords) {
	t.Helper()
	recs := loadPl0045(t)
	var cmps []pl0045Cmp
	records := &EnergyRecords{capTrace: func(record int, read, ceiling float64) {
		cmps = append(cmps, pl0045Cmp{place: record, read: read, ceiling: ceiling})
	}}
	var gs *gameState
	wantGames := pl0045GameStarts(recs)
	// Games after the one a franchise 2 team plays read energies that team left
	// behind.
	games, floor, bench, capped, raised, carried, restored := 0, 0, 0, 0, 0, 0, 0
	for i, rec := range recs {
		if rec.gameStart {
			games++
			records = handOff(records)
			gs = &gameState{sweepTeams: [2]*teamState{rec.team(t, i, 1), rec.team(t, i, 2)}}
			for _, tm := range gs.sweepTeams {
				tm.startGame(records)
			}
		}
		if gs == nil {
			t.Fatalf("record %d: no game has started", i)
		}

		if len(rec.between) != 0 {
			pl0045CheckRestore(t, i, rec, gs)
			restored++
			for _, tm := range gs.sweepTeams {
				tm.restoreFull()
			}
		}

		if gs.energyElapsed != rec.lastSettle {
			t.Fatalf("record %d: last settle at %d seconds, capture %d", i, gs.energyElapsed, rec.lastSettle)
		}
		dt := float64(gameElapsedSeconds(rec.period, rec.clock) - rec.lastSettle)

		// The energies going in, and who is on the floor.
		want := make(map[int]float64) // PID to energy after the settle
		for _, tm := range gs.sweepTeams {
			tm.players = nil
		}
		for _, w := range rec.writes {
			tm := gs.sweepTeams[w.side-1]
			p, ok := tm.playerByPID[w.pid]
			if !ok || p.Ordinal != w.record || float64(p.Stamina) != w.ceiling {
				t.Fatalf("record %d: player %d is not the one the game started with: %+v", i, w.pid, w)
			}
			want[w.pid] = w.after
			switch w.site {
			case pl0045FloorStore:
				floor++
				tm.players = append(tm.players, onCourt{Player: p})
				if w.onCourt != 1 || w.after != w.before-dt {
					t.Fatalf("record %d: floor store %+v over %v seconds", i, w, dt)
				}
			case pl0045BenchStore:
				bench++
				if w.onCourt != 0 || w.after != w.before+recoveryMultiple*dt {
					t.Fatalf("record %d: bench store %+v over %v seconds", i, w, dt)
				}
			case pl0045CapStore:
				capped++
				if w.before < w.after {
					raised++
				}
				continue // its before is the recovered value the bench store wrote
			default:
				t.Fatalf("record %d: unknown store site %d", i, w.site)
			}
			if got := tm.energy[w.pid]; got != w.before {
				t.Fatalf("record %d: player %d energy before the settle = %v, capture %v", i, w.pid, got, w.before)
			}
		}
		players := 0
		for side, tm := range gs.sweepTeams {
			if len(tm.players) != 5 {
				t.Fatalf("record %d: side %d has %d players on the floor", i, side+1, len(tm.players))
			}
			players += len(tm.roster)
		}
		if len(want) != players {
			t.Fatalf("record %d: the capture stores %d players, the game lists %d", i, len(want), players)
		}

		cmps = cmps[:0]
		gs.updateEnergy(rec.period, rec.clock)

		for _, w := range rec.writes {
			tm := gs.sweepTeams[w.side-1]
			if got := tm.energy[w.pid]; got != want[w.pid] {
				t.Errorf("record %d: player %d energy after the settle = %v, capture %v", i, w.pid, got, want[w.pid])
			}
		}
		if len(cmps) != len(rec.cmps) {
			t.Fatalf("record %d: %d cap checks, capture %d", i, len(cmps), len(rec.cmps))
		}
		for k, got := range cmps {
			c := rec.cmps[k]
			if got.place != c.place || got.read != c.read || got.ceiling != c.ceiling {
				t.Errorf("record %d: cap check %d reads record %d: %v against %v; capture record %d: %v against %v",
					i, k, got.place, got.read, got.ceiling, c.place, c.read, c.ceiling)
			}
			tm, at := gs.sweepTeams[0], c.place-1
			if c.place > franchiseRecords {
				tm, at = gs.sweepTeams[1], c.place-franchiseRecords-1
			}
			if tm.roster[at].Ordinal != c.record {
				t.Errorf("record %d: list place %d holds record %d, capture %d", i, c.place, tm.roster[at].Ordinal, c.record)
			}
			if c.read != 0 {
				carried++
			}
		}
	}
	if wantGames == 0 || games != wantGames || restored != wantGames {
		t.Errorf("%d games and %d halftimes, capture opens %d games; want that many of each", games, restored, wantGames)
	}
	for name, n := range map[string]int{"floor": floor, "bench": bench, "capped": capped, "raised to the ceiling": raised, "live read": carried} {
		if n == 0 {
			t.Errorf("the capture never shows the %s case", name)
		}
	}
	t.Logf("%d settles, %d games: %d floor and %d bench stores, %d capped (%d raised), %d cap checks read a live energy",
		len(recs), games, floor, bench, capped, raised, carried)
}

// pl0045CheckRestore checks the players the halftime restore is about to
// change: exactly those whose energy differs from their ceiling.
func pl0045CheckRestore(t *testing.T, i int, rec pl0045Record, gs *gameState) {
	t.Helper()
	listed := make(map[int]bool)
	for _, r := range rec.between {
		listed[r.pid] = true
		tm := gs.sweepTeams[(r.place-1)/franchiseRecords]
		p := tm.playerByPID[r.pid]
		if p.Ordinal != r.record || float64(p.Stamina) != r.ceiling || tm.energy[r.pid] != r.before {
			t.Errorf("record %d: player %d at halftime: record %d, energy %v, ceiling %d; capture %+v",
				i, r.pid, p.Ordinal, tm.energy[r.pid], p.Stamina, r)
		}
	}
	for _, tm := range gs.sweepTeams {
		for _, p := range tm.roster {
			if moved := tm.energy[p.PID] != float64(p.Stamina); moved != listed[p.PID] {
				t.Errorf("record %d: player %d energy %v against ceiling %d, but the capture lists them as restored: %v",
					i, p.PID, tm.energy[p.PID], p.Stamina, listed[p.PID])
			}
		}
	}
}

// pl0045LiveBundle is the rotation fixture with league record numbers and deep
// benches, so a game has benched players for the cap to act on. Team 7 visits
// team 3. Franchise 1 and 2 are elsewhere.
func pl0045LiveBundle() bundle.Bundle {
	b := rotationBundle()
	next := map[int]int{}
	for i := range b.Players {
		p := &b.Players[i]
		p.Ordinal = (p.TeamID-1)*franchiseRecords + next[p.TeamID] + 1
		next[p.TeamID]++
	}
	return b
}

// TestTracePinnedPl0045LiveGame checks the live game runs the settle the
// capture pins: at tip-off it ties both teams to the run's records, and its last
// act is a settle at the end of the final period. Records left above every
// ceiling cap the whole bench at that settle. Records left at 0 cap nobody.
func TestTracePinnedPl0045LiveGame(t *testing.T) {
	b := pl0045LiveBundle()
	for _, left := range []float64{0, 1e6} {
		checks := 0
		records := &EnergyRecords{capTrace: func(int, float64, float64) { checks++ }}
		for n := 1; n <= energyRecordLast; n++ {
			records.set(n, left)
		}
		gr, _, visitor, home := simGameWith(b, b.Schedule[0], rng.New(7), Options{EnergyRecords: records})

		periods := 0
		for _, ev := range gr.Events {
			if ev.Kind == result.EventPeriodBoundary {
				periods++
			}
		}
		if floor := (periods + 2) * (len(visitor.roster) + len(home.roster) - 10); checks < floor {
			t.Errorf("records at %v: %d cap checks, want at least %d", left, checks, floor)
		}
		over := 0
		for _, tm := range []*teamState{visitor, home} {
			onFloor := map[int]bool{}
			for _, oc := range tm.players {
				onFloor[oc.PID] = true
			}
			for _, p := range tm.roster {
				if onFloor[p.PID] {
					continue
				}
				switch e := tm.energy[p.PID]; {
				case left > 0 && e != float64(p.Stamina):
					t.Errorf("records at %v: benched player %d ends at energy %v, want their ceiling %d", left, p.PID, e, p.Stamina)
				case e > float64(p.Stamina):
					over++
				}
			}
		}
		if left == 0 && over == 0 {
			t.Error("records at 0: no benched player ends above their ceiling")
		}
	}
}

// TestTracePinnedPl0045RecordsCarry checks the records outlive a game. A run of
// two games shares them: team 2 plays the first, and the second, between two
// other teams, reads what team 2 left.
func TestTracePinnedPl0045RecordsCarry(t *testing.T) {
	b := pl0045LiveBundle()
	for _, p := range b.Players[:len(b.Players)/2] { // team 7's players again, as team 2
		p.PID += 1000
		p.Ordinal += (2 - p.TeamID) * franchiseRecords
		p.TeamID = 2
		b.Players = append(b.Players, p)
	}
	second := b.Schedule[0]
	first := second
	first.VisitorTeamID = 2
	b.Schedule = []bundle.Game{first, second}

	var high float64
	records := &EnergyRecords{capTrace: func(record int, read, _ float64) {
		if record > franchiseRecords && read > high {
			high = read
		}
	}}
	opts := Options{EnergyRecords: records}
	r := rng.New(7)
	_, _, left, _ := simGameWith(b, first, r, opts)
	for _, p := range left.roster {
		if got := records.energy[p.Ordinal]; got != left.energy[p.PID] {
			t.Errorf("record %d = %v after team 2's game, want player %d's energy %v", p.Ordinal, got, p.PID, left.energy[p.PID])
		}
	}
	kept := records.energy
	high = 0
	simGameWith(b, second, r, opts)
	if records.energy != kept {
		t.Error("a game between two other teams changed team 1 or 2's records")
	}
	if high <= 0 {
		t.Error("the second game's cap checks never read what team 2 left")
	}

	// SimulateWith shares one set of records over its whole schedule.
	carried := false
	opts.EnergyRecords = &EnergyRecords{capTrace: func(record int, read, _ float64) {
		carried = carried || (record > franchiseRecords && read > 0)
	}}
	if _, err := SimulateWith(bundle.Bundle{Teams: b.Teams, Players: b.Players, Schedule: b.Schedule}, 7, opts); err != nil {
		t.Fatal(err)
	}
	if !carried {
		t.Error("SimulateWith: no cap check read a carried energy")
	}

	// Team 2's next game clears the old values before it seeds new ones.
	records.set(60, 999)
	simGameWith(b, first, r, opts)
	tm := newTeamState(b.Players, 2, false)
	tm.startGame(records)
	if got := records.energy[60]; got != 0 {
		t.Errorf("record 60 = %v after team 2 starts a game, want 0", got)
	}
}

// TestTracePinnedPl0045ListPlace covers the bounds of the 60-place list: the
// home team starts at place 31, and a 31st roster player has no place and no cap.
func TestTracePinnedPl0045ListPlace(t *testing.T) {
	for _, c := range []struct {
		home    bool
		i, want int
	}{{false, 0, 1}, {false, 29, 30}, {true, 0, 31}, {true, 29, 60}, {false, 30, 0}, {true, 30, 0}} {
		tm := &teamState{isHome: c.home}
		if got := tm.listPlace(c.i); got != c.want {
			t.Errorf("listPlace(%d), home %v = %d, want %d", c.i, c.home, got, c.want)
		}
	}
	records := &EnergyRecords{}
	records.set(61, 100)
	records.set(0, 100)
	if records.capHit(0, 1) || records.capHit(61, 1) {
		t.Error("a place outside 1 to 60 caps a player")
	}
	var none *EnergyRecords
	none.set(1, 100)
	if none.capHit(1, 1) {
		t.Error("a team with no records caps a player")
	}
}

// TestTracePinnedPl0045TipOffFive checks who starts each captured game. Until
// the first substitution the floor holds the five players the pre-game ladder
// lists first at each slot. Capture pl-0007 logs that ladder for the same
// games in the same order, so seating its starters must give the five players
// pl-0045's first settle finds on each side's floor.
func TestTracePinnedPl0045TipOffFive(t *testing.T) {
	ladders := jsbtrace.MustLoad(t, "pl-0007.jsonl").Records
	game := 0
	recs := loadPl0045(t)
	for i, rec := range recs {
		if !rec.gameStart {
			continue
		}
		if game == len(ladders) {
			t.Fatalf("record %d opens game %d, and pl-0007 holds %d", i, game+1, len(ladders))
		}
		var out pl0007LadderOut
		if err := json.Unmarshal(ladders[game].Out, &out); err != nil {
			t.Fatalf("game %d: decode ladder: %v", game, err)
		}
		game++

		// pl-0007 names players by league record, so these teams do too.
		gs := &gameState{subLadder: &subLadder{}}
		floor := [2]map[int]bool{{}, {}}
		for side := 1; side <= 2; side++ {
			team := rec.team(t, i, side)
			players := make([]bundle.Player, len(team.roster))
			for k, p := range team.roster {
				players[k] = p
				players[k].PID = p.Ordinal
			}
			gs.sweepTeams[side-1] = newTeamState(players, players[0].TeamID, side == 2)
		}
		for _, w := range rec.writes {
			if w.site == pl0045FloorStore {
				floor[w.side-1][w.record] = true
			}
		}
		for _, l := range out.Ladder {
			gs.subLadder.at(l.Team, l.Slot)[ladderEntryStarter].Cand = int(l.Entries[0][0])
		}

		gs.seatLadderStarters()

		for side, tm := range gs.sweepTeams {
			got := map[int]bool{}
			for _, oc := range tm.players {
				got[oc.PID] = true
			}
			if len(got) != 5 || !reflect.DeepEqual(got, floor[side]) {
				t.Errorf("record %d: side %d tips off with records %v, capture %v", i, side+1, got, floor[side])
			}
		}
	}
	if want := pl0045GameStarts(recs); want == 0 || game != want {
		t.Errorf("%d tip-offs checked, capture opens %d games", game, want)
	}
}
