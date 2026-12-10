package sim

import (
	"math"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// foulDefenderTroubleScale is _DAT_00669ef8 = 2/3: a defender in foul trouble
// keeps two thirds of its foul rate into the defender pick.
const foulDefenderTroubleScale = 2.0 / 3.0

// foulDefenderInput is one defender slot's input to selectDefender: the live
// energy, the per-48 foul rate the pick weighs, and the foul-trouble flag.
type foulDefenderInput struct {
	energy      float64
	rate        float64
	foulTrouble bool
}

// foulDefenderWeights returns the running pick weight after each slot, with
// cum[0] = 0 and cum[5] the total. A slot adds (2.0 − fatigue) × rate, where
// fatigue is the bucket3E88Initial energy clamp and rate takes the 2/3 cut in
// foul trouble. Energy at or above 0 clamps fatigue to 1.0, so only a defender
// with negative energy weighs more than its rate.
func foulDefenderWeights(in [5]foulDefenderInput) [6]float64 {
	var cum [6]float64
	for s := 1; s <= 5; s++ {
		d := in[s-1]
		fatigue := bucket3E88Initial(d.energy)
		rate := d.rate
		if d.foulTrouble {
			rate *= foulDefenderTroubleScale
		}
		cum[s] = float64((foulBaseFatigueRef-fatigue)*rate) + cum[s-1]
	}
	return cum
}

// selectDefender picks the defender slot (1 to 5) charged with a foul. It
// draws twice: a FUN_005c6100 roll through r.Raw() scaled to [0, total), then
// a randInt(5) default. The pick is the slot whose running-weight band
// (cum[s-1], cum[s]] holds the roll; the scan has no break, so the last band
// that matches wins. When no band holds the roll (a zero roll, or a total of
// zero), the randInt draw is the pick.
func selectDefender(in [5]foulDefenderInput, r *rng.RNG) int {
	cum := foulDefenderWeights(in)
	roll := foulDefenderRoll(r.Raw(), cum[5])
	pick := randInt(r, 5)
	for s := 1; s <= 5; s++ {
		if roll <= cum[s] && cum[s-1] < roll {
			pick = s
		}
	}
	return pick
}

// foulDefenderRoll scales one raw draw to the pick roll in [0, total):
// raw × 1/32768 × total.
func foulDefenderRoll(raw int, total float64) float64 {
	return float64(raw) * (1.0 / (rng.RawMax + 1)) * total
}

// foulDefenderRate is the per-48 foul rate the defender pick weighs: JSB's
// +0xDF0, the Confidence-projected (PF − TOV/10)/MIN×48 the bundle carries as
// DF0. The bundle builder leaves DF0 at 0 with no real-life minutes, and a
// rating-only bundle takes it from the foul rating (withRatingStandIns).
func foulDefenderRate(p bundle.Player) float64 {
	return p.DF0
}

// foulDefenderInputsFor reads the defender-pick inputs for the on-court five by
// slot. A defender is in foul trouble when the live foul count reaches
// foulPickThreshold for the period and clock. A slot with no player keeps zero inputs.
func foulDefenderInputsFor(d *teamState, period, clock int) [5]foulDefenderInput {
	var in [5]foulDefenderInput
	threshold := foulPickThreshold(period, clock)
	for _, p := range d.players {
		if p.slot < slotPG || p.slot > slotC {
			continue
		}
		in[p.slot-1] = foulDefenderInput{
			energy:      float64(p.energy),
			rate:        foulDefenderRate(p.Player),
			foulTrouble: d.fouls[p.PID] >= threshold,
		}
	}
	return in
}

// orebProbability is P(offensive rebound) = off/(off+def) × 0.5 + 0.25, floored
// at .25 and capped at .75. Equal strengths give .50. Equal-zero strengths
// (an all-unrated roster) are guarded to .50 with no divide-by-zero.
func orebProbability(off, def float64) float64 {
	denom := off + def
	ratio := 0.5
	if denom > 0 {
		ratio = off / denom
	}
	p := ratio*0.5 + 0.25
	if p < 0.25 {
		p = 0.25
	}
	if p > 0.75 {
		p = 0.75
	}
	return p
}

// gate1Probability is the "which team wins the board" gate that JSB 5.60 applies
// AHEAD of the linear retention roll (orebProbability = gate-2) — the L1 carrier
// ADR-0057 positively identified. Since ADR-0058 it is the LIVE offensive-rebound
// continuation roll (gs.orebProb resolves the single determination against it by
// default); the old linear gate-2 path survives only behind the UnfaithfulOreb hatch.
//
// Faithful port of FUN_004e22a0 (jsb560_decompiled.c:97352-97405), the sqrt
// diminishing-returns team-strength pick:
//
//	off ← min(off, def)                                  // off≤def cap (97393-97395)
//	share = off/(off+def) × 100                          // offensive board share, 0..100
//	adv   = (share − baseline) × 0.5                     // centered advantage (97396)
//	value = adv ≤ 0 ? (adv + baseline) − √|adv|          // sqrt diminishing returns
//	              : √|adv| + adv + baseline              // (97397-97402)
//	P(offense wins board) = clamp(value / 100, 0, 1)     // vs rand(0,100) (97403-97405)
//
// baseline is the league offensive-rebound SHARE × 100, from leagueReboundBaseline
// (the loader's +0x6818/+0x6848 league ORB/DRB baselines; master-ref 186-187). It is
// ADDITIVE-CENTERING, not a multiplicative neutral constant — it sets the sign
// threshold of adv (which sqrt branch fires) and shifts P by ~0.005 per baseline
// point — so a wrong baseline biases the discriminator, hence it is computed from the
// bundle (not hardcoded) and swept in the archive instrument. The pl-0012 capture pins
// it as the league ORB/48 and DRB/48 share (leagueReboundBaseline).
func gate1Probability(off, def, baseline float64) float64 {
	_, value := reboundTeamValue(off, def, baseline)
	p := value / 100
	if p < 0 {
		p = 0
	}
	if p > 1 {
		p = 1
	}
	return p
}

// reboundTeamValue is the team pick's centered advantage and its gate-1 value
// on the 0 to 100 scale, from the two team strengths and the league baseline.
// The offense is capped at the defense first. Two zero strengths give a 50%
// share where JSB would divide by zero. The product share × 100 is rounded
// before the subtraction so no platform fuses the two into one step; the
// pl-0012 capture pins the unfused result bit for bit.
func reboundTeamValue(off, def, baseline float64) (adv, value float64) {
	if def < off { // off≤def cap (decompile: if local_14 < local_c { local_c = local_14 })
		off = def
	}
	denom := off + def
	share := 0.5
	if denom > 0 {
		share = off / denom
	}
	adv = (float64(share*100) - baseline) * 0.5
	if adv <= 0 {
		value = (adv + baseline) - math.Sqrt(math.Abs(adv))
	} else {
		value = math.Sqrt(math.Abs(adv)) + adv + baseline
	}
	return adv, value
}

// reboundBaseline is the team pick's baseline: the league offensive-rebound
// share × 100, leagueO/(leagueD + leagueO) × 100. The product is rounded on
// its own so an inlined caller cannot fuse it with the subtraction in
// reboundTeamValue.
func reboundBaseline(leagueO, leagueD float64) float64 {
	return float64(leagueO / (leagueD + leagueO) * 100)
}

// reboundFatigueRaw is the team pick's energy term before its 1.0 cap,
// (energy × 1/30 + 100) × 0.01. Energy below 0 is not clamped. Each product is
// rounded on its own so no platform fuses it with the add that follows.
func reboundFatigueRaw(energy float64) float64 {
	return (float64(energy*dat66d3a8) + dat669f40) * dat669e80
}

// reboundTeamTerm is one slot's share of a team's rebound strength: the
// rating, the energy term before its cap, and the running sum before the slot.
type reboundTeamTerm struct {
	rating    float64
	fatigue   float64
	sumBefore float64
}

// reboundTeamSum is a team's rebound strength: the sum over slots 1 to 5, in
// slot order, of rating × min(reboundFatigueRaw(energy), 1.0). It also
// returns each slot's term. An empty slot carries rating 0 and adds nothing.
func reboundTeamSum(ratings, energies [5]float64) (float64, [5]reboundTeamTerm) {
	var terms [5]reboundTeamTerm
	var sum float64
	for i := range ratings {
		f := reboundFatigueRaw(energies[i])
		terms[i] = reboundTeamTerm{rating: ratings[i], fatigue: f, sumBefore: sum}
		if dat669ed8 < f {
			f = dat669ed8
		}
		sum = float64(ratings[i]*f) + sum
	}
	return sum, terms
}

// reboundTeamRollDraw is the team pick's uniform roll. Its one draw comes from
// FUN_005c6100 and reads r.Raw(), so a replay logs api "raw" under the wrapper
// label the JSB draw log uses. The draw is scaled to [0, 100) as
// raw × 1/32768 × 100, the same scale as the gate-1 value it is compared with.
func reboundTeamRollDraw(r *rng.RNG) float64 {
	return float64(r.Raw()) * (1.0 / (rng.RawMax + 1)) * 100
}

// offenseWinsBoard is the team pick's compare: the offense wins the board when
// the roll is at or below the gate-1 value (both on the 0 to 100 scale), and
// the defense wins when the value is below the roll.
func offenseWinsBoard(roll, value float64) bool {
	return roll <= value
}

// leagueReboundBaseline is gate-1's baseline term: the league offensive-rebound
// share × 100. A bundle that carries the league ORB/48 and DRB/48 rates
// (hasLeagueReboundRates) feeds them to reboundBaseline; the pl-0012 capture
// pins that baseline bit for bit. Otherwise it falls back to the share of the
// mean floor1(ORB)/floor1(DRB) ratings across every player in the bundle,
// where the mean-vs-sum scale cancels. An all-zero-rated bundle (or an empty
// one) returns the neutral 50.0 (a 50% share), with no divide-by-zero.
func leagueReboundBaseline(b bundle.Bundle) float64 {
	if hasLeagueReboundRates(b) {
		return reboundBaseline(b.LeagueRate48.ORB, b.LeagueRate48.DRB)
	}
	var sumORB, sumDRB float64
	for _, p := range b.Players {
		sumORB += floor1(p.ORB)
		sumDRB += floor1(p.DRB)
	}
	denom := sumORB + sumDRB
	if denom <= 0 {
		return 50.0
	}
	return reboundBaseline(sumORB, sumDRB)
}

// hasLeagueReboundRates reports whether the bundle carries the league ORB/48
// and DRB/48 rates backup.ToBundle builds from the .plr. When it does, both
// rebound picks weigh each player's per-48 rebound rates (reboundRating) and
// the team pick's baseline comes from the league rates. A hand-built bundle,
// or one assembled before the rates existed, keeps the rating stand-ins.
func hasLeagueReboundRates(b bundle.Bundle) bool {
	return b.LeagueRate48 != nil && b.LeagueRate48.ORB > 0 && b.LeagueRate48.DRB > 0
}

// teamReboundStrength is reboundTeamSum over a team's on-court five, by slot,
// with each player's live energy. It weighs the offensive-rebound rate on the
// offensive glass and the defensive one otherwise (reboundRating).
func teamReboundStrength(t *teamState, offensive bool) float64 {
	var ratings, energies [5]float64
	for _, p := range t.players {
		if p.slot < slotPG || p.slot > slotC {
			continue
		}
		ratings[p.slot-1] = reboundRating(p, offensive, t.reboundRates)
		energies[p.slot-1] = float64(p.energy)
	}
	sum, _ := reboundTeamSum(ratings, energies)
	return sum
}

// reboundRating is the per-slot rebound rate both rebound picks weigh. With
// perGame set (the bundle carries the league rebound rates) it is the
// player's Confidence-projected season rate: DB8, the ORB/MIN×48, on an
// offensive board and DC0, the (REB − ORB)/MIN×48, on a defensive one. The
// pl-0012 capture pins both rates bit for bit for every player in it, and the
// pl-0041 rebounder capture logs the same values. A player with no real-life
// minutes has no composites and weighs 0. Without perGame it is the ORB or DRB
// rating floored at 1, the stand-in hand-built bundles keep.
func reboundRating(p onCourt, offensive, perGame bool) float64 {
	if perGame {
		if !p.Composites {
			return 0
		}
		if offensive {
			return p.DB8
		}
		return p.DC0
	}
	if offensive {
		return floor1(p.ORB)
	}
	return floor1(p.DRB)
}

// ftRebound runs the rebound JSB plays when the last free throw of the foul
// just resolved missed. JSB hands the ball back to the shooting team for the
// free throws, so the shooting team is the offense on this board, the same as
// on a missed shot. It returns rebound's (offensiveRetained, newHandler, end).
// When the last free throw was made, or the foul shot none, it draws nothing
// and returns (false, onCourt{}, possNormal). It clears the miss flag, so a
// second call for the same foul draws nothing.
func (gs *gameState) ftRebound(offense, defense *teamState, periodIdx int) (bool, onCourt, possOutcome) {
	if !gs.ftMissRebound {
		return false, onCourt{}, possNormal
	}
	gs.ftMissRebound = false
	return gs.rebound(offense, defense, periodIdx)
}

// reboundWeights returns the running rebounder-pick weight after each slot,
// with cum[0] = 0 and cum[5] the total. A slot adds rating × the
// bucket3E88Initial energy clamp, the same clamp the defender pick uses, so
// only a player with negative energy weighs less than its rating. An empty
// slot adds 0.
func reboundWeights(t *teamState, offensive bool) [6]float64 {
	var rates, energies [5]float64
	for _, p := range t.players {
		if p.slot < slotPG || p.slot > slotC {
			continue
		}
		rates[p.slot-1] = reboundRating(p, offensive, t.reboundRates)
		energies[p.slot-1] = float64(p.energy)
	}
	return rebounderCum(rates, energies)
}

// rebounderCum is the running rebounder-pick weight over five slots, from
// each slot's rebound rate and live energy (index 0 is slot 1). cum[0] = 0;
// each slot adds rate × the bucket3E88Initial energy clamp; cum[5] is the
// total. A slot with rate 0 adds 0. Capture pl-0041 pins it bit for bit.
func rebounderCum(rates, energies [5]float64) [6]float64 {
	var cum [6]float64
	for s := 1; s <= 5; s++ {
		w := float64(rates[s-1] * bucket3E88Initial(energies[s-1]))
		cum[s] = w + cum[s-1]
	}
	return cum
}

// rebounderPick is what rebounderSlot decides: the picked slot, the scaled
// roll, and the randInt(5) default the pick falls back to.
type rebounderPick struct {
	slot     int
	roll     float64
	fallback int
}

// rebounderSlot picks the rebounder slot (1 to 5) from the running weights
// cum. It draws twice: a FUN_005c6100 roll through r.Raw() scaled to
// [0, cum[5]), then a randInt(5) default. The pick is the slot whose band
// (cum[s-1], cum[s]] holds the roll; the scan has no break, so the last band
// that matches wins. When no band holds the roll (a zero roll, or a total of
// zero), the randInt draw is the pick. Both draws happen on every call.
// Capture pl-0041 pins the roll, the default and the pick.
func rebounderSlot(cum [6]float64, r *rng.RNG) rebounderPick {
	roll := float64(float64(r.Raw())*(1.0/(rng.RawMax+1))) * cum[5]
	p := rebounderPick{roll: roll, fallback: randInt(r, 5)}
	p.slot = p.fallback
	for s := 1; s <= 5; s++ {
		if roll <= cum[s] && cum[s-1] < roll {
			p.slot = s
		}
	}
	return p
}

// reboundFollowThreshold is the cut the rebound-follow roll must pass. On a
// defensive board a roll above it arms the fast break; at or below it the
// board arms nothing.
const reboundFollowThreshold = 0.06

// reboundFollowRoll is the uniform roll JSB takes on every rebound, after the
// rebounder pick and before any play-by-play draws (parity row pl-0025). Its
// one draw comes from FUN_005c6100 and reads r.Raw(), so a replay logs api
// "raw" under the wrapper label the JSB draw log uses. The draw is scaled to
// [0, 1) as raw × 1/32768. It returns true when the roll lies strictly above
// reboundFollowThreshold. The raw cut sits at 1966.08, so float rounding
// cannot move a draw across it.
func reboundFollowRoll(r *rng.RNG) bool {
	return float64(r.Raw())*(1.0/(rng.RawMax+1)) > reboundFollowThreshold
}

// reboundOutcome maps a defensive board to the possession outcome: possDRB
// arms the fast break for the next possession only when the rebound-follow
// roll passed; otherwise the board ends the trip with the flag clear.
func reboundOutcome(armed bool) possOutcome {
	if armed {
		return possDRB
	}
	return possNormal
}

// defensiveReboundTextDraws ports the RNG use of the routine JSB runs after a
// defensive rebound that arms the fast break, to write the board's play-by-play
// lines (parity row pl-0036). It makes three raw draws, each scaled to [0, 1)
// as raw × 1/32768, and stores them in order. The routine changes no game state
// beyond those three values, and this engine writes no play-by-play text, so
// the port only consumes the draws and returns them to keep the stream in step
// with JSB.
// Its three draws come from FUN_005c6100 and read r.Raw(), so a replay logs api
// "raw" under the wrapper label the JSB draw log uses.
func defensiveReboundTextDraws(r *rng.RNG) [3]float64 {
	var u [3]float64
	for i := range u {
		u[i] = float64(r.Raw()) * (1.0 / (rng.RawMax + 1))
	}
	return u
}

// reboundRetentionRoll is the uniform roll JSB takes on an offensive board
// whose rebound-follow roll passed the cut (parity row pl-0037). The offense
// keeps the ball when the roll is below retentionThreshold. Its one draw comes
// from FUN_005c6100 and reads r.Raw(), so a replay logs api "raw" under the
// wrapper label the JSB draw log uses. The draw is scaled to [0, 1) as
// raw × 1/32768.
func reboundRetentionRoll(r *rng.RNG) float64 {
	return float64(r.Raw()) * (1.0 / (rng.RawMax + 1))
}

// offensiveReboundTextDraws ports the RNG use of the routine JSB runs after the
// retention roll on an offensive board, to write the board's play-by-play
// lines (parity row pl-0037). JSB runs it whether or not the offense kept the
// ball. It makes three raw draws, each scaled to [0, 1) as raw × 1/32768, and
// stores them in order. This engine writes no play-by-play text, so the port
// only consumes the draws and returns them to keep the stream in step with JSB.
// Its three draws come from FUN_005c6100 and read r.Raw(), so a replay logs api
// "raw" under the wrapper label the JSB draw log uses.
func offensiveReboundTextDraws(r *rng.RNG) [3]float64 {
	var u [3]float64
	for i := range u {
		u[i] = float64(r.Raw()) * (1.0 / (rng.RawMax + 1))
	}
	return u
}

// retentionThreshold is the bar the retention roll must fall below for the
// offense to keep an offensive board: d88/(db8+d88) × 0.5 + 0.25, read from the
// rebounder's own +0xD88 two-point-attempt rate and +0xDB8 offensive-rebound
// rate, the same values twoPARate and db8Rate return. The rebound routine
// copies the rebounder's player record and reads those two doubles. The team
// rebound strengths pick which team wins the board and play no part here.
// When both rates are 0 the ratio is NaN. JSB's x87 compare treats the
// unordered result as "below", so reboundTail keeps the board. A rebounder
// with no real-life minutes takes the rating stand-ins twoPARate and db8Rate
// use; what JSB stores in those two doubles for such a player is not pinned.
// The week replay pins the rule: with it, day 1 game 0 matches JSB for 24
// more draws, through the next offensive board the offense keeps.
func retentionThreshold(reb onCourt) float64 {
	d88, db8 := twoPARate(reb), db8Rate(reb)
	return d88/(db8+d88)*d90MakeShareHalf + d90MakeShareQuarter
}

// retainedBoardClockMax is the rand_int bound of the clock step JSB runs when
// the offense keeps the ball on an offensive board. The step is 1 to 3 seconds.
const retainedBoardClockMax = 3

// boardTail is what the rebound routine decides after the team pick and the
// rebounder pick. retained means the offense kept the ball and the trip goes
// on, armed means a defensive board armed the fast break, newTrip means the
// offense won the board but its retention roll failed, so the trip ends and the
// same offense starts a new possession, and clockStep is the seconds a kept
// offensive board takes off the clock (0 otherwise). teamBoard means the follow
// roll failed: the board goes to the team and no player's rebound count moves
// (JSB adds to the count only past the cut, 0x4d6f00).
type boardTail struct {
	retained  bool
	armed     bool
	newTrip   bool
	teamBoard bool
	clockStep int
}

// reboundTail ports the draws the rebound routine takes after the rebounder
// pick (parity rows pl-0025, pl-0036 and pl-0037). The rebound-follow roll
// comes first on every board. On a defensive board a roll above the cut arms
// the fast break and runs the three defensive play-by-play draws. On an
// offensive board a roll at or below the cut ends the trip with no more draws,
// and the offense keeps the ball.
// Above the cut the retention roll decides whether the offense keeps the ball
// in the same trip (roll below retainP), and the three offensive play-by-play
// draws follow either way. A kept board then takes a randInt(3) clock step. A
// failed retention roll or a failed follow roll on an offensive board ends the
// trip, but the offense keeps the ball and starts a new possession (newTrip).
// The parity week replay pins this: after each such board, JSB's next trip
// belongs to the same offense. The routine's
// clock helper also redraws on a game-state flag; the caller takes that redraw
// (gs.lateLeadRedraw).
func reboundTail(r *rng.RNG, offenseWon bool, retainP float64) boardTail {
	pass := reboundFollowRoll(r)
	if !offenseWon {
		if pass {
			defensiveReboundTextDraws(r)
		}
		return boardTail{armed: pass, teamBoard: !pass}
	}
	if !pass {
		// JSB's failed-cut branch (0x4d7341) writes the board's line and
		// leaves the ball with the offense, so its next trip belongs to the
		// same team, as after a failed retention roll.
		return boardTail{newTrip: true, teamBoard: true}
	}
	kept := !(reboundRetentionRoll(r) >= retainP)
	offensiveReboundTextDraws(r)
	if !kept {
		return boardTail{newTrip: true}
	}
	return boardTail{retained: true, clockStep: randInt(r, retainedBoardClockMax)}
}

// selectRebounder picks which player on the rebounding team is credited: the
// player in the slot rebounderSlot picks over reboundWeights. It always makes
// both rebounderSlot draws, even for a short lineup. When the picked slot is
// empty (a lineup under five), the first on-court player is credited.
func selectRebounder(t *teamState, offensive bool, r *rng.RNG) onCourt {
	pick := rebounderSlot(reboundWeights(t, offensive), r).slot
	for _, p := range t.players {
		if p.slot == pick {
			return p
		}
	}
	return t.players[0]
}
