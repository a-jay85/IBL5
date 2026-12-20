package offseason

import (
	"fmt"

	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// teamPassRolls is how many rolls FUN_005dcca0 makes for one team. It has 14
// call sites in two branches of seven, and a team runs one branch.
const teamPassRolls = 7

// teamPassRoll ports one uniform(1.0) roll in FUN_005dcca0, at decompile lines
// 219499-219553.
func teamPassRoll(r *rng.RNG) float64 { return uniform(r.Raw(), 1.0) }

// Where the .bud file holds a team's running money, the +0x34 field of its record.
// FUN_00492c20 writes it at decompile lines 64502-64594, 18th of the 10-wide numbers.
const (
	offBudMoney = 170
	widthMoney  = 10
)

// teamPass makes the yearly team money rolls, team by team. The results change
// a .frn number, which End Season's output files do not carry, so they are dropped.
// Only the count of rolls matters here.
//
// JSB skips a team when its money field at +0x34 is 0. The .bud file holds that
// field. Without it, the team's current-year payroll stands in.
//
// TODO(gap team-pass-fields): JSB also skips a team whose divisor is 0. No save
// byte is known to hold the divisor, so the games its players played stand in for
// it. Every team in a played season has both, so the count is 7 per team there.
func teamPass(ro *roster, lge, bud []byte, r *rng.RNG) error {
	teams, err := teamCount(lge)
	if err != nil {
		return err
	}
	if teams > teamBlocks {
		return fmt.Errorf("offseason: the .lge says %d teams, and JSB holds %d", teams, teamBlocks)
	}
	var money [teamBlocks]int
	if len(bud) == 0 {
		for team := 1; team <= teams; team++ {
			money[team-1], _ = teamMoneyStandIns(ro, team)
		}
	} else if money, err = teamNumbers("bud", bud, offBudMoney, widthMoney); err != nil {
		return err
	}
	for team := 1; team <= teams; team++ {
		_, divisor := teamMoneyStandIns(ro, team)
		if money[team-1] != 0 && divisor != 0 {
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
