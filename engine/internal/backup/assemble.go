package backup

import (
	"cmp"
	"errors"
	"fmt"
	"math"
	"sort"
	"strings"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
)

// ErrUnknownTeam reports a schedule slot referencing a team that has no players
// in the parsed roster — the "schedule references an unknown team" boundary.
var ErrUnknownTeam = errors.New("backup: schedule references a team with no roster")

// teamDRBRateBase / teamASTRateBase are the JSB per-48 team-rate scale constants
// (COMPOSITE_DOUBLES_TRACE.md §1/§5): team[+0xDC0] DRB-rate uses ×48 (_DAT_00669ed0),
// team[+0xDD0] AST-rate uses the distinct ×44 (_DAT_0066d328). The team rate is
// (Σ_player season_stat / Σ_player season_GP) × base — JSB's per-half accumulation
// over a team's players (§2 stride 0xE28), NOT the team-summary record (whose GP is
// team-games, the wrong divisor — yields a degenerate over-shrink).
const (
	teamDRBRateBase = 48.0
	teamASTRateBase = 44.0
)

// astRatingRefScale is the DefAST48 rating stand-in's rating-to-scale divisor
// (0-99 rating mid-scale), mirroring teamquality.go's pinned ratingRefScale =
// 50.0 anchor used by stlRate/tovRate. leagueAST48Standin is NOT a §6 .rdata
// pin — the J16 artifact does not surface a CEngine leagueAST48 offset, so
// (per plan §3b) it is computed at bundle-build time as the population mean
// of the assembled LeagueAST48ByPos buckets (computeLeagueAST48ByPos) — the
// same real-data source the matchupQuality matched term subtracts against —
// rather than an invented literal.
const astRatingRefScale = 50.0

// floor1AST floors a 0-99 AST rating at 1 (teamquality.go stlRate's floor1
// idiom — not exported from sim, so redefined locally here) so the DefAST48
// rating stand-in is always > 0, never a divide/multiply-by-zero degenerate.
func floor1AST(r int) float64 {
	return math.Max(1, float64(r))
}

// leagueShotBaselineMaxRecordIndex is the FUN_004385f0 league-table scan
// boundary: JSB 5.60 computes the league 2PA/48 baseline over .plr file
// RECORDS 1-959 only, at league-select time — records 960+ (which hold
// hundreds more named players on a full IBL5.plr) are outside that scan and
// must never leak into the sum (see jsb-native/re-artifacts/jsb-J9-baseline-
// pin-20260712.md, exact-reproduction pin 19.78050919336985, n=376).
const leagueShotBaselineMaxRecordIndex = 959

// teamDF0 is the team +0xDF0 defensive-foul aggregate: the DF0 of the team
// block teamCompositesFor builds over the game roster (gameRosterLines). That
// is the projected ΣPF over the integer (ΣMIN + empty slots)/5, × 48. Capture
// pl-0011 (other_player.df0) pins it bit for bit on all six teams it covers.
// A roster with no real-life minutes gets nil, and the sim keeps its rating
// path. DF0 reads no league rate, so the zero compositeLeague is safe here.
func teamDF0(lines []seasonLine) *float64 {
	mins := 0
	for _, l := range lines {
		mins += l.MIN
	}
	if mins <= 0 {
		return nil
	}
	df0 := teamCompositesFor(lines, compositeLeague{}).DF0
	return &df0
}

// teamPace is the part of the team block the base-time routine reads, over the
// same game roster teamDF0 uses. It is nil when the roster has no real-life
// games or too few minutes for a rate, or the league table is missing.
func teamPace(lines []seasonLine, lr *bundle.LeagueRate48) *bundle.TeamPace {
	mins, games := max(rosterSlots-len(lines), 0)*emptySlotMIN, 0
	for _, l := range lines {
		mins += l.MIN
		games += l.GP
	}
	if mins < 5 || games <= 0 || lr == nil || lr.FTA <= 0 {
		return nil
	}
	lg := compositeLeague{Foul: leagueFoulTable{PF48: lr.PF, TOV48: lr.TOV, FTA48: lr.FTA}}
	c := teamCompositesFor(lines, lg)
	return &bundle.TeamPace{
		D70: c.D70, D88: c.D88, DA8: c.DA8, DB8: c.DB8, DC0: c.DC0, DD0: c.DD0, DD8: c.DD8,
		GameMinutes: float64(mins) / float64(games),
	}
}

// gameRosterMax is the most players a team dresses, and gameRosterMinMIN the
// fewest real-life minutes a dressed player has (FUN_004f0560).
const (
	gameRosterMax    = 12
	gameRosterMinMIN = 72
)

// inTeamSlots reports whether a record sits among its team's thirty .plr slots.
// FUN_004f0560 walks no others. A record with no number passes.
func inTeamSlots(p PlrPlayer) bool {
	return p.Ordinal <= 0 || (p.Ordinal-1)/teamSlots+1 == p.TeamID
}

// gameRosterLines groups the season lines of each team's game roster: the
// team's first gameRosterMax .plr players whose CanPlayInGame flag is set, who
// are not hurt, who have gameRosterMinMIN real-life minutes and whose record is
// one of the team's own thirty. sim.GameRoster makes the same cut. Keyed by TeamID.
func gameRosterLines(players []PlrPlayer) map[int][]seasonLine {
	rosters := make(map[int][]seasonLine, 32)
	for _, p := range players {
		if len(rosters[p.TeamID]) < gameRosterMax && p.CanPlayInGame != 0 &&
			p.InjuryGames == 0 && p.RealLifeMIN >= gameRosterMinMIN && inTeamSlots(p) {
			rosters[p.TeamID] = append(rosters[p.TeamID], plrSeasonLine(p))
		}
	}
	return rosters
}

