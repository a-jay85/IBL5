package sim

import (
	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/result"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// transitionTriggerDenom is the bound of the opening's break roll, the rand_int
// at 0x4d86a4.
const transitionTriggerDenom = 18

// openingDraws is what the possession opening drew and decided.
type openingDraws struct {
	coin    int     // rand_int(2), every possession
	slot    int     // rand_int(5), lineup slot 1..5 (PG..C); 0 when not armed
	roll    int     // rand_int(18); 0 when not armed
	handler onCourt // set only when fired
	fired   bool
}

// transitionOpening ports the opening of FUN_004d8570. Every possession draws a
// coin (the rand_int at 0x4d861a). Only while flag +0x4be4 is armed does it also
// draw a lineup slot (0x4d8688) and a break roll (0x4d86a4). Both are drawn
// before the slot is looked up, so a slot nobody holds still consumes the roll.
//
// The roll is compared with the slot player's +0x1E8 rating (TransOff, bundle
// r_trans_off), less 1 when +0x63b4 is 4 (the existing playoff mapping). A pass
// makes that player the ball handler (+0x4c1c) and skips the FUN_004e04e0 pick.
//
// JSB then adds a coaching adjust (strategyAdjust) read from field +0x12c of
// the offensive team's record at +0x63d8 (stride 0x438), at 0x4d86dd. The
// value reaches the bundle as Team.StrategyAdj from the .fro staff file
// (backup.ReadStaffAdj). The adjust reuses the opening coin and draws nothing.
// All-star games take no adjust: JSB forces neutral coaching for game types 5
// and 6 (00_MASTER_REFERENCE.md, game-type table).
func transitionOpening(offense *teamState, gt bundle.GameType, armed bool, r *rng.RNG) openingDraws {
	op := openingDraws{coin: randInt(r, 2)}
	if !armed {
		return op
	}
	op.slot = randInt(r, slotC)
	op.roll = randInt(r, transitionTriggerDenom)
	p, ok := offense.playerAtSlot(op.slot)
	if !ok {
		return op
	}
	threshold := p.TransOff
	if isPlayoff(gt) {
		threshold -= playoffFastBreakSub
	}
	if !isASG(gt) {
		threshold += strategyAdjust(offense.strategyValue(), op.coin)
	}
	if op.roll <= threshold {
		op.handler, op.fired = p, true
	}
	return op
}

// strategyValue is the team's raw +0x12c staff value, or 0 (neutral) when the
// bundle carries no Teams entry for it.
func (t *teamState) strategyValue() int {
	if t.team == nil {
		return 0
	}
	return t.team.StrategyAdj
}

// strategyAdjust maps one raw staff value to its adjust: +0x12c on the break
// threshold, the other seven on a rating (staffshift.go). coin is the opening's
// rand_int(2), 1-based like JSB's. 5 adds 1 and
// 1 subtracts 1. 4 adds 1 and 2 subtracts 1 only when coin == 1. 3 and every
// other value add 0, so a bundle without the field stays neutral.
func strategyAdjust(value, coin int) int {
	switch value {
	case 5:
		return 1
	case 4:
		if coin == 1 {
			return 1
		}
	case 2:
		if coin == 1 {
			return -1
		}
	case 1:
		return -1
	}
	return 0
}

// transitionNet is the Stage-4 net advantage for a fast break (L916-920):
// a fixed 5.0 minus only the defender's transition-defense rating. No position
// penalty and no OO/DO/PO term apply; TransOff does not affect this formula.
// TD is not floored, so a 0 counts as 0. A rushed three (shotClock) takes 4 off.
// The playoff multiplier comes last, at 0x4d93da, where the fast break and the
// half-court path have joined, so it scales both.
func transitionNet(defender onCourt, shotClock bool, gt bundle.GameType) float64 {
	net := 5.0 - float64(defender.TD)
	if shotClock {
		net -= 4.0
	}
	if isPlayoff(gt) {
		net *= playoffNetMultiplier
	}
	return net
}

// runTransitionPossession resolves a fired fast break (Stage 4).
// bh is the player the opening roll picked, so this routine draws no handler.
// The contesting transition defender supplies the 5.0−TD net. The outcome routes through the
// standard four-bucket selector — a code-7 fast break runs the
// same selector as the half-court path, per the adjudication proof in
// jsb-native/re-artifacts/jsb-J24-transition-3pt-ADJUDICATION-20260723.md. A defensive
// rebound or steal ending the break re-arms the fast-break flag (returned as the
// possOutcome — possDRB or possSteal respectively). Offensive rebounds continue
// the break, bounded by maxOffensiveRebounds.
func (gs *gameState) runTransitionPossession(offense, defense *teamState, periodIdx int, bh onCourt) (outcome possOutcome) {
	gs.transitions++
	// A fast break jumps straight to the same late-game forcing block as the
	// half-court path (JSB 0x4d875b to 0x4d8794), before the shot type.
	fm, sc := gs.lateGameForcing(offense.score-defense.score, bh)
	if fm {
		gs.lateLeadRedraw = false
	}
	for trip := 0; trip <= maxOffensiveRebounds; trip++ {
		scoreDiff := offense.score - defense.score
		matched := defenderAtSlot(defense, bh.slot)
		// The fast break enters the same trip loop as the half-court path, so the
		// handler's offense game plan runs here too (FUN_004e4a30, decompile 93077).
		bhPlan := gs.staffOffense(offenseGamePlan(bh, gs.rng), trip, offense, defense)
		// The shot-type draw stays in the stream; a fast break reads no play
		// type once the defender roll is gone.
		selectShotType(bhPlan, matched, gs.rng)
		pass := selectPassTarget(passTargetInputsFor(offense.players), bh.slot, gs.rng)
		gs.setAssister(offense, pass, trip)
		// No defender roll before the outcome roll, as on the half-court path
		// (possession.go): the slot-matched defender stands in.
		def := matched

		// The usage-dominance shift runs on a fast break too, off the flag table
		// the last half-court handler pick left (the pl-0032 tap logs its Phase 4
		// in the matchup quality). Its rating shift has no effect here, because
		// transitionNet reads no handler rating.
		phase4, _ := gs.usageAdjustFor(bhPlan, offense, defense)
		mq := matchupQuality(bh, pass, offense.players, gs.leagueAST48ByPos, phase4)
		// Play-outcome buckets use the same faithful helpers as the half-court path
		// (bucketweights.go) — the second of the two outcomeInputs assembly sites. sv2
		// (below) feeds shotAttempt on the 2pt path ONLY; it does not double as the
		// 2pt bucket weight. The raw home-court delta reaches the foul and turnover
		// weights here as on the half-court path: capture pl-0011 records hca=1 on
		// every selector call. The rating-path foul stand-in takes no HCA here,
		// because its scaled addend was fitted on half-court trips.
		// playBuckets threads this possession's bh through so its deterministic base
		// (2−fatigue)·tovRate(bh) matches the fast-break ball handler, same as the
		// half-court path.
		// allow3pt=true: faithful JSB port — fast break can be a 3pt attempt.
		// SuppressTransition3pt (FreezeConfig) zeroes threePtW for the A/B suppress arm.
		hca := hcaDelta(gs.gameType, offense.isHome)
		twoPtW, threePtW, tovW, foulW := gs.playBuckets(bh, offense, defense, hca, 0, mq, true, true)
		if gs.freeze.SuppressTransition3pt {
			threePtW = 0 // A/B suppress arm: restores pre-port baseline for measurement
		}
		in := outcomeInputs{
			twoPtWeight:    twoPtW,
			threePtWeight:  threePtW,
			foulWeight:     foulW,
			turnoverWeight: tovW,
			overrideRating: bh.DF8,
			overrideArmed:  true,
		}
		// After an offensive rebound JSB sets the selector's putback flag on a
		// fast break too, so a 3pt or turnover pick rolls again (the pl-0011
		// tap logs the flag as 1 there).
		putback := trip > 0 && !gs.freeze.UnfaithfulPutback3pt
		if gs.outcomeDiag != nil {
			gs.outcomeDiag.Add(twoPtW, threePtW, tovW, in.foulWeight, threePtW > 0 && !putback /*eligible3pt*/, true /*transition*/, bh.RealLifeMIN == 0)
		}

		tpath := selectOutcome(in, putback, sc && !putback, false, gs.freeze.SuppressW4Rescale, gs.rng)
		if pathObserver != nil {
			pathObserver(tpath, true)
		}
		// The defender's game plan moves their ratings after the outcome roll, as
		// on the half-court path (possession.go).
		guard := gs.staffDefense(defenseGamePlan(defense.guardAtSlot(def), gs.rng), defense)
		net := transitionNet(guard, false, gs.gameType)
		// Make/foul/turnover arms route through the gameState freeze wrappers
		// (freeze.go) on the transition path too, so a frozen Make/Foul/TVR arm
		// applies to fast-break FGA — not only the half-court loop.
		// JSB gives a shot after an offensive rebound the putback make value on a
		// fast break too (the pl-0032 tap logs d60 × 4/3 there), so trip > 0 asks
		// for the OriginOffReb form. The shot event keeps the OriginTransition tag.
		makeOrigin := result.OriginTransition
		if trip > 0 {
			makeOrigin = result.OriginOffReb
		}
		defBlkSum := gs.defBlockSum(defense.players)
		sv2 := gs.makeValue2pt(bh, twoPtValueInputs{
			net: net, mq: mq, homeShift: hcaShotShift(gs.gameType, offense.isHome),
			clutch: bh.Clutch, period: gs.period, scoreDiff: scoreDiff,
			leagueBlk48: gs.leagueBlk48, defBlkSum: defBlkSum,
		}, makeOrigin)
		if fm {
			// A forced foul ignores the outcome pick, as in possession.go.
			if tpath == outcomeFoul {
				observePathEnd(tpath, pathEndFoul)
			} else {
				observePathEnd(tpath, pathEndForcedFoul)
			}
			if !gs.resolveFoul(offense, defense, bh, def, 2, false, true, periodIdx) {
				return possRetained
			}
			cont, next, end := gs.ftRebound(offense, defense, periodIdx)
			if cont {
				bh = next
				continue
			}
			return end
		}
		switch tpath {
		case outcome2pt:
			// The fast break runs the half-court selector and shot code, so the
			// block sum's draw sits between the outcome roll and the make roll
			// here too (parity row pl-0031).
			gs.liveBlockLineupSum(defense.players)
			// Every shot on a fired fast break is tagged transition — including a
			// putback after an offensive rebound within the break (the possession
			// ORIGIN is the fast break, so the half-court oreb_continuation bucket
			// stays half-court-only for the ADR-0042 empty-FGA split).
			made, _ := gs.shotAttempt(offense, defense, bh, sv2, result.ShotTwoPoint, result.OriginTransition, periodIdx)
			if made && andOneMadeTwoRoll(gs.rng) { // JSB made-2pt roll: and-one
				madeShotTextDraw(gs.rng, true, true) // play-by-play line for the and-one make
				gs.resolveFoulAt(offense, defense, bh, def, 1, true, false, false, periodIdx, result.FoulSiteAndOneMadeTwo)
				observePathEnd(tpath, pathEndAndOne)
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
				return end // a defensive board re-arms the DRB-push fast break when the roll passes
			}
			return possNormal // made shot
		case outcome3pt:
			// Faithful fast-break 3pt resolution — mirrors possession.go:311-332.
			defBlkSum = gs.liveBlockLineupSum(defense.players)
			net3 := net
			if sc && !putback {
				net3 = transitionNet(guard, true, gs.gameType) // a rushed three, as on the half-court path (0x4d93c6)
			}
			sv3 := shotValue3pt(net3, bh.D80, hcaShotShift(gs.gameType, offense.isHome), gs.shotBaselineOrFallback(), gs.leagueBlk48, defBlkSum)
			res := gs.threePtShot(offense, defense, bh, def, sv3, result.OriginTransition, periodIdx)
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
				gs.threePtDiag.Add(float64(bh.D80), net*netToShotValue/b3, blockMod(b3, gs.leagueBlk48, defBlkSum), made, fatigueFactor(bh.Stamina), sv3)
			}
			if !made {
				cont, next, end := gs.rebound(offense, defense, periodIdx)
				if cont {
					bh = next
					continue
				}
				return end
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
			observePathEnd(tpath, pathEndFoul)
			if !gs.resolveFoul(offense, defense, bh, def, 2, false, false, periodIdx) {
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
			if gs.resolveTurnoverPath(offense, defense, bh, tpath) {
				return possSteal // steal → steal fast-break pending for the defense
			}
			return possNormal
		case outcomeOverride:
			return gs.resolveInjury(offense, bh) // code 5: the handler is hurt and the offense keeps the ball
		}
	}
	return possNormal
}
