package sim

import (
	"math"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/result"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// twoTeams builds offense/defense states from richBundle (team 7 visitor, team 3
// home), each with five fully-rated starters.
func twoTeams() (*teamState, *teamState) {
	b := richBundle()
	return newTeamState(b.Players, 7, false), newTeamState(b.Players, 3, true)
}

// stealLineupPlayers builds a 5-starter player slice for team `teamID`, overriding
// every player's TVR (turnover rate stand-in) and STL (steal rate stand-in) so the
// steal split is controllable.
func stealLineupPlayers(teamID, tvr, stl int) []bundle.Player {
	var players []bundle.Player
	pid := teamID * 100
	for slot := slotPG; slot <= slotC; slot++ {
		pid++
		p := mkPlayer(pid, teamID, slot, 48)
		p.TVR = tvr
		p.STL = stl
		players = append(players, p)
	}
	return players
}

// stealLineups builds offense (team 7) and defense (team 3) 5-starter teams with a
// given offense TVR and defender STL. Returned via newTeamState so the live
// maps (injured, box) are initialized.
func stealLineups(offenseTVR, defenderSTL int) (*teamState, *teamState) {
	players := append(stealLineupPlayers(7, offenseTVR, 30), stealLineupPlayers(3, 40, defenderSTL)...)
	return newTeamState(players, 7, false), newTeamState(players, 3, true)
}

// turnoverPathTally runs `seeds` independent code-4 turnover paths (one fresh RNG
// per seed) and counts the steals and offensive fouls among them.
func turnoverPathTally(offenseTVR, defenderSTL int, seeds uint64) (steals, offFouls int) {
	for s := uint64(1); s <= seeds; s++ {
		off, def := stealLineups(offenseTVR, defenderSTL)
		gs := &gameState{rng: rng.New(s), period: 1, clock: 500}
		if gs.resolveTurnoverPath(off, def, off.players[0], outcomeTurnover) {
			steals++
		}
		if off.teamFouls > 0 {
			offFouls++
		}
	}
	return steals, offFouls
}

// The steal split is the defense's steal pool against the offense's turnover
// pool (FUN_004e2fc0): a higher-STL defense steals more of the turnovers, and a
// more turnover-prone offense (a bigger roll range) loses fewer of them to steals.
func TestResolveTurnoverPath_StealSplitOrientation(t *testing.T) {
	hiSTL, _ := turnoverPathTally(40, 60, 4000)
	loSTL, _ := turnoverPathTally(40, 10, 4000)
	if hiSTL <= loSTL {
		t.Errorf("STL=60 defense steals %d, STL=10 steals %d; want more steals from the higher-STL defense", hiSTL, loSTL)
	}
	loTVR, _ := turnoverPathTally(20, 30, 4000)
	hiTVR, _ := turnoverPathTally(80, 30, 4000)
	if hiTVR >= loTVR {
		t.Errorf("TVR=80 offense lost %d steals, TVR=20 lost %d; want fewer steals against the bigger turnover pool", hiTVR, loTVR)
	}
}

// stealPool caps at defQualityCapMultiplier·defQualityCapTeamMult·stealCapLeagueSTL48.
func TestStealPool_CappedAtDefQualityCeiling(t *testing.T) {
	_, def := stealLineups(40, 99)
	for i := range def.players {
		setRealSTL(&def.players[i], 1, 100) // 4400 per 44: far past the cap
		def.players[i].fatigue = 1
	}
	want := stealCap(stealCapParam)
	if got := stealPool(def); got != want {
		t.Errorf("stealPool = %v, want the cap %v", got, want)
	}
}

// Over the cap, stealPool returns the cap built from the live league STL/48,
// 2.043037974683544 (the pl-0014 capture's value). The literal pins it so a
// revert to leagueSTL48 (1.834) or to the rounded 2.043 fails.
func TestStealPool_CapUsesLiveLeagueSTL48(t *testing.T) {
	def := realSTLDefense(5000, 5000, 5000, 5000, 5000)
	want := defQualityCapMultiplier * defQualityCapTeamMult * 2.043037974683544
	if got := stealPool(def); math.Abs(got-want) > 1e-12 {
		t.Errorf("stealPool = %v, want the 2.043037974683544 cap %v", got, want)
	}
}

// Below the cap, stealPool returns the raw summed terms.
func TestStealPool_BelowCapReturnsSum(t *testing.T) {
	def := realSTLDefense(10, 20, 30)
	want := stealTerm(def.players[0]) + stealTerm(def.players[1]) + stealTerm(def.players[2])
	if got := stealPool(def); math.Abs(got-want) > 1e-12 {
		t.Errorf("stealPool = %v, want the raw sum %v", got, want)
	}
}

// turnoverPool weights each offensive player's tovRate by (2.0 − fatigue) on
// live energy, with no 1.0 cap and no floor at 0 energy: 1500 energy weighs
// 0.5, -300 weighs 1.1, and 3600 weighs -0.2.
func TestTurnoverPool_FatigueWeighting(t *testing.T) {
	cases := []struct {
		energy int
		weight float64
	}{{1500, 0.5}, {-300, 1.1}, {3600, -0.2}}
	for _, c := range cases {
		off, _ := stealLineups(40, 30)
		var want float64
		for i := range off.players {
			off.players[i].energy = c.energy
			want += c.weight * tovRate(off.players[i])
		}
		if got := turnoverPool(off); math.Abs(got-want) > 1e-12 {
			t.Errorf("energy %d: turnoverPool = %v, want %v", c.energy, got, want)
		}
	}
}

// --- on a steal, the defender is credited STL and the ball handler keeps TOV ---

// On a steal resolveTurnoverPath emits EventTurnover (ball handler, → GameTOV)
// AND EventSteal (DefenderID = stealer, → the stealer's GameSTL). aggregateBoxes
// derives the box counters from those events; the helper writes no box rows.
func TestStealTurnover_CreditsDefenderVictimKeepsTOV(t *testing.T) {
	for seed := uint64(1); seed < 200; seed++ {
		offense, defense := stealLineups(10, 45)
		victim := offense.players[0]
		gs := &gameState{rng: rng.New(seed), period: 1, clock: 500}
		if !gs.resolveTurnoverPath(offense, defense, victim, outcomeTurnover) {
			continue
		}

		var tos, steals, fouls []result.Event
		for _, e := range gs.events {
			switch e.Kind {
			case result.EventTurnover:
				tos = append(tos, e)
			case result.EventSteal:
				steals = append(steals, e)
			case result.EventFoul:
				fouls = append(fouls, e)
			}
		}
		if len(tos) != 1 || len(steals) != 1 || len(fouls) != 0 {
			t.Fatalf("expected 1 turnover + 1 steal + 0 fouls, got %d / %d / %d", len(tos), len(steals), len(fouls))
		}
		if tos[0].PlayerID != victim.PID || tos[0].TeamID != offense.teamID {
			t.Errorf("turnover PlayerID/TeamID = %d/%d, want victim %d / offense %d",
				tos[0].PlayerID, tos[0].TeamID, victim.PID, offense.teamID)
		}
		st := steals[0]
		if st.PlayerID != victim.PID {
			t.Errorf("steal PlayerID = %d, want victim %d", st.PlayerID, victim.PID)
		}
		if defense.box(st.DefenderID) == nil {
			t.Fatalf("DefenderID %d is not on the defending team", st.DefenderID)
		}
		if defense.box(st.DefenderID).GameSTL != 0 {
			t.Error("resolveTurnoverPath must not write GameSTL (box is event-derived)")
		}
		return
	}
	t.Fatal("no seed in range produced a steal")
}

// An offensive foul (10% of code-4 turnovers, 0x4da7a0) charges the ball handler
// a turnover and a personal foul tagged FoulSiteOffensiveTurnover, adds one to the
// offense's team fouls and the handler's foul tally, shoots no free throws, and
// never credits a steal.
func TestResolveTurnoverPath_OffensiveFoul(t *testing.T) {
	for seed := uint64(1); seed < 400; seed++ {
		offense, defense := stealLineups(40, 30)
		bh := offense.players[0]
		gs := &gameState{rng: rng.New(seed), period: 1, clock: 500}
		steal := gs.resolveTurnoverPath(offense, defense, bh, outcomeTurnover)
		if offense.teamFouls == 0 {
			continue
		}
		if steal {
			t.Fatal("an offensive foul must not end in a steal")
		}
		if offense.teamFouls != 1 || offense.fouls[bh.PID] != 1 || defense.teamFouls != 0 {
			t.Errorf("team fouls off/def = %d/%d, handler fouls = %d; want 1/0/1",
				offense.teamFouls, defense.teamFouls, offense.fouls[bh.PID])
		}
		var tos, fouls, fts, steals int
		for _, e := range gs.events {
			switch e.Kind {
			case result.EventTurnover:
				tos++
			case result.EventFoul:
				fouls++
				if e.PlayerID != bh.PID || e.TeamID != offense.teamID || e.FoulSite != result.FoulSiteOffensiveTurnover {
					t.Errorf("foul event = player %d team %d site %v; want handler %d, offense %d, offensive-turnover",
						e.PlayerID, e.TeamID, e.FoulSite, bh.PID, offense.teamID)
				}
			case result.EventFreeThrow:
				fts++
			case result.EventSteal:
				steals++
			}
		}
		if tos != 1 || fouls != 1 || fts != 0 || steals != 0 {
			t.Errorf("events: %d turnovers, %d fouls, %d FT, %d steals; want 1, 1, 0, 0", tos, fouls, fts, steals)
		}
		return
	}
	t.Fatal("no seed in range produced an offensive foul")
}

// --- the stealer pick reuses the steal roll (FUN_004e2fc0) ---

// setRealSTL gives p real career steals over min minutes and the matching DD0
// the steal roll reads. The fixture has no Confidence projection (f = 1), so
// DD0 equals stlRate's raw STL/MIN×44.
func setRealSTL(p *onCourt, min, stl int) {
	p.RealLifeMIN = min
	p.RealLifeSTL = stl
	p.DD0 = stlRate(*p)
}

// setRealTOV gives p real career turnovers over min minutes and the matching
// DD8 the steal roll reads, with no Confidence projection.
func setRealTOV(p *onCourt, min, tov int) {
	p.RealLifeMIN = min
	p.RealLifeTVR = tov
	p.DD8 = tovRate(*p)
}

// realSTLDefense builds a defense whose players carry real career steals, so each
// steal-roll rate is exact (steals per minute × 44) and a zero gives a
// zero-width bin.
func realSTLDefense(stls ...int) *teamState {
	_, def := stealLineups(40, 30)
	def.players = def.players[:len(stls)]
	for i, stl := range stls {
		setRealSTL(&def.players[i], 1000, stl)
		def.players[i].fatigue = 1
	}
	return def
}

// stealTerm is one defender's bin width, stealRollSTL × fatigue.
func stealTerm(d onCourt) float64 { return stealRollSTL(d) * d.fatigue }

// A roll exactly on a bin's upper edge credits that slot; a roll just above it
// credits the next slot.
func TestPickStealerFromRoll_BinsBySlot(t *testing.T) {
	def := realSTLDefense(10, 20, 30)
	if stealTermSum(def) > stealPool(def) {
		t.Fatalf("fixture terms %v pass the cap %v; want an uncapped defense", stealTermSum(def), stealPool(def))
	}
	e1 := stealTerm(def.players[0])
	e2 := e1 + stealTerm(def.players[1])
	e3 := e2 + stealTerm(def.players[2])
	cases := []struct {
		roll float64
		want int
	}{
		{e1, 0},
		{e1 + 1e-9, 1},
		{(e2 + e3) / 2, 2},
	}
	for _, c := range cases {
		got, ok := pickStealerFromRoll(def, c.roll)
		if !ok || got.PID != def.players[c.want].PID {
			t.Errorf("roll %v: got PID %d ok=%v, want slot %d PID %d ok=true",
				c.roll, got.PID, ok, c.want, def.players[c.want].PID)
		}
	}
}

// A zero-width first bin is never credited: roll 0 matches nothing, and a tiny
// positive roll lands in slot 1.
func TestPickStealerFromRoll_ZeroTermNeverCredited(t *testing.T) {
	def := realSTLDefense(0, 20)
	if got, ok := pickStealerFromRoll(def, 0); ok {
		t.Errorf("roll 0 credited PID %d; want no bin to match", got.PID)
	}
	got, ok := pickStealerFromRoll(def, 1e-9)
	if !ok || got.PID != def.players[1].PID {
		t.Errorf("roll 1e-9: got PID %d ok=%v, want slot 1 PID %d ok=true", got.PID, ok, def.players[1].PID)
	}
}

// A roll no bin holds, above the pool or below zero, falls back to the first
// defender with false.
func TestPickStealerFromRoll_NoBinFallsBackToFirstSlot(t *testing.T) {
	def := realSTLDefense(10, 20)
	for _, roll := range []float64{stealTermSum(def) + 1, -0.5} {
		got, ok := pickStealerFromRoll(def, roll)
		if ok {
			t.Errorf("roll %v: ok should be false when no bin holds the roll", roll)
		}
		if got.PID != def.players[0].PID {
			t.Errorf("roll %v: fallback returned PID %d, want the first defender %d", roll, got.PID, def.players[0].PID)
		}
	}
}

// A negative turnover pool (an offense past 3000 energy) gives a negative roll.
// The roll sits under the steal pool, so it is a steal, and no bin holds it, so
// the first defender gets the steal.
func TestStealSlot_NegativeRollCreditsFirstDefender(t *testing.T) {
	def := []stealRollInput{{rate: 1, energy: 0}, {rate: 2, energy: 0}, {rate: 3, energy: 0}}
	off := []stealRollInput{{rate: 2, energy: 4500}} // (2 − 2.5) × 2 = −1
	if r := turnoverRange(off); r >= 0 {
		t.Fatalf("fixture turnover range %v, want negative", r)
	}
	if got := stealSlot(def, off, stealCapParam, 16384); got != 1 {
		t.Errorf("negative roll: steal slot %d, want 1", got)
	}
}

// When a negative term makes the edges fall, two bins can hold the same roll,
// and the later bin gets the steal.
func TestStealBin_LaterMatchWins(t *testing.T) {
	// Edges 2, 1, 3: roll 1.5 sits in bin 0 (0, 2] and in bin 2 (1, 3].
	terms := []float64{2, -1, 2}
	got, ok := stealBin(terms, 3, 100, 1.5)
	if !ok || got != 2 {
		t.Errorf("stealBin = %d, %v; want 2, true", got, ok)
	}
}

// The steal check compares the roll with the last steal edge, which over the
// cap is the total rescaled to the cap and can sit one ulp off the cap itself.
// The roll lands exactly on the smaller of the two, so the edge rule and a cap
// rule disagree: a steal when the edge is above the roll, none otherwise.
func TestStealSlot_ChecksRescaledLastEdge(t *testing.T) {
	ceiling := stealCap(stealCapParam)
	for a := 7.0; a < 400; a++ {
		def := []stealRollInput{{rate: a, energy: 0}, {rate: 9.3, energy: 0}}
		terms, total := stealTerms(def)
		edges := stealEdges(terms, total, ceiling)
		last := edges[len(edges)-1]
		if total <= ceiling || last == ceiling {
			continue
		}
		// One offensive player at energy 0 has fatigue exactly 1, so the range
		// equals its rate and raw 16384 rolls exactly half of it.
		target := min(last, ceiling)
		off := []stealRollInput{{rate: 2 * target, energy: 0}}
		want := 0
		if target < last {
			want = 2 // the roll sits in the last bin
		}
		if got := stealSlot(def, off, stealCapParam, 16384); got != want {
			t.Fatalf("rate %v: roll %v, last edge %v, cap %v: steal slot %d, want %d", a, target, last, ceiling, got, want)
		}
		return
	}
	t.Fatal("no fixture put the rescaled last edge off the cap")
}

// An empty defense returns the zero onCourt with false and never indexes a slot.
func TestPickStealerFromRoll_EmptyDefense(t *testing.T) {
	got, ok := pickStealerFromRoll(&teamState{}, 0.5)
	if ok || got.PID != 0 {
		t.Errorf("empty defense: got PID %d ok=%v, want the zero onCourt and false", got.PID, ok)
	}
}

// Over the cap, JSB scales every bin edge by pool/total, so the bins split the
// capped pool: a roll just under the pool still credits the last defender.
func TestPickStealerFromRoll_ScalesBinsToCap(t *testing.T) {
	def := realSTLDefense(5000, 5000, 5000)
	total, pool := stealTermSum(def), stealPool(def)
	if total <= pool {
		t.Fatalf("fixture total %v sits under the cap %v; want a capped defense", total, pool)
	}
	got, ok := pickStealerFromRoll(def, pool*(1-1e-9))
	if !ok || got.PID != def.players[2].PID {
		t.Errorf("roll just under the pool: got PID %d ok=%v, want slot 2 PID %d ok=true", got.PID, ok, def.players[2].PID)
	}
	got, ok = pickStealerFromRoll(def, pool/3+1e-9)
	if !ok || got.PID != def.players[1].PID {
		t.Errorf("roll just past the first scaled edge: got PID %d ok=%v, want slot 1 PID %d ok=true", got.PID, ok, def.players[1].PID)
	}
}

// A steal possession and a no-steal possession from the same seed draw the
// offensive-foul roll and the steal roll. The steal then adds only the three
// steal-text draws, so the stealer pick consumes nothing.
func TestResolveTurnoverPath_StealDrawsOneRoll(t *testing.T) {
	build := func(stl int) (*teamState, *teamState) {
		off, _ := stealLineups(40, 30)
		for i := range off.players {
			setRealTOV(&off.players[i], 1000, 1) // tiny turnover pool, under the steal cap
			off.players[i].fatigue = 1
		}
		return off, realSTLDefense(stl, stl, stl, stl, stl)
	}
	var seed uint64
	for s := uint64(1); s < 1000; s++ {
		if rng.New(s).Float64() >= offensiveFoulOnTurnover {
			seed = s
			break
		}
	}
	if seed == 0 {
		t.Fatal("no seed in range skips the offensive foul")
	}
	offA, defA := build(0)
	gsA := &gameState{rng: rng.New(seed), period: 1, clock: 500}
	if gsA.resolveTurnoverPath(offA, defA, offA.players[0], outcomeTurnover) {
		t.Fatal("a zero steal pool must not steal")
	}
	offB, defB := build(5000)
	if stealPool(defB) <= turnoverPool(offB) {
		t.Fatalf("steal pool %v must exceed the turnover pool %v", stealPool(defB), turnoverPool(offB))
	}
	gsB := &gameState{rng: rng.New(seed), period: 1, clock: 500}
	if !gsB.resolveTurnoverPath(offB, defB, offB.players[0], outcomeTurnover) {
		t.Fatal("a steal pool above the turnover pool must steal")
	}
	// The steal adds stealTextDraws' three draws, and the plain turnover adds
	// one substitution sweep. Take the other side's extra draws on each, so any
	// further gap would come from the stealer pick.
	stealTextDraws(gsA.rng)
	subSweepDraws(gsB.rng, gameElapsedSeconds(gsB.period, gsB.clock))
	if a, b := gsA.rng.Float64(), gsB.rng.Float64(); a != b {
		t.Errorf("next draw after no-steal %v != after steal %v; the stealer pick drew from the RNG", a, b)
	}
}

// The steal roll reads the bundle's projected DD0 and DD8, not the raw
// STL/MIN×44 and TOV/MIN×48 that stlRate and tovRate build. A player with no
// real-life minutes takes the rating stand-in.
func TestStealRollRates_ReadProjectedFields(t *testing.T) {
	var p onCourt
	p.STL, p.TVR = 50, 50
	p.RealLifeMIN, p.RealLifeSTL, p.RealLifeTVR = 1850, 78, 134
	p.DD0, p.DD8 = 1.25, 3.5
	if got := stealRollSTL(p); got != 1.25 {
		t.Errorf("stealRollSTL = %v, want DD0 1.25 (stlRate %v)", got, stlRate(p))
	}
	if got := stealRollTOV(p); got != 3.5 {
		t.Errorf("stealRollTOV = %v, want DD8 3.5 (tovRate %v)", got, tovRate(p))
	}
	p.RealLifeMIN = 0
	if got, want := stealRollSTL(p), stlRate(p); got != want {
		t.Errorf("no minutes: stealRollSTL = %v, want the stand-in %v", got, want)
	}
	if got, want := stealRollTOV(p), tovRate(p); got != want {
		t.Errorf("no minutes: stealRollTOV = %v, want the stand-in %v", got, want)
	}
}
