package offseason

import (
	"fmt"

	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// finalizeRosters ports Finalize Team Rosters, FUN_0045d9e0. It returns each
// slot's value per game. JSB works the value out when it loads the file and moves
// it with the player, so it judges the stat line from before loop B.
func finalizeRosters(ro *roster, in Files, r *rng.RNG) ([maxSlot + 1]float64, error) {
	if err := reorderRosters(ro, in.FRN, in.RET); err != nil {
		return [maxSlot + 1]float64{}, err
	}
	values := perGameValues(ro)
	if err := campLoopB(ro, r); err != nil {
		return values, fmt.Errorf("offseason: finalize rosters: %w", err)
	}
	return values, nil
}

// leagueAverages are the targets loop B scales the league to: minutes per game,
// shooting percentages, and counts per 48 minutes.
type leagueAverages struct {
	mpg, fgPct, ftPct, threePct                        float64
	fga, fta, threeGA, orb, drb, ast, stl, to, blk, pf float64
}

// ibl5Avg holds IBL's own values, from the IBL5.avg file every league save
// carries. Files does not hold that file, so they are pinned here as ibl5Eng
// is. TestArchiveAvgMatchesLeagueAvg checks them against a real save.
var ibl5Avg = leagueAverages{
	mpg: 23.62, fgPct: 47.00, ftPct: 76.05, threePct: 33.01,
	fga: 18.16, fta: 5.52, threeGA: 2.17, orb: 2.92, drb: 5.91,
	ast: 5.01, stl: 1.81, to: 3.35, blk: 1.18, pf: 4.34,
}

// avgGames is the games per player loop B scales the league to.
const avgGames = 70

// lastAverageSlot ends the 32 team blocks. Only their slots count toward the
// league averages and gain a bird year. The last four blocks hold no team.
const lastAverageSlot = 960

// lastTeamSlot ends the slots of the league's 28 teams. The four team blocks
// above it hold no team.
const lastTeamSlot = 28 * slotsPerBlock

// OwnerlessSlot reports whether a slot is in the four team blocks no team owns.
func OwnerlessSlot(slot int) bool { return slot > lastTeamSlot && slot <= lastAverageSlot }

// talentRoll ports the three-point percentage reroll in FUN_00461b30, at
// decompile line 47365.
func talentRoll(r *rng.RNG, talent int) int { return intOf(r.Raw(), talent*10) }

// slotRoll ports the games played roll FUN_00461b30 makes for every slot, at
// decompile line 47371.
func slotRoll(r *rng.RNG) int { return intOf(r.Raw(), 2) }

// statRoll ports the 14 stat rolls FUN_00461b30 makes per player, at decompile
// lines 47381-47446. Each one adds 0 or 1.
func statRoll(r *rng.RNG) int { return intOf(r.Raw(), 2) }

// leagueScale holds the factors that pull each stat toward the league average.
type leagueScale struct {
	games, minutes        float64
	fgPct, ftPct, threePc float64
	per48                 [statCount]float64
	anyMakes              bool
}

// scaleLeague adds up the stat lines of the rostered players who average more
// than 2 minutes, and compares them with the league averages.
func scaleLeague(ro *roster) leagueScale {
	var sum [statCount]float64
	players := 0.0
	for slot := 1; slot <= lastAverageSlot; slot++ {
		rec := ro.at(slot)
		if !rec.named() {
			continue
		}
		s := rec.stats()
		if s[colMIN] <= 2*s[colGP] {
			continue
		}
		players++
		for i, v := range s {
			sum[i] += float64(v)
		}
	}
	for _, col := range []int{colFGA, colFTA, col3GA} {
		if sum[col] == 0 {
			sum[col] = 1
		}
	}
	a := ibl5Avg
	k := leagueScale{
		fgPct:    a.fgPct / (sum[colFGM] / sum[colFGA] * 100),
		ftPct:    a.ftPct / (sum[colFTM] / sum[colFTA] * 100),
		threePc:  a.threePct / (sum[col3GM] / sum[col3GA] * 100),
		games:    avgGames / (sum[colGP] / players),
		anyMakes: sum[colFGM] >= 1,
	}
	k.minutes = k.games * (a.mpg / (sum[colMIN] / sum[colGP]))
	for col, avg := range map[int]float64{
		colFGA: a.fga, colFTA: a.fta, col3GA: a.threeGA, colORB: a.orb, colREB: a.drb + a.orb,
		colAST: a.ast, colSTL: a.stl, colTO: a.to, colBLK: a.blk, colPF: a.pf,
	} {
		k.per48[col] = avg / (sum[col] / sum[colMIN] * 48)
	}
	return k
}

// statRollOrder is the order the 14 rolls change the line in. The tries come
// before the makes, because the makes use the new tries.
var statRollOrder = [14]int{
	colMIN, colFGA, colFTA, col3GA, colFGM, colFTM, col3GM,
	colORB, colREB, colAST, colSTL, colTO, colBLK, colPF,
}

func shootingRate(made, att int, factor float64) float64 {
	if att == 0 {
		return 0
	}
	return float64(made) / float64(att) * factor
}

// campLoopB ports loop B of Finalize Team Rosters, FUN_00461b30. It pulls the
// league back to its averages, then works out every player's ratings again.
//
// Loop A (decompile 46900-47265) comes first. It rates each player on a scratch
// copy that it throws away, and keeps only the league totals. scaleLeague adds up
// the same totals.
func campLoopB(ro *roster, r *rng.RNG) error {
	k := scaleLeague(ro)
	for slot := 1; slot <= lastPlayerSlot; slot++ {
		rec := ro.at(slot)
		var old statLine
		if rec.named() {
			old = rec.stats()
		}
		threeGA, ratio, factor := old[col3GA], 0.0, k.threePc
		if threeGA != 0 {
			ratio = float64(old[col3GM]) / float64(threeGA)
		}
		threeRate := ratio * factor
		if threeGA != 0 && ratio*factor > 0.45 {
			threeRate = float64(talentRoll(r, rec.num(offTalent, widthPair))+450) * 0.001
		}
		gameRoll := slotRoll(r)
		holdsPlayer := rec.named()
		if !holdsPlayer {
			// JSB rolls for an empty slot too, and saves the roll as its games.
			if savedByCamp(slot, rec) {
				if err := rec.set(offStatLine, widthStat, gameRoll-1); err != nil {
					return err
				}
			}
			continue
		}
		next := old
		next[colGP] = min(ftol(float64(old[colGP])*k.games)+gameRoll-1, maxSeasonGames)
		target := func(col int) float64 {
			switch col {
			case colMIN:
				return float64(old[colMIN]) * k.minutes
			case colFGM:
				return float64(next[colFGA]) * shootingRate(old[colFGM], old[colFGA], k.fgPct)
			case colFTM:
				return float64(next[colFTA]) * shootingRate(old[colFTM], old[colFTA], k.ftPct)
			case col3GM:
				return float64(next[col3GA]) * threeRate
			}
			return float64(old[col]) * k.minutes * k.per48[col]
		}
		for i := 0; i < 14; i++ {
			col := statRollOrder[i]
			next[col] = ftol(target(col)) + statRoll(r) - 1
		}
		if err := rec.setStats(raiseToFloors(next, old[colMIN], k.anyMakes)); err != nil {
			return err
		}
		calcRatings(rec) // 47518
	}
	return nil
}

// raiseToFloors gives a line the least JSB allows for the minutes the player
// had before loop B. Two of JSB's floors write the wrong variable, and both are
// kept: too few assists gives the steals floor as the new assists, and too few
// turnovers raises assists and leaves turnovers alone (decompile 47473-47483).
func raiseToFloors(s statLine, oldMinutes int, anyMakes bool) statLine {
	m := float64(oldMinutes)
	if s[col3GA] < 3 && anyMakes {
		s[col3GM] = 0
	}
	if least := ftol(m * (1.0 / 120)); s[colORB] < least {
		s[colORB] = least
	}
	if least := ftol(m * (1.0 / 60)); s[colREB]-s[colORB] < least {
		s[colREB] = least + s[colORB]
	}
	hundredth := ftol(m * 0.01)
	if s[colSTL] < hundredth {
		s[colSTL] = hundredth
	}
	if s[colAST] < ftol(m*(1.0/240)) {
		s[colAST] = hundredth
	}
	if least := ftol(m * (1.0 / 48)); s[colTO] < least {
		s[colAST] = least
	}
	if least := ftol(m * (1.0 / 1200)); s[colBLK] < least {
		s[colBLK] = least
	}
	return s
}
