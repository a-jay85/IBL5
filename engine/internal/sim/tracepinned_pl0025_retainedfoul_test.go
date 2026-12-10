package sim

import (
	"encoding/json"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
	"github.com/a-jay85/IBL5/engine/internal/result"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// Capture caller words for the calls around a foul.
const (
	pl0025FoulPickCaller    = 5122673 // the foul handler's defender pick
	pl0025FTTextCaller      = 5152786 // first free-throw text draw
	pl0025PassPickCaller    = 5123955 // pass-target pick
	pl0025OutcomeRollCaller = 5119726 // play-outcome roll
)

type pl0025RetainedIn struct {
	Caller int     `json:"caller"`
	Param  float64 `json:"param"`
	Rand   []int   `json:"rand"`
}

type pl0025RetainedOut struct {
	Value float64 `json:"value"`
}

// TestTracePinnedPl0025RetainedFoul replays every capture record through
// scaledDraw and asserts the scaled value equals the capture exactly. It then
// reads the call order after each foul. A foul that shoots no free throws ends
// the possession: the next calls are the clock step and a fresh ball-handler
// pick, never a pass pick or an outcome roll in the same set. The engine side
// is held by TestPl0025RetainedFoulEndsPossession and
// TestPl0025RetainedFoulGameLoop.
func TestTracePinnedPl0025RetainedFoul(t *testing.T) {
	c := jsbtrace.MustLoad(t, "pl-0025.jsonl")
	if len(c.Records) == 0 {
		t.Fatal("capture holds no records")
	}
	ins := make([]pl0025RetainedIn, len(c.Records))
	for i, rec := range c.Records {
		var out pl0025RetainedOut
		if err := json.Unmarshal(rec.In, &ins[i]); err != nil {
			t.Fatalf("record %d: decode in: %v", i, err)
		}
		if err := json.Unmarshal(rec.Out, &out); err != nil {
			t.Fatalf("record %d: decode out: %v", i, err)
		}
		if len(ins[i].Rand) != 1 {
			t.Fatalf("record %d: want 1 raw draw, got %d", i, len(ins[i].Rand))
		}
		r, err := rng.NewReplay(ins[i].Rand)
		if err != nil {
			t.Fatalf("record %d: replay: %v", i, err)
		}
		if got := scaledDraw(r.Float64(), ins[i].Param); got != out.Value {
			t.Fatalf("record %d: scaledDraw(raw %d, scale %v) = %v, capture value %v", i, ins[i].Rand[0], ins[i].Param, got, out.Value)
		}
		if d := r.Draws(); len(d) != 1 || d[0].Value != ins[i].Rand[0] {
			t.Fatalf("record %d: draws %v, want one draw of %d", i, d, ins[i].Rand[0])
		}
	}

	shot, retained := 0, 0
	for i := range ins {
		if ins[i].Caller != pl0025FoulPickCaller {
			continue
		}
		j := i + 1
		for j < len(ins) {
			switch ins[j].Caller {
			case pl0025FTTextCaller, pl0025ClockStepCaller, pl0025PickCaller, pl0025PassPickCaller, pl0025OutcomeRollCaller:
			default:
				j++
				continue
			}
			break
		}
		if j == len(ins) {
			continue
		}
		switch ins[j].Caller {
		case pl0025FTTextCaller:
			shot++
		case pl0025ClockStepCaller:
			if j+1 >= len(ins) || ins[j+1].Caller != pl0025PickCaller {
				t.Fatalf("record %d: clock step after the foul at %d is not followed by a ball-handler pick", j, i)
			}
			retained++
		case pl0025PickCaller:
			retained++ // a fast-break step draws through rand_int, outside this capture
		default:
			t.Fatalf("record %d: foul at %d re-enters the set (caller %d) without a new ball-handler pick", j, i, ins[j].Caller)
		}
	}
	if shot == 0 || retained == 0 {
		t.Fatalf("capture must hold both foul kinds: %d with free throws, %d retained", shot, retained)
	}
	t.Logf("%d records, %d fouls with free throws, %d retained fouls", len(ins), shot, retained)
}

// TestPl0025RetainedFoulEndsPossession drives single possessions and pins
// that a below-bonus foul returns possRetained with the foul as the last event
// and the substitution sweep as the last draw. No trip runs after it.
func TestPl0025RetainedFoulEndsPossession(t *testing.T) {
	// The fixture's code-3 slice of the roll is narrow, so a retained foul is
	// rare (one in 10000 seeds at the pl-0011 foul weights). Check every seed
	// up to 2000, then keep going only until the first retained foul.
	seen := 0
	for seed := uint64(1); seed <= 20000 && (seen == 0 || seed <= 2000); seed++ {
		offense, defense := noTransitionTeams()
		gs := withLiveSweep(&gameState{rng: seededReplay(t, seed), period: 1, clock: 500}, offense, defense)
		outcome := possession(gs, offense, defense, 0, possNormal)
		last := gs.events[len(gs.events)-1]
		// An offensive foul on a turnover also ends on a foul event, charged to
		// the offense; only a defensive foul can be retained.
		endsOnFoul := last.Kind == result.EventFoul && last.TeamID == defense.teamID
		// An offensive board whose retention roll failed is the other way to
		// hand the same offense a new possession.
		lostRetention := endsOnLostRetention(gs)
		if (endsOnFoul || lostRetention) != (outcome == possRetained) {
			t.Fatalf("seed %d: outcome %v, last event %+v", seed, outcome, last)
		}
		if !endsOnFoul {
			continue
		}
		seen++
		if last.FoulSite != result.FoulSiteNonShooting && last.FoulSite != result.FoulSiteLateGame {
			t.Fatalf("seed %d: retained foul has site %v, want a non-shooting site", seed, last.FoulSite)
		}
		d := gs.rng.Draws()
		if got := d[len(d)-1].Caller; got != "sim.subSweepRoll" {
			t.Fatalf("seed %d: retained possession's last draw is %s, want the substitution sweep", seed, got)
		}
	}
	if seen == 0 {
		t.Fatal("no seed produced a retained foul")
	}
	t.Logf("%d retained fouls", seen)
}

// TestPl0025RetainedFoulGameLoop runs full games and pins the loop side: after
// a retained foul the same team starts the next possession, and the draws after
// the sweep are the half-court clock step, the opening rand_int(2) with no
// break pending, and a fresh ball-handler pick. The clock step takes one draw,
// or two when it redraws once.
func TestPl0025RetainedFoulGameLoop(t *testing.T) {
	b := richBundle()
	g := bundle.Game{HomeTeamID: 3, VisitorTeamID: 7, Date: "1988-11-04", GameType: bundle.GameTypeRegular}
	kept, restarts := 0, 0
	for seed := uint64(1); seed <= 5; seed++ {
		src := rng.New(seed)
		vals := make([]int, 200000)
		for i := range vals {
			vals[i] = src.Raw()
		}
		r, err := rng.NewReplay(vals)
		if err != nil {
			t.Fatalf("seed %d: replay: %v", seed, err)
		}
		gr, _, _, _ := simGame(b, g, r)

		evs := gr.Events
		for i, ev := range evs {
			if ev.Kind != result.EventFoul {
				continue
			}
			for _, nx := range evs[i+1:] {
				if nx.Kind == result.EventFreeThrow {
					break
				}
				if nx.Kind == result.EventPeriodBoundary {
					break // JSB picks each period's opener by tip parity, not by the last foul
				}
				if nx.Kind == result.EventPossessionStart {
					if nx.TeamID == ev.TeamID {
						t.Fatalf("seed %d: event %d: team %d fouled below the bonus and then got the ball", seed, i, ev.TeamID)
					}
					kept++
					break
				}
			}
		}

		d := r.Draws()
		for i := 0; i+3 < len(d); i++ {
			if d[i].Caller != "sim.subSweepRoll" || d[i+1].Caller != "sim.possessionTime" {
				continue
			}
			// Only a foul's sweep can end a retained possession. It follows the
			// defender pick, whose last draw is a randInt. Turnover sweeps
			// follow the turnover path's draws instead.
			j := i
			for j > 0 && d[j-1].Caller == "sim.subSweepRoll" {
				j--
			}
			if j == 0 || d[j-1].Caller != "sim.randInt" {
				continue
			}
			// The half-court step redraws once when it lands on trunc(pt).
			// Replay it on the logged raws to find where the opening starts.
			k := i + 1 + possessionTimeDraws(t, d[i+1].Value, d[i+2].Value)
			if k+1 >= len(d) {
				break
			}
			if d[k].Caller == "sim.subSweepRoll" {
				continue // the step ran the period out: the period-end sweep follows, and no restart
			}
			restarts++
			if d[k].Caller != "sim.randInt" || d[k+1].Caller != "sim.selectBallHandlerJSB" {
				t.Fatalf("seed %d: draw %d: retained restart took %s, %s; want sim.randInt, sim.selectBallHandlerJSB",
					seed, k, d[k].Caller, d[k+1].Caller)
			}
		}
	}
	if kept == 0 || restarts == 0 {
		t.Fatalf("no retained foul observed: %d kept possessions, %d restarts", kept, restarts)
	}
	t.Logf("%d kept possessions, %d half-court restarts", kept, restarts)
}

// possessionTimeDraws replays the half-court step on the two raws the game
// logged from its first draw on and returns how many draws it took: 1, or 2
// when the step landed on trunc(pt) and redrew once.
func possessionTimeDraws(t *testing.T, raw0, raw1 int) int {
	t.Helper()
	r, err := rng.NewReplay([]int{raw0, raw1})
	if err != nil {
		t.Fatalf("replay: %v", err)
	}
	possessionTime(baseTimeMid, r)
	return len(r.Draws())
}