// j18Eligible is the J18 league-table population filter shared by every
// league rate assembled from raw .plr records: the record sits within the scan
// (RecordIndex ≤ leagueShotBaselineMaxRecordIndex), carries a non-empty Name,
// and has RealLifeMIN > 2×RealLifeGP (strict, so MIN == 2×GP is excluded).
func j18Eligible(p PlrPlayer) bool {
	return p.RecordIndex <= leagueShotBaselineMaxRecordIndex &&
		strings.TrimSpace(p.Name) != "" &&
		p.RealLifeMIN > 2*p.RealLifeGP
}

// computeLeagueRate48 assembles the league PF/TOV/FTA/FGA/ORB/DRB/STL
// per-48-player-minute rates over the j18Eligible population (C+0x6668 is
// total FGA/48, 3GA+2PA; ORB and DRB are C+0x6818 and C+0x6848, the team
// rebound pick's league terms). The pl-0012 capture pins ORB and DRB bit for
// bit; on that .plr the ungated computeLeagueNonMatchedParams population gives
// the same two values, so the capture does not settle which population JSB sums.
// Sums stay integers; each rate is float64(sumX)/float64(sumMIN)*48 in that
// order, which reproduces the J18 reader's pins to every digit. Returns nil
// when no eligible player has minutes.
func computeLeagueRate48(players []PlrPlayer) *bundle.LeagueRate48 {
	r, _, _ := leagueRate48Stats(players)
	return r
}

// leagueRate48Stats is computeLeagueRate48 plus the population size and ΣMIN
// the calibration gate prints.
func leagueRate48Stats(players []PlrPlayer) (*bundle.LeagueRate48, int, int) {
	var n, sumPF, sumTOV, sumFTA, sumFGA, sumORB, sumDRB, sumSTL, sumMIN int
	for _, p := range players {
		if !j18Eligible(p) {
			continue
		}
		n++
		sumPF += p.RealLifePF
		sumTOV += p.RealLifeTVR
		sumFTA += p.RealLifeFTA
		sumFGA += p.RealLifeFGA
		sumORB += p.RealLifeORB
		sumDRB += p.RealLifeREB - p.RealLifeORB
		sumSTL += p.RealLifeSTL
		sumMIN += p.RealLifeMIN
	}
	if sumMIN == 0 {
		return nil, n, sumMIN
	}
	rate := func(sum int) float64 { return float64(sum) / float64(sumMIN) * 48 }
	return &bundle.LeagueRate48{
		PF:  rate(sumPF),
		TOV: rate(sumTOV),
		FTA: rate(sumFTA),
		FGA: rate(sumFGA),
		ORB: rate(sumORB),
		DRB: rate(sumDRB),
		STL: rate(sumSTL),
	}, n, sumMIN
}

// LeagueRate48Calibration exposes the league per-48 rates with the population
// size and ΣMIN, for the cmd/reallife-fixture calibration gate.
func LeagueRate48Calibration(players []PlrPlayer) (rate *bundle.LeagueRate48, n, sumMIN int) {
	return leagueRate48Stats(players)
}

// computeLeagueShotBaseline is the faithful FUN_004385f0 league-table port
// for the CEngine+0x6638 row: the league's 2-point attempts per 48 player-
// minutes, (Σ2PA / ΣMIN) × 48 over qualifying RAW .plr records — deliberately
// NOT over the assembled bundle player list, which is a different (and
// larger) population. A record qualifies when its RecordIndex is within the
// scan (≤ leagueShotBaselineMaxRecordIndex), it carries a non-empty Name, and
// RealLifeMIN > 2×RealLifeGP (the decompile's inclusion gate). 2PA = FGA −
// 3GA, since RealLifeFGA is the combined FG-attempts total. The ratio is of
// ACCUMULATED SUMS, never a mean of per-player rates (write loop,
// jsb560_decompiled.c:27124-27175). An empty qualifying population (e.g. a
// synthetic/short test roster, or degenerate ΣMIN/Σ2PA) returns 0 — the
// engine-side documented constant fallback lives in sim/shotdecision.go
// (leagueBaselineFallback) and applies when it reads a zero
// bundle.LeagueShotBaseline (sim/state.go shotBaselineOrFallback), never here.
func computeLeagueShotBaseline(players []PlrPlayer) float64 {
	var sum2PA, sumMIN float64
	for _, p := range players {
		if j18Eligible(p) {
			sum2PA += float64(p.RealLifeFGA - p.RealLife3GA)
			sumMIN += float64(p.RealLifeMIN)
		}
	}
	if sumMIN <= 0 || sum2PA <= 0 {
		return 0
	}
	return sum2PA / sumMIN * 48.0
}

// computeLeagueBlk48 assembles the league BLK-per-48-player-minutes rate
// (bundle.Bundle.LeagueBlk48), the block-modifier denominator for shotValue3pt/2pt.
// Same qualifying population as computeLeagueShotBaseline: RecordIndex ≤
// leagueShotBaselineMaxRecordIndex, non-empty Name, RealLifeMIN > 2×RealLifeGP.
// Expected ~1.7484 on the game-install IBL5.plr. Returns 0 on empty pop.
func computeLeagueBlk48(players []PlrPlayer) float64 {
	var sumBLK, sumMIN float64
	for _, p := range players {
		if j18Eligible(p) {
			sumBLK += float64(p.RealLifeBLK)
			sumMIN += float64(p.RealLifeMIN)
		}
	}
	if sumMIN <= 0 {
		return 0
	}
	return sumBLK / sumMIN * 48.0
}

