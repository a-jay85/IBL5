package backup

// FUN_004cfa50 rebuilds every rostered player's composite block once per sim
// day. Its first pass walks each team's 30 roster slots. For each slot it
// copies the player record to the stack, scales the real-life season line by
// the player's Confidence and conditioning, derives the composite rates from the
// scaled line, snapshots five of them (FUN_00578b30), and copies the block back
// (FUN_00405970). This file ports that first pass for one player.
//
// The second pass (team rates, the per-player usage shrink of +0xD90, +0xD78,
// +0xDB0 and +0xDE0, and +0xD98) is not ported. Its shrink factor needs the
// league foul scalar, which the pl-0007 capture does not carry. The pl-0007
// note in engine/docs/jsb-trace-capture.md lists every field the capture leaves
// open. The routine calls no rand wrapper, so it takes no draws.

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

// projectSeasonLine scales the made shots and box counts by
// f = ((Confidence + 95)·0.01 + conditioning·0.01)·0.5 and the two negative
// counts (TOV, PF) by 2 − f, truncating each product (__ftol). A Confidence of 5
// with conditioning 100 gives f = 1.0, which keeps the line as is.
func projectSeasonLine(l seasonLine) projectedLine {
	f := float64(float64(float64(l.Confidence)+95.0)*0.01) + float64(float64(l.Conditioning)*0.01)
	f *= 0.5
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

// roundPastHalf ports FUN_0049cd10: truncate, and step up to trunc(x + 1) only
// when the dropped fraction is strictly above 0.5. An exact .5 rounds down.
func roundPastHalf(x float64) int32 {
	r := int32(x)
	if x-float64(r) > 0.5 {
		return int32(x + 1.0)
	}
	return r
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
	c.DF0 = float64(p.PF-p.TOV/10) / m * 48.0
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
