package offseason

import (
	"fmt"

	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// coach holds a team's eight coach ratings, 1 to 5. Below they are named by
// what each one moves.
type coach [8]int

const (
	coachTalent = iota
	coachSkill
	coachIntangibles
	coachScoring
	coachShooting
	coachRebounds
	coachBall
	coachDefense
)

// neutralCoach changes nothing: every factor it feeds comes out as 1.
//
// JSB reads coach ratings from the .fro file. IBL keeps individual coaches off
// (.lge byte 10482 is '1'), and then JSB counts every coach as the neutral 3, so
// this is exact for IBL. If IBL ever turns individual coaches on, the port must
// read .fro. No draw's gate reads a coach rating directly.
var neutralCoach = coach{3, 3, 3, 3, 3, 3, 3, 3}

// teamBlockSlots is how many slots each team owns.
const teamBlockSlots = 30

// peakRoll ports the roll in FUN_00467260's first loop, at decompile line
// 49505.
func peakRoll(r *rng.RNG) float64 { return uniform(r.Raw(), 1.0) }

// slotGapRoll ports the coach pick for a slot past the team blocks in
// FUN_00467260, at decompile line 49525.
func slotGapRoll(r *rng.RNG, teams int) int { return intOf(r.Raw(), teams) }

// peakLoop draws a player's peak age for the league-wide minutes split: each
// roll under one half adds a year. JSB keeps the result in a local variable and
// never stores it, so the peak at byte 46 stays as it was.
func peakLoop(rec record, r *rng.RNG) int {
	peak := rec.num(offPeak, widthStat)
	for peakRoll(r) < 0.5 {
		peak++
	}
	return peak
}

// devDirectionRoll ports the up-or-down pick for a player at his peak, in
// FUN_00469f90 at decompile line 50095.
func devDirectionRoll(r *rng.RNG) int { return intOf(r.Raw(), 2) }

// devSpreadRoll ports the first roll in FUN_00469f90, at decompile line 50103.
// The pushed double 0x4062000000000000 is 144.
func devSpreadRoll(r *rng.RNG) float64 { return uniform(r.Raw(), 144) }

// devLateRoll ports the roll FUN_00469f90 makes and drops for a player more
// than 6 years past his peak, at decompile line 50125.
func devLateRoll(r *rng.RNG) float64 { return uniform(r.Raw(), 2) }

// devChangeRoll ports the size-of-change roll in FUN_00469f90, at decompile
// line 50139.
func devChangeRoll(r *rng.RNG, top float64) float64 { return uniform(r.Raw(), top) }

// devWildGateRoll ports the roll that decides on a wild change in FUN_00469f90,
// at decompile line 50140.
func devWildGateRoll(r *rng.RNG) float64 { return uniform(r.Raw(), 1) }

// devWildRoll ports the wild change in FUN_00469f90, at decompile line 50147.
func devWildRoll(r *rng.RNG) float64 { return uniform(r.Raw(), 24) }

// devStat ports FUN_00469f90. It returns the factor one skill moves by this
// summer: above 1 is growth. delta is years left to the peak, skill the 1-5
// rating behind the stat, and drive the intangibles rating.
func devStat(delta int, scale, skill, drive float64, r *rng.RNG) float64 {
	if skill == 0 {
		skill = 3
	}
	if delta == 0 {
		delta = 2*devDirectionRoll(r) - 3
	}
	if delta < 0 {
		scale *= 12
	} else {
		scale *= 2.0 / 3
	}
	spread := devSpreadRoll(r)
	up, down := (drive+1)*0.25, (7-drive)*0.25
	switch {
	case spread == up && delta > 0:
		scale *= 0.25
	case spread <= up*13 && delta > 0:
		scale *= 0.5
	case spread <= down*14 && delta < 0:
		scale *= 0.75
	}
	years := max(delta, -delta)
	if years > 3 {
		years = max(8-years, 1)
	}
	if delta < -6 {
		_ = devLateRoll(r)
	}
	size, f := float64(years), (skill+1)*0.25
	if delta < 0 {
		size, f = 1.0/3, (7-skill)*0.25
	}
	size /= scale
	change := devChangeRoll(r, float64(f*size)*2)
	if gate := devWildGateRoll(r); f*(1.0/12) >= gate {
		wild := devWildRoll(r) - 12
		if delta < 0 {
			wild *= 0.5
		}
		return (wild + 100) * 0.01
	}
	if delta > 0 {
		return (change + 100) * 0.01
	}
	return (100 - change) * 0.01
}

// coachFactor bends a change by how far a coach rating is from 3.
func coachFactor(v float64, rating int) float64 {
	return coachWeight(v < 1, rating) * (v - 1)
}

func coachWeight(falling bool, rating int) float64 {
	if falling {
		rating = 6 - rating
	}
	return float64(float64(rating-3)*0.1) + 1
}

// twoPctHighRoll ports the reroll of a two-point percentage over 60, in
// FUN_00467260 at decompile line 49621.
func twoPctHighRoll(r *rng.RNG, talent int) int { return intOf(r.Raw(), talent*10) }

// twoPctLowRoll ports the reroll of a two-point percentage under 22.5, in
// FUN_00467260 at decompile line 49626.
func twoPctLowRoll(r *rng.RNG) int { return intOf(r.Raw(), 50) }

// ftNoiseRoll ports the free throw percentage noise in FUN_00467260, at
// decompile line 49632.
func ftNoiseRoll(r *rng.RNG, drive float64) float64 { return uniform(r.Raw(), drive*4) }

// ftHighRoll ports the reroll of a free throw percentage of 95 or more, in
// FUN_00467260 at decompile line 49638.
func ftHighRoll(r *rng.RNG) int { return intOf(r.Raw(), 20) }

// ftLowRoll ports the reroll of a free throw percentage under 33.3, in
// FUN_00467260 at decompile line 49642.
func ftLowRoll(r *rng.RNG) int { return intOf(r.Raw(), 50) }

// threeCapRoll ports the cap on three-point tries per minute in FUN_00467260,
// at decompile line 49654.
func threeCapRoll(r *rng.RNG) float64 { return uniform(r.Raw(), 0.2) }

// threeNoiseRoll ports the three-point percentage noise in FUN_00467260, at
// decompile line 49662.
func threeNoiseRoll(r *rng.RNG, drive float64) float64 { return uniform(r.Raw(), drive+drive) }

// fewThreesRoll ports the pick among three kinds of rare three-point shooter in
// FUN_00467260, at decompile line 49668.
func fewThreesRoll(r *rng.RNG) int { return intOf(r.Raw(), 3) }

// lowThreesRoll ports the first kind's tries in FUN_00467260, at decompile line
// 49670.
func lowThreesRoll(r *rng.RNG) int { return intOf(r.Raw(), 6) }

// lowThreeMakesRoll ports the first kind's makes in FUN_00467260, at decompile
// line 49672.
func lowThreeMakesRoll(r *rng.RNG) int { return intOf(r.Raw(), 2) }

// midThreesRoll ports the second kind's tries in FUN_00467260, at decompile
// line 49675.
func midThreesRoll(r *rng.RNG) int { return intOf(r.Raw(), 9) }

// midThreeMakesRoll ports the second kind's makes in FUN_00467260, at decompile
// line 49677.
func midThreeMakesRoll(r *rng.RNG) int { return intOf(r.Raw(), 3) }

// missedThreesRoll ports the third kind's tries in FUN_00467260, at decompile
// line 49680. The third kind makes none.
func missedThreesRoll(r *rng.RNG) int { return intOf(r.Raw(), 3) }

// firstThreesRoll ports the tries of a player who had none last season, in
// FUN_00467260 at decompile line 49684.
func firstThreesRoll(r *rng.RNG) int { return intOf(r.Raw(), 3) }

// threePctHighRoll ports the reroll of a three-point percentage over 40, in
// FUN_00467260 at decompile line 49695.
func threePctHighRoll(r *rng.RNG, skill int) int { return intOf(r.Raw(), skill*10) }

// threePctFloorRoll ports the reroll of a three-point percentage floor over 24,
// in FUN_00467260 at decompile line 49699.
func threePctFloorRoll(r *rng.RNG) int { return intOf(r.Raw(), 20) }

// stealResetRoll ports the steal rate reset in FUN_00467260, at decompile line
// 49719.
func stealResetRoll(r *rng.RNG) float64 { return uniform(r.Raw(), 0.2) }

// turnoverResetRoll ports the turnover rate reset in FUN_00467260, at decompile
// line 49726.
func turnoverResetRoll(r *rng.RNG) float64 { return uniform(r.Raw(), 0.2) }

// groupUpRoll ports the chance of a one-point gain in an in-game rating, in
// FUN_00467260 at decompile lines 49739, 49750, 49768, 49795, 49822, 49840,
// 49858 and 49885.
func groupUpRoll(r *rng.RNG) int { return intOf(r.Raw(), 18) }

// groupDownRoll ports the chance of a one-point loss in an in-game rating, in
// FUN_00467260 at decompile lines 49741, 49752, 49770, 49797, 49824, 49842,
// 49860 and 49887.
func groupDownRoll(r *rng.RNG) int { return intOf(r.Raw(), 18) }

// groupDoubleRoll ports the 1 in 18 chance that a rating change counts twice,
// in FUN_00467260 at decompile lines 49743, 49754, 49772, 49799, 49826, 49844,
// 49862 and 49889.
func groupDoubleRoll(r *rng.RNG) int { return intOf(r.Raw(), 18) }

// weightRoll ports the weight drift in FUN_00467260, at decompile line 49933.
func weightRoll(r *rng.RNG) int { return intOf(r.Raw(), 5) }

// heightRoll ports the growth chance of a player under 22 in FUN_00467260, at
// decompile line 49936.
func heightRoll(r *rng.RNG) int { return intOf(r.Raw(), 12) }

// valueDropRoll ports the minutes cut when a player's value went negative and
// fell, in FUN_00467260 at decompile line 49957.
func valueDropRoll(r *rng.RNG) float64 { return uniform(r.Raw(), 0.08) }

// valueRiseRoll ports the minutes gain when a player's value is negative and
// rose, in FUN_00467260 at decompile line 49960.
func valueRiseRoll(r *rng.RNG) float64 { return uniform(r.Raw(), 0.1) }

// minutesRoll ports the minutes per game noise in FUN_00467260, at decompile
// line 49964.
func minutesRoll(r *rng.RNG) float64 { return uniform(r.Raw(), 2) }

// gamesRoll ports the games played noise in FUN_00467260, at decompile line
// 49965.
func gamesRoll(r *rng.RNG) float64 { return uniform(r.Raw(), 0.1) }

// turnoverFloorRoll ports the roll in FUN_00467260's last loop, at decompile
// line 50060.
func turnoverFloorRoll(r *rng.RNG) float64 { return uniform(r.Raw(), 1) }

// Columns of the stat line at byte 52.
const (
	colGP = iota
	colMIN
	colFGM
	colFGA
	colFTM
	colFTA
	col3GM
	col3GA
	colORB
	colREB
	colAST
	colSTL
	colTO
	colBLK
	colPF
)

type statLine [statCount]int

func (rec record) stats() statLine {
	var s statLine
	for i := range s {
		s[i] = rec.num(offStatLine+i*widthStat, widthStat)
	}
	return s
}

func (rec record) setStats(s statLine) error {
	for i, v := range s {
		if err := rec.set(offStatLine+i*widthStat, widthStat, v); err != nil {
			return err
		}
	}
	return nil
}

// value is JSB's rating of a stat line, the sum behind the field at +0x600, in
// FUN_00467260 at decompile lines 49943-49953. JSB multiplies by rounded constants
// for two thirds, a third and a sixth, where a division can land one bit off. That
// bit matters when it moves a ratio of 1 to just under 1.
func (s statLine) value() float64 {
	const twoThirds, third, sixth = float64(2.0 / 3), float64(1.0 / 3), float64(1.0 / 6)
	f := func(col int) float64 { return float64(s[col]) }
	scoring := f(col3GM) + f(colFGM) - float64((f(colFGA)-f(colFGM))*twoThirds) + f(colFTM) -
		float64(f(colFTA)*0.5) + float64((f(colFTA)-f(colFTM))*sixth)
	rest := float64((f(colREB)-f(colORB))*third) + float64(f(colORB)*twoThirds) + f(colSTL) - f(colTO) + f(colBLK) +
		float64(f(colAST)*0.8)
	return float64(1.5*scoring) + float64(0.75*rest)
}

// group is one of the eight in-game ratings at byte 112. Offense ratings use
// talent and defense ratings use intangibles.
type group struct {
	index   int
	defense bool
	// chance is how many of 18 rolls force a one-point move, and it depends on
	// the position, guards 1 and 2 up to center 5.
	chance func(pos int) int
	// weightUp and weightDown are the pounds gained when the rating rises and
	// when it does not.
	weightUp, weightDown int
}

func flatChance(int) int      { return 3 }
func guardChance(pos int) int { return 6 - pos }
func bigChance(pos int) int   { return pos }

// groups lists the ratings in the order FUN_00467260 develops them.
var groups = [groupCount]group{
	{index: 0, chance: flatChance},
	{index: 2, chance: guardChance},
	{index: 4, chance: bigChance, weightUp: 1, weightDown: -1},
	{index: 6, chance: guardChance, weightUp: -1, weightDown: 1},
	{index: 1, defense: true, chance: flatChance},
	{index: 3, defense: true, chance: guardChance},
	{index: 5, defense: true, chance: bigChance, weightUp: 1, weightDown: -1},
	{index: 7, defense: true, chance: guardChance, weightUp: -1, weightDown: 1},
}

// groupChange turns a development factor into a whole-point rating move.
func groupChange(v float64, chance int, r *rng.RNG) float64 {
	switch {
	case groupUpRoll(r) <= chance && v > 1:
		v = 1
	case groupDownRoll(r) <= chance && !(v > 1):
		v = -1
	case v != 1 && v != -1:
		return 0
	}
	if groupDoubleRoll(r) <= 1 {
		v *= 2
	}
	return v
}

var positions = map[string]int{"PG": 1, "SG": 2, "SF": 3, "PF": 4, "C": 5}

// developer carries one player's inputs through the stat steps.
type developer struct {
	r                  *rng.RNG
	delta              int
	ageSplit           float64
	talent, skill, tic float64
	coach              coach
}

// change is one devStat roll, with growth scaled by the league's split of
// minutes between players past their peak and players before it.
func (d *developer) change(scale, skill float64) float64 {
	return d.split(devStat(d.delta, scale, skill, d.tic, d.r))
}

func (d *developer) split(v float64) float64 {
	if d.delta > 0 {
		return float64((v-1)*d.ageSplit) + 1
	}
	return v
}

// coached is change with a coach rating applied.
func (d *developer) coached(scale, skill float64, rating int) float64 {
	return coachFactor(d.change(scale, skill), d.coach[rating]) + 1
}

// developRecord ports FUN_00467260's second loop for one player, decompile
// lines 49560-50010. ageSplit is the minutes split and games the season length.
func developRecord(rec record, ageSplit float64, games int, c coach, r *rng.RNG) error {
	old := rec.stats()
	pos := positions[string(trimmed(rec[50:52]))]
	age := rec.num(offAge, widthAge)
	d := &developer{r: r, delta: rec.num(offPeak, widthStat) - age, ageSplit: ageSplit, coach: c}
	d.talent = coachedSkill(rec.num(offTalent, widthPair), c[coachTalent])
	d.skill = coachedSkill(rec.num(offSkill, widthPair), c[coachSkill])
	d.tic = coachedSkill(rec.num(offIntangibles, widthPair), c[coachIntangibles])

	next := old
	twoGA, twoGM := d.twoPointers(old)
	next[colFTA], next[colFTM] = d.freeThrows(old)
	next[col3GA], next[col3GM] = d.threes(old)
	next[colFGM], next[colFGA] = twoGM+next[col3GM], twoGA+next[col3GA]
	orb, drb := d.rebounds(old, pos)
	next[colAST], next[colSTL], next[colTO] = d.ballSkills(old)
	next[colBLK] = ftol(d.coached(1, d.skill, coachDefense) * float64(old[colBLK]))
	next[colPF] = ftol((2 - d.coached(4, d.skill, coachDefense)) * float64(old[colPF]))
	next[colORB], next[colREB] = orb, orb+drb

	weight := rec.num(offWeight, widthWeight)
	for _, g := range groups {
		skill := d.talent
		if g.defense {
			skill = d.tic
		}
		v := groupChange(devStat(d.delta, 1, skill, d.tic, r), g.chance(pos), r)
		off := offGroupRatings + g.index*widthPair
		rating := min(max(ftol(float64(rec.num(off, widthPair))+v), 1), 9)
		if err := rec.set(off, widthPair, rating); err != nil {
			return err
		}
		if v > 0 {
			weight += g.weightUp
		} else {
			weight += g.weightDown
		}
	}
	weight += weightRoll(r) - 2
	if err := rec.set(offWeight, widthWeight, weight); err != nil {
		return err
	}
	if age < 22 {
		if heightRoll(r) == 1 {
			if err := rec.set(offHeight, widthPair, rec.num(offHeight, widthPair)+1); err != nil {
				return err
			}
		}
	}
	return rec.setStats(d.playingTime(old, next, drb, games))
}

func trimmed(b []byte) []byte {
	for len(b) > 0 && b[0] == ' ' {
		b = b[1:]
	}
	for len(b) > 0 && b[len(b)-1] == ' ' {
		b = b[:len(b)-1]
	}
	return b
}

// coachedSkill moves a 1-5 rating by half a point per coach point over 1, less
// one, and holds it to 1-5.
func coachedSkill(rating, c int) float64 {
	return min(max(float64(float64(c-1)*0.5)+float64(rating-1), 1), 5)
}

// perMille is made per thousand tries.
func perMille(made, att int) int { return ftol(float64(made) / float64(att) * 1000) }

func (d *developer) twoPointers(old statLine) (att, made int) {
	att, made = old[colFGA]-old[col3GA], old[colFGM]-old[col3GM]
	if rate := float64(made) / float64(att) * 1000; att < old[colORB] {
		att = old[colORB]
		made = ftol(float64(att) * rate * 0.001)
	}
	pct := perMille(made, att)
	att = ftol(d.coached(1, d.talent, coachScoring) * float64(att))
	v := d.change(2, d.talent)
	falling := v < 1
	if v > 1.125 {
		v, falling = 1, false
	} else if v < 0 {
		v, falling = 0, true
	}
	v = float64(coachWeight(falling, d.coach[coachShooting])*(v-1)) + 1
	pct += ftol((v - 1) * float64(1000-pct))
	if pct > 600 {
		pct = 600 + twoPctHighRoll(d.r, ftol(d.talent))
	} else if pct < 225 {
		pct = 200 + twoPctLowRoll(d.r)
	}
	return att, ftol(float64(pct) * 0.001 * float64(att))
}

func (d *developer) freeThrows(old statLine) (att, made int) {
	pct := perMille(old[colFTM], old[colFTA])
	att = max(old[colFTA], ftol(float64(old[colORB])*0.25))
	att = ftol(d.coached(1, d.talent, coachScoring) * float64(att))
	v := d.coached(1, d.talent, coachShooting)
	noise := ftol(ftNoiseRoll(d.r, d.tic) - 6)
	pct += ftol((v-1)*float64(1000-pct)) + noise
	if pct >= 950 {
		pct = 940 + ftHighRoll(d.r)
	} else if pct < 333 {
		pct = 300 + ftLowRoll(d.r)
	}
	return att, ftol(float64(pct) * 0.001 * float64(att))
}

func (d *developer) threes(old statLine) (att, made int) {
	minutes, was := float64(old[colMIN]), old[col3GA]
	made = old[col3GM]
	pct := perMille(made, was)
	scale := 1.0
	if d.delta < 0 {
		scale = 2
	}
	att = ftol(d.coached(scale, d.talent, coachScoring) * float64(was))
	if att > 0 && old[colMIN]/att < 4 {
		att = ftol((threeCapRoll(d.r) + 0.9) * minutes * 0.25)
	}
	scale = 1
	if d.delta < 0 || pct > 350 {
		scale = 2
	}
	x := coachFactor(d.change(scale, d.talent), d.coach[coachShooting])
	noise := ftol(threeNoiseRoll(d.r, d.tic) - 3)
	before := pct
	pct += noise - ftol(350-float64((x+1)*350))
	att = ftol(float64(pct) / float64(before) * float64(att))
	if att <= 3 {
		att, made = d.rareThrees(was)
		pct = perMille(made, att)
	}
	if pct > 400 {
		pct = 400 + threePctHighRoll(d.r, ftol(d.skill))
	} else if pct < 0 {
		pct = 0
	}
	if floor := float64(was) / minutes * 48 * 12; float64(pct) < floor {
		if pct = ftol(floor); pct > 240 {
			pct = 230 + threePctFloorRoll(d.r)
		}
	}
	return att, ftol(float64(pct) * 0.001 * float64(att))
}

// rareThrees makes up a line for a player left with three tries or fewer. was
// is last season's tries.
func (d *developer) rareThrees(was int) (att, made int) {
	switch fewThreesRoll(d.r) {
	case 1:
		att = lowThreesRoll(d.r) + 3
		made = lowThreeMakesRoll(d.r) - 1
	case 2:
		att = midThreesRoll(d.r) + 9
		made = midThreeMakesRoll(d.r)
	default:
		att = missedThreesRoll(d.r)
	}
	if float64(att)*0.5 > float64(was) {
		att = was * 2
		if was == 0 {
			att = firstThreesRoll(d.r)
		}
	}
	return att, made
}

func (d *developer) rebounds(old statLine, pos int) (orb, drb int) {
	orb = ftol(d.coached(1, d.skill, coachRebounds) * float64(old[colORB]))
	drb = ftol(d.coached(1, d.skill, coachRebounds) * float64(old[colREB]-old[colORB]))
	sum := float64(orb + drb)
	share := float64(orb) / sum
	switch {
	case ltn(share, 1.0/12) && pos == 1:
		orb = ftol(sum / 12)
	case ltn(share, 0.125) && (pos == 2 || pos == 3):
		orb = ftol(sum * 0.125)
	case ltn(share, 1.0/6):
		orb = ftol(sum / 6)
	}
	return orb, drb
}

func (d *developer) ballSkills(old statLine) (ast, stl, to int) {
	minutes := float64(old[colMIN])
	ast = ftol(d.coached(1, d.skill, coachBall) * float64(old[colAST]))

	v := float64((d.change(1, d.skill)-1)*1.2) + 1
	v = coachFactor(v, d.coach[coachDefense]) + 1
	stl = old[colSTL]
	if per48 := float64(stl) / minutes * 48; ltn(per48, 0.5) {
		stl = ftol(minutes / 96)
		v = stealResetRoll(d.r) + 0.9
	} else if per48 > 6 {
		stl = ftol(minutes * 0.125)
		v = stealResetRoll(d.r) + 0.9
	}
	stl = ftol(float64(stl) * v)

	v = d.change(1, d.skill)
	to = old[colTO]
	if per48 := float64(to) / minutes * 48; ltn(per48, 1) {
		to = ftol(minutes / 48)
		v = turnoverResetRoll(d.r) + 0.9
	} else if per48 > 8 {
		to = ftol(minutes / 6)
		v = turnoverResetRoll(d.r) + 0.9
	}
	extra := 0.0
	if old[colAST] != 0 {
		extra = max(0, float64(ast-old[colAST])*(float64(old[colTO])/float64(old[colAST])))
	}
	v = float64((d.split(v)-1)*0.5) + 1 // JSB applies the age split a second time here
	v = 2 - (coachFactor(v, d.coach[coachBall]) + 1)
	to = ftol(float64(v*float64(to)) + extra)
	if to > 0 && float64(ast)/float64(to) < 0.1 {
		ast = ftol(float64(to) * 0.1)
	}
	return ast, stl, to
}

// playingTime sets the new games and minutes from how the player's value moved,
// then scales the whole line to the new minutes.
func (d *developer) playingTime(old, next statLine, drb, games int) statLine {
	was, now := old.value(), next.value()
	ratio := 1.0
	if was != 0 {
		ratio = now / was
	}
	if now < 0 || was < 0 {
		if now > was {
			ratio = 1 + valueRiseRoll(d.r)
		} else {
			ratio = 1 - valueDropRoll(d.r)
		}
	}
	perGame := float64(ftol(float64(old[colMIN])*ratio)) / float64(old[colGP])
	if perGame >= 40 {
		perGame = 40
	}
	perGame = minutesRoll(d.r) + (perGame - 1)
	season := float64(maxSeasonGames)
	if games > 0 {
		season = float64(old[colGP]) / float64(games) * maxSeasonGames
		if season <= 70 {
			season = min(perGame+50, 70)
		}
	}
	next[colGP] = min(maxSeasonGames, ftol((gamesRoll(d.r)+0.95)*season*ratio))
	next[colMIN] = max(ftol(float64(next[colGP])*perGame), 1)
	scaled := func(v int) int {
		return ftol(float64(v) / float64(old[colMIN]) * float64(next[colMIN]))
	}
	for col := colFGM; col <= colPF; col++ {
		if col != colREB {
			next[col] = scaled(next[col])
		}
	}
	for col := colFGM; col <= col3GA; col++ {
		next[col] = max(next[col], 0)
	}
	next[colREB] = next[colORB] + scaled(drb)
	return next
}

// developSlot runs the second loop's body for one slot. A slot past the team
// blocks picks a team at random before JSB looks at the name, so an empty one
// still draws.
func developSlot(rec record, slot, teams int, ageSplit float64, games int, r *rng.RNG) error {
	if (slot-1)/teamBlockSlots > teams-1 {
		_ = slotGapRoll(r, teams)
	}
	if !rec.named() {
		return nil
	}
	if err := developRecord(rec, ageSplit, games, neutralCoach, r); err != nil {
		return fmt.Errorf("offseason: develop slot %d: %w", slot, err)
	}
	return nil
}

// ageSplit ports FUN_00467260's first loop. It returns the minutes played by
// players past a rolled peak over the minutes played by players before it.
func ageSplit(ro *roster, r *rng.RNG) float64 {
	past, before := 0, 0
	for slot := 0; slot <= lastPlayerSlot; slot++ {
		rec := ro.at(slot)
		if !rec.named() {
			continue
		}
		age := rec.num(offAge, widthAge)
		minutes := rec.num(offStatLine+colMIN*widthStat, widthStat)
		switch peak := peakLoop(rec, r); {
		case peak < age:
			past += minutes
		case peak > age:
			before += minutes
		}
	}
	return float64(past) / float64(before)
}

// turnoverFloor ports FUN_00467260's last loop. A stat line under 0.9 turnovers
// per 48 minutes gets a rolled number of them. An empty line counts as under.
func turnoverFloor(ro *roster, r *rng.RNG) error {
	for slot := 0; slot <= lastPlayerSlot; slot++ {
		rec := ro.at(slot)
		var s statLine
		if rec != nil {
			s = rec.stats()
		}
		minutes := float64(s[colMIN])
		if !ltn(float64(s[colTO])/minutes*48, 0.9) {
			continue
		}
		to := 1 - ftol((turnoverFloorRoll(r)+0.5)*minutes*(-1.0/48))
		if !savedByEndSeason(slot, rec) {
			continue
		}
		if err := rec.set(offStatLine+colTO*widthStat, widthStat, to); err != nil {
			return err
		}
	}
	return nil
}

// developPass ports the player development in FUN_00467260. It runs after
// ageUp, so ages are already next season's.
func developPass(ro *roster, lge []byte, r *rng.RNG) error {
	teams, err := teamCount(lge)
	if err != nil {
		return err
	}
	games, split := seasonGames(ro), ageSplit(ro, r)
	for slot := 0; slot <= lastPlayerSlot; slot++ {
		if err := developSlot(ro.at(slot), slot, teams, split, games, r); err != nil {
			return err
		}
	}
	return turnoverFloor(ro, r)
}