// nonMatchedLeagueParams carries the ten league per-48 rates FUN_00561c00
// receives as params 2-11 when it bakes each player's +0x350 NON-MATCHED
// matchupQuality term (bundle.Player.NonMatchedTerm). Provenance: the season
// class fills them from its stat bank (writer 0x439d87-0x439f6f), each cell =
// (Σ stat over roster records 1-960) / ΣMIN × 48 for the ALL-positions bucket
// — see re-artifacts/jsb-J25-nonmatched-0x350-20260718.md §3. Field order
// matches the call's stack-slot order (ebp+8 … ebp+0x50).
type nonMatchedLeagueParams struct {
	TwoPA48 float64 // p2:  league 2PA/48 (Σ(FGA−3PA)/ΣMIN×48)
	FTA48   float64 // p3:  league FTA/48
	TPA48   float64 // p4:  league 3PA/48
	Prod48  float64 // p5:  production-composite/48 of every team's first eight roster slots
	ORB48   float64 // p6:  league ORB/48
	DRB48   float64 // p7:  league DRB/48 (Σ(REB−ORB))
	AST48   float64 // p8:  league AST/48
	STL48   float64 // p9:  league STL/48
	TOV48   float64 // p10: league TOV/48
	BLK48   float64 // p11: league BLK/48
}

// productionComposite is the FUN_0043bef0 mode-2 production scalar over a
// player's raw season totals — the bank's this+0xCD8 accumulator input
// (accumulation block 0x439b6d-0x439d2d: push $0x2 / call FUN_0043bef0 per
// record). Shooting side × 1.5 (.rdata 0x669ac0), floor side × 0.75 (0x669f60).
func productionComposite(p PlrPlayer) float64 {
	fgm := float64(p.RealLifeFGM)
	fga := float64(p.RealLifeFGA)
	ftm := float64(p.RealLifeFTM)
	fta := float64(p.RealLifeFTA)
	tpm := float64(p.RealLife3GM)
	orb := float64(p.RealLifeORB)
	drb := float64(p.RealLifeREB - p.RealLifeORB)
	shoot := (fta-ftm)*(1.0/6.0) +
		((tpm + fgm) - (fga-fgm)*(2.0/3.0) + ftm - fta*0.5)
	floor := float64(p.RealLifeAST)*0.8 +
		(orb*(2.0/3.0) + drb*(1.0/3.0) + float64(p.RealLifeSTL)) -
		float64(p.RealLifeTVR) + float64(p.RealLifeBLK)
	return shoot*1.5 + floor*0.75
}

// PlayerValuation is JSB's player valuation (record +0x540). FUN_004659e0
// builds the per-game base from the production scalar and the four defense
// ratings; it gives 0 to a player with no real-life games or an injury of 5 or
// more games. FUN_0048ebc0 then scales the base by the three growth ratings
// and by age around 28. The constants are .rdata doubles.
func PlayerValuation(p PlrPlayer) float64 {
	if p.RealLifeGP == 0 || p.InjuryGames >= 5 {
		return 0
	}
	def := float64(p.RatingTD) + float64(p.RatingPD) + float64(p.RatingDD) + float64(p.RatingOD)
	base := ((def-20)*0.25*float64(p.RealLifeMIN)*(1.0/48.0) + productionComposite(p)) / float64(p.RealLifeGP)
	past := min(1-(float64(p.Age)-28)*0.01, 1)
	youth := float64(28 - min(p.Age, 28))
	talent, skill := float64(p.Talent), float64(p.Skill)
	growth := youth*3*0.01*(skill+1+talent+1)*0.25*0.5 + 1
	return ((float64(p.Intangibles) + talent + skill + 100) - 9) * 0.01 * growth * past * base
}

// prodBankSlots is how many roster slots per team feed p5 (cmp ecx, 8 at
// 0x4396a7). teamSlots is a team's share of the .plr, and lastRosterSlot the
// last slot the loop visits.
const (
	prodBankSlots  = 8
	teamSlots      = 30
	lastRosterSlot = 960
)

// computeLeagueNonMatchedParams accumulates the ten-param bank over the raw
// .plr records. Nine params use the j18Eligible population (the name and
// MIN > 2×GP gate at 0x439773-0x4397cb). p5 is a different cell, bank +0x5d0:
// it sums before that gate, and only the first eight roster slots of each
// team. It sums empty slots too. ReadPlr drops their pid-0 rows, so empty
// carries them (ReadPlrEmptySlots). An empty row holds 1 minute and sometimes
// 1 turnover, and both count. A slot with no row at all, in players or empty,
// adds 1 minute and no production. Returns the zero value when ΣMIN ≤ 0.
func computeLeagueNonMatchedParams(players, empty []PlrPlayer) nonMatchedLeagueParams {
	var sumMIN, sum2PA, sumFTA, sum3PA, sumProd, prodMIN float64
	var sumORB, sumDRB, sumAST, sumSTL, sumTOV, sumBLK float64
	missingSlots := lastRosterSlot / teamSlots * prodBankSlots
	inBank := func(p PlrPlayer) bool {
		s := p.Ordinal - 1
		return s >= 0 && s < lastRosterSlot && s%teamSlots < prodBankSlots
	}
	for _, p := range empty {
		if inBank(p) {
			sumProd += productionComposite(p)
			prodMIN += float64(p.RealLifeMIN)
			missingSlots--
		}
	}
	for _, p := range players {
		if inBank(p) {
			sumProd += productionComposite(p)
			prodMIN += float64(p.RealLifeMIN)
			missingSlots--
		}
		if !j18Eligible(p) {
			continue
		}
		sumMIN += float64(p.RealLifeMIN)
		sum2PA += float64(p.RealLifeFGA - p.RealLife3GA)
		sumFTA += float64(p.RealLifeFTA)
		sum3PA += float64(p.RealLife3GA)
		sumORB += float64(p.RealLifeORB)
		sumDRB += float64(p.RealLifeREB - p.RealLifeORB)
		sumAST += float64(p.RealLifeAST)
		sumSTL += float64(p.RealLifeSTL)
		sumTOV += float64(p.RealLifeTVR)
		sumBLK += float64(p.RealLifeBLK)
	}
	if sumMIN <= 0 {
		return nonMatchedLeagueParams{}
	}
	per48 := func(sum float64) float64 { return sum / sumMIN * 48.0 }
	prod48 := sumProd / (prodMIN + float64(max(missingSlots, 0))) * 48.0
	return nonMatchedLeagueParams{
		TwoPA48: per48(sum2PA),
		FTA48:   per48(sumFTA),
		TPA48:   per48(sum3PA),
		Prod48:  prod48,
		ORB48:   per48(sumORB),
		DRB48:   per48(sumDRB),
		AST48:   per48(sumAST),
		STL48:   per48(sumSTL),
		TOV48:   per48(sumTOV),
		BLK48:   per48(sumBLK),
	}
}

