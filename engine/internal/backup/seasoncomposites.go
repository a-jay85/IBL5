package backup

// FUN_004cfa50 rebuilds every rostered player's composite block once per sim
// day. Its first pass walks each team's 30 roster slots. For each slot it
// copies the player record to the stack, scales the real-life season line by
// the player's Confidence and conditioning, derives the composite rates from the
// scaled line, snapshots five of them (FUN_00578b30), and copies the block back
// (FUN_00405970). This file ports that first pass for one player.
//
// The first pass also sums each player's projected line into team totals and
// writes the team's composite block from them (teamCompositesFor). The second
// pass then walks the roster again and shrinks each player's usage composites
// by a team factor (usageShrink). The routine calls no rand wrapper, so it takes
// no draws.

// seasonLine is the part of the player record the first pass reads: the
// Confidence rating (+0x14), the conditioning rating (+0x18) and the real-life
// season totals (+0x144 GP through +0x17C PF).
type seasonLine struct {
	Confidence   int
	Conditioning int
	GP, MIN      int
	FGM, FGA     int
	FTM, FTA     int
	TGM, TGA     int
	ORB, REB     int
	AST, STL     int
	TOV, BLK, PF int
}

// projectedLine holds the season counts after the Confidence projection. FGA,
// FTA, 3GA, MIN and GP are not projected.
type projectedLine struct {
	FGM, FTM, TGM int
	ORB, REB, AST int
	STL, BLK      int
	TOV, PF       int
}

// projectionFactor is FUN_004cfa50's Confidence scale,
// ((Confidence + 95)·0.01 + conditioning·0.01)·0.5.
func projectionFactor(confidence, conditioning int) float64 {
	f := float64(float64(float64(confidence)+95.0)*0.01) + float64(float64(conditioning)*0.01)
	return f * 0.5
}

// projectSeasonLine scales the made shots and box counts by
// f = ((Confidence + 95)·0.01 + conditioning·0.01)·0.5 and the two negative
// counts (TOV, PF) by 2 − f, truncating each product (__ftol). A Confidence of 5
// with conditioning 100 gives f = 1.0, which keeps the line as is.
func projectSeasonLine(l seasonLine) projectedLine {
	f := projectionFactor(l.Confidence, l.Conditioning)
	g := 2.0 - f
	return projectedLine{
		FGM: int(float64(l.FGM) * f),
		FTM: int(float64(l.FTM) * f),
		TGM: int(float64(l.TGM) * f),
		ORB: int(f * float64(l.ORB)),
		REB: int(float64(l.REB) * f),
		AST: int(float64(l.AST) * f),
		STL: int(f * float64(l.STL)),
		BLK: int(f * float64(l.BLK)),
		TOV: int(g * float64(l.TOV)),
		PF:  int(float64(l.PF) * g),
	}
}

// blockRate48 is the first pass's +0xDE8: the projected BLK over MIN, times
// 48. The defending lineup's block sum (FUN_004e3ba0, parity row pl-0031) reads
// it, so the live bundle builds DE8 here too.
func blockRate48(l seasonLine) float64 {
	return float64(projectSeasonLine(l).BLK) / float64(l.MIN) * 48.0
}

// stealRate44 is the first pass's +0xDD0: the projected STL over MIN, times
// 44. The steal roll (FUN_004e2fc0, parity row pl-0014) reads it, so the live
// bundle builds DD0 here too.
func stealRate44(l seasonLine) float64 {
	return float64(projectSeasonLine(l).STL) / float64(l.MIN) * 44.0
}

// turnoverRate48 is the first pass's +0xDD8: the projected TOV over MIN, times
// 48. +0xDE0 starts as the same value and the second pass shrinks it by usage;
// +0xDD8 keeps the raw rate. The steal roll's turnover pool reads +0xDD8, so
// the live bundle builds DD8 here too.
func turnoverRate48(l seasonLine) float64 {
	return float64(projectSeasonLine(l).TOV) / float64(l.MIN) * 48.0
}

// foulRate48 is the first pass's +0xDF0: the projected PF less a tenth of the
// projected TOV (integer division), over MIN, times 48. The defender pick
// (FUN_004e2850, parity row pl-0034) weighs it, so the live bundle builds DF0
// here too.
func foulRate48(l seasonLine) float64 {
	p := projectSeasonLine(l)
	return float64(p.PF-p.TOV/10) / float64(l.MIN) * 48.0
}

