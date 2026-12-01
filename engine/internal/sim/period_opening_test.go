package sim

import "testing"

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