// computeNonMatchedTerm ports the +0x350 NON-MATCHED matchupQuality term as
// FUN_004cfa50 bakes it before each game (0x4d3559-0x4d3eab): FUN_00561c00's
// formula, then the Confidence projection factor (see projectionFactor) when
// the term is above 0, or 2 − f otherwise. The per-game home/away factor that
// JSB multiplies in last is applied by the sim (teammateTermFactors). All 67
// players of capture pl-0016 match. Shape: (A48 − p5) − B + C where A48 is the
// player's own production composite per 48, p5 the league's, B the same
// composite rebuilt from the player's per-48 rates with shooting replaced by
// pct × league-volume products, and C the league counting-stat composite that
// B omits. NOTE the +C sign — the J16 §5 rendering (−C) was a Ghidra artifact;
// the raw FPU trace (de c1 FADDP at the tail) is decisive. Term = 0 when the
// player has no real minutes (binary gates on MIN via fild/ftst up front).
// Expression grouping mirrors the traced FPU evaluation order so float64
// results match the x87 sequence as closely as Go permits.
func computeNonMatchedTerm(p PlrPlayer, lp nonMatchedLeagueParams) float64 {
	if p.RealLifeMIN <= 0 {
		return 0
	}
	min := float64(p.RealLifeMIN)
	fgm := float64(p.RealLifeFGM)
	fga := float64(p.RealLifeFGA)
	ftm := float64(p.RealLifeFTM)
	fta := float64(p.RealLifeFTA)
	tpm := float64(p.RealLife3GM)
	tpa := float64(p.RealLife3GA)
	orb := float64(p.RealLifeORB)
	reb := float64(p.RealLifeREB)
	ast := float64(p.RealLifeAST)
	stl := float64(p.RealLifeSTL)
	tov := float64(p.RealLifeTVR)
	blk := float64(p.RealLifeBLK)

	// pct × league-volume products; 0 when the attempt denominator is 0.
	var t2, t3, tf float64
	if twoPA := fga - tpa; twoPA != 0 {
		t2 = (fgm - tpm) / twoPA * lp.TwoPA48
	}
	if tpa != 0 {
		t3 = tpm / tpa * lp.TPA48
	}
	if fta != 0 {
		tf = ftm / fta * lp.FTA48
	}

	// A: raw-total production numerator, then per-48.
	aNum := ((fgm + tpm) - (fga-fgm)*(2.0/3.0)) + ftm - fta*0.5 + (fta-ftm)*(1.0/6.0) +
		(reb-orb)*(1.0/3.0) + orb*(2.0/3.0) + stl - tov + blk + ast*0.8
	a48 := aNum / min * 48.0

	// B: same composite over the player's own per-48 rates, shooting terms
	// swapped for the pct × league-volume products. The ORB·(2/3) piece is
	// built as ORB/MIN × 32.0 (.rdata 0x669ec8) in the binary — kept verbatim.
	reb48 := reb / min * 48.0
	orb48 := orb / min * 48.0
	b := t2 - (lp.TwoPA48-(t2-t3))*(2.0/3.0) + tf - lp.FTA48*0.5 + (lp.FTA48-tf)*(1.0/6.0) +
		(reb48-orb48)*(1.0/3.0) + orb/min*32.0 +
		stl/min*48.0 - tov/min*48.0 + blk/min*48.0

	// C: league per-48 counting-stat composite (the pieces B's league-relative
	// form subtracted out).
	c := 0.8*lp.AST48 + (2.0/3.0)*lp.ORB48 + (1.0/3.0)*lp.DRB48 +
		lp.STL48 - lp.TOV48 + lp.BLK48

	v := (a48 - lp.Prod48) - b + c
	f := projectionFactor(p.Confidence, p.Conditioning)
	if v > 0 {
		return v * f
	}
	return v * (2.0 - f)
}

// computeLeagueAST48ByPos assembles the league AST-per-48-min rate per lineup
// position (index 1-5 = PG/SG/SF/PF/C; index 0 unused/self-slot), the Phase 3
// MATCHED-term baseline leagueAST48[pos] (matchup.go, RE §5 +0xDC8). It buckets
// the J18 population (j18Eligible, RealLifeMIN > 0) by the .plr position
// string, the same buckets computeLeaguePosTwoPtPct uses, and takes the pooled
// ratio ΣAST / ΣMIN × 48 per bucket. The pl-0016 capture's league_ast48 table
// matches these string buckets bit for bit; the depth-chart buckets and the
// per-player mean do not. A bucket with no qualifying players stays 0
// (graceful degrade — matched term reduces to DefAST48·0.8·fatigue).
func computeLeagueAST48ByPos(players []PlrPlayer) [6]float64 {
	var ast, min [6]float64
	for _, p := range players {
		if !j18Eligible(p) || p.RealLifeMIN <= 0 {
			continue
		}
		if pos := leaguePosIndex[strings.TrimSpace(p.Pos)]; pos >= 1 {
			ast[pos] += float64(p.RealLifeAST)
			min[pos] += float64(p.RealLifeMIN)
		}
	}
	var out [6]float64
	for i := 1; i <= 5; i++ {
		if min[i] > 0 {
			out[i] = ast[i] / min[i] * 48.0
		}
	}
	return out
}

