package offseason

import "github.com/a-jay85/IBL5/engine/internal/rng"

// teamPassRolls is how many rolls FUN_005dcca0 makes for one team. It has 14
// call sites in two branches of seven, and a team runs one branch.
const teamPassRolls = 7

// teamPassRoll ports one uniform(1.0) roll in FUN_005dcca0, at decompile lines
// 219499-219553.
func teamPassRoll(r *rng.RNG) float64 { return uniform(r.Raw(), 1.0) }

// teamPass makes the yearly team money rolls, team by team. The results go to
// the .frn file, which End Season does not write, so they are dropped.
//
// TODO(gap team-pass-fields): JSB skips a team when its money field at +0x34 or
// the divisor is 0, and both come from .frn. The team's current-year payroll
// and its players' games stand in for them. Every team in a played season has
// both, so the count is 7 per team there.
func teamPass(ro *roster, lge []byte, r *rng.RNG) error {
	teams, err := teamCount(lge)
	if err != nil {
		return err
	}
	for team := 1; team <= teams; team++ {
		payroll, divisor := teamMoneyStandIns(ro, team)
		gate := payroll != 0
		if gate && divisor != 0 {
			for i := 0; i < teamPassRolls; i++ {
				_ = teamPassRoll(r)
			}
		}
	}
	return nil
}

func teamMoneyStandIns(ro *roster, team int) (payroll, games int) {
	for slot := 1; slot <= lastPlayerSlot; slot++ {
		rec := ro.at(slot)
		if !rec.named() || rec.num(offTeam, widthPair) != team {
			continue
		}
		payroll += currentSalary(rec)
		games += rec.num(seasonGPOff, widthStat)
	}
	return payroll, games
}

// currentSalary is the salary of the contract year the player is in. Year 0
// reads the field just before year 1, as JSB's array does.
func currentSalary(rec record) int {
	cy := rec.num(offContractYear, widthPair)
	if cy < 0 || cy > 6 {
		return 0
	}
	return rec.num(offSalary+(cy-1)*widthStat, widthStat)
}
