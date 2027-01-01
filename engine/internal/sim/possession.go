package sim

import (
	"github.com/a-jay85/IBL5/engine/internal/result"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// maxOffensiveRebounds caps offensive-rebound continuations within a single
// trip, guaranteeing the inner loop terminates even on a pathological roster.
const maxOffensiveRebounds = 8

// defenderAtSlot returns the defender sharing the ball-handler's slot, falling
// back to the first defender when no exact match exists (short lineup).
func defenderAtSlot(d *teamState, slot int) onCourt {
	for _, p := range d.players {
		if p.slot == slot {
			return p
		}
	}
	return d.players[0]
}

// guardAtSlot returns the player whose defense ratings the net advantage reads
// for def's slot. That is def, except after a closing refill of this lineup,
// when JSB still reads the player the refill replaced (staleGuards).
func (t *teamState) guardAtSlot(def onCourt) onCourt {
	if def.slot < 1 || def.slot > len(t.staleGuards) {
		return def
	}
	p, ok := t.playerByPID[t.staleGuards[def.slot-1]]
	if !ok {
		return def
	}
	return onCourt{Player: p, slot: def.slot}
}

// threePtPropensity is the share of a player's attempts that are 3-pointers,
// from r_3ga / (r_fga + r_3ga). An unrated roster defaults to 0.25 so the engine
// still attempts some 3s without dividing by zero.
func threePtPropensity(p onCourt) float64 {
	denom := p.FGA + p.TGA
	if denom <= 0 {
		return 0.25
	}
	return float64(p.TGA) / float64(denom)
}

// playBuckets assembles the 2pt/3pt/foul play-outcome bucket weights for one
// attempt. The 2pt weight is the handler's +0xD90 composite with no home-court
// term: in FUN_004e1ba0 the param_5==1 block (decompile :97157-97161) moves
// only e88 (code 3) and e80 (code 4). Capture pl-0011 agrees: every record has
// hca=1, and each handler that shows up on both offense teams carries the same
// 2pt weight. HCA reaches the outcome only through those two weights:
//   - hca (RAW ±0.2) feeds the foul bucket, where the base (leg B) and offQ (leg C)
//     carry the raw delta on the faithful CEngine TOV48 basis — see foulBucketWeight.
//   - hcaScaled (= hca·hcaSite2BasisScale) feeds only the rating-path and-one
//     stand-in (halfCourtAndOneWeight), used when the bucket-3 chain cannot run.
//
// Both are 0 in an ASG (hcaDelta returns 0). The transition path passes the raw
// hca, which capture pl-0011 pins at 1 on every call, and 0 for hcaScaled. andOneW is JSB index 3, drawn before the index-4
// foul weight (andOneAndFoulWeights). hca doubles as hcaRaw for the bucket-3 leg D:
// hcaDelta returns the raw ±hcaMagnitude, JSB's (2·team−3)·C+0x18b58.
//
// allow3pt is false on a fast break (3pt path excluded).
//
// BranchB is an OFF-by-default diagnostic. When active it passes the foul weight
// through branchBShrink; acceptable because BranchB is not exercised by any shipped
// path, golden snapshot, or sign gate. BranchB and freeze arms are exclusive.
func (gs *gameState) playBuckets(bh onCourt, offense, defense *teamState, hca, hcaScaled, mq float64, allow3pt, halfCourt bool) (twoPtW, threePtW, tovW, foulW float64) {
	raw3pt := 0.0
	if allow3pt {
		raw3pt = threePtBucketWeight(bh)
	}
	// foulW is live code 3 (foul); tov is live code 4 (turnover, foulBucketWeight).
	foulW, tov := andOneAndFoulWeights(bh, offense.players, defense.players, defense.team, gs.bucket3League, hca, hca, hcaScaled, mq, halfCourt, gs.rng)
	if !gs.freeze.BranchB {
		tov = gs.recordFoulWeight(tov)
		return twoPtBucketWeight(bh), raw3pt, tov, foulW
	}
	raw2pt := twoPtBucketWeight(bh)
	s2, s3, sf := gs.branchBShrink(raw2pt, raw3pt, tov, offense.drbRate, offense.astRate, bh.TransOff)
	return s2, s3, sf, foulW
}

// possOutcome classifies how a possession ended, so the caller can route both
// the next possession's fast-break eligibility (fbPending, unchanged) and its
// step-class draw (J24 Phase 3+): a steal arms the FAST steal-transition class
// (0-2s, Phase 3), a defensive rebound arms the DRB-push class (2-4s, Phase 4),
// and everything else (a make or a non-arming turnover) draws the normal
// half-court jittered step.
type possOutcome int

const (
	possNormal    possOutcome = iota // ended in make / non-arming turnover — no break armed
	possSteal                        // ended in a steal -> arms steal fast break (step 0-2)
	possDRB                          // ended in a defensive rebound -> arms DRB push (step 2-4, Phase 4)
	possGameStart                    // input only: flag +0x4be4 armed by the game constructor (FUN_004cee00); possession() never returns it
	// possRetained: a non-shooting foul below the bonus. JSB ends the
	// possession there, takes the step draw this possession's class calls for,
	// and starts a new possession for the same offense with no break armed:
	// clock step, opening rand_int(2), then a fresh ball-handler pick (parity
	// row pl-0025). The game loop keeps the offense and feeds possNormal on.
	possRetained
)

// doForcedMakeMax is the rand_int upper bound for Mechanism 2B (forced-make DO check).
// 5.60 source: FUN_0047f5a0() (rand_int) at possession_handler_RAW.c:224.
//
// PINNED (J17c, objdump of jsb_560/app/jumpshot.exe, 2026-07-20): the rand_int
// argument is `pushl $0xa` at VA 0x4d87fc — the sole argument feeding the
// `calll 0x47f5a0` at 0x4d881c — so the bound is 10, NOT the earlier 120 estimate.
// rand_int returns [1,bound] (FUN_0047f5a0 = __ftol(rand()) + 1), so Go's
// rng.IntN(10)+1 ∈ [1,10] is byte-faithful. The gate at 0x4d8821 (`cmpl %edi,%eax`;
// edi=bh.DriveOff, eax=rand) sets forcedMake (movb $0x1,0x16(%esp) at 0x4d8825)
// when DriveOff < rand. Full derivation: jsb-native/re-artifacts/
// jsb-J17-forcing-gate-RE-20260720.md. DriveOff is a small-integer rating
// (~[0,13]), so at bound 10 the mechanism is selective (fires only for low-DO
// handlers) rather than near-always as the 120 estimate produced.
const doForcedMakeMax = 10

// randInt ports JSB's integer rand_int(bound), FUN_0047f5a0, from one raw draw: scale the
// draw by 1/32768, multiply by bound, truncate toward zero, add one. For
// bound >= 1 the result is uniform in 1..bound. The product raw*bound fits
// exactly in a float64 and 1/32768 is a power of two, so the result does not
// depend on floating-point precision.
func randInt(r *rng.RNG, bound int) int {
	return randIntFromRaw(r.Raw(), bound)
}

// randIntFromRaw is randInt's arithmetic on a raw draw already taken.
func randIntFromRaw(raw, bound int) int {
	return int(float64(raw)*(1.0/32768)*float64(bound)) + 1
}

// lateGameForcing returns (forcedMake, shotClock) flags for a half-court crunch-time
// possession per 5.60's game-state foul-coupling mechanisms.
//
// Mechanism 1 (param_8 clock-expiry, J5-pinned): clock < 4 → shotClock.
// Mechanism 2A (trailing-by-3): Q4+, clock < 25, scoreDiff == -3 → shotClock.
//
//	Trailing offense heaves a 3 to tie, or gets fouled for 2 FTs by leading defense.
//
// Mechanism 2B (leading-by-1-3): Q4+, clock < 25, scoreDiff ∈ [1,3],
//
//	bh.DriveOff < rand_int(doForcedMakeMax) → forcedMake. Low-DO players fire more.
//	forcedFoulFires (foulvolume.go) holds the period, clock and margin gate. The
//	caller turns forcedMake into a non-shooting foul (JSB 93458, J27).
//
// scoreDiff = offense.score − defense.score (positive = offense leading).
// The half-court and the fast-break path both call this once per possession.
func (gs *gameState) lateGameForcing(scoreDiff int, bh onCourt) (forcedMake, shotClock bool) {
	// Mechanism 1: clock expiry (fires regardless of period/margin)
	if gs.clock < 4 {
		shotClock = true
	}
	// Mechanisms 2A/2B: late-game crunch block (Q4 or OT, < 25 seconds)
	if gs.period >= forcedFoulMinPeriod && gs.clock < forcedFoulClockLimit {
		switch {
		case scoreDiff == -3:
			shotClock = true
		case forcedFoulFires(gs.period, gs.clock, scoreDiff):
			// 5.60: local_15e=1 when bh.DriveOff < rand_int(max)
			if bh.DriveOff < randInt(gs.rng, doForcedMakeMax) {
				forcedMake = true
			}
		}
	}
	return
}

// possession resolves one offensive trip: ball-handler selection, shot-type and
// matchup resolution, the play-outcome path, and any free throws or rebounds.
// Offensive rebounds continue the trip; a made shot, defensive rebound, or
// turnover ends it. The caller flips possession after every trip.
//
// prev models flag +0x4be4 as the possession finds it: possGameStart is the
// constructor arm, possDRB and possSteal are set by the prior possession, and
// possNormal means clear. The opening draws a coin on every possession, and a
// slot and a roll only when armed (fbPending). A passing roll runs the fast
// break with the rolled player as ball handler; otherwise the possession falls
// through to the normal half-court loop. The named return outcome re-arms
// possSteal or possDRB when THIS possession ends via a steal or a defensive
// rebound respectively (the team that gained the ball gets the next break); it
// also lets the caller (gameloop.go) route the NEXT possession's step-class draw
// off how THIS one ended.
func possession(gs *gameState, offense, defense *teamState, periodIdx int, prev possOutcome) (outcome possOutcome) {
	gs.offense = offense
	fbPending := prev != possNormal
	// Reset on EVERY call (not just the DRB-armed branch below) so a stale
	// true from a prior possession never leaks into this one, including the
	// empty-roster early return.
	gs.drbPushFired = false
	gs.stealPushFired = false
	gs.ftMissRebound = false
	if len(offense.players) == 0 || len(defense.players) == 0 {
		return possNormal
	}
	gs.emit(result.Event{
		Kind: result.EventPossessionStart, Period: gs.period, Clock: gs.clock, TeamID: offense.teamID,
	})

	// The opening: a rand_int(2) on every possession, then a slot pick and a
	// break roll while flag +0x4be4 is armed. Call it exactly once per possession.
	op := transitionOpening(offense, gs.gameType, fbPending, gs.rng)
	gs.openingCoin = op.coin
	if fbPending {
		if prev == possDRB || prev == possGameStart {
			gs.drbPushFired = op.fired // code-7 clock class
		}
		if prev == possSteal {
			gs.stealPushFired = op.fired // steal-sourced code-7 clock class
		}
		if op.fired {
			return gs.runTransitionPossession(offense, defense, periodIdx, op.handler)
		}
	}

	bh, call := gs.pickBallHandler(offense, ballHandlerPlayPossession)
	// JSB rolls the late-game forcing once, right after it picks the ball
	// handler (0x4d8794), and keeps the flags for the whole trip.
	fm, sc := gs.lateGameForcing(offense.score-defense.score, bh)
	if fm {
		gs.lateLeadRedraw = false // 0x4d889c: a forced trip keeps its normal clock step
	}
	for trip := 0; trip <= maxOffensiveRebounds; trip++ {
		// trip 0 is the initial attempt; trip > 0 is reached via a `continue`
		// after an offensive rebound, so the attempt is a putback continuation.
		origin := result.OriginInitial
		if trip > 0 {
			origin = result.OriginOffReb
		}
		scoreDiff := offense.score - defense.score
		matched := defenderAtSlot(defense, bh.slot)
		// JSB moves the handler's offense ratings by their own game plan here
		// (FUN_004e4a30, called at decompile 93077). The call sits inside the trip
		// loop, so an offensive rebound rolls it again for the new handler. The
		// shot-type pick and the net advantage read the moved ratings. Every other
		// read of the handler uses bh.
		bhPlan := gs.staffOffense(offenseGamePlan(bh, gs.rng), trip, offense, defense)
		pt := call.pickShotType(trip > 0, bh, bhPlan, matched, gs.rng)
		pass := selectPassTarget(passTargetInputsFor(offense.players), bh.slot, gs.rng)
		gs.setAssister(offense, pass, trip)
		// The JSB draw stream holds no defender roll between the pass pick and
		// the outcome roll: the play-outcome selector's first draw is the
		// defensive lineup sum's randInt (parity row pl-0029). The slot-matched
		// defender stands in until the foul-time defender pick is ported.
		def := matched

		penalty := positionPenalty(bh)
		// Playoff net×1.25 lives in netAdvantage and feeds shot_value only — matching
		// JSB, where net enters solely via shot_value (+0xD90 is an independent
		// offensive-rate composite). The 2pt bucket weight is now net-free (see
		// bucketweights.go), so the playoff multiplier no longer amplifies it.
		// The usage-dominance shift runs after the play-type pick: it moves the
		// ball handler's OO, DO and PO for the net advantage and feeds Phase 4 of
		// the matchup quality.
		phase4, shifted := gs.usageAdjustFor(bhPlan, offense, defense)
		mq := matchupQuality(bh, pass, offense.players, gs.leagueAST48ByPos, phase4)

		// defBlkSum is the defending lineup's block sum (parity row pl-0031):
		// the running sum of DE8 (BLK/MIN×48), rescaled when it passes
		// 1.5×(5×leagueBlk48). A foul, steal or injury sweep can change the
		// lineup in the middle of a possession, so every trip reads it again.
		// The routine's draw comes later, from liveBlockLineupSum on each 2pt
		// and 3pt attempt.
		defBlkSum := gs.defBlockSum(defense.players)

		// Home-court advantage (raw delta = +0.2 home / −0.2 away, 0 for ASG),
		// decompile :97157-97164. The 2pt weight takes none of it (playBuckets).
		// The foul base (leg B) and offQ (leg C) take the RAW delta inside
		// foulBucketWeight, and the ported and-one chain (leg D) adds the RAW
		// delta to e88. hcaScaled feeds only the rating-path and-one stand-in
		// (halfCourtAndOneWeight, hcaSite2BasisScale in gametype.go).
		hca := hcaDelta(gs.gameType, offense.isHome)
		hcaScaled := hca * hcaSite2BasisScale
		twoPtW, threePtW, tovW, foulW := gs.playBuckets(bh, offense, defense, hca, hcaScaled, mq, true, true)
		// Putback 3pt IS suppressed by default (JSB 5.60 faithful — ADJUDICATION
		// 2026-07-23). FUN_004e1ba0's reject-retry clause: param_3 (= local_15c, the
		// OReb continuation flag, pushed as edi at 0x4d8f7e) == '\x01' → reject
		// outcomes 2 and 4, restricting an OReb putback to {1,3} = {2pt, foul}.
		// The 2026-07-22 removal of this zero was itself the misread: the caller's
		// shot-clock clear at 0x4d8f2c is a livelock guard (with both param_3==1 and
		// param_8==1 live every outcome would be rejected), not evidence of a widened
		// bucket set. The 2026-07-23 adjudication (param_6 is a double, consuming two
		// stack slots — shifting naive slot→param mapping) reversed the removal.
		// Proof: jsb-native/re-artifacts/jsb-J24-transition-3pt-ADJUDICATION-20260723.md.
		// Set UnfaithfulPutback3pt=true to restore the 2026-07-22-to-2026-07-23
		// reachable-3pt behavior as an A/B arm only.
		// The selector keeps the 3pt weight in its roll total and rejects a
		// putback's 3pt and turnover codes by rolling again (parity row pl-0011),
		// so the putback flag goes to the selector and threePtW stays whole.
		putback := origin == result.OriginOffReb && !gs.freeze.UnfaithfulPutback3pt
		in := outcomeInputs{
			twoPtWeight:    twoPtW,
			threePtWeight:  threePtW,
			foulWeight:     foulW, // JSB index 3: FUN_004e1ba0 e88 -> e90, rating path when DF0 or lineup D78 is undefined
			turnoverWeight: tovW,
			overrideRating: bh.DF8,
			overrideArmed:  true,
		}
		if gs.outcomeDiag != nil {
			// eligible3pt is false exactly when the selector rejects a putback 3pt —
			// the faithful default (UnfaithfulPutback3pt=false); true only when
			// UnfaithfulPutback3pt is set (the A/B arm). The diagnostic records the 3pt
			// weight as 0 on an ineligible trip, as it did before the selector port.
			diag3pt := threePtW
			if putback {
				diag3pt = 0
			}
			gs.outcomeDiag.Add(twoPtW, diag3pt, tovW, in.foulWeight, !putback, false /*transition*/, bh.RealLifeMIN == 0)
		}

		// JSB clears the shot-clock flag on a putback before the selector call:
		// with both flags set the selector would reject every code. The forced-make
		// flag never reaches the selector; the fm branch below overrides the path.
		path := selectOutcome(in, putback, sc && !putback, false, gs.freeze.SuppressW4Rescale, gs.rng)
		if pathObserver != nil {
			pathObserver(path, false)
		}
		// The slot-matched defender's game plan settings move their defense
		// ratings here, whatever the outcome code. guard feeds the net advantage
		// only; every later read of the defender uses def.
		guard := gs.staffDefense(defenseGamePlan(defense.guardAtSlot(def), gs.rng), defense)
		net := netAdvantage(pt, shifted, guard, penalty, false, gs.gameType)
		// Make/foul/turnover arms route through the gameState freeze wrappers
		// (freeze.go): live values in the normal/baseline path, league-mean
		// substitutes when an arm is frozen for the ADR-0043 attribution.
		sv2 := gs.makeValue2pt(bh, twoPtValueInputs{
			net: net, mq: mq, homeShift: hcaShotShift(gs.gameType, offense.isHome),
			clutch: bh.Clutch, period: gs.period, scoreDiff: scoreDiff,
			leagueBlk48: gs.leagueBlk48, defBlkSum: defBlkSum,
		}, origin)
		if fm {
			// JSB 93458: local_15e == 1 jumps to the foul handler (LAB_004d9d4d)
			// whatever outcome FUN_004e1ba0 drew, and 93478 clears the shooting
			// flag. The trailing defense fouls on purpose: a non-shooting foul
			// that shoots 2 FTs only in the bonus (foulvolume.go).
			if path == outcomeFoul {
				observePathEnd(path, pathEndFoul)
			} else {
				observePathEnd(path, pathEndForcedFoul)
			}
			if !gs.resolveFoul(offense, defense, bh, def, 2, false, true, periodIdx) {
				return possRetained // below the bonus: offense keeps the ball in a new possession
			}
			cont, next, end := gs.ftRebound(offense, defense, periodIdx) // missed last FT: rebound
			if cont {
				bh = next
				continue
			}
			return end
		}
		switch path {
		case outcome2pt:
			// JSB runs the block sum between the outcome roll and the make roll.
			// sv2 already holds its value; this call adds its one draw.
			gs.liveBlockLineupSum(defense.players)
			made, _ := gs.shotAttempt(offense, defense, bh, sv2, result.ShotTwoPoint, origin, periodIdx)
			if made && andOneMadeTwoRoll(gs.rng) { // JSB made-2pt roll: and-one
				madeShotTextDraw(gs.rng, true, true) // play-by-play line for the and-one make
				gs.resolveFoulAt(offense, defense, bh, def, 1, true, false, false, periodIdx, result.FoulSiteAndOneMadeTwo)
				observePathEnd(path, pathEndAndOne)
				cont, next, end := gs.ftRebound(offense, defense, periodIdx) // missed and-one FT: rebound
				if cont {
					bh = next
					continue
				}
				return end
			}
			if !made {
				gs.creditBlock(offense, defense, bh, def)
				cont, next, end := gs.rebound(offense, defense, periodIdx)
				if cont {
					bh = next
					continue
				}
				return end // DRB-push fast break pending when a defensive board's roll passed
			}
			return possNormal // made shot
		case outcome3pt:
			// sv computed ONCE and passed to both the roll and the diag — eliminates any
			// "diag sv differs from roll sv" branch. Diag recorded AFTER the roll so it
			// captures the roll's actual make verdict and fatigue (it issues no rng draw,
			// so post-roll ordering keeps the GameResult byte-identical).
			// JSB runs the block sum between the outcome roll and the make roll.
			defBlkSum = gs.liveBlockLineupSum(defense.players)
			// A late-clock three takes 4 off the net (0x4d93c6). JSB clears the
			// flag on a putback.
			net3 := net
			if sc && !putback {
				net3 = netAdvantage(pt, shifted, guard, penalty, true, gs.gameType)
			}
			sv := shotValue3pt(net3, bh.D80, hcaShotShift(gs.gameType, offense.isHome), gs.shotBaselineOrFallback(), gs.leagueBlk48, defBlkSum)
			res := gs.threePtShot(offense, defense, bh, def, sv, origin, periodIdx)
			if res == threePtFouled {
				// JSB 94102-94150: fouled missed 3, FTs already shot. A missed
				// last FT goes to the rebound.
				cont, next, end := gs.ftRebound(offense, defense, periodIdx)
				if cont {
					bh = next
					continue
				}
				return end
			}
			made := res == threePtMade
			if gs.threePtDiag != nil {
				b3 := gs.shotBaselineOrFallback() * 1.5
				netTerm := net * netToShotValue / b3
				blockTerm := blockMod(b3, gs.leagueBlk48, defBlkSum)
				gs.threePtDiag.Add(float64(bh.D80), netTerm, blockTerm, made, fatigueFactor(bh.Stamina), sv)
			}
			if !made {
				cont, next, end := gs.rebound(offense, defense, periodIdx)
				if cont {
					bh = next
					continue
				}
				return end // DRB-push fast break pending when a defensive board's roll passed
			}
			// Made three. On a four-point play a missed FT goes to the
			// rebound; otherwise ftRebound draws nothing and returns possNormal.
			cont, next, end := gs.ftRebound(offense, defense, periodIdx)
			if cont {
				bh = next
				continue
			}
			return end
		case outcomeFoul:
			// Live code 3: every return goes to the foul handler (0x4d9ea2).
			observePathEnd(path, pathEndFoul)
			if !gs.resolveFoul(offense, defense, bh, def, 2, false, fm, periodIdx) {
				return possRetained // below the bonus: offense keeps the ball in a new possession
			}
			cont, next, end := gs.ftRebound(offense, defense, periodIdx) // missed last FT: rebound
			if cont {
				bh = next
				continue
			}
			return end
		case outcomeTurnover:
			// Live code 4: offensive foul, steal, or plain turnover (steal.go).
			if gs.resolveTurnoverPath(offense, defense, bh, path) {
				return possSteal // steal → steal fast-break pending for the defense
			}
			return possNormal
		case outcomeOverride:
			return gs.resolveInjury(offense, bh) // code 5: the handler is hurt and the offense keeps the ball
		}
	}
	return possNormal
}

// shotAttempt records a field-goal attempt of the given type, rolls make/miss,
// and scores points on a make. It emits the attempt event (the box-score
// Game2GA/Game3GA counters are derived from it by aggregateBoxes). It returns
// (made, ended): ended is always true for a single attempt; made distinguishes a
// basket from a miss so the caller can route a miss to the rebound phase.
func (gs *gameState) shotAttempt(offense, defense *teamState, shooter onCourt, shotValue float64, st result.ShotType, origin result.ShotOrigin, periodIdx int) (made, ended bool) {
	gs.emit(result.Event{
		Kind: result.EventShotAttempt, Period: gs.period, Clock: gs.clock,
		TeamID: offense.teamID, PlayerID: shooter.PID, ShotType: st, Origin: origin,
	})
	// FG make uses BASE stamina fatigue (per spec, distinct from the live-energy
	// outcome weights/selectors) inside shotDecision.
	if gs.fieldGoalMade(shooter, shotValue, shotVarietySpan(shooter, st)) {
		gs.creditMadeFieldGoal(offense, shooter, st, origin, periodIdx)
		return true, true
	}
	gs.emit(result.Event{
		Kind: result.EventShotMiss, Period: gs.period, Clock: gs.clock,
		TeamID: offense.teamID, PlayerID: shooter.PID, ShotType: st, Origin: origin,
	})
	return false, true
}

// creditMadeFieldGoal scores the points (live score, read for clutch/OT) and
// emits the make event. The box-score Game2GM/Game3GM counters are derived
// from that event by aggregateBoxes — no box row is written here.
func (gs *gameState) creditMadeFieldGoal(offense *teamState, shooter onCourt, st result.ShotType, origin result.ShotOrigin, periodIdx int) {
	pts := 2
	if st == result.ShotThree {
		pts = 3
	}
	offense.addPeriodPoints(periodIdx, pts)
	gs.emit(result.Event{
		Kind: result.EventShotMake, Period: gs.period, Clock: gs.clock,
		TeamID: offense.teamID, PlayerID: shooter.PID, ShotType: st, Origin: origin,
		AssistID: gs.assistPID,
	})
}

// setAssister records who gets the assist if this trip's shot goes in: the
// player in the passTarget slot. JSB gives none when the pick is 0 (no pass) or
// on a putback (FUN_004d7750's callers at 0x4d96a1 and 0x4d99a4).
func (gs *gameState) setAssister(offense *teamState, passTarget, trip int) {
	gs.assistPID = 0
	if passTarget == 0 || trip > 0 {
		return
	}
	for _, p := range offense.players {
		if p.slot == passTarget {
			gs.assistPID = p.PID
			return
		}
	}
}

// chargeFoul charges a personal foul to defender (feeding foul-out and
// foul-trouble substitution) and emits the EventFoul that box PF is built from.
// site tags the event with the engine site that charged it (json:"-", so it
// never reaches serialized output).
func (gs *gameState) chargeFoul(defense *teamState, defender onCourt, site result.FoulSite) {
	tallyFoul(defense, defender)
	gs.emitFoul(defense, defender, site)
}

// tallyFoul adds one to defender's live PF tally, the count foul-out and the
// substitution sweep's foul-trouble tests read. Box PF is event-derived.
func tallyFoul(defense *teamState, defender onCourt) {
	defense.fouls[defender.PID]++
}

// emitFoul emits the EventFoul that box PF is built from, without touching
// the live tally.
func (gs *gameState) emitFoul(defense *teamState, defender onCourt, site result.FoulSite) {
	gs.emit(result.Event{
		Kind: result.EventFoul, Period: gs.period, Clock: gs.clock,
		TeamID: defense.teamID, PlayerID: defender.PID, FoulSite: site,
	})
}

// freeThrows emits the foul charged to the contesting defender and resolves n
// free-throw attempts for the shooter, scoring each make. It emits the foul and
// free-throw events (the latter carrying FTAttempts/FTMade so aggregateBoxes can
// reconstruct GamePF/GameFTA/GameFTM); only the live score is mutated here.
//
// JSB reads the shooter's player record at each attempt, after the foul's
// substitution sweep has settled energy (parity row pl-0019). The shooter
// argument was copied before that sweep, so its energy is refreshed here. This
// also covers a shooter the sweep just benched, who still shoots.
func (gs *gameState) freeThrows(offense, defense *teamState, shooter, defender onCourt, n, periodIdx int, site result.FoulSite) {
	gs.emitFoul(defense, defender, site) // resolveFoulAt tallied the foul before the sweep
	if live, ok := offense.energy[shooter.PID]; ok {
		shooter.energy = int(live)
	}
	made, lastMissed := shootFreeThrowsLast(shooter, n, gs.rng)
	gs.ftMissRebound = lastMissed
	offense.addPeriodPoints(periodIdx, made)
	gs.emit(result.Event{
		Kind: result.EventFreeThrow, Period: gs.period, Clock: gs.clock,
		TeamID: offense.teamID, PlayerID: shooter.PID, ShotType: result.ShotFreeThrow,
		FTAttempts: n, FTMade: made,
	})
}

// rebound resolves a missed-shot rebound. It returns (offensiveRetained,
// newHandler, end): when offensiveRetained is true, the offense kept the ball
// and newHandler continues the trip; when false, the possession ends with
// outcome end. A defensive board ends it with reboundOutcome (possDRB when the
// board armed the fast break). An offensive board can still end the trip
// (parity row pl-0037): when its follow roll or its retention roll fails, the
// offense keeps the ball in a new possession (possRetained). A kept offensive board takes its
// clock step here, mid-trip, and drains energy for it the way the game loop
// drains every step.
func (gs *gameState) rebound(offense, defense *teamState, periodIdx int) (bool, onCourt, possOutcome) {
	offStr := teamReboundStrength(offense, true)
	defStr := teamReboundStrength(defense, false)
	// L1 gate-1 decomposition instrument (ADR-0057/0058): record the linear gate-2, the
	// sqrt gate-1 (the live continuation roll since ADR-0058), and their product BEFORE
	// the outcome roll. Read-only — issues no rng draw and is a no-op unless the instrument
	// is attached, so attaching it leaves the live outcome (the single gs.orebProb roll
	// below) unchanged and goldens stay byte-identical.
	gs.accumulateGateCont(offense.teamID, offStr, defStr)
	// ORB-continuation arm routes through the freeze wrapper (freeze.go); shared by
	// the half-court and transition rebound paths, so one site covers both. The
	// team pick takes one raw draw scaled to [0, 100) and compares it with the
	// gate-1 value. On the faithful path that is reboundTeamValue's value itself;
	// a frozen arm or the UnfaithfulOreb hatch compares 100 × the probability
	// orebProb returns.
	value := 100 * gs.orebProb(offStr, defStr)
	if !gs.freeze.ORB && !gs.freeze.UnfaithfulOreb {
		_, value = reboundTeamValue(offStr, defStr, gs.gateBaseline)
	}
	offenseWon := offenseWinsBoard(reboundTeamRollDraw(gs.rng), value)
	board := defense
	if offenseWon {
		board = offense
	}
	reb := selectRebounder(board, offenseWon, gs.rng)
	// The rest of the routine: the rebound-follow roll, then the defensive
	// play-by-play draws, or the offensive retention roll (against the
	// rebounder's retentionThreshold) with its play-by-play draws and, on a kept board, a
	// clock step. An offensive board whose follow roll fails the cut, or whose
	// retention roll fails, ends the trip. A failed follow roll leaves the board
	// as a team rebound; every other board counts for the rebounder.
	tail := reboundTail(gs.rng, offenseWon, retentionThreshold(reb))
	if tail.retained && gs.lateLeadRedraw {
		tail.clockStep = lateLeadStep(gs.rng)
		gs.lateLeadRedraw = false
	}
	credited := reb.PID
	if tail.teamBoard {
		credited = 0 // a team rebound, in no player's line
	}
	gs.emit(result.Event{
		Kind: result.EventRebound, Period: gs.period, Clock: gs.clock,
		TeamID: board.teamID, PlayerID: credited, OffensiveRebound: offenseWon,
	})
	if tail.clockStep > 0 {
		// Energy settles at the next sweep. In periods 1 to 3 a step that runs
		// out the clock rolls to the next period while the trip goes on. Later
		// on the clock keeps 1 second instead (gameClock.spend).
		gs.spendClock(tail.clockStep, true)
	}
	if tail.retained {
		return true, reb, possNormal
	}
	if tail.newTrip {
		return false, onCourt{}, possRetained
	}
	return false, onCourt{}, reboundOutcome(tail.armed)
}