// leaguePosIndex maps a .plr position string to its lineup slot, 1 (PG) to 5
// (C). Any other string maps to 0.
var leaguePosIndex = map[string]int{"PG": 1, "SG": 2, "SF": 3, "PF": 4, "C": 5}

// computeLeaguePosTwoPtPct assembles the league two-point FG% (x100) per listed
// position over the J18 population (j18Eligible): Σ(FGM−3GM) / Σ(FGA−3GA) × 100.
// Index 1-5 buckets players by their .plr position string, not the depth chart;
// the pl-0010 capture's table matches the string buckets exactly and the
// depth-chart buckets do not. Index 0 covers every eligible player with a known
// position. A bucket with no attempts stays 0.
func computeLeaguePosTwoPtPct(players []PlrPlayer) [6]float64 {
	var made, att [6]float64
	for _, p := range players {
		if !j18Eligible(p) {
			continue
		}
		k := leaguePosIndex[strings.TrimSpace(p.Pos)]
		if k == 0 {
			continue
		}
		for _, j := range [2]int{0, k} {
			made[j] += float64(p.RealLifeFGM - p.RealLife3GM)
			att[j] += float64(p.RealLifeFGA - p.RealLife3GA)
		}
	}
	var out [6]float64
	for j := range out {
		if att[j] > 0 {
			out[j] = made[j] / att[j] * 100
		}
	}
	return out
}

// AssembleOptions carries the bundle-level metadata the backup files do not
// themselves provide. The .sch has no game type, so the caller supplies one;
// the zero value defaults to a regular-season game.
type AssembleOptions struct {
	LeagueID int
	Seed     uint64
	GameType bundle.GameType // 0 -> GameTypeRegular (2)
	// Depth maps a player ordinal -> depth-chart entry, parsed from the
	// snapshot's .plb file (see ReadPlb). A nil map means no .plb was present:
	// every player's DCMinutes and game plan settings fall back to 0.
	Depth map[int]PlbSlot
	// StrategyAdj maps team ID -> the raw +0x12c staff value, parsed by
	// ReadStaffAdj from the snapshot's .lge option and .fro staff file. A nil
	// map is neutral for every team: no .lge was present, or the league uses
	// "do not use team scouting and coaching".
	StrategyAdj map[int]int
	// LeagueGameMinutes is the league's real-life minutes per game, from
	// ReadLeagueGameMinutes. 0 leaves the teams without a Pace block, and the
	// sim then runs its constant base time.
	LeagueGameMinutes float64
	// Loaded is the player list as JSB read it when it loaded the league. JSB
	// works out the league tables (shot baseline, per-48 rates, assist and
	// block rates, two-point rates) and each player's r_fgp only at load, so
	// they come from Loaded. players may hold a season line an injury cut since
	// then (sim.injuryStatLossDraws), and the per-player rates read that. On
	// rec-20261212-1303, league tables built from PID 3278's cut line break
	// day 97 game 0. nil means players is the load.
	Loaded []PlrPlayer
	// EmptySlots holds the .plr's empty roster rows, from ReadPlrEmptySlots.
	// Only the league p5 sum reads them. nil counts each empty slot in the
	// first eight as 1 minute and no production.
	EmptySlots []PlrPlayer
}