// roundPastHalf ports FUN_0049cd10: truncate, and step up to trunc(x + 1) only
// when the dropped fraction is strictly above 0.5. An exact .5 rounds down.
//
// JSB rounds its argument to a double before the test. The explicit conversion
// does the same here: without it, arm64 Go may fuse a caller's product into the
// x − r subtraction, and 93/240·1000 then tests just above 387.5 and gives 388
// where JSB gives 387.
func roundPastHalf(x float64) int32 {
	x = float64(x)
	r := int32(x)
	if x-float64(r) > 0.5 {
		return int32(x + 1.0)
	}
	return r
}

// fieldGoalRating is the player's r_fgp rating (+0x54C): his real-life two-point
// percentage through roundPastHalf. JSB works it out from the makes and attempts
// (FUN_0043bc50 for one player, FUN_004cb7a0 for all of them). Their callers are
// the league load (FUN_004385f0), the engine object's setup (FUN_004cdb20 runs
// FUN_004cb7a0), the off-season age step (FUN_00594ba0), development
// (FUN_005a1e10) and a few screens. None of them is on the per-day sim path, so
// r_fgp is not worked out again mid-session. An injury stat cut (FUN_0057e1f0)
// leaves it at its load-time value until the league is loaded again: on
// rec-20261212-1303 day 118, PID 3278 plays at 57 from his pre-cut line 429/752,
// and 56 from the cut line 418/748 breaks game 2. A player with no two-point
// attempts keeps the .plr's.
func fieldGoalRating(p PlrPlayer) int {
	attempts := p.RealLifeFGA - p.RealLife3GA
	if attempts <= 0 {
		return p.RatingFGP
	}
	return int(roundPastHalf(float64(p.RealLifeFGM-p.RealLife3GM) / float64(attempts) * 100.0))
}

// leagueFoulTable holds the three league per-48 doubles the first pass reads
// from the engine object for the +0xD70 foul-drawing rate: league PF/48,
// TOV/48 and FTA/48.
type leagueFoulTable struct {
	PF48, TOV48, FTA48 float64
}

// compositeLeague holds the engine-object inputs of the first pass that are
// not part of the player record.
type compositeLeague struct {
	Foul leagueFoulTable
	// SeasonGames is the season-length field the +0xDF8 code caps at 82.
	SeasonGames int
	// DF8ClampTwoToFive is set when the engine mode field equals 2, which
	// clamps the +0xDF8 code to [2, 5].
	DF8ClampTwoToFive bool
}

// seasonComposites is the composite block the first pass writes, named by
// record offset. E00 through E20 are the FUN_00578b30 snapshots of D78, D90,
// DB0, DD0 and DE8.
type seasonComposites struct {
	D60, D64, D68, D80 int32

	D70, D78, D88, D90 float64
	DA0, DA8, DB0, DB8 float64
	DC0, DC8, DD0, DD8 float64
	DE0, DE8, DF0      float64

	// D98 is written by the second pass: three times the sum of the four
	// usage composites after the shrink.
	D98 float64

	DF8, DFC int32

	E00, E08, E10, E18, E20 float64
}

