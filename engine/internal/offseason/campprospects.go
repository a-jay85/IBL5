package offseason

import (
	"strings"

	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// campPicks is how many players FUN_0049ce40 picks from the league for each new
// prospect. JSB uses the first ten and throws the other ten away.
const campPicks = 20

// poolPlayer is one rostered player a prospect can take a stat from.
type poolPlayer struct {
	pos  int
	line statLine
}

// campProspects ports the call of FUN_00496e60 that Training Camp makes after
// loop B. It makes the 96 prospects of the next draft. JSB saves them in the
// draft file, which Files does not hold, so the port makes every draw and drops
// the players.
//
// TODO(gap season-end-rolls): the prospects are not saved.
func campProspects(ro *roster, r *rng.RNG) error {
	season := mostGames(ro)
	pool := prospectPool(ro, season)
	// JSB picks until a player of the rolled position comes up, so it would never
	// end on a league that has none.
	held := map[int]bool{}
	for _, p := range pool {
		held[p.pos] = true
	}
	for name, pos := range positions {
		if !held[pos] {
			return &UndeterminedDrawsError{Site: "FUN_0049ce40", Field: "a regular at position " + name}
		}
	}
	ages := make([]int, 0, seasonEndRollRecords)
	for i := 0; i < seasonEndRollRecords; i++ {
		ages = append(ages, makeProspect(pool, season, r))
	}
	for _, age := range ages {
		finishProspect(age, r)
	}
	return nil
}

// mostGames is the most games any rostered player has on the new stat line. JSB
// holds it at +0xce608 and uses it as the season length here.
func mostGames(ro *roster) int {
	most := 0
	for slot := 1; slot <= lastAverageSlot; slot++ {
		if rec := ro.at(slot); rec.named() {
			most = max(most, rec.stats()[colGP])
		}
	}
	return most
}

// prospectPool lists the rostered players who played a quarter of the season and
// more than 8 minutes per season game.
func prospectPool(ro *roster, season int) []poolPlayer {
	var pool []poolPlayer
	for slot := 1; slot <= lastAverageSlot; slot++ {
		rec := ro.at(slot)
		if !rec.named() {
			continue
		}
		s := rec.stats()
		if s[colGP] < season/4 || s[colMIN] <= 8*season {
			continue
		}
		pos := strings.TrimSpace(string(rec[offPos : offPos+widthPair]))
		pool = append(pool, poolPlayer{pos: positions[pos], line: s})
	}
	return pool
}

// prospectRoll is a whole-number roll from 1 to n in FUN_00496e60.
func prospectRoll(r *rng.RNG, n int) int { return intOf(r.Raw(), n) }

// prospectUniform is a roll from 0 to x in FUN_00496e60.
func prospectUniform(r *rng.RNG, x float64) float64 { return uniform(r.Raw(), x) }

// ratingRoll is the whole-number roll FUN_0044e640 from 1 to n.
func ratingRoll(r *rng.RNG, n int) int { return intOf(r.Raw(), n) }

// bodyRoll is one draw of FUN_0057ce80, which rolls a height and a weight.
func bodyRoll(r *rng.RNG) float64 { return unitOf(r.Raw()) }

// prospectRatings ports FUN_0049ce40. It picks a random player from the pool
// until one plays the prospect's position. The second pick takes any player for
// a power forward or a center.
func prospectRatings(pool []poolPlayer, pos, pick int, r *rng.RNG) poolPlayer {
	for {
		p := pool[intOf(r.Raw(), len(pool))-1]
		if p.pos == pos || (pos >= 4 && pick == 2) {
			return p
		}
	}
}

// rollName rolls a first and a last name from JSB's two name lists. It rolls
// both again when the last name is past the end of its list or the two names are
// the same word.
func rollName(r *rng.RNG) {
	for {
		first := prospectRoll(r, 1000)
		last := prospectRoll(r, 3000)
		if last <= lastNameCount && !sameName[[2]int{first, last}] {
			return
		}
	}
}

// rollAge rolls an age from 18 to 25. Both rerolls only follow a 23.
func rollAge(r *rng.RNG) int {
	age := prospectRoll(r, 4) + 19
	if age == 23 {
		age = prospectRoll(r, 6) + 18
		if age == 23 {
			age = prospectRoll(r, 8) + 17
		}
	}
	return age
}

// makeProspect ports one pass of the first loop of FUN_00496e60 and returns the
// prospect's age. Each stat comes from another player, cut down by a quality
// factor that is lower for a younger prospect.
func makeProspect(pool []poolPlayer, season int, r *rng.RNG) int {
	rollName(r)
	pos := prospectRoll(r, 5)
	var from [campPicks + 1]statLine
	for pick := 1; pick <= campPicks; pick++ {
		from[pick] = prospectRatings(pool, pos, pick, r).line
	}
	age := rollAge(r)
	spread := 0.75
	if prospectRoll(r, 9) == 1 {
		spread = 1
	}
	line := prospectLine(from, season, age, spread, r)
	defense := line.defenseRatings(r)
	rollTraits(r)
	rollBody(defense, r)
	return age
}

// prospectStats holds a prospect's numbers per game while JSB shapes them.
type prospectStats struct {
	twoM, twoA, threeM, threeA, ftm, fta   float64
	orb, drb, ast, stl, to, blk, pf        float64
	twoPct, ftPct, threePct, games, minute float64
}

// value is FUN_0049d000, the prospect's value per 48 minutes.
func (p *prospectStats) value(mpg float64) float64 {
	if p.games == 0 {
		return 0
	}
	made := p.twoM + p.threeM
	missed := (p.twoA + p.threeA) - made
	scoring := (made + p.threeM) - float64(missed*2/3) + p.ftm - float64(p.fta*0.5) + (p.fta-p.ftm)/6
	rest := float64(p.orb*2/3) + p.drb/3 + p.stl - p.to + p.blk + float64(p.ast*0.8)
	return (float64(scoring*1.5) + float64(rest*0.75)) / mpg * 48
}

// scale changes every count by the same factor. The makes are worked out later
// from the percentages.
func (p *prospectStats) scale(by float64) {
	for _, v := range []*float64{&p.twoA, &p.threeA, &p.fta, &p.orb, &p.drb, &p.ast, &p.stl, &p.to, &p.blk, &p.pf} {
		*v *= by
	}
}

// prospectLine builds the stat line of one prospect.
func prospectLine(from [campPicks + 1]statLine, season, age int, spread float64, r *rng.RNG) statLine {
	weight := 2 * (1 - (float64(float64(min(age, 23))*0.02) + 0.45))
	quality := (1 - weight) + prospectUniform(r, weight*spread)
	half := 1 - float64((1-quality)*0.5)

	p, mpg := perGameStats(from, season, quality, half, r)

	minutes := float64(float64(mpg*(1.0/48)*p.value(mpg))*2.5) + float64(prospectRoll(r, 7)) + 4
	if !(minutes > 2) {
		minutes = 2
	}
	p.minute = minutes
	p.twoPct = p.twoM / p.twoA * half * 1.03
	p.ftPct = half * p.ftPct * 1.05
	p.threePct = p.threeM / p.threeA * half * 1.05
	p.scale(minutes / mpg)
	p.capStats(r)
	return p.line(r)
}

// perGameStats turns the ten source lines into per-game numbers. It returns them
// with the minutes per game they are for.
func perGameStats(from [campPicks + 1]statLine, season int, quality, half float64, r *rng.RNG) (prospectStats, float64) {
	f := func(pick, col int) float64 { return float64(from[pick][col]) }
	var p prospectStats
	p.games = float64(ftol(f(1, colGP) / float64(season) * maxSeasonGames))
	mpg := f(1, colMIN) / p.games
	if mpg > 40 {
		mpg = prospectUniform(r, 2) + 38
	}
	twoM, twoA := f(2, colFGM)-f(2, col3GM), f(2, colFGA)-f(2, col3GA)
	threeM, threeA := f(3, col3GM), f(3, col3GA)
	ftm, fta := f(4, colFTM), f(4, colFTA)
	// A line with more threes than twos loses some of the threes.
	if d := twoA - fta/6; threeA > d && d > 0 {
		if e := twoA - fta/3; e > 0 {
			share := e / twoA
			if keep := prospectUniform(r, 1-share) + share; keep < 1 {
				threeM *= keep
				threeA *= keep
			}
		}
	}
	perGame := func(x float64, pick int) float64 { return x / f(pick, colMIN) * mpg }
	p.twoM, p.twoA = perGame(twoM*quality, 2), perGame(twoA*quality, 2)
	p.threeM, p.threeA = perGame(threeM*quality, 3), perGame(threeA*quality, 3)
	p.ftm, p.fta = perGame(quality*ftm, 4), perGame(quality*fta, 4)
	p.ftPct = p.ftm / p.fta
	if p.fta > p.twoA {
		p.ftm, p.fta = p.ftPct*p.twoA, p.twoA
	}
	p.orb = perGame(f(5, colORB)*quality, 5)
	p.drb = perGame((f(5, colREB)-f(5, colORB))*quality, 5)
	p.ast = perGame(f(6, colAST)*quality, 6)
	p.stl = perGame(f(7, colSTL)*half, 7)
	p.to = perGame(f(8, colTO)*(2-quality), 8)
	p.blk = perGame(f(9, colBLK)*half, 9)
	p.pf = perGame(f(10, colPF), 10)
	return p, mpg
}

// capStats rolls a new number for a stat that is out of range.
func (p *prospectStats) capStats(r *rng.RNG) {
	if p.twoPct > 0.5555555555555556 {
		p.twoPct = float64(prospectRoll(r, 75)+500) * 0.001
	}
	p.twoM = p.twoPct * p.twoA
	if p.ftPct > 0.8888888888888888 {
		p.ftPct = float64(prospectRoll(r, 100)+825) * 0.001
	}
	p.ftm = p.ftPct * p.fta
	if p.threePct > 0.4444444444444444 {
		p.threePct = float64(prospectRoll(r, 100)+325) * 0.001
	}
	p.threeM = p.threePct * p.threeA
	if p.pf > 4 {
		p.pf = prospectUniform(r, 0.5) + 4
	}
	if p.to > 0 && p.ast > 0 {
		ratio := p.ast / p.to
		if ratio > 3 {
			ratio = prospectUniform(r, 1) + 3
		}
		p.to = p.ast / ratio
	}
	if x := p.orb + p.twoA; ltn(p.fta/x, 1.0/6) {
		rate := prospectUniform(r, 1.0/30) + 1.0/6
		made := p.ftm / p.fta
		p.fta = rate * x
		p.ftm = made * p.fta
	}
	if p.to < 0 {
		p.to = 1
	}
}

// line turns the per-game numbers into season totals.
func (p *prospectStats) line(r *rng.RNG) statLine {
	total := func(x float64) int { return ftol(x * p.games) }
	s := statLine{}
	s[colGP] = int(p.games)
	s[colMIN] = total(p.minute)
	s[colFGM], s[colFGA] = total(p.threeM+p.twoM), total(p.threeA+p.twoA)
	s[col3GM], s[col3GA] = total(p.threeM), total(p.threeA)
	s[colFTM], s[colFTA] = total(p.ftm), total(p.fta)
	s[colORB], s[colREB] = total(p.orb), total(p.drb+p.orb)
	s[colAST], s[colSTL], s[colTO] = total(p.ast), total(p.stl), total(p.to)
	s[colBLK] = total(p.blk)
	if !(p.blk > 0 || p.blk < 0) && prospectUniform(r, 1) < 0.5 {
		s[colBLK] = 1
	}
	s[colPF] = total(p.pf)
	return s
}

// defenseRatings rolls the eight group ratings and returns the sum of the post
// and transition defense ratings, the two that set the height range.
func (s statLine) defenseRatings(r *rng.RNG) int {
	var rolls [groupCount]int
	for i := range rolls {
		rolls[i] = ratingRoll(r, 3)
	}
	if s[colMIN] == 0 {
		return clampRating(0, rolls[4]) + clampRating(0, rolls[5])
	}
	f := func(col int) float64 { return float64(s[col]) }
	third := f(colREB) / 3
	orbShare, fgPct, ftRate := 0.0, 0.0, 0.0
	if third > 0 {
		orbShare = f(colORB) / (third * 3)
	}
	if s[colFGA] != 0 {
		fgPct = f(colFGM) / f(colFGA)
		ftRate = 2 * f(colFTA) / f(colFGA)
	}
	inside := float64(f(colFTA)*0.6) + float64((float64(f(colORB)*0.8)+third)*fgPct) - float64(f(colTO)*0.8)
	fifth := ((1 - orbShare) + float64(inside/f(colMIN)*48) + 1) * 1.125
	bigs := (float64(f(colORB)*2/3) + f(colBLK) + third) - float64(f(colPF)*0.25)
	sixth := (ftRate + float64(bigs/f(colMIN)*48)) - orbShare
	return clampRating(fifth, rolls[4]) + clampRating(sixth, rolls[5])
}

// clampRating rounds a base rating, moves it by a roll of 1 to 3 less 3, and
// keeps it from 1 to 9.
func clampRating(base float64, roll int) int {
	whole := ftol(base)
	if base-float64(whole) > 0.5 {
		whole++
	}
	return min(max(whole+roll-3, 1), 9)
}

// rollTraits makes the rolls for clutch, consistency, the injury rate and the
// seven one-to-five traits.
func rollTraits(r *rng.RNG) {
	for i := 0; i < 2; i++ {
		if prospectRoll(r, 8) == 1 {
			prospectRoll(r, 3)
		}
	}
	if rate := prospectRoll(r, 40) + 30; rate <= 35 || rate >= 66 {
		prospectRoll(r, 99)
	}
	for i := 0; i < 7; i++ {
		prospectRoll(r, 5)
	}
}

// rollBody ports FUN_0057ce80, the height and weight rolls, and the two rolls
// FUN_00496e60 makes next. The height draw repeats until it falls in a range
// that sits higher for a better post defender.
func rollBody(defense int, r *rng.RNG) {
	bodyRoll(r)
	bodyRoll(r)
	low := min(float64(defense)*0.01, 0.18)
	high := low + 0.78
	for i := 0; i < 2; i++ {
		for bodyRoll(r) > high {
		}
		for bodyRoll(r) < low {
		}
	}
	bodyRoll(r)
	prospectRoll(r, 6)
	prospectRoll(r, 6)
}

// finishProspect ports one pass of the second loop of FUN_00496e60, which rolls
// talent, skill and intangibles and then the peak age. A prospect under 20 or
// over 21 gets three more rolls that can move each one by a point.
func finishProspect(age int, r *rng.RNG) {
	for i := 0; i < 3; i++ {
		prospectRoll(r, 5)
	}
	if age < 20 || age > 21 {
		for i := 0; i < 3; i++ {
			prospectUniform(r, 1)
		}
	}
	seasonEndRolls(1, r)
}