// ToBundle assembles a parsed .plr roster and .sch schedule into a
// bundle.Bundle the native engine accepts. Players map onto bundle.Player by
// the shared ibl_plr field names; each schedule slot becomes a bundle.Game
// stamped with opts.GameType (the .sch carries none). Teams are the distinct
// IDs referenced by the schedule, in sorted order so the output is
// deterministic. An empty roster or schedule, or a schedule referencing a team
// with no roster players, is a typed error rather than a silent empty bundle.
//
// Two engine inputs are NOT per-player fields of the .plr text record and are
// supplied here instead of read from it:
//   - stamina — JSB's per-player tip-off energy (+0xDFC), computed by
//     tipoffEnergy from real-life MIN and GP in tipoff.go, because the .plr
//     holds no stamina rating (verified: DB ibl_plr.stamina matches no .plr
//     offset). See ibl5/docs/JSB_FILE_FORMATS.md.
//   - dc_minutes and dc_of/df/oi/di/bh — the GM depth-chart minutes and game
//     plan settings, sourced from the snapshot's .plb file via opts.Depth (keyed
//     by player Ordinal). A nil map -> 0 (no .plb). The sim reads df, oi and di
//     for the defender's game plan (internal/sim/defensegameplan.go).
//
// The real-life / previous-season counting-stat sums (RealLifeMIN/FGA/FTA/ORB) ARE
// per-player .plr fields (static block at offsets 52-111, parsed by ReadPlr) and
// are mapped straight through; they feed the engine's per-48-minute shot-volume
// rate composite (sim/bucketweights.go). On the PHP production path the same bundle
// fields come from PlrParserService's rl_* columns (a follow-on PR).
//
// Still zeroed (correct, not a gap):
//   - r_foul — no foul rating in the .plr ratings block.
func ToBundle(players []PlrPlayer, sched []SchGame, opts AssembleOptions) (bundle.Bundle, error) {
	if len(players) == 0 {
		return bundle.Bundle{}, fmt.Errorf("backup: assemble: %w", bundle.ErrEmptyRoster)
	}
	if len(sched) == 0 {
		return bundle.Bundle{}, fmt.Errorf("backup: assemble: %w", bundle.ErrNoSchedule)
	}

	gameType := opts.GameType
	if gameType == 0 {
		gameType = bundle.GameTypeRegular
	}

	// Computed once, over the raw players slice, BEFORE the per-player assembly
	// loop: computeLeagueAST48ByPos is both a Bundle-level league field (wired
	// below, alongside LeagueShotBaseline/LeagueBlk48) AND the source of the
	// DefAST48 rating stand-in's leagueAST48Standin scalar (per-player loop,
	// toBundlePlayer) — computed here once and reused in both places rather
	// than calling the pure function twice.
	loaded := players
	if opts.Loaded != nil {
		loaded = opts.Loaded
	}
	leagueAST48ByPos := computeLeagueAST48ByPos(loaded)
	var ast48Sum float64
	var ast48N int
	for i := 1; i <= 5; i++ {
		if leagueAST48ByPos[i] > 0 {
			ast48Sum += leagueAST48ByPos[i]
			ast48N++
		}
	}
	var leagueAST48Standin float64
	if ast48N > 0 {
		leagueAST48Standin = ast48Sum / float64(ast48N)
	}
	// Ten-param bank for the per-player +0x350 NON-MATCHED term — computed
	// once over the raw records (its own ungated population, see
	// computeLeagueNonMatchedParams), consumed per player in toBundlePlayer.
	nmParams := computeLeagueNonMatchedParams(loaded, opts.EmptySlots)

	rosterTeams := make(map[int]bool, 32)
	bundlePlayers := make([]bundle.Player, 0, len(players))
	// Accumulate each team's Σ season GP/DRB/AST over its player rows — the faithful
	// JSB team-rate inputs (see teamDRBRateBase). Keyed by TeamID.
	type rateAcc struct{ gp, drb, ast int }
	rates := make(map[int]*rateAcc, 32)
	leagueRate48 := computeLeagueRate48(loaded)
	seasonGames := LeagueSeasonGames(loaded)
	fieldGoal := make(map[int]int, len(loaded))
	if opts.Loaded != nil {
		for _, p := range loaded {
			fieldGoal[p.PID] = fieldGoalRating(p)
		}
	}
	for _, p := range players {
		rosterTeams[p.TeamID] = true
		bp := toBundlePlayer(p, opts.Depth[p.Ordinal], leagueAST48Standin, nmParams)
		if fgp, ok := fieldGoal[p.PID]; ok {
			bp.FGP = fgp
		}
		if c, ok := firstPass(p, leagueRate48, seasonGames); ok {
			applyFirstPass(&bp, c)
		}
		bundlePlayers = append(bundlePlayers, bp)
		ra := rates[p.TeamID]
		if ra == nil {
			ra = &rateAcc{}
			rates[p.TeamID] = ra
		}
		ra.gp += p.SeasonGP
		ra.drb += p.SeasonDRB
		ra.ast += p.SeasonAST
	}
	rosters := gameRosterLines(players)
	for i, de0 := range usageDE0(players, leagueRate48) {
		bundlePlayers[i].DE0 = de0
	}

	scheduleTeams := make(map[int]bool, 32)
	games := make([]bundle.Game, 0, len(sched))
	for _, g := range sched {
		if !rosterTeams[g.VisitorTeamID] {
			return bundle.Bundle{}, fmt.Errorf("%w: visitor team %d", ErrUnknownTeam, g.VisitorTeamID)
		}
		if !rosterTeams[g.HomeTeamID] {
			return bundle.Bundle{}, fmt.Errorf("%w: home team %d", ErrUnknownTeam, g.HomeTeamID)
		}
		scheduleTeams[g.VisitorTeamID] = true
		scheduleTeams[g.HomeTeamID] = true
		games = append(games, bundle.Game{
			HomeTeamID:    g.HomeTeamID,
			VisitorTeamID: g.VisitorTeamID,
			Date:          fmt.Sprintf("%02d-%02d", g.Month, g.Day),
			GameType:      gameType,
		})
	}

	teamIDs := make([]int, 0, len(scheduleTeams))
	for id := range scheduleTeams {
		teamIDs = append(teamIDs, id)
	}
	sort.Ints(teamIDs) // deterministic ordering — never map-iteration order
	teams := make([]bundle.Team, 0, len(teamIDs))
	for _, id := range teamIDs {
		t := bundle.Team{TeamID: id, Name: fmt.Sprintf("team-%d", id)}
		adj, err := strategyAdjFor(opts.StrategyAdj, id)
		if err != nil {
			return bundle.Bundle{}, err
		}
		t.StrategyAdj = adj
		if ra := rates[id]; ra != nil && ra.gp > 0 {
			t.DRBRate = float64(ra.drb) / float64(ra.gp) * teamDRBRateBase
			t.ASTRate = float64(ra.ast) / float64(ra.gp) * teamASTRateBase
		}
		t.DF0 = teamDF0(rosters[id])
		if opts.LeagueGameMinutes > 0 {
			t.Pace = teamPace(rosters[id], leagueRate48)
		}
		teams = append(teams, t)
	}

	return bundle.Bundle{
		LeagueID:           opts.LeagueID,
		Seed:               opts.Seed,
		Teams:              teams,
		Players:            bundlePlayers,
		Schedule:           games,
		LeagueShotBaseline: computeLeagueShotBaseline(loaded),
		LeagueBlk48:        computeLeagueBlk48(loaded),
		LeagueAST48ByPos:   leagueAST48ByPos,
		LeaguePosTwoPtPct:  computeLeaguePosTwoPtPct(loaded),
		LeagueRate48:       leagueRate48,
		LeagueGameMinutes:  opts.LeagueGameMinutes,
	}, nil
}

