package sim

import (
	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/result"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// Lineup slot numbers (1=PG … 5=C), the JSB "position slot" that three
// mechanics read (shot-type selection, ball-handler selection, position
// penalty). See 00_MASTER_REFERENCE.md "What IS and IS NOT Slot-Dependent".
const (
	slotPG = 1
	slotSG = 2
	slotSF = 3
	slotPF = 4
	slotC  = 5
)

// playType is the offensive play the shot-type selector picks. It selects which
// ODPT pair drives the net advantage; it is NOT the 2pt-vs-3pt distinction
// (that is decided later, as buckets 1 vs 2 of the play-outcome selector).
type playType int

const (
	playOutside playType = iota // OO vs OD
	playDrive                   // DO vs DD
	playPost                    // PO vs PD
)

// onCourt is one player currently on the floor plus the per-game live values.
// energy is the player's current energy (drained on court, recovered on the
// bench); fatigue is fatigueFactor(energy), refreshed each possession. Under the
// committed fatigue curve fatigue is identically 1.0 for any energy ≥ 0 and
// clamps to 1.0 for negative energy too — see fatigueFactor — so live energy is
// behaviorally inert today, but the wiring is faithful for when the curve is
// repaired.
type onCourt struct {
	bundle.Player
	slot    int
	energy  int
	fatigue float64
}

// teamState is one team's live game state: its current on-court players, running
// score, quarter splits, a box-score row per rostered player (including DNPs),
// and the live energy/minutes/foul-out bookkeeping the substitution system reads.
type teamState struct {
	teamID  int
	isHome  bool
	players []onCourt           // on-court players, ordered by slot (1..5); may be < 5
	boxes   []*result.PlayerBox // one per rostered player, in bundle order
	byPID   map[int]*result.PlayerBox

	// roster is the team's eligible players (TeamID match, dc_can_play_in_game
	// != 0), in bundle order — the candidate pool for substitution backups.
	// playerByPID indexes it for O(1) sub-in lookups.
	roster      []bundle.Player
	playerByPID map[int]bundle.Player

	// refillPool is the players the closing refill can pick, in .plr record
	// order (buildRefillPool). Empty on a bundle without real record numbers.
	refillPool []bundle.Player
	// undressed holds the refillPool players who are not on roster. JSB lists no
	// box line for them, and their stats count only in the team total.
	undressed map[int]bool

	// sweeps counts the substitution sweeps that set this team's lineup.
	sweeps int
	// staleGuards holds the players JSB still has guarding each slot after the
	// closing refill swapped this team's lineup (refillAcrossFoulLimit). It is
	// all zero when the last sweep did not refill this team.
	staleGuards [5]int

	// energy/minutes are keyed by PID for every eligible player (on court or
	// bench). energy may go negative (drain is unfloored); minutes accumulates
	// on-court seconds and is finalized into GameMIN at game end. fouls is the
	// live per-player personal-foul tally the substitution sweep and the
	// defender pick read. It is decision state kept live (like the score), NOT
	// the output: the box GamePF is derived from EventFoul by aggregateBoxes.
	// injured marks players hurt mid-game (set by resolveInjury); the sweep
	// passes over them. The Injuries slice derives from the event stream.
	energy map[int]float64
	// records is the run's league energy records (energy.go), which setEnergy
	// keeps in step with energy. nil leaves bench recovery without a cap.
	records *EnergyRecords
	minutes map[int]float64
	injured map[int]bool
	// injuredGames is the games missed of each player hurt this game (JSB
	// player +0x138), written with injured. The bench scan reads it.
	injuredGames map[int]int
	fouls        map[int]int
	// reboundRates is set when the bundle carries the league rebound rates
	// (hasLeagueReboundRates); both rebound picks then weigh each player's
	// per-48 rebound rates instead of the rating stand-in (reboundRating).
	reboundRates bool
	// teamFouls is the JSB 5.60 per-period team-foul count of fouls this team
	// committed (J27). Zero at game start; playPeriod resets it every period.
	teamFouls int

	score    int
	quarters []int // points per period in order; index 0 = Q1

	// drbRate/astRate are the offensive team's per-48 defensive-rebound and assist
	// rates (bundle.Team.DRBRate/ASTRate), reached at the play-outcome bucket sites
	// for the JSB Branch-B usage-shrink (bucketweights.go). Default 0 — a team absent
	// from bundle.Teams, the DB-built bundle, or any test-constructed teamState leaves
	// them 0, so Branch-B is inert (Branch-A cold-start) there. Set in simGameWith.
	drbRate float64
	astRate float64

	// team is this team's bundle.Teams entry (nil when absent). The bucket-3
	// e88 chain reads the defending team's DF0 from it. Set in simGameWith.
	team *bundle.Team
}

// playerAtSlot returns the on-court player in slot, and false when no player holds it.
func (t *teamState) playerAtSlot(slot int) (onCourt, bool) {
	for _, p := range t.players {
		if p.slot == slot {
			return p, true
		}
	}
	return onCourt{}, false
}

// addPeriodPoints credits n points to the team in the current 0-based period
// index, growing the quarter slice as overtime periods are reached.
func (t *teamState) addPeriodPoints(periodIdx, n int) {
	for len(t.quarters) <= periodIdx {
		t.quarters = append(t.quarters, 0)
	}
	t.quarters[periodIdx] += n
	t.score += n
}

// gameState threads the per-game clock, period, event stream, and RNG through
// the possession loop.
type gameState struct {
	rng *rng.RNG
	// league is the run's player records, the game's bundle Players. An
	// injury stat cut changes the injured player's record here in place.
	league   []bundle.Player
	gameType bundle.GameType // read-only; gates playoff (net×1.25, fast-break special_sub). Never serialized.
	period   int             // 1-based; 1..4 regulation, 5+ overtime
	clock    int             // seconds remaining in the current period
	// periodEnded is JSB's flag +0x4c79: a clock step ran out the period, so
	// period and clock already read the next one.
	periodEnded bool
	events      []result.Event

	// ftMissRebound is true when the last free throw of the most recent foul
	// missed. resolveFoulAt clears it on every foul and freeThrows sets it, so
	// it never carries over from one foul to the next. A caller reads it once,
	// through ftRebound, to run the rebound JSB plays after that miss.
	ftMissRebound bool

	// shotVariety holds each shooter's shot-variety row for this game, keyed
	// by PID. A row starts at zero when the game starts, and 2-point and
	// 3-point attempts share it. fieldGoalMade reads and updates it.
	shotVariety map[int]*shotVarietyRow

	// subLadder is the pre-game substitution ladder that FUN_004cfa50 builds
	// (buildSubLadder), in JSB's record layout. It is nil until the build
	// runs. runSubSweep reads it.
	subLadder *subLadder
	// sweepTeams holds the visitor and the home team, the sweep's teams 1
	// and 2. garbage is the blowout flag, which carries from sweep to sweep.
	sweepTeams [2]*teamState
	garbage    bool
	// energyElapsed is the game time, in elapsed seconds, up to which energy
	// and minutes are settled. JSB settles them lazily: each sweep charges the
	// seconds since the last settle (updateEnergy).
	energyElapsed int
	// subSweepTrace is Options.subSweepTrace.
	subSweepTrace func(period, clock int)
	// offense is the team on offense in the current possession. Only the
	// replay state fingerprint reads it.
	offense *teamState

	// drbPushFired reports, for the possession about to be stepped, whether the
	// opening roll (transitionOpening) passed on a DRB-armed possession (prev ==
	// possDRB) or on the game-start arm (prev == possGameStart) THIS iteration
	// (J24 Phase 4, FUN_004e42e0 code 7). possession() captures the result ONCE
	// (the same draws that decide whether the possession runs as a transition
	// break) rather than gameloop.go re-evaluating transitionOpening, which would
	// draw a second set of opening values and desync the step class from the run
	// decision. gameloop.go reads this flag to route the DRB-push clock step
	// ({2,3,4}s). Reset to false at the top of EVERY possession() call so a stale
	// true never leaks into a later iteration or an unarmed possession.

	drbPushFired bool

	// assistPID is who gets the assist if the current trip scores, 0 for none.
	assistPID int

	// stealPushFired reports, for the possession about to be stepped, whether the
	// opening roll (transitionOpening) passed on a STEAL-armed possession (prev ==
	// possSteal) THIS iteration. It is the steal-side twin of drbPushFired: the
	// J24 §1d RE (jsb-native/re-artifacts/jsb-J24-arming-share-RE-20260717.md)
	// proves the 5.60 binary arms the SAME +0x4be4 flag for steals as for DRB and
	// runs ONE opening roll on the next possession — pass → code 7 → {2,3,4}s
	// clock step (FUN_004e42e0); fail → half-court. possession() captures the
	// result ONCE rather than gameloop.go re-evaluating transitionOpening, which
	// would draw a second set of opening values and desync the step class from the
	// run decision. gameloop.go reads this flag to route the steal-sourced code-7
	// clock step ({2,3,4}s) vs the half-court step. Reset to false at the top of
	// EVERY possession() call so a stale true never leaks into a later iteration
	// or a non-steal-armed possession.
	stealPushFired bool
	// openingCoin is the rand_int(2) this possession's opening drew, 1 or 2.
	// The staff shifts read it on every trip of the possession.
	openingCoin int

	// lateLeadRedraw is JSB's clock flag +0x30: this possession's offense leads
	// late (lateLead), so the next clock step is redrawn by lateLeadStep.
	// Whoever takes that step clears it.
	lateLeadRedraw bool

	// transitions counts fast-break possessions that actually fired this game
	// (the opening roll passed). It is internal observability for tests;
	// it is never serialized into the result contract.
	transitions int

	// freeze / accum drive the empty-FGA source-isolation diagnostic (freeze.go,
	// ADR-0043). freeze is the per-arm counterfactual config (zero value = live
	// engine); accum, when non-nil, harvests league-mean derived values during a
	// no-freeze baseline pass. Both are internal observability — never serialized.
	freeze FreezeConfig
	accum  *FreezeAccum

	// branchB, when non-nil, harvests the Branch-B engagement instrument (freeze.go
	// branchBShrink, ADR-0048) across the run: possessions where the usage-shrink
	// engaged vs fell back to Branch-A, plus the s distribution. Shared across a run's
	// games (like accum); nil outside the Phase-7 A/B harness. Internal, never serialized.
	branchB *BranchBAccum
	// fastClass, when non-nil, receives per-class step-count increments for
	// the J24 fast-class arming-share instrument (freeze.go FastClassAccum).
	// A nil pointer (a plain run) is a no-op at all three nil-guard sites in
	// gameloop.go's step-routing switch — no rng draw, no state mutation beyond
	// the counter fields. Internal, never serialized.
	fastClass *FastClassAccum
	// threePtDiag, when non-nil, receives one Add() per 3pt attempt (case outcome3pt,
	// possession.go) with the d80/net/block make-value components. Mirrors accum/fastClass:
	// caller-owned, shared across a run's games, nil outside the 3pt-undershoot instrument.
	threePtDiag *ThreePtDiagAccum
	outcomeDiag *OutcomeDiagAccum

	// gateCont, when non-nil, harvests the L1 gate-1 decomposition instrument
	// (freeze.go accumulateGateCont, ADR-0057/0058): per offensive-rebound resolution,
	// the gate-1 (live since ADR-0058) / linear gate-2 / product, keyed by offensive team.
	// gateBaseline is gate-1's league-baseline term, set once per game (ADR-0058: read by
	// the live faithful ORB roll on EVERY run) from opts.GateBaseline, else
	// leagueReboundBaseline. Both internal, never serialized; nil gateCont (a zero Options)
	// leaves the read-only instrument inert.
	gateCont     *GateContAccum
	gateBaseline float64

	// shotBaseline is the league 2PA-per-48-player-minutes shot baseline
	// (CEngine+0x6638), copied ONCE per game from bundle.Bundle.LeagueShotBaseline
	// (gameloop.go) — assembled at bundle-build time over raw .plr records
	// (backup.ToBundle's computeLeagueShotBaseline), league-constant within a
	// snapshot, like gateBaseline. It feeds shotValue2pt's net term and
	// shotValue3pt (= baseline×1.5).
	shotBaseline float64
	// leagueBlk48 is the league BLK-per-48-player-minutes rate
	// (bundle.Bundle.LeagueBlk48), copied once per game from the bundle.
	// Feeds blockMod in shotValue3pt/2pt (shotdecision.go). A zero value
	// (unwired bundle or synthetically-constructed gameState) is intentional:
	// the defBlkSum cap (≤ 1.5×5×leagueBlk48) forces defBlkSum to 0 when
	// leagueBlk48=0, so blockMod returns 0 — a no-op fallback requiring no
	// separate accessor.
	leagueBlk48 float64
	// bucket3League is the league PF/TOV/FTA/FGA per-48 rates the bucket-3
	// chain reads (bucket3LeagueFor over bundle.Bundle.LeagueRate48), copied
	// once per game. The zero value falls back to the static pins.
	bucket3League bucket3League
	// leagueAST48ByPos is bundle.Bundle.LeagueAST48ByPos, copied once per game;
	// matchupQuality Phase 3 matched-term baseline. Zero bucket → matched term
	// reduces to DefAST48·0.8·fatigue.
	leagueAST48ByPos [6]float64
	// posTwoPtPct is bundle.Bundle.LeaguePosTwoPtPct, copied once per game. The
	// ball-handler pick reads index 1-5. A zero entry (unwired bundle) turns
	// the pick's handling multiplier off (pickBallHandler).
	posTwoPtPct [6]float64
	// usageFlags is the ball-handler pick's usage-dominance flag table. It
	// starts at zero each game and every pick carries it forward; the pl-0010
	// capture shows the same lifetime.
	usageFlags [ballHandlerFlagCount]int
	// ballHandlerTrace is Options.ballHandlerTrace.
	ballHandlerTrace func(ballHandlerInputs, ballHandlerResult)
}

// emit appends e to the game's event stream.
//
// Once the period has rolled (periodEnded), events still belong to the period
// that just ended and carry it at clock 0. That covers the rest of a trip after
// a mid-trip roll, since JSB writes a period's points when the trip is over, and
// the period-end sweep's substitutions after any roll.
func (g *gameState) emit(e result.Event) {
	if g.periodEnded {
		e.Period, e.Clock = g.period-1, 0
	}
	g.events = append(g.events, e)
}

// spendClock takes step seconds off the game clock (gameClock.spend).
func (g *gameState) spendClock(step int, putback bool) {
	c := gameClock{period: g.period, clock: g.clock, periodEnded: g.periodEnded}
	c.spend(step, putback)
	g.period, g.clock, g.periodEnded = c.period, c.clock, c.periodEnded
}

// shotBaselineOrFallback returns the per-game league 2PA/48 shot baseline, or
// leagueBaselineFallback when unset — a zero-value gameState constructed
// directly (as unit tests do), OR a bundle whose LeagueShotBaseline was never
// wired (a hand-built test bundle, or computeLeagueShotBaseline finding no
// qualifying raw records). This guards the shotValue2pt zero divisor: an
// unset baseline must degrade to the documented constant, never to ±Inf
// make-values.
func (g *gameState) shotBaselineOrFallback() float64 {
	if g.shotBaseline > 0 {
		return g.shotBaseline
	}
	return leagueBaselineFallback
}

// fatigueFactor is the shared JSB fatigue curve: (energy/30 + 100) × 0.01,
// capped at 1.0. Negative energy clamps to 0 first, so the result is 1.0 for
// every input, JSB's 480-742 tip-off energies and higher bench values included.
// The curve is a faithful port and stays inert at every energy.
func fatigueFactor(energy int) float64 {
	if energy < 0 {
		energy = 0
	}
	f := (float64(energy)/30.0 + 100.0) * 0.01
	if f > 1.0 {
		f = 1.0
	}
	return f
}
