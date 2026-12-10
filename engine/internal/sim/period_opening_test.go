package sim

import (
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/result"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// TestPeriodOpeningOutcomeArmsOnlyPeriodOne pins that the game's first
// possession finds flag +0x4be4 armed (constructor write at 90224).
func TestPeriodOpeningOutcomeArmsOnlyPeriodOne(t *testing.T) {
	if got := periodOpeningOutcome(1); got != possGameStart {
		t.Fatalf("periodOpeningOutcome(1) = %v, want possGameStart", got)
	}
}

// TestPeriodOpeningOutcomeLaterPeriodsUnarmed pins that periods 2-4 and every
// overtime period open clear (period-advance clear at 94400).
func TestPeriodOpeningOutcomeLaterPeriodsUnarmed(t *testing.T) {
	for period := 2; period <= 8; period++ {
		if got := periodOpeningOutcome(period); got != possNormal {
			t.Errorf("periodOpeningOutcome(%d) = %v, want possNormal", period, got)
		}
	}
}

// checkPeriodOpeners runs periodOpeningOffense for both tip orders and asserts
// which side of the tip opens each period.
func checkPeriodOpeners(t *testing.T, winnerOpens map[int]bool) {
	t.Helper()
	a := &teamState{teamID: 1}
	b := &teamState{teamID: 2}
	for _, tip := range []struct{ winner, loser *teamState }{{a, b}, {b, a}} {
		for period, winnerFirst := range winnerOpens {
			wantOff, wantDef := tip.winner, tip.loser
			if !winnerFirst {
				wantOff, wantDef = tip.loser, tip.winner
			}
			off, def := periodOpeningOffense(period, tip.winner, tip.loser)
			if off != wantOff || def != wantDef {
				t.Errorf("periodOpeningOffense(%d, tip winner %d) = (%d, %d), want (%d, %d)",
					period, tip.winner.teamID, off.teamID, def.teamID, wantOff.teamID, wantDef.teamID)
			}
		}
	}
}

// TestPeriodOpeningOffenseOddPeriodsGoToTipWinner pins that periods 1 and 3
// open with the tip winner.
func TestPeriodOpeningOffenseOddPeriodsGoToTipWinner(t *testing.T) {
	checkPeriodOpeners(t, map[int]bool{1: true, 3: true})
}

// TestPeriodOpeningOffenseEvenPeriodsGoToTipLoser pins that periods 2 (the
// first flip) and 4 open with the tip loser.
func TestPeriodOpeningOffenseEvenPeriodsGoToTipLoser(t *testing.T) {
	checkPeriodOpeners(t, map[int]bool{2: false, 4: false})
}

// TestPeriodOpeningOffenseOvertimeKeepsParity pins that OT1, OT2 and OT3 keep
// the odd/even parity of regulation.
func TestPeriodOpeningOffenseOvertimeKeepsParity(t *testing.T) {
	checkPeriodOpeners(t, map[int]bool{5: true, 6: false, 7: true})
}

// TestFirstPossessionOfEachPeriodMatchesTipParity plays whole games and checks
// that every period's first possession belongs to the tip winner (odd periods)
// or the tip loser (even periods).
func TestFirstPossessionOfEachPeriodMatchesTipParity(t *testing.T) {
	b := richBundle()
	g := b.Schedule[0]
	homeTips, visitorTips, otGames := 0, 0, 0
	// At least 200 seeds, then on until one game reaches overtime.
	for seed := uint64(1); seed <= 200 || (otGames == 0 && seed <= 2000); seed++ {
		gr, _, _, _ := simGame(b, g, rng.New(seed))
		first := map[int]int{}
		last := 0
		for _, ev := range gr.Events {
			if ev.Kind != result.EventPossessionStart {
				continue
			}
			if _, seen := first[ev.Period]; !seen {
				first[ev.Period] = ev.TeamID
			}
			if ev.Period > last {
				last = ev.Period
			}
		}
		tip := first[1]
		var other int
		switch tip {
		case g.HomeTeamID:
			other = g.VisitorTeamID
			homeTips++
		case g.VisitorTeamID:
			other = g.HomeTeamID
			visitorTips++
		default:
			t.Fatalf("seed %d: period 1 opener %d is neither team", seed, tip)
		}
		for period := 1; period <= last; period++ {
			got, ok := first[period]
			if !ok {
				t.Fatalf("seed %d: period %d has no possession", seed, period)
			}
			want := tip
			if period%2 == 0 {
				want = other
			}
			if got != want {
				t.Fatalf("seed %d: period %d opened by team %d, want %d", seed, period, got, want)
			}
		}
		if last > regulationPeriods {
			otGames++
		}
	}
	if homeTips == 0 || visitorTips == 0 {
		t.Fatalf("tip winners not both exercised: home %d, visitor %d", homeTips, visitorTips)
	}
	t.Logf("overtime games: %d", otGames)
	if otGames == 0 {
		t.Fatal("no overtime game in seeds 1-2000")
	}
}