// plrSeasonLine maps a .plr record onto the season line FUN_004cfa50 reads:
// Confidence, conditioning and the real-life season totals. JSB projects the
// counts by Confidence before it divides, so DE8 is not the raw BLK/MIN×48.
func plrSeasonLine(p PlrPlayer) seasonLine {
	return seasonLine{
		Confidence: p.Confidence, Conditioning: p.Conditioning,
		GP: p.RealLifeGP, MIN: p.RealLifeMIN,
		FGM: p.RealLifeFGM, FGA: p.RealLifeFGA,
		FTM: p.RealLifeFTM, FTA: p.RealLifeFTA,
		TGM: p.RealLife3GM, TGA: p.RealLife3GA,
		ORB: p.RealLifeORB, REB: p.RealLifeREB,
		AST: p.RealLifeAST, STL: p.RealLifeSTL,
		TOV: p.RealLifeTVR, BLK: p.RealLifeBLK, PF: p.RealLifePF,
	}
}

// LeagueSeasonGames is the season length JSB's injury rating and conditioning
// roll read: the most real-life games any j18Eligible player played. It is one
// value for the whole league, set when the league loads, and the schedule plays
// no part. Both seasons on record schedule 82 games per team, but the pl-0007
// capture reads 80 for the 2008-09 league, where nobody played more than 80.
// The floor of 1 keeps a roster with no real-life games from dividing by zero.
func LeagueSeasonGames(players []PlrPlayer) int {
	games := 1
	for _, p := range players {
		if j18Eligible(p) {
			games = max(games, p.RealLifeGP)
		}
	}
	return games
}

// firstPass is the player's FUN_004cfa50 first-pass block, built from the
// Confidence-projected season line, this league's PF/48, TOV/48 and FTA/48
// table, and its season length (LeagueSeasonGames). Its D64 is the +0xD64 2pt base. ok is false, and the block zero, when the player has no
// real-life minutes or the league table is missing; the sim then keeps its
// stand-ins. The block's D90 and D78 are what the play-outcome selector and
// its code-3 chain read: the second pass leaves both at these values
// (usageShrink).
func firstPass(p PlrPlayer, lr *bundle.LeagueRate48, seasonGames int) (seasonComposites, bool) {
	if p.RealLifeMIN <= 0 || lr == nil || lr.FTA <= 0 {
		return seasonComposites{}, false
	}
	lg := compositeLeague{
		Foul:        leagueFoulTable{PF48: lr.PF, TOV48: lr.TOV, FTA48: lr.FTA},
		SeasonGames: seasonGames, DF8ClampTwoToFive: true,
	}
	return seasonCompositesFor(seasonComposites{}, plrSeasonLine(p), lg), true
}

// applyFirstPass copies the first-pass block fields the sim reads onto the
// bundle player. DB8 and DC0 are the rebound rates both rebound picks weigh.
// DefAST48 is the block's +0xDC8, the projected AST/MIN×48 that the matched
// matchupQuality term reads (pl-0016's fdc8 matches it bit for bit); it
// replaces the raw AST/MIN×48 toBundlePlayer set. D60 and D80 are the 2P‰ and
// 3P‰ the block holds, built from the Confidence-projected makes; they replace
// the raw make rates toBundlePlayer set, because the shot values, the block
// picks and the bucket weights all read the projected ones. D68 is the FT‰ the
// free-throw roll reads. DF8 is the injury rating the code-5 gate and the injury
// severity read.
func applyFirstPass(bp *bundle.Player, c seasonComposites) {
	bp.D60, bp.D80 = int(c.D60), int(c.D80)
	bp.D64, bp.D68 = int(c.D64), int(c.D68)
	bp.Composites = true
	bp.D70, bp.DB8, bp.DC0, bp.D78, bp.D90 = c.D70, c.DB8, c.DC0, c.D78, c.D90
	bp.DefAST48 = c.DC8
	bp.DF8 = int(c.DF8)
}

// usageDE0 returns each player's +0xDE0 turnover rate after the usage shrink
// of FUN_004cfa50's second pass, indexed like players. A team's block sums the
// season lines of its game roster: the .plr players on that team whose
// CanPlayInGame flag is set, the same filter sim lineup uses. Players off the
// game roster or with no real-life minutes get 0, and so does everyone when
// the league table is missing; the sim then keeps its raw TOV/MIN×48 rate.
func usageDE0(players []PlrPlayer, lr *bundle.LeagueRate48) []float64 {
	out := make([]float64, len(players))
	if lr == nil || lr.FTA <= 0 {
		return out
	}
	lg := compositeLeague{Foul: leagueFoulTable{PF48: lr.PF, TOV48: lr.TOV, FTA48: lr.FTA}}
	rosters := gameRosterLines(players)
	teams := make(map[int]teamComposites, len(rosters))
	for id, lines := range rosters {
		teams[id] = teamCompositesFor(lines, lg)
	}
	for i, p := range players {
		if p.RealLifeMIN <= 0 || p.CanPlayInGame == 0 {
			continue
		}
		first := seasonCompositesFor(seasonComposites{}, plrSeasonLine(p), lg)
		out[i] = usageShrink(first, p.RatingTO, teams[p.TeamID]).DE0
	}
	return out
}