// seasonCompositesFor ports the first pass of FUN_004cfa50 for one player.
// prev is the block already on the record; the routine starts its stack copy
// from it, and +0xD90 keeps the earlier value when the 2PA and foul rates sum
// to zero or less. Every per-minute rate divides by MIN with no guard, so a
// zero-minute line yields JSB's x87 infinities and NaNs.
func seasonCompositesFor(prev seasonComposites, l seasonLine, lg compositeLeague) seasonComposites {
	c := prev
	p := projectSeasonLine(l)
	m := float64(l.MIN)

	c.D60 = 0
	if pa2 := l.FGA - l.TGA; pa2 > 0 {
		c.D60 = roundPastHalf(float64(p.FGM-p.TGM) / float64(pa2) * 1000.0)
	}
	c.D68 = 0
	if l.FTA > 0 {
		c.D68 = roundPastHalf(float64(p.FTM) / float64(l.FTA) * 1000.0)
	}
	c.D70 = 0
	if l.MIN >= 1 {
		ft := lg.Foul
		scale := (float64(ft.PF48*5.0) - float64(ft.TOV48*0.5)) / float64(ft.FTA48*5.0)
		c.D70 = float64(l.FTA) * scale / m * 48.0
	}
	c.D80 = 0
	if l.TGA > 0 {
		c.D80 = roundPastHalf(float64(p.TGM) / float64(l.TGA) * 1000.0)
	}

	c.D88 = float64(l.FGA-l.TGA) / m * 48.0
	c.DA8 = float64(l.TGA) / m * 48.0
	c.DB0 = c.DA8
	c.DB8 = float64(p.ORB) / m * 48.0
	c.DC0 = float64(p.REB-p.ORB) / m * 48.0
	c.DC8 = float64(p.AST) / m * 48.0
	c.DD0 = stealRate44(l)
	c.DD8 = turnoverRate48(l)
	c.DE0 = c.DD8
	c.DE8 = blockRate48(l)
	c.DF0 = foulRate48(l)
	c.DA0 = c.DA8 * 4.0

	if c.D88+c.D70 > 0 {
		share := float64(float64(c.D88/(c.DB8+c.D88))*0.5) + 0.25
		c.D90 = c.D88 - float64(c.D88/(c.D70+c.D88)*c.DB8*share)
	}

	c.D78 = 0
	if sum := c.DB8 + c.D88; sum > 0 && c.D90 > 0 {
		share := float64(float64(c.D88/sum)*0.5) + 0.25
		shot := float64(float64(c.D60)*0.001*c.D88*0.05) + float64(c.DA8*0.02)
		c.D78 = c.D70 - float64(c.D70/c.D90*c.DB8*share) - shot
	}

	c.D64 = 0
	if c.D90 > 0 {
		c.D64 = roundPastHalf((float64(c.D90*4.0) - c.D88) * float64(c.D60) * (1.0 / 3000) / c.D90 * 1000.0)
	}

	c.DF8 = df8Code(l, p, lg)
	c.DFC = int32(tipoffEnergy(l.GP, l.MIN))

	c.E00, c.E08, c.E10, c.E18, c.E20 = c.D78, c.D90, c.DB0, c.DD0, c.DE8
	return c
}

// df8Code is the +0xDF8 int: 1000·(a − GP) over (FGA + FTA + TOV')/GP · a,
// with a the season length capped at 82, clamped to [1, 27] and truncated. The
// engine mode flag narrows it to [2, 5].
func df8Code(l seasonLine, p projectedLine, lg compositeLeague) int32 {
	a := min(lg.SeasonGames, 82)
	load := p.TOV + l.FTA + l.FGA
	v := float64((a-l.GP)*1000) / (float64(load) / float64(l.GP) * float64(a))
	if v < 1.0 {
		v = 1.0
	} else if v > 27.0 {
		v = 27.0
	}
	n := int32(v)
	if lg.DF8ClampTwoToFive {
		n = max(2, min(n, 5))
	}
	return n
}

// practiceSeasonGames is the season length in the between-games injury rating.
const practiceSeasonGames = 82

// PracticeRatings gives each player's injury rating between games, by PID,
// for a player who has not played a game since JSB loaded the league. It
// matches every such rating in the pl-0048 capture.
//
// It differs from the game rating (bundle.Player.DF8) in three ways: the
// season is 82 games, three-point tries and the Confidence projection stay out
// of the workload, and it runs from 1 to 27. A game gives everyone on its game
// rosters the game rating. A player with no real-life games or minutes gets no
// entry.
func PracticeRatings(players []PlrPlayer) map[int]int {
	ratings := make(map[int]int, len(players))
	for _, p := range players {
		if p.RealLifeGP <= 0 || p.RealLifeMIN <= 0 {
			continue
		}
		l := plrSeasonLine(p)
		l.FGA -= l.TGA
		ratings[p.PID] = int(df8Code(l, projectedLine{TOV: l.TOV}, compositeLeague{SeasonGames: practiceSeasonGames}))
	}
	return ratings
}

// teamComposites is the team's composite block, which the first pass writes
// from the summed projected lines of the team's roster, named by record offset.
// The second pass reads DC0 and DD0.
type teamComposites struct {
	D60, D68, D80 int32

	D70, D88, DA0, DA8 float64
	DB8, DC0, DC8, DD0 float64
	DD8, DE8, DF0      float64
}

// rosterSlots is the number of roster slots the first pass walks per team.
// emptySlotMIN is the MIN an empty slot adds to the team total. In the pl-0007
// capture, every team rostered 12 players, and on all 8 teams the shrink
// target fits a divisor of (ΣMIN + 18)/5 exactly: one minute for each of the 18
// empty slots. The empty slots add nothing to the other totals there.
const (
	rosterSlots  = 30
	emptySlotMIN = 1
)

