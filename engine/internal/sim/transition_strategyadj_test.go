package sim

import (
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// strategyTeam is a five-slot team whose bundle entry carries the given raw
// staff value.
func strategyTeam(value int) *teamState {
	p := mkPlayer(slotPG, 7, slotPG, 46)
	p.TransOff = 9
	ts := fiveSlotTeam(p)
	ts.team = &bundle.Team{TeamID: 7, StrategyAdj: value}
	return ts
}

// strategyOpening runs one armed opening on a fresh seeded generator and also
// returns the raw draw that follows it.
func strategyOpening(value int, gt bundle.GameType, seed uint64) (openingDraws, int) {
	r := rng.New(seed)
	op := transitionOpening(strategyTeam(value), gt, true, r)
	return op, r.Raw()
}

func TestStrategyAdjustMap(t *testing.T) {
	cases := []struct {
		value, coin1, coin2 int
	}{
		{-1, 0, 0},
		{0, 0, 0},
		{1, -1, -1},
		{2, -1, 0},
		{3, 0, 0},
		{4, 1, 0},
		{5, 1, 1},
		{6, 0, 0},
		{12, 0, 0},
	}
	for _, c := range cases {
		if got := strategyAdjust(c.value, 1); got != c.coin1 {
			t.Errorf("strategyAdjust(%d, 1) = %d, want %d", c.value, got, c.coin1)
		}
		if got := strategyAdjust(c.value, 2); got != c.coin2 {
			t.Errorf("strategyAdjust(%d, 2) = %d, want %d", c.value, got, c.coin2)
		}
	}
}

func TestTransitionOpeningStrategyAdjNoExtraDraw(t *testing.T) {
	for seed := uint64(1); seed <= 200; seed++ {
		ref := rng.New(seed)
		coin := randInt(ref, 2)
		slot := randInt(ref, slotC)
		roll := randInt(ref, transitionTriggerDenom)
		next := ref.Raw()
		for value := 1; value <= 5; value++ {
			op, gotNext := strategyOpening(value, bundle.GameTypeRegular, seed)
			if op.coin != coin || op.slot != slot || op.roll != roll || gotNext != next {
				t.Fatalf("seed %d value %d: coin/slot/roll/next = %d/%d/%d/%d, want %d/%d/%d/%d",
					seed, value, op.coin, op.slot, op.roll, gotNext, coin, slot, roll, next)
			}
		}
	}
}

func TestTransitionOpeningStrategyAdjFlipsFire(t *testing.T) {
	var upOnly, downLost, lostAtFive int
	for seed := uint64(1); seed <= 2000; seed++ {
		low, _ := strategyOpening(1, bundle.GameTypeRegular, seed)
		mid, _ := strategyOpening(3, bundle.GameTypeRegular, seed)
		high, _ := strategyOpening(5, bundle.GameTypeRegular, seed)
		if high.fired && !mid.fired {
			upOnly++
		}
		if mid.fired && !low.fired {
			downLost++
		}
		if mid.fired && !high.fired {
			lostAtFive++
		}
	}
	if upOnly == 0 {
		t.Error("no seed fires at value 5 and not at value 3")
	}
	if downLost == 0 {
		t.Error("no seed fires at value 3 and not at value 1")
	}
	if lostAtFive != 0 {
		t.Errorf("%d seeds fire at value 3 and not at value 5, want 0", lostAtFive)
	}
}

func TestTransitionOpeningStrategyAdjSkipsAllStar(t *testing.T) {
	for _, gt := range []bundle.GameType{bundle.GameTypeAllStarA, bundle.GameTypeAllStarB} {
		for seed := uint64(1); seed <= 2000; seed++ {
			mid, _ := strategyOpening(3, gt, seed)
			for _, value := range []int{1, 5} {
				op, _ := strategyOpening(value, gt, seed)
				if op.fired != mid.fired {
					t.Fatalf("game type %d seed %d value %d: fired=%v, value 3 fired=%v",
						gt, seed, value, op.fired, mid.fired)
				}
			}
		}
	}
}

func TestSimGameCarriesStrategyAdj(t *testing.T) {
	b := richBundle()
	g := b.Schedule[0]
	b.Teams = []bundle.Team{
		{TeamID: g.VisitorTeamID, StrategyAdj: 5},
		{TeamID: g.HomeTeamID, StrategyAdj: 1},
	}

	_, _, visitor, home := simGameWith(b, g, rng.New(1), Options{})
	if got := visitor.strategyValue(); got != 5 {
		t.Errorf("visitor strategyValue = %d, want 5", got)
	}
	if got := home.strategyValue(); got != 1 {
		t.Errorf("home strategyValue = %d, want 1", got)
	}

	b.Teams = nil
	_, _, visitor, home = simGameWith(b, g, rng.New(1), Options{})
	if got := visitor.strategyValue(); got != 0 {
		t.Errorf("teamless visitor strategyValue = %d, want 0", got)
	}
	if got := home.strategyValue(); got != 0 {
		t.Errorf("teamless home strategyValue = %d, want 0", got)
	}
}
