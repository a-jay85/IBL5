package sim

import "github.com/a-jay85/IBL5/engine/internal/rng"

// cappedRunningSum is the running-sum-and-cap core shared by the two 5.60
// lineup sums (parity rows pl-0029 and pl-0031). Slot i of pre holds v[i] plus
// slot i−1, in lineup order, starting from 0. When ceiling < pre[4], every
// slot is scaled by ceiling/pre[4] into slots, so the last slot becomes
// (ceiling/total)·total. That product can differ from ceiling in the last bit.
// Otherwise slots equals pre.
func cappedRunningSum(v [5]float64, ceiling float64) (pre, slots [5]float64, capped bool) {
	prev := 0.0
	for i, x := range v {
		prev = x + prev
		pre[i] = prev
	}
	slots = pre
	total := pre[4]
	if ceiling < total {
		for i := range slots {
			slots[i] = (ceiling / total) * slots[i]
		}
		return pre, slots, true
	}
	return pre, slots, false
}

// blockSumResult is blockLineupSum's result: the running sum before the cap
// (pre), the running sum after it (slots, whose last entry is the returned
// value), the pre-cap total, and whether the cap fired.
type blockSumResult struct {
	pre    [5]float64
	slots  [5]float64
	total  float64
	capped bool
}

// value is the routine's return: the last running-sum slot after the cap.
func (b blockSumResult) value() float64 { return b.slots[4] }

// blockCapBase is the cap base the 2pt and 3pt shot paths pass to the
// defending lineup's block sum: the league BLK/48 times
// defQualityCapTeamMult (5.0). The routine multiplies it by
// defQualityCapMultiplier (1.5) in that order.
func blockCapBase(leagueBlk48 float64) float64 { return leagueBlk48 * defQualityCapTeamMult }

// blockLineupSum is the faithful 5.60 defending-lineup block sum (parity row
// pl-0031). It takes one randInt(r, 5) draw first and never reads it. Then it
// builds a running sum over the five defenders' DE8 (BLK/MIN×48) values in
// lineup order and caps it at capBase·defQualityCapMultiplier through
// cappedRunningSum. JSB calls it on the half-court 2pt and 3pt paths, after
// the outcome roll and just before the make roll.
func blockLineupSum(blk [5]float64, capBase float64, r *rng.RNG) blockSumResult {
	randInt(r, 5)
	pre, slots, capped := cappedRunningSum(blk, capBase*defQualityCapMultiplier)
	return blockSumResult{pre: pre, slots: slots, total: pre[4], capped: capped}
}

// defenderBlocks returns the defending lineup's DE8 values in lineup order.
func defenderBlocks(defenders []onCourt) [5]float64 {
	var blk [5]float64
	for i := 0; i < len(blk) && i < len(defenders); i++ {
		blk[i] = defenders[i].DE8
	}
	return blk
}

// defBlockSum is the capped defending-lineup block sum that feeds blockMod. It
// is blockLineupSum's value without the draw. The make value is built before
// the outcome roll, so the shot paths read this value there and call
// liveBlockLineupSum later to put the draw in JSB's place in the stream.
func (gs *gameState) defBlockSum(defenders []onCourt) float64 {
	_, slots, _ := cappedRunningSum(defenderBlocks(defenders), blockCapBase(gs.leagueBlk48)*defQualityCapMultiplier)
	return slots[4]
}

// liveBlockLineupSum runs blockLineupSum on the defending lineup with the live
// league BLK/48. The 2pt and 3pt shot paths call it once per attempt, right
// before the make roll, so its randInt(5) lands where JSB draws it. Its value
// equals defBlockSum's for the same lineup.
func (gs *gameState) liveBlockLineupSum(defenders []onCourt) float64 {
	return blockLineupSum(defenderBlocks(defenders), blockCapBase(gs.leagueBlk48), gs.rng).value()
}
