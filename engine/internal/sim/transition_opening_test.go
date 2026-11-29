package sim

import (
	"errors"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// fiveSlotTeam puts a copy of p in every lineup slot, so the drawn slot always
// resolves to p's ratings.
func fiveSlotTeam(p bundle.Player) *teamState {
	t := &teamState{}
	for slot := slotPG; slot <= slotC; slot++ {
		t.players = append(t.players, oc(slot, p))
	}
	return t
}

// replayRNG builds a replay RNG over raw draw values. A raw v gives randInt
// result int(v*bound/32768)+1.
func replayRNG(t *testing.T, raws ...int) *rng.RNG {
	t.Helper()
	r, err := rng.NewReplay(raws)
	if err != nil {
		t.Fatalf("replay: %v", err)
	}
	return r
}

func TestTransitionOpeningRollAtThresholdFires(t *testing.T) {
	p := mkPlayer(1, 7, slotPG, 46)
	p.TransOff = 7

	at := transitionOpening(fiveSlotTeam(p), bundle.GameTypeRegular, true, replayRNG(t, 0, 0, 10923))
	if at.roll != 7 || !at.fired || at.handler.slot != slotPG {
		t.Errorf("roll at threshold: roll=%d fired=%v handler slot=%d, want 7, true, %d", at.roll, at.fired, at.handler.slot, slotPG)
	}
	above := transitionOpening(fiveSlotTeam(p), bundle.GameTypeRegular, true, replayRNG(t, 0, 0, 12744))
	if above.roll != 8 || above.fired {
		t.Errorf("roll above threshold: roll=%d fired=%v, want 8, false", above.roll, above.fired)
	}
}

func TestTransitionOpeningPlayoffSubtractsOne(t *testing.T) {
	p := mkPlayer(1, 7, slotPG, 46)
	p.TransOff = 7

	seven := transitionOpening(fiveSlotTeam(p), bundle.GameTypePlayoff, true, replayRNG(t, 0, 0, 10923))
	if seven.roll != 7 || seven.fired {
		t.Errorf("playoff roll 7: roll=%d fired=%v, want 7, false", seven.roll, seven.fired)
	}
	six := transitionOpening(fiveSlotTeam(p), bundle.GameTypePlayoff, true, replayRNG(t, 0, 0, 9103))
	if six.roll != 6 || !six.fired {
		t.Errorf("playoff roll 6: roll=%d fired=%v, want 6, true", six.roll, six.fired)
	}
}

func TestTransitionOpeningUnarmedDrawsCoinOnly(t *testing.T) {
	p := mkPlayer(1, 7, slotPG, 46)
	p.TransOff = transitionTriggerDenom
	r := replayRNG(t, 16384)

	op := transitionOpening(fiveSlotTeam(p), bundle.GameTypeRegular, false, r)
	if op.coin != 2 || op.slot != 0 || op.roll != 0 || op.fired {
		t.Errorf("unarmed opening = coin %d slot %d roll %d fired %v, want 2, 0, 0, false", op.coin, op.slot, op.roll, op.fired)
	}
	if n := len(r.Draws()); n != 1 {
		t.Errorf("unarmed opening made %d draws, want 1", n)
	}
}

func TestTransitionOpeningEmptySlotDrawsPairNoFire(t *testing.T) {
	team := &teamState{}
	for slot := slotPG; slot <= slotPF; slot++ {
		p := mkPlayer(slot, 7, slot, 46)
		p.TransOff = transitionTriggerDenom
		team.players = append(team.players, oc(slot, p))
	}
	r := replayRNG(t, 0, 26215, 0)

	op := transitionOpening(team, bundle.GameTypeRegular, true, r)
	if n := len(r.Draws()); n != 3 {
		t.Errorf("empty slot made %d draws, want 3", n)
	}
	if op.slot != slotC || op.fired {
		t.Errorf("empty slot: slot=%d fired=%v, want %d, false", op.slot, op.fired, slotC)
	}
}

func openingState(r *rng.RNG) *gameState {
	return &gameState{rng: r, gameType: bundle.GameTypeRegular, period: 1, clock: 500, madeFG: map[int]int{}}
}

func TestPossessionGameStartDrawsOpeningPair(t *testing.T) {
	for seed := uint64(1); seed <= 100; seed++ {
		offense, defense := alwaysTransitionTeams()
		gs := openingState(rng.New(seed))
		possession(gs, offense, defense, 0, possGameStart)
		if gs.transitions != 1 || !gs.drbPushFired {
			t.Fatalf("seed %d: game start: transitions=%d drbPushFired=%v, want 1, true", seed, gs.transitions, gs.drbPushFired)
		}

		offense, defense = alwaysTransitionTeams()
		gs = openingState(rng.New(seed))
		possession(gs, offense, defense, 0, possNormal)
		if gs.transitions != 0 {
			t.Fatalf("seed %d: normal possession fired %d transitions, want 0", seed, gs.transitions)
		}
	}
}

// drawsUntilExhausted runs fn and requires it to stop because the replay ran out.
func drawsUntilExhausted(t *testing.T, fn func()) *rng.ExhaustedError {
	t.Helper()
	var recovered any
	func() {
		defer func() { recovered = recover() }()
		fn()
	}()
	err, ok := recovered.(error)
	var exhausted *rng.ExhaustedError
	if !ok || !errors.As(err, &exhausted) {
		t.Fatalf("recovered %v, want *rng.ExhaustedError", recovered)
	}
	return exhausted
}

func assertDrawCallers(t *testing.T, draws []rng.Draw, want []string) {
	t.Helper()
	got := make([]string, len(draws))
	for i, d := range draws {
		got[i] = d.Caller
	}
	if len(got) != len(want) {
		t.Fatalf("draw callers = %v, want %v", got, want)
	}
	for i := range want {
		if got[i] != want[i] {
			t.Fatalf("draw callers = %v, want %v", got, want)
		}
	}
}

func TestPossessionOpeningDrawOrder(t *testing.T) {
	cases := []struct {
		name      string
		teams     func() (*teamState, *teamState)
		prev      possOutcome
		raws      []int
		callers   []string
		nextAPI   string
		nextCall  string
		nextIndex int
	}{
		{
			name:      "fired",
			teams:     alwaysTransitionTeams,
			prev:      possDRB,
			raws:      []int{0, 0, 0, 100, 200},
			callers:   []string{"sim.randInt", "sim.randInt", "sim.randInt", "sim.randInt", "sim.randInt"},
			nextAPI:   "float64",
			nextCall:  "sim.selectDefender",
			nextIndex: 5,
		},
		{
			name:      "armed and failed",
			teams:     noTransitionTeams,
			prev:      possDRB,
			raws:      []int{0, 0, 0, 0},
			callers:   []string{"sim.randInt", "sim.randInt", "sim.randInt", "sim.selectBallHandler"},
			nextIndex: 4,
		},
		{
			name:      "unarmed",
			teams:     noTransitionTeams,
			prev:      possNormal,
			raws:      []int{0, 0},
			callers:   []string{"sim.randInt", "sim.selectBallHandler"},
			nextIndex: 2,
		},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			offense, defense := c.teams()
			r := replayRNG(t, c.raws...)
			gs := openingState(r)
			exhausted := drawsUntilExhausted(t, func() { possession(gs, offense, defense, 0, c.prev) })
			assertDrawCallers(t, r.Draws(), c.callers)
			if exhausted.Index != c.nextIndex {
				t.Errorf("exhausted at index %d, want %d", exhausted.Index, c.nextIndex)
			}
			if c.nextAPI != "" && (exhausted.API != c.nextAPI || exhausted.Caller != c.nextCall) {
				t.Errorf("exhausted at %s in %s, want %s in %s", exhausted.API, exhausted.Caller, c.nextAPI, c.nextCall)
			}
		})
	}
}

func TestSimGameEmptyRostersNoPanic(t *testing.T) {
	b := richBundle()
	b.Players = nil
	defer func() {
		if p := recover(); p != nil {
			t.Fatalf("simGame with empty rosters panicked: %v", p)
		}
	}()
	simGame(b, b.Schedule[0], rng.New(1))
}