// teamCompositesFor builds the team block from the lines of the team's
// rostered players. Each count is summed after the Confidence projection, as
// the first pass accumulates it, and each empty roster slot adds emptySlotMIN.
// The per-48 rates divide by the integer ΣMIN/5; a team with no minutes yields
// JSB's x87 infinities and NaNs.
func teamCompositesFor(lines []seasonLine, lg compositeLeague) teamComposites {
	mins := max(rosterSlots-len(lines), 0) * emptySlotMIN
	var fga, fgm, fta, ftm, tga, tgm, orb, reb, ast, stl, tov, blk, pf int
	for _, l := range lines {
		p := projectSeasonLine(l)
		mins += l.MIN
		fga += l.FGA
		fgm += p.FGM
		fta += l.FTA
		ftm += p.FTM
		tga += l.TGA
		tgm += p.TGM
		orb += p.ORB
		reb += p.REB
		ast += p.AST
		stl += p.STL
		tov += p.TOV
		blk += p.BLK
		pf += p.PF
	}
	d := mins / 5
	m := float64(d)
	var t teamComposites
	pa2 := fga - tga
	if pa2 > 0 {
		t.D60 = roundPastHalf(float64(fgm-tgm) / float64(pa2) * 1000.0)
	}
	if fta > 0 {
		t.D68 = roundPastHalf(float64(ftm) / float64(fta) * 1000.0)
	}
	if d >= 1 {
		ft := lg.Foul
		scale := (float64(ft.PF48*5.0) - float64(ft.TOV48*0.5)) / float64(ft.FTA48*5.0)
		t.D70 = float64(fta) * scale / m * 48.0
	}
	if tga > 0 {
		t.D80 = roundPastHalf(float64(tgm) / float64(tga) * 1000.0)
	}
	t.D88 = float64(pa2) / m * 48.0
	t.DA8 = float64(tga) / m * 48.0
	t.DB8 = float64(orb) / m * 48.0
	t.DC0 = (float64(reb) - float64(orb)) / m * 48.0
	t.DC8 = float64(ast) / m * 48.0
	t.DD0 = float64(stl) / m * 44.0
	t.DD8 = float64(tov) / m * 48.0
	t.DE8 = float64(blk) / m * 48.0
	t.DF0 = float64(pf) / m * 48.0
	t.DA0 = t.DA8 + t.D88 + t.D70
	return t
}

// usageShrink ports the second pass of FUN_004cfa50 for one player. c is the
// player's first-pass block and transOff the player's TO rating (+0x1E8). The
// usage target is TO × ((team DC0 + team DD0) × 0.2) × 0.04. When the target
// or D90 is 0 or less, D90 is rebuilt from D88, D70 and DB8, which gives the
// first-pass value again. Otherwise D90, DB0, DE0 and D78 all scale by
// (sum − target)/sum, where sum is their total. D98 is three times the four
// after the shrink.
//
// At the routine's exit the pl-0007 capture holds D90, D78 and DB0 at their
// first-pass values (the +0xE00 snapshots), while DE0 and D98 keep the shrink.
// So the port keeps those three as they were and returns DE0 and D98 shrunk.
func usageShrink(c seasonComposites, transOff int, tm teamComposites) seasonComposites {
	d90, d78, db0, de0 := c.D90, c.D78, c.DB0, c.DE0
	// Each float64() conversion rounds the product, so Go cannot fuse it
	// into the subtraction below (arm64 FMA). JSB rounds target to double.
	target := float64(float64(float64(transOff)*float64((tm.DC0+tm.DD0)*0.2)) * 0.04)
	if target <= 0 || d90 <= 0 {
		if c.D70+c.D88 > 0 {
			share := float64(float64(c.D88/(c.DB8+c.D88))*0.5) + 0.25
			d90 = c.D88 - float64(c.D88/(c.D70+c.D88)*c.DB8*share)
		}
	} else {
		sum := d90 + db0 + de0 + d78
		s := (sum - target) / sum
		d90 *= s
		d78 *= s
		de0 *= s
		db0 *= s
	}
	c.DE0 = de0
	c.D98 = (de0 + db0 + d90 + d78) * 3.0
	return c
}
