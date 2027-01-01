package sim

import (
	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/result"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

const (
	quarterSeconds    = 720 // 12:00 regulation quarter
	otSeconds         = 300 // 5:00 overtime period
	regulationPeriods = 4
	maxOvertime       = 20 // hard ceiling so a tied game always terminates
)

// periodStartSeconds is the clock at the start of period: a full quarter in
// regulation and a full overtime period after it.
func periodStartSeconds(period int) int {
	if period > regulationPeriods {
		return otSeconds
	}
	return quarterSeconds
}

// simGame plays one scheduled game: four regulation quarters plus overtime
// while tied, alternating possessions within each period (periodOpeningOffense
// picks each period's opener) and decrementing the clock by a tempo-
// derived possession length. It returns the full event stream and box scores
// (visitor team first), the count of fast-break possessions that fired, and the
// two live teamStates — the latter two are internal observability for tests (the
// live quarter tally lets the conservation test cross-check the event-derived
// box), not part of the result contract.
func simGame(b bundle.Bundle, g bundle.Game, r *rng.RNG) (result.GameResult, int, *teamState, *teamState) {
	return simGameWith(b, g, r, Options{})
}

// resolveBaseTimeMid returns the base time of a game whose bundle lacks the
// base-time inputs (gameBaseTime): the package const baseTimeMid (tempo.go) when
// opts.BaseTimeMid is nil, else the overridden value (the J23 mean-pace re-center
// sweep seam).
// A pure function so "resolves the const when nil" is a direct unit test, not
// through-the-sim.
func resolveBaseTimeMid(opts Options) float64 {
	if opts.BaseTimeMid != nil {
		return *opts.BaseTimeMid
	}
	return baseTimeMid
}

// tipOffWinner returns the index of the team that wins the opening tip, in
// the native routine's own index convention (1 or 2). It takes exactly one raw
// draw and applies the native arithmetic: scale the draw to 0..1 and add 1.
// TestTracePinnedPl0028TipOff pins the draw and the returned index against the
// native capture.
func tipOffWinner(r *rng.RNG) int {
	return randInt(r, 2)
}

// simGameWith is simGame plus the freeze/accumulation Options (freeze.go). A zero
// Options leaves every possession decision byte-identical to simGame; a non-zero
// Options either harvests league-mean derived values (opts.Accum) or substitutes a
// frozen league mean at one or more mechanism arms (opts.Freeze).
func simGameWith(b bundle.Bundle, g bundle.Game, r *rng.RNG, opts Options) (result.GameResult, int, *teamState, *teamState) {
	// The teams play on their game rates. gs.league below keeps the season
	// records, which an injury cut changes.
	players := withGameSettings(b.Players, opts.SettingsDraws)
	visitor := newTeamState(players, g.VisitorTeamID, false)
	home := newTeamState(players, g.HomeTeamID, true)
	// Attach each team's Branch-B usage-shrink rates (bucketweights.go). A team absent
	// from b.Teams (DB-built bundle, or a test bundle with no Teams) leaves them 0 —
	// Branch-B inert. Reading b.Teams here is the only place the loop touches it.
	visitor.drbRate, visitor.astRate = teamRates(b, g.VisitorTeamID)
	home.drbRate, home.astRate = teamRates(b, g.HomeTeamID)
	visitor.team, home.team = teamOf(b, g.VisitorTeamID), teamOf(b, g.HomeTeamID)
	visitor.reboundRates = hasLeagueReboundRates(b)
	home.reboundRates = visitor.reboundRates

	records := opts.EnergyRecords
	if records == nil {
		records = &EnergyRecords{}
	}
	visitor.seedTipOffEnergy(b.Players)
	home.seedTipOffEnergy(b.Players)
	visitor.startGame(records)
	home.startGame(records)

	fv, fh := teammateTermFactors(visitor.roster, home.roster)
	visitor.scaleTeammateTerms(fv)
	home.scaleTeammateTerms(fh)

	gs := &gameState{rng: r, league: b.Players, gameType: g.GameType, freeze: opts.Freeze, accum: opts.Accum, branchB: opts.BranchBAccum, gateCont: opts.GateCont, fastClass: opts.FastClassAccum, threePtDiag: opts.ThreePtDiag, outcomeDiag: opts.OutcomeDiag}
	// The L1 gate-1 baseline is league-constant, so resolve it ONCE per game. The live
	// faithful ORB roll (gs.orebProb) reads gs.gateBaseline on EVERY run (ADR-0058), so
	// this MUST populate unconditionally — a zero baseline biases the sqrt branch and
	// breaks ORB fidelity. The GateBaseline override (nil ⇒ bundle-derived) feeds both
	// the ADR-0058 archive baseline sweep and the counterfactual instrument.
	if opts.GateBaseline != nil {
		gs.gateBaseline = *opts.GateBaseline
	} else {
		gs.gateBaseline = leagueReboundBaseline(b)
	}
	// The shot baseline (league 2PA/48, CEngine+0x6638) is likewise league-
	// constant: it is assembled ONCE per snapshot at bundle-build time, over
	// raw .plr records 1-959 (backup.ToBundle's computeLeagueShotBaseline) —
	// NOT over the bundle's player list, which is a different, larger
	// population. A zero/unwired field (e.g. a hand-built test bundle) falls
	// back to leagueBaselineFallback via shotBaselineOrFallback below.
	gs.shotBaseline = b.LeagueShotBaseline
	gs.leagueBlk48 = b.LeagueBlk48
	gs.bucket3League = bucket3LeagueFor(b.LeagueRate48)
	gs.leagueAST48ByPos = b.LeagueAST48ByPos
	gs.posTwoPtPct = b.LeaguePosTwoPtPct
	gs.ballHandlerTrace = opts.ballHandlerTrace
	gs.subSweepTrace = opts.subSweepTrace

	// JSB builds the substitution ladder once, before the tip. Every sweep
	// reads it. The visitor is the sweep's team 1.
	gs.sweepTeams = [2]*teamState{visitor, home}
	r.SetStateSource(func() map[string]any { return fingerprint(gs, visitor, home) })
	gs.buildSubLadder(ladderInputFor(gs.sweepTeams))
	gs.seatLadderStarters()

	// base_time is one value for the whole game: JSB's base-time ratio when the
	// bundle carries its inputs, else the 13.0 clamp floor (tempo.go).
	// This retired the ADR-0042 roster-dependent teamBaseTime stand-in.
	// But base_time being
	// a per-game constant does NOT mean the possession step is: each possession
	// draws its OWN jittered length from it (FUN_004e42e0 half-court step class,
	// J24 Phase 2 — see possessionTime's docblock); the steal (Phase 3) and
	// DRB-push (Phase 4) fast classes widen the mix further, drawn off the
	// PRIOR possession's outcome below.
	baseTime := gameBaseTime(b, visitor.team, home.team, opts)

	// The tip-off winner opens period 1. Possessions alternate within a period,
	// and periodOpeningOffense resets the opener at every period start. The tip
	// index is 1 for the visitor and 2 for the home team.
	offense, defense := visitor, home
	if tipOffWinner(r) == 2 {
		offense, defense = home, visitor
	}
	tipWinner, tipLoser := offense, defense

	// JSB picks a ball handler once per game, after the tip and before the first
	// possession opening (FUN_004e04e0, called at 94619 with prior handler 0).
	// The engine takes the draw and drops the pick. JSB drops it too in a
	// headless sim: at the top of every normal call FUN_004d8570 overwrites the
	// held handler +0x4c1c from lineup entry +0x63a8 (92937-92939). Only UI code
	// sets +0x63a8 (25608; the constructor zeroes it at 90195), and entry 0
	// holds 0, so every later pick also gets prior handler 0.
	// TestPl0010CapturesHoldNoPriorHandler pins that on the pl-0010 captures.
	if len(offense.players) > 0 {
		_, _ = gs.pickBallHandler(offense, ballHandlerPlayGameStart)
	}

	// playPeriod plays one period from the clock it is given and returns the
	// clock the next one starts at. That is a full period, except after a trip
	// whose offensive rebound already rolled the period: JSB then takes
	// every later step of that trip off the new period's clock, and the new
	// period starts that much shorter.
	playPeriod := func(period, seconds int) int {
		gs.period = period
		gs.clock = seconds
		gs.periodEnded = false
		visitor.teamFouls, home.teamFouls = 0, 0 // JSB 5.60 team-foul reset at each period advance (94467-94468)
		prevOutcome := periodOpeningOutcome(period)
		offense, defense = periodOpeningOffense(period, tipWinner, tipLoser)
		for !gs.periodEnded {
			// One-iteration offset: prevOutcome going INTO possession() this
			// iteration is what armed (or didn't) THIS possession's fast break —
			// so it's also what governs THIS possession's step class, drawn
			// below. The value RETURNED by possession() (how THIS one ended)
			// only takes effect as prevOutcome on the NEXT iteration.
			// JSB sets its clock-redraw flag at the top of the possession, off
			// the score and clock before any of it is played.
			gs.lateLeadRedraw = lateLead(period, gs.clock, offense.score-defense.score)
			outcome := possession(gs, offense, defense, period-1, prevOutcome)

			// Per-possession step draw, routed by prevOutcome (the outcome that
			// armed THIS possession) and the per-possession gate flags
			// gs.drbPushFired / gs.stealPushFired (set by THIS iteration's
			// possession() call above — see its docblock and state.go's field
			// comments):
			//   - possSteal AND gs.stealPushFired: the possession followed a
			//     steal AND the transitionOpening roll passed (captured
			//     once in possession() as gs.stealPushFired — §1d faithful per
			//     jsb-J24-arming-share-RE-20260717.md: the 5.60 binary arms
			//     +0x4be4 unconditionally for steals and runs the SAME gate as
			//     DRB) → code-7 {3,4,5}s, counted in DRBPushClass alongside
			//     DRB survivors (steal and DRB survivors share code 7).
			//   - possSteal AND NOT gs.stealPushFired: the roll failed → half-court
			//     step (same as a failed-DRB possession).
			//   - gs.drbPushFired (prevOutcome == possDRB or possGameStart): the
			//     opening roll passed → transition-push class, {3,4,5}s
			//     (FUN_004e42e0 code 7, J24 Phase 4, strategy_adj from the offense's bundle Team — see
			//     transition.go's transitionOpening docblock). Steal and DRB
			//     survivors both count in DRBPushClass.
			//   - default (possNormal, or an armed possession whose roll failed):
			//     half-court jittered step (J24 Phase 2).
			//
			// Ordering note: possession() (called above, this same iteration)
			// already read prevOutcome to decide which flag to capture, so both
			// flags reflect exactly the possession whose step is being drawn
			// here — no additional offset beyond the existing one documented above.
			var step int
			switch {
			case prevOutcome == possSteal:
				// §1d faithful: steal-armed possessions run the SAME opening roll
				// (transitionOpening) as DRB (captured once in possession() as
				// gs.stealPushFired). A pass → code-7 {3,4,5}s (FUN_004e42e0),
				// counted in DRBPushClass alongside DRB survivors (steal & DRB
				// survivors share code 7 in the 5.60 binary). A fail → half-court
				// step. The old
				// unconditional r.IntN(3) StealClass routing was the J24 §1d
				// wrong-class stand-in and is removed.
				if gs.stealPushFired {
					step = transitionPushStep(r) // code-7 {3,4,5}s (steal-sourced, gated — §1d faithful)
					if gs.fastClass != nil {
						gs.fastClass.DRBPushClass++
						gs.fastClass.TotalPossessions++
					}
				} else {
					step = possessionTime(baseTime, r) // gate failed → half-court
					if gs.fastClass != nil {
						gs.fastClass.HalfCourt++
						gs.fastClass.TotalPossessions++
					}
				}
			case gs.drbPushFired:
				step = transitionPushStep(r) // DRB push (code 7): {3,4,5}s
				if gs.fastClass != nil {
					gs.fastClass.DRBPushClass++
					gs.fastClass.TotalPossessions++
				}
			default:
				step = possessionTime(baseTime, r) // half-court jitter (Phase 2)
				if gs.fastClass != nil {
					gs.fastClass.HalfCourt++
					gs.fastClass.TotalPossessions++
				}
			}
			if gs.lateLeadRedraw {
				step = lateLeadStep(r)
				gs.lateLeadRedraw = false
			}
			prevOutcome = outcome
			retained := outcome == possRetained
			if retained {
				prevOutcome = possNormal // the retained possession starts with no break armed
			}

			// Energy and minutes for this step settle at the next sweep
			// (runSubSweep), so the step only moves the clock.
			if !retained {
				offense, defense = defense, offense
			}
			gs.spendClock(step, false)
		}
		// JSB runs the substitution sweep when a period ends, right after the
		// last step draw. The period and clock already read the next period:
		// the last step rolled to it, or an earlier rebound step did. It runs after period 4 even when the game ends there.
		gs.runSubSweep(gs.period, gs.clock)
		gs.emit(result.Event{Kind: result.EventPeriodBoundary, Period: period, Clock: 0})
		return gs.clock
	}

	seconds := quarterSeconds
	for period := 1; period <= regulationPeriods; period++ {
		if period == 3 { // halftime: full energy restore for both teams
			visitor.restoreFull()
			home.restoreFull()
		}
		seconds = playPeriod(period, seconds)
	}
	for ot := 1; ot <= maxOvertime && visitor.score == home.score; ot++ {
		playPeriod(regulationPeriods+ot, otSeconds)
	}

	// JSB settles energy once more when the game ends. The last sweep already
	// settled to this time, so nothing drains, but that sweep may have benched
	// players, and the bench-recovery cap now runs on them.
	gs.updateEnergy(gs.period, gs.clock)

	visitor.finalizeMinutes()
	home.finalizeMinutes()

	// The box score is derived purely from the event stream, joined with each
	// team's roster metadata (PID/Pos set at construction, GameMIN by
	// finalizeMinutes). The live teamState.boxes carry only that metadata now.
	playerBoxes, teamBoxes := aggregateBoxes(gs.events, rosterMetaOf(visitor), rosterMetaOf(home))

	gr := result.GameResult{
		Date:          g.Date,
		HomeTeamID:    g.HomeTeamID,
		VisitorTeamID: g.VisitorTeamID,
		GameOfThatDay: 1,
		SimGameType:   int(g.GameType),
		Events:        gs.events,
		PlayerBoxes:   playerBoxes,
		TeamBoxes:     teamBoxes,
		Injuries:      aggregateInjuries(gs.events),
	}
	return gr, gs.transitions, visitor, home
}

// teamRates returns the team's per-48 DRB/AST rates from b.Teams (the Branch-B
// usage-shrink inputs), or (0, 0) when the team is absent — leaving Branch-B inert.
// Linear scan: b.Teams holds ≤ a league's worth of teams, looked up twice per game.
func teamRates(b bundle.Bundle, teamID int) (drbRate, astRate float64) {
	for _, t := range b.Teams {
		if t.TeamID == teamID {
			return t.DRBRate, t.ASTRate
		}
	}
	return 0, 0
}

// teamOf returns the team's b.Teams entry, or nil when the team is absent (the
// bucket-3 chain then keeps the rating path).
func teamOf(b bundle.Bundle, teamID int) *bundle.Team {
	for i := range b.Teams {
		if b.Teams[i].TeamID == teamID {
			return &b.Teams[i]
		}
	}
	return nil
}

// rosterMetaOf snapshots a team's roster metadata (identity, position, finalized
// minutes) in bundle order for the box aggregator.
func rosterMetaOf(t *teamState) rosterMeta {
	rm := rosterMeta{teamID: t.teamID, isHome: t.isHome, players: make([]playerMeta, 0, len(t.boxes)), undressed: t.undressed}
	for _, b := range t.boxes {
		rm.players = append(rm.players, playerMeta{PID: b.PID, Pos: b.Pos, GameMIN: b.GameMIN})
	}
	return rm
}

// periodOpeningOutcome returns the state of JSB flag +0x4be4 that the first
// possession of a period finds. The constructor FUN_004cee00 arms it (line
// 90224), so period 1 opens armed. The period-advance block of FUN_004d8570
// clears it whenever the new period number exceeds 1 (94386-94400), and no
// write sits between that clear and the next possession, so every later
// period, overtime included, opens unarmed. That later-period claim rests on
// the static read. Captures pl-0019, pl-0020 and pl-0045 carry the period, but
// none of them records this outcome.
func periodOpeningOutcome(period int) possOutcome {
	if period == 1 && newEngineInit().fastBreakArmed {
		return possGameStart // armed by the constructor
	}
	return possNormal // cleared by the period-advance block
}

// periodOpeningOffense returns the team on offense for the first possession of
// a period, and its opponent. JSB keeps the opening team in +0x48: the tip-off
// sets it to the winner (94603-94608), and the period-advance block of
// FUN_004d8570 flips it between 1 and 2 and copies it into the offense slot
// +0x33e4 whenever the new period exceeds 1 (94386-94397). That copy overwrites
// the end-of-possession swap (94373). The only other writers of +0x33e4 are the
// constructor (90231) and the side toggle FUN_004d6ee0 (92121), and every call
// that reaches the toggle from FUN_004d8570 sits above the period-advance
// block. +0x4c19, the tip-done flag, is written only at 90279 and 94604, so
// overtime has no second jump ball. The overtime rewind in FUN_004e42e0
// (98430-98435) can only cancel a period advance made in that same call, since
// its elapsed step is at least one second, so every period that starts gets one
// flip. Odd periods, overtime included, open with the tip winner and even
// periods with the tip loser. The capture
// engine/testdata/jsb-captures/period-opening-offense.jsonl pins this rule
// for periods 1 to 4 and for the advance into period 5:
// TestTracePinnedPeriodOpeningOffense compares it with the offense side JSB
// held at the first trip of each period, and with the side it held when the
// last trip of period 4 returned. No captured trip starts in overtime, so
// later overtime periods rest on the static read.
func periodOpeningOffense(period int, tipWinner, tipLoser *teamState) (offense, defense *teamState) {
	if period%2 == 1 {
		return tipWinner, tipLoser
	}
	return tipLoser, tipWinner
}
