package sim

import (
	"github.com/a-jay85/IBL5/engine/internal/result"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// blockDirectionMod is the shot-type factor in FUN_004e3400 (_DAT_0066d310).
// A missed two scales each block weight by (cap − cap×0.04)/cap, so about 0.96;
// a missed three scales it by (cap×0.04)/cap, so about 0.04.
const blockDirectionMod = 0.04

// blockSlotInput is one defender's inputs to the block pick, in lineup order.
type blockSlotInput struct {
	energy float64 // live energy (+0x24)
	de8    float64 // blocks per 48 minutes (DE8)
	d60    int     // two-point make rate, per mille (D60)
	d88    float64 // two-point attempts per 48 minutes (twoPARate)
	d80    int     // three-point make rate, per mille (D80)
	da8    float64 // three-point attempts per 48 minutes (threePtBucketWeight)
}

// blockPickResult is blockPick's full working: the default slot draw, the
// five block weights before the cap, the capped running sum of those weights,
// the running sum of the lineup's missed-shot volume, and the pick. slot is 0
// when no block happens, else the blocker's 1-based lineup slot.
type blockPickResult struct {
	defaultSlot int
	weights     [5]float64
	cum1        [5]float64
	cum2        [5]float64
	roll        float64
	slot        int
}

// blockPick ports FUN_004e3400, the block step JSB runs on every missed field
// goal (parity row pl-0015). It takes two draws, blocked or not:
//
//  1. a randInt(5) default slot;
//  2. a uniform roll (blockRollDraw) scaled by the lineup's total missed-shot
//     volume.
//
// Each defender's block weight is DE8 × bucket3E88Initial(energy) × factor,
// where factor is (cap − cap×0.04)/cap on a missed two and (cap×0.04)/cap on a
// missed three. The weights run into a sum capped at cap×1.5, the same
// cappedRunningSum the pl-0031 lineup sum uses. The miss volume per defender
// is D88 − D60×D88×0.001 on a two and DA8 − D80×DA8×0.001 on a three. When the
// roll is at most the capped block total, the slot whose interval
// (cum1[k−1], cum1[k]] holds the roll blocks; a roll on no interval (a zero
// roll) keeps the default slot. A roll above the block total is no block.
//
// Each product is wrapped in float64() so Go cannot fuse it into a
// multiply-add, which would round differently from JSB's x87 code.
func blockPick(slots [5]blockSlotInput, three bool, capBase float64, r *rng.RNG) blockPickResult {
	var res blockPickResult
	res.defaultSlot = randInt(r, 5)

	scaled := float64(capBase * blockDirectionMod)
	if !three {
		scaled = capBase - scaled
	}
	factor := scaled / capBase

	for i, s := range slots {
		res.weights[i] = float64(float64(s.de8*bucket3E88Initial(s.energy)) * factor)
	}
	_, res.cum1, _ = cappedRunningSum(res.weights, capBase*defQualityCapMultiplier)

	prev := 0.0
	for i, s := range slots {
		att, pct := s.d88, s.d60
		if three {
			att, pct = s.da8, s.d80
		}
		miss := att - float64(float64(float64(pct)*att)*dat66be10)
		prev = miss + prev
		res.cum2[i] = prev
	}

	res.roll = scaledDraw(blockRollDraw(r), res.cum2[4])
	if res.roll <= res.cum1[4] {
		res.slot = res.defaultSlot
		lo := 0.0
		for k, hi := range res.cum1 {
			if res.roll <= hi && lo < res.roll {
				res.slot = k + 1
			}
			lo = hi
		}
	}
	return res
}

// blockRollDraw is the block step's uniform roll. Its one draw comes from
// FUN_005c6100 and reads r.Raw(), so a replay logs api "raw" under the wrapper
// label the JSB draw log uses. The draw is scaled to [0, 1) as raw × 1/32768.
func blockRollDraw(r *rng.RNG) float64 {
	return float64(r.Raw()) * (1.0 / (rng.RawMax + 1))
}

// blockSlotInputs reads blockPick's per-slot inputs off the defending lineup.
// A lineup short of five leaves the missing slots at zero.
func blockSlotInputs(defenders []onCourt) [5]blockSlotInput {
	var in [5]blockSlotInput
	for i := 0; i < len(in) && i < len(defenders); i++ {
		p := defenders[i]
		in[i] = blockSlotInput{
			energy: float64(p.energy), de8: p.DE8,
			d60: p.D60, d88: twoPARate(p),
			d80: p.D80, da8: threePtBucketWeight(p),
		}
	}
	return in
}

// blockRoll runs the block step on a missed field goal (three = a missed
// three) against the defending lineup. It reports whether a block happened and
// who blocked. A pick that lands on a slot the lineup does not fill falls back
// to defender, the shot's contesting defender.
func (gs *gameState) blockRoll(defenders []onCourt, defender onCourt, three bool) (onCourt, bool) {
	res := blockPick(blockSlotInputs(defenders), three, blockCapBase(gs.leagueBlk48), gs.rng)
	if res.slot == 0 {
		return onCourt{}, false
	}
	if res.slot <= len(defenders) {
		return defenders[res.slot-1], true
	}
	return defender, true
}

// missBlockCheck ports FUN_004d7e10, the block check JSB runs on every missed
// field goal, two-point and three-point alike (parity row pl-0008). roll is the
// block step (FUN_004e3400): it takes that step's two draws and reports whether
// a blocker was picked. On a block the check then writes the block's
// play-by-play lines, which costs blockTextDraws' three draws. It reports
// whether the shot was blocked. JSB picks a second line routine when a caller
// flag is set. Every pl-0008 record has that flag clear, so only the
// blockTextDraws branch is ported.
func (gs *gameState) missBlockCheck(roll func() bool) bool {
	if !roll() {
		return false
	}
	blockTextDraws(gs.rng)
	return true
}

// creditBlock runs the block step on a missed two-point field goal. On a block
// it emits EventBlock (TeamID = offense, PlayerID = shooter, DefenderID = the
// picked blocker), from which aggregateBoxes credits GameBLK to that defender.
// It never changes make/miss and never touches the rebound path; the miss
// still flows to the rebound phase unchanged. The 3pt path calls
// missBlockCheck itself, because it orders the block event after its own miss
// events.
func (gs *gameState) creditBlock(offense, defense *teamState, shooter, defender onCourt) {
	var blocker onCourt
	if gs.missBlockCheck(func() bool {
		var ok bool
		blocker, ok = gs.blockRoll(defense.players, defender, false)
		return ok
	}) {
		gs.emit(result.Event{
			Kind: result.EventBlock, Period: gs.period, Clock: gs.clock,
			TeamID: offense.teamID, PlayerID: shooter.PID, DefenderID: blocker.PID,
		})
	}
}

// blockTextDraws ports the RNG use of the routine JSB runs right after a block
// of a missed two-point shot, to write the block's play-by-play lines (parity
// row pl-0038). It makes three raw draws, each scaled to [0, 1) as
// raw × 1/32768, and stores them in order. The routine changes no game state
// beyond those three values, and this engine writes no play-by-play text, so
// the port only consumes the draws and returns them to keep the stream in step
// with JSB.
// Its three draws come from FUN_005c6100 and read r.Raw(), so a replay logs api
// "raw" under the wrapper label the JSB draw log uses.
func blockTextDraws(r *rng.RNG) [3]float64 {
	var u [3]float64
	for i := range u {
		u[i] = float64(r.Raw()) * (1.0 / (rng.RawMax + 1))
	}
	return u
}