// toBundlePlayer maps a .plr record onto bundle.Player. The ODPT pairing
// follows the .plr rating names: DO=drive offense -> r_drive_off,
// TO=transition offense -> r_trans_off. depth is the player's own
// .plb entry, zero when the file or the entry is missing.
func toBundlePlayer(p PlrPlayer, depth PlbSlot, leagueAST48Standin float64, nmParams nonMatchedLeagueParams) bundle.Player {
	// Per-player derived make-rate composites (D-fields), named for the JSB
	// +0xD80/+0xD60/+0xDE8 per-player offsets. Zero when real-life data is
	// absent — shotdecision.go falls back to fgpToPermille for D60==0. D64 needs
	// the league foul table, so applyFirstPass sets it.
	var d80, d60 int
	var de8, dd0, dd8, df0 float64
	if p.RealLifeMIN > 0 {
		line := plrSeasonLine(p)
		de8 = blockRate48(line)
		dd0 = stealRate44(line)
		dd8 = turnoverRate48(line)
		df0 = foulRate48(line)
	}
	var defAST48 float64
	if p.RealLifeMIN > 0 && p.RealLifeAST > 0 {
		defAST48 = float64(p.RealLifeAST) / float64(p.RealLifeMIN) * 48.0
	} else {
		// Rating stand-in for players with no real minutes/assists (rookie / un-wired
		// bundle) — the exact form teamquality.go stlRate uses: floor1(rating)/50 ×
		// leagueAST48 mean. floor1AST floors the 0-99 rating at 1 so defAST48 > 0 always.
		defAST48 = floor1AST(p.RatingAST) / astRatingRefScale * leagueAST48Standin
	}
	if p.RealLife3GA > 0 {
		d80 = int(math.Round(float64(p.RealLife3GM) / float64(p.RealLife3GA) * 1000))
	}
	twoPA := p.RealLifeFGA - p.RealLife3GA
	if twoPA > 0 {
		d60 = int(math.Round(float64(p.RealLifeFGM-p.RealLife3GM) / float64(twoPA) * 1000))
	}
	return bundle.Player{
		PID:    p.PID,
		Name:   p.Name,
		TeamID: p.TeamID,

		Ordinal: p.Ordinal,

		OO:       p.RatingOO,
		OD:       p.RatingOD,
		DriveOff: p.RatingDO,
		DD:       p.RatingDD,
		PO:       p.RatingPO,
		PD:       p.RatingPD,
		TransOff: p.RatingTO,
		TD:       p.RatingTD,

		FGA: p.RatingFGA,
		FGP: fieldGoalRating(p),
		FTA: p.RatingFTA,
		FTP: p.RatingFTP,
		TGA: p.Rating3GA,
		TGP: p.Rating3GP,
		ORB: p.RatingORB,
		DRB: p.RatingDRB,
		AST: p.RatingAST,
		STL: p.RatingSTL,
		TVR: p.RatingTVR,
		BLK: p.RatingBLK,
		// Foul: no .plr source -> 0.

		// Real-life / previous-season sums -> the per-48-minute rate composite
		// inputs. GP/3GA are ALSO read directly off the raw PlrPlayer records
		// (not this bundle.Player copy) by computeLeagueShotBaseline above, which
		// runs over a different, narrower population (RecordIndex ≤ 959 + name).
		RealLifeGP:  p.RealLifeGP,
		RealLifeMIN: p.RealLifeMIN,
		RealLifeFGA: p.RealLifeFGA,
		RealLifeFTA: p.RealLifeFTA,
		RealLife3GA: p.RealLife3GA,
		RealLifeORB: p.RealLifeORB,
		RealLifeFTM: p.RealLifeFTM,
		RealLifeREB: p.RealLifeREB,
		RealLifeAST: p.RealLifeAST,
		RealLifeSTL: p.RealLifeSTL,
		RealLifeTVR: p.RealLifeTVR,
		RealLifeFGM: p.RealLifeFGM,
		RealLife3GM: p.RealLife3GM,
		RealLifeBLK: p.RealLifeBLK,
		RealLifePF:  p.RealLifePF,
		D80:         d80,
		D60:         d60,
		DE8:         de8,
		DD0:         dd0,
		DD8:         dd8,
		DF0:         df0,
		DefAST48:    defAST48,
		// The +0x350 NON-MATCHED matchupQuality term (computeNonMatchedTerm), fed
		// by the ten-param league bank. Zero for players with no real-life
		// minutes, matching the binary's MIN gate.
		NonMatchedTerm: computeNonMatchedTerm(p, nmParams),

		Age:    p.Age,
		Clutch: p.Clutch,
		// JSB sets a zero rating to 50 before it reads it (FUN_004e3860).
		MatchupRating: cmp.Or(p.MatchupRating, 50),
		Consistency:   p.Consistency,
		Talent:        p.Talent,
		Skill:         p.Skill,
		Intangibles:   p.Intangibles,
		Valuation:     PlayerValuation(p),
		Exp:           p.Exp,
		Peak:          p.Peak,
		// Stamina carries JSB's tip-off energy (+0xDFC). tipoffEnergy ports the
		// per-game formula from real-life MIN and GP (tipoff.go). Box seeding and
		// the halftime reset read it, and so does the bench-recovery cap.
		Stamina: tipoffEnergy(p.RealLifeGP, p.RealLifeMIN),

		Pos:             p.Pos,
		DCPGDepth:       p.PGDepth,
		DCSGDepth:       p.SGDepth,
		DCSFDepth:       p.SFDepth,
		DCPFDepth:       p.PFDepth,
		DCCDepth:        p.CDepth,
		DCCanPlayInGame: p.CanPlayInGame,
		InjuryGames:     p.InjuryGames,
		DCMinutes:       depth.Minutes,
		DCOf:            depth.Of,
		DCDf:            depth.Df,
		DCOi:            depth.Oi,
		DCDi:            depth.Di,
		DCBh:            depth.Bh,
	}
}
