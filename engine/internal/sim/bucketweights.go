package sim

import (
	"math"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// Play-outcome bucket-weight helpers — the faithful JSB 5.60 basis recovered in
// COMPOSITE_DOUBLES_TRACE.md (2nd-pass RESOLUTION) and 00_MASTER_REFERENCE.md
// (L1340 team-quality helpers, L653-690 HCA sites). Each helper is decoupled from
// the per-mille make-roll path (shotdecision.go): the buckets pick the shot PATH;
// shot_decision later rolls make/miss inside the 2pt/3pt paths.
//
// FAITHFUL STRUCTURE (this PR, landing HCA on top of #952's O(1) rescale):
//
//   - 2pt (twoPtBucketWeight) = the recovered +0xD90 Branch-A cold composite
//     (jsb560_decompiled.c:91078-91086): an offensive-rate composite, O(10s). This
//     is the dominant, field-goal-heavy path. Net-free (net lives only in
//     shot_value, not the bucket — so the playoff ×1.25 multiplier never amplifies
//     the bucket).
//   - 3pt (threePtBucketWeight) = the recovered +0xDB0 composite (FUN_004cfa50's
//     stack-built player record; copied into the league record by FUN_00405970 —
//     the same provenance chain as +0xDC8/+0xD70): the player's season 3GA/MIN×48,
//     an f-projected per-48-minute three-point-attempt rate. LIVE, not dead: the J6
//     RE session (2026-07-10) overturned COMPOSITE_DOUBLES_TRACE.md §RESOLUTION's
//     "always 0" finding — FUN_004e1ba0's Σ(de0+db0+d90) play-outcome normalization
//     reads it directly. Faithful when the bundle carries real-life minutes; falls
//     back to the previous derived stand-in (2pt composite × 3pt propensity)
//     otherwise — see threePtBucketWeight.
//   - and-one (andOneBucketWeight) = matchup×0.25 + made-rate, floored to 0.03
//     (the verbatim JSB floor, _DAT…→0.03). A small minority of plays, as in JSB.
//   - foul (foulBucketWeight) = the faithful JSB 5.60 foul bucket with a symmetric
//     two-arm BASE plus the small ±0.2 half-court HCA legs (jsb560_decompiled.c:97116-
//     97173, J15 Phase 5 2026-07-11): a DETERMINISTIC base (2.0 − bh.fatigue)·tovRate(bh)
//     − s·hca (leg B) — NOT a stochastic draw — multiplied by a defQ/offQ coupling
//     factor = 1 + (defQ − baseline)/offQ with offQ = Σ (TOV − s·hca) (leg C), INCREASING
//     in defQ (a steal-gambling defense fouls MORE). The BASE two-arm structure is
//     side-symmetric (Fable-confirmed, SUPERSEDING the ADR-0082 home-deterministic/away-
//     stochastic stand-in); the ±0.2 site-2/site-3 HCA legs are the small RAW delta the
//     R1 rewrite over-symmetrized away and Phase 5 restores. Net foul is anti-home (leg B
//     dominates leg C by ~an order of magnitude, ratio ~0.91) — the home MARGIN is a
//     scoring phenomenon (the e88/e90 and-one leg D, possession.go), not a
//     foul one.
//     The result is returned unscaled, on the raw 5.60 e80 basis that the
//     index-3 and-one chain (bucket3Weight) shares.
//
// FAITHFULNESS / STAND-INS: the formula SHAPES (+0xD90 Branch-A, the 0.6 foul
// floor + quality divisor, the per-lineup off/def sums, the ±0.2 HCA) are ported
// exactly. Their numeric inputs are documented VALIDATION-PHASE STAND-INS: the
// per-48 rate inputs D88/DB8 derive from r_fga/r_orb (the bundle carries no season
// GP/FGA sums), D70 stands in for the CEngine team/league FTA-weighted aggregate
// absent from the bundle, and the off/def per-player doubles (teamquality.go) have
// unpinned source offsets. The .rdata scale constants are now pinned
// (COMPOSITE_DOUBLES_TRACE.md §5, 2026-06-02): _DAT_0066d318=0.2 and
// _DAT_0066d310=0.04 form the Branch-B usage target
// in_f0 = player[+0x1E8] × (DRB-rate + AST-rate) × 0.2 × 0.04, which gates the
// +0xD90 Branch-B usage-shrink — still deferred (this port implements only
// Branch-A). All three Branch-B inputs are now identified: player[+0x1E8] is the
// TO (Transition Offense) ODPT rating = bundle r_trans_off (already available);
// the DRB/AST team rates live in the .plr team-summary rows (gp/drb/ast at
// 148/184/188) and would need bundle wiring. _DAT_0066d320=1/3000 (:90985) and
// _DAT_00669ad0=20000 (:6537) were formerly grouped here but are unrelated to the
// shrink. NONE affect this Branch-A cold composite. Numeric corpus calibration of the
// stand-in magnitudes — and JSB's exact ~55% home-edge magnitude — is deferred
// (dev/nightly, no automated optimizer); THIS PR proves only the home-favorable
// SIGN, the invariant PR7a got wrong.

const (
	// +0xD90 Branch-A per-48 rate FALLBACK stand-ins (COMPOSITE_DOUBLES_TRACE.md
	// §1, §4). Used only when the bundle carries no real-life minutes
	// (RealLifeMIN == 0): a player with no prior-season reference, or a production
	// bundle whose PHP builder is not yet wired. Each maps a 0-99 rating to a per-48
	// rate analog: fgaRateScale r_fga 60 → ~18 FGA/48; orbRateScale r_orb 20 → ~3
	// ORB/48; ftaRateScale r_fta 20 → ~6. The PRIMARY path now computes the real
	// per-48-MINUTE rates (stat/MIN)×48 from the bundle's real-life sums — see
	// twoPtBucketWeight. The compressed-rating stand-in is why team offense did not
	// disperse (ADR-0040); these constants survive only as the no-reference fallback.
	// (The stand-in scales target this same ~18-FGA/48 O(10s) magnitude, which is why
	// the real rate must be per-48-MINUTES — per-48-GAMES would be ~55× larger and
	// collapse the foul/FTA mix; see twoPtBucketWeight.)
	fgaRateScale = 0.30
	orbRateScale = 0.15
	ftaRateScale = 0.30

	// d70LeagueScalar carries D70's league-relative factor S =
	// (leaguePF48×5 − leagueTOV48×0.5)/(leagueFTA48×5) — asm 4d4380–4d43cd
	// (COMPOSITE_DOUBLES_TRACE.md §3; RE artifact
	// jsb-J6-composite-scales-20260710.md §2). The three inputs are FUN_004385f0
	// league-table means computed from the 5.60 game-install IBL5.plr (records
	// 1–959, non-empty name, MIN>2·GP, n=376): leaguePF48 = 4.294130331651356,
	// leagueTOV48 = 3.3531432843116113 (matches the leagueTOV48 pin in
	// teamquality.go exactly), leagueFTA48 = 6.116607485995505 — giving S =
	// 0.6472241372826754. This is a static pin from the same league table as
	// teamquality.go's leagueTOV48/leagueSTL48, not a runtime CEngine read (ADR-0040
	// negative finding 2 — the "loader-populated, not modeled" class); a per-season
	// dynamic league table is a tracked follow-up, not this change.
	d70LeagueScalar = 0.6472241372826754

	// C+0x6668: league FGA/48 (3GA+2PA), J18 filter, current-season .plr; proven by TestRealLifeFixture_LeagueCalibration
	leagueFGA48 = 25.035101086336688

	// C+0x6938 and C+0x6728: league PF/48 and FTA/48, the J18 pins the
	// d70LeagueScalar comment records at full precision. The bucket-3 chain
	// (FUN_004e1ba0) reads them with leagueFGA48 and leagueTOV48.
	leaguePF48  = 4.294130331651356
	leagueFTA48 = 6.116607485995505

	// +0xD90 Branch-A pinned constants (COMPOSITE_DOUBLES_TRACE.md §5): the 0.5
	// (_DAT_00669ef0) and 0.25 (_DAT_00669f58) factors in the make-share weighting.
	d90MakeShareHalf    = 0.5
	d90MakeShareQuarter = 0.25

	// foulFloor is the CEILING of the :97170 non-positive FLOOR REDRAW ONLY — U[0,
	// foulFloor) — fired when w = base·factor ≤ 0. It is NOT the base (that was the
	// pre-correction C2 error; see foulBucketWeight). Applied SYMMETRICALLY (either
	// side can trigger the redraw; J6/J16).
	foulFloor = 0.6

	// foulBaseFatigueRef (_DAT_00669f38 = 2.0, :97126) is the base coefficient in
	// base = (2.0 − fatigue)·BH_TOV48 — the DETERMINISTIC foul-propensity base (see
	// foulBucketWeight). Named foulBaseFatigueRef because it is the fatigue reference
	// point the ball-handler's live fatigue is subtracted from, not a foul-count.
	foulBaseFatigueRef = 2.0

	// foulDivisorTeamDefCoef = 5/6 (_DAT_0066d3a0 = 0.8333, PE 0x66D3A0, J6 line 95),
	// the coefficient on the league-STL BASELINE subtracted from defQ in the faithful
	// coupling factor = 1 + (defQ − foulDivisorTeamDefCoef·defQualityCapTeamMult·
	// leagueSTL48)/offQ (verbatim :97163). Corrected 2026-07-11 (C1): J6 §5's inline
	// paraphrase "1 − defQ·(5/6)/offQ" was a mis-transcription — the decompile at
	// :97163 is INCREASING in defQ and league-baselined, not a decreasing raw ratio.
	foulDivisorTeamDefCoef = 0.8333333333

	// andOneBucketFloor is the verbatim JSB and-one floor (0.03). Ensures the
	// and-one path cannot be zeroed by a negative matchup quality. Unchanged from
	// the faithful #952 basis.
	andOneBucketFloor = 0.03

	// D78 block memory operands (asm 4d45ff-4d4640). 0x669ef0 (0.5) and
	// 0x669f58 (0.25) reuse d90MakeShareHalf and d90MakeShareQuarter.
	dat66be10 = 0.001 // _DAT_0066be10 = 0.001 (PE read, 0x66d318 = 0.2 calibrated)
	dat66c7d8 = 0.05  // _DAT_0066c7d8 = 0.05 (PE read, 0x66d318 = 0.2 calibrated)
	dat669ae8 = 0.02  // _DAT_00669ae8 = 0.02 (PE read, 0x66d318 = 0.2 calibrated)

	// FUN_004e1ba0 bucket-3 literals with no named engine twin. The first four
	// are the fatigueFactor (state.go) /30, +100, ×0.01 and 1.0-cap slots; the
	// last is the function-local matchup matchedWeight (matchup.go).
	dat66d3a8 = 0.03333333333333333 // _DAT_0066d3a8 = 1/30 (PE read, 0x66d318 = 0.2 calibrated)
	dat669f40 = 100.0               // _DAT_00669f40 = 100.0 (PE read, 0x66d318 = 0.2 calibrated)
	dat669e80 = 0.01                // _DAT_00669e80 = 0.01 (PE read, 0x66d318 = 0.2 calibrated)
	dat669ed8 = 1.0                 // _DAT_00669ed8 = 1.0 (PE read, 0x66d318 = 0.2 calibrated)
	dat669e78 = 0.8                 // _DAT_00669e78 = 0.8 (PE read, 0x66d318 = 0.2 calibrated)

	// andOneMadeRateScale maps the player's FGP rating to a made-rate proxy for the
	// and-one stand-in (a small minority of scoring plays). Unchanged from #952.
	andOneMadeRateScale = 0.0008

	// branchBTeamScale (_DAT_0066d318 = 0.2 = 1/5) and branchBPlayerScale
	// (_DAT_0066d310 = 0.04 = 1/25) are the two pinned constants forming the JSB
	// Branch-B usage target (COMPOSITE_DOUBLES_TRACE.md §5, direct .rdata read):
	//   usage = player[+0x1E8](TO) × (team DRB-rate + team AST-rate) × 0.2 × 0.04
	// (= × 0.008). The usage is then subtracted-proportionally from the live play-
	// outcome bucket composites (branchBShrink in freeze.go). Gated OFF by default
	// (FreezeConfig.BranchB) — a measurement seam, not a live-engine change.
	branchBTeamScale   = 0.2
	branchBPlayerScale = 0.04
)

// per48Min is the per-48-MINUTE season rate (stat / minutes) × 48 (_DAT_00669ed0 =
// 48.0). The divisor is season minutes by elimination — a games-scale divisor
// collapses the play-outcome mix; see plr.go's offRealLifeMIN note for the .sco
// evidence and the open decompile-identity caveat. Callers guard minutes > 0.
func per48Min(stat, minutes int) float64 {
	return float64(stat) / float64(minutes) * 48.0
}

// db8Rate is the +0xDB8 per-48 offensive-rebound rate, extracted from
// twoPtBucketWeight. A bundle-built player carries JSB's first-pass value, the
// Confidence-projected ORB/MIN×48 (bundle.Player.Composites). Otherwise it is
// ORB/MIN×48 with real-life minutes, else the rating stand-in.
func db8Rate(p onCourt) float64 {
	if p.Composites {
		return p.DB8
	}
	if p.RealLifeMIN > 0 {
		return per48Min(p.RealLifeORB, p.RealLifeMIN)
	}
	return floor1(p.ORB) * orbRateScale
}

// d70Rate is the +0xD70 FTA-weighted rate, extracted from twoPtBucketWeight. A
// bundle-built player carries JSB's first-pass value, whose league factor comes
// from the bundle's own league table (bundle.Player.Composites). Otherwise it is
// FTA/MIN×48 × d70LeagueScalar with real-life minutes, else the rating stand-in.
func d70Rate(p onCourt) float64 {
	if p.Composites {
		return p.D70
	}
	if p.RealLifeMIN > 0 {
		return per48Min(p.RealLifeFTA, p.RealLifeMIN) * d70LeagueScalar
	}
	return floor1(p.FTA) * ftaRateScale
}

// d78Composite is player +0xD78 (asm 4d45af-4d4662):
//
//	d70 − (d70/d90)·db8·(0.5·d88/(db8+d88) + 0.25) − (2P‰·0.001·d88·0.05 + da8·0.02)
//
// with d90 = twoPtBucketWeight and da8 = threePtBucketWeight. Both guards
// (db8+d88 > 0 at 4d45da, d90 > 0 at 4d45eb-4d45fd) send ≤0 or NaN to the
// else-0 store. Rookies (RealLifeMIN == 0) take JSB's else-0 branch: their
// divides yield NaN and fail both guards. When d88+d70 <= 0, JSB skips the
// +0xD90 store and keeps a prior value the trace could not confirm; this port
// returns 0 there. A bundle-built player carries JSB's first-pass +0xD78
// instead (bundle.Player.Composites).
func d78Composite(p onCourt) float64 {
	if p.Composites {
		return p.D78
	}
	if p.RealLifeMIN <= 0 {
		return 0
	}
	d88, db8, d70 := twoPARate(p), db8Rate(p), d70Rate(p)
	if d88+d70 <= 0 {
		return 0 // JSB skips the +0xD90 store here; see the doc comment
	}
	d90 := twoPtBucketWeight(p)
	if !(db8+d88 > 0) || !(d90 > 0) {
		return 0
	}
	m := d88/(db8+d88)*d90MakeShareHalf + d90MakeShareQuarter
	t := float64(p.D60)*dat66be10*d88*dat66c7d8 + threePtBucketWeight(p)*dat669ae8
	return d70 - (d70/d90)*db8*m - t
}

// twoPARate is the +0xD88 per-48 two-point-attempt rate (2PA = FGA − 3GA),
// bucketweights.go:203 / J6 RE. Extracted verbatim from twoPtBucketWeight so the
// same rate can serve as the usage-dominance numerator (usagedominance.go) without
// duplicating the two-branch real-life-minutes vs stand-in computation.
func twoPARate(p onCourt) float64 {
	if p.RealLifeMIN > 0 {
		twoPA := p.RealLifeFGA - p.RealLife3GA
		if twoPA < 0 {
			twoPA = 0 // corrupt record guard: 3GA can never exceed FGA in valid .plr data
		}
		return per48Min(twoPA, p.RealLifeMIN)
	}
	return floor1(p.FGA) * fgaRateScale
}

// twoPtBucketWeight is the recovered +0xD90 Branch-A cold composite
// (jsb560_decompiled.c:91078-91086, COMPOSITE_DOUBLES_TRACE.md §4):
//
//	D90 = D88 − (D88/(D70+D88)) × DB8 × ((D88/(DB8+D88)) × 0.5 + 0.25)
//
// where D88 = per-48 2PA rate (2PA = FGA − 3GA), DB8 = per-48 ORB rate, D70 = the
// FTA-weighted rate. The composite formula is unchanged; what changed (ADR-0040,
// candidate A) is its INPUTS. When the bundle carries the real-life minutes
// (RealLifeMIN > 0) D88/DB8/D70 are the FAITHFUL per-48-MINUTE rates (stat/MIN)×48
// — the wide team-to-team spread 5.60 disperses team offense on, in the same
// O(10s) magnitude as the stand-in (a high-volume player ≈ 27 2PA/48). Absent them
// (rookie / unwired production bundle) it falls back to the compressed rating
// stand-in (fgaRateScale etc.), the behavior this PR preserves byte-for-byte for
// the no-reference case. (Using minutes, not games, is load-bearing: per-48-GAMES
// would be ~55× larger, driving the 2pt bucket to O(100s) and collapsing the
// foul/FTA play-outcome share to ~0 — verified degenerate against the .sco
// corpus.)
//
// 5.60's +0xD88 composite input is the two-point-attempt rate, not total FGA (J6
// RE session 2026-07-10, FUN_004cfa50 stack-record store family — the same
// provenance chain as +0xDB0/+0xDC8/+0xD70), parallel to the league 2PA/48
// baseline at CEngine+0x6638 (assemble.go computeLeagueShotBaseline): both
// subtract 3GA from the combined FGA total to isolate the two-point economy
// 5.60 feeds this bucket.
//
// It is net-free: in JSB net enters only via shot_value, so the playoff ×1.25
// multiplier never amplifies this bucket. The composite is O(10s), keeping the
// 0.6-floored foul bucket a realistic minority share and field-goal attempts the
// majority path.
//
// A bundle-built player carries JSB's first-pass +0xD90 (bundle.Player.Composites):
// the same formula over the Confidence-projected ORB and the league factor of the
// bundle's own league table. The play-outcome selector reads that value as is.
// A NaN there (no 2PA and no ORB) falls through to the guarded formula below.
func twoPtBucketWeight(p onCourt) float64 {
	if p.Composites && !math.IsNaN(p.D90) {
		return p.D90
	}
	d88, db8, d70 := twoPARate(p), db8Rate(p), d70Rate(p)
	// Guard both composite divisions. The real-rate path can yield d88 == 0 (a
	// player who took no FGs) where the stand-in's floor1 always made d88 > 0; with
	// d88 == 0 the faithful composite limit is d88 (the subtracted term carries d88
	// as a factor), and without this guard makeShare's d88/(db8+d88) is 0/0 = NaN
	// when db8 is also 0 — a NaN that would silently poison the weighted pick.
	if d88 <= 0 || d70+d88 <= 0 {
		return d88
	}
	makeShare := (d88/(db8+d88))*d90MakeShareHalf + d90MakeShareQuarter
	return d88 - (d88/(d70+d88))*db8*makeShare
}

// threePtBucketWeight is the recovered +0xDB0 composite (FUN_004cfa50's
// stack-built player record; copied into the league record by FUN_00405970 — the
// same provenance chain as +0xDC8/+0xD70): the player's season 3GA/MIN×48, an
// f-projected per-48-minute three-point-attempt rate. LIVE, not dead: the J6 RE
// session (2026-07-10) overturned COMPOSITE_DOUBLES_TRACE.md §RESOLUTION's "always
// 0" finding — FUN_004e1ba0's Σ(de0+db0+d90) play-outcome normalization reads it
// directly. When the bundle carries real-life minutes (RealLifeMIN > 0) the weight
// is the FAITHFUL per48Min(RealLife3GA, RealLifeMIN) rate — a non-shooter correctly
// gets a zero 3pt bucket, mirroring 5.60. Absent real-life minutes (rookie / unwired
// production bundle) it falls back to the previous derived stand-in (2pt composite ×
// 3pt propensity), preserved byte-for-byte for the no-reference case — the same
// two-branch shape as twoPtBucketWeight.
//
// Legacy-serialized-bundle caveat: a bundle written before this port's rl_3ga field
// existed deserializes RealLife3GA as 0 while RealLifeMIN > 0 carries over, zeroing
// the 3pt bucket for that player. Acceptable: bundles are assembled fresh from .plr
// at runtime rather than persisted across ports — the same caveat the J9
// LeagueShotBaseline field (RealLifeFGA) already carries for an identical
// field-addition case.
func threePtBucketWeight(p onCourt) float64 {
	if p.RealLifeMIN > 0 {
		return per48Min(p.RealLife3GA, p.RealLifeMIN)
	}
	return twoPtBucketWeight(p) * threePtPropensity(p)
}

// andOneBucketWeight is the matchup×0.25 + made-rate stand-in, floored to
// andOneBucketFloor (0.03, the verbatim JSB floor). The mq term (≈−0.02 under
// default ratings) contributes negligible negative weight; the made-rate term
// carries the bucket above the floor. Unchanged from the faithful #952 basis.
func andOneBucketWeight(mq float64, p onCourt) float64 {
	return max(andOneBucketRaw(mq, p), andOneBucketFloor)
}

// bucket3Inputs carries the traced FUN_004e1ba0 inputs.
type bucket3Inputs struct {
	energy     float64 // bh record +0x24
	bhD78      float64 // local_e78 = bh +0xD78
	lineupD78  float64 // dVar5: sum of +0xD78 over the offense five
	lineupSum3 float64 // sum of +0xDE0 + +0xDB0 + +0xD90 over the offense five
	defDF0     float64 // defending team +0xDF0
	league     bucket3League
}

// bucket3League holds the league per-48 rates the FUN_004e1ba0 chain reads
// from the engine: PF (+0x6938), TOV (+0x68D8), FTA (+0x6728) and FGA
// (+0x6668). JSB loads them from the season's .plr each run, so they move from
// league file to league file. Capture pl-0007 records the PF, TOV and FTA
// values, and they equal the bundle's LeagueRate48 rows.
type bucket3League struct {
	pf, tov, fta, fga float64
}

// staticBucket3League is the fallback for a bundle with no LeagueRate48 (a
// DB-built or hand-built test bundle). It holds the J18 pins.
var staticBucket3League = bucket3League{pf: leaguePF48, tov: leagueTOV48, fta: leagueFTA48, fga: leagueFGA48}

// bucket3LeagueFor returns the bundle's live league rates, or the static pins
// when the bundle carries none or a rate the chain would divide by is not
// positive.
func bucket3LeagueFor(lr *bundle.LeagueRate48) bucket3League {
	if lr == nil || !(lr.TOV > 0) || !(lr.FTA+lr.FGA+lr.TOV > 0) {
		return staticBucket3League
	}
	return bucket3League{pf: lr.PF, tov: lr.TOV, fta: lr.FTA, fga: lr.FGA}
}

// orStatic returns lg, or the static pins when lg is the zero value (a
// gameState built by hand, without gameloop's bundle read).
func (lg bucket3League) orStatic() bucket3League {
	if lg == (bucket3League{}) {
		return staticBucket3League
	}
	return lg
}

// bucket3E88Initial: min((energy/30 + 100) * 0.01, 1.0). JSB does not clamp
// negative energy, so this does not call fatigueFactor. The product is wrapped
// in float64() so Go cannot fuse it into an FMA; capture pl-0041 pins the
// unfused result bit for bit on negative energies.
func bucket3E88Initial(energy float64) float64 {
	e := (float64(energy*dat66d3a8) + dat669f40) * dat669e80 // _DAT_0066d3a8, _DAT_00669f40, _DAT_00669e80
	if dat669ed8 < e {                                       // _DAT_00669ed8
		return dat669ed8
	}
	return e
}

// bucket3Clamp is the one-sided clamp at asm 4e1d90-4e1dc4. A value below the
// anchor drops to anchor − 1.0; a value above anchor + 1.0 is capped there.
func bucket3Clamp(v, anchor float64) float64 {
	if v < anchor {
		return anchor - dat669ed8 // _DAT_00669ed8
	}
	if v > anchor+dat669ed8 { // _DAT_00669ed8
		return anchor + dat669ed8
	}
	return v
}

// bucket3E88 returns ok=false when lineupD78 is not positive (or NaN); JSB
// divides unguarded there (FUN_004e1ba0 :97157), so the caller keeps the
// rating path.
func bucket3E88(in bucket3Inputs) (float64, bool) {
	if !(in.lineupD78 > 0) {
		return 0, false
	}
	// _DAT_0066d318 (branchBTeamScale), _DAT_00669e78 (dat669e78)
	dVar7 := in.lineupSum3 * branchBTeamScale / ((in.league.fta + in.league.fga + in.league.tov) * dat669e78)
	// _DAT_00669e78 (dat669e78), _DAT_00669ea0 (defQualityCapTeamMult)
	v := bucket3Clamp(in.defDF0*dat669e78*dVar7, in.league.pf*dat669e78*dVar7*defQualityCapTeamMult)
	return (v / in.lineupD78) * in.bhD78 * bucket3E88Initial(in.energy), true
}

// scaledDraw scales one uniform draw u by scale. JSB uses this one-draw scaled
// uniform at many call sites; each caller takes the draw itself, so the
// DrawSites table keeps naming the real call site. The trace-pinned tests
// check the draw count, the raw value and the exact scaled result against
// the native capture.
func scaledDraw(u, scale float64) float64 {
	return u * scale // u in [0, 1), so the result lies in [0, scale) for scale > 0
}

// bucket3Weight: half-court adds the raw signed hca, then e90 = mq*0.25 + e88,
// redrawn U[0, 0.03) when e90 is not positive (asm 4e1e47-4e1e69).
func bucket3Weight(e88, mq, hcaRaw float64, halfCourt bool, r *rng.RNG) float64 {
	if halfCourt {
		e88 += hcaRaw
	}
	e90 := mq*d90MakeShareQuarter + e88 // _DAT_00669f58
	if e90 <= 0 {                       // _DAT_00669f00 = 0.0
		return scaledDraw(r.Float64(), andOneBucketFloor) // floor redraw: U[0, andOneBucketFloor)
	}
	return e90
}

// bucket3InputsFor assembles the FUN_004e1ba0 inputs from the offense five and
// the defending team. It returns false when the defending team carries no DF0
// (a team absent from bundle.Teams, or one with no real-life minutes). Every
// lineup term is a per-player composite; the caller's 3pt weight never enters,
// because the OReb path zeroes it.
func bucket3InputsFor(bh onCourt, offense []onCourt, def *bundle.Team, lg bucket3League) (bucket3Inputs, bool) {
	if def == nil || def.DF0 == nil {
		return bucket3Inputs{}, false
	}
	in := bucket3Inputs{energy: float64(bh.energy), bhD78: d78Composite(bh), defDF0: *def.DF0, league: lg}
	for _, p := range offense {
		in.lineupD78 += d78Composite(p)
		in.lineupSum3 += tovRate(p) + threePtBucketWeight(p) + twoPtBucketWeight(p) // +0xDE0 + +0xDB0 + +0xD90
	}
	return in, true
}

// andOneAndFoulWeights computes JSB index 3 (and-one) and then index 4 (foul),
// the FUN_004e1ba0 draw order: each may redraw once from r. Index 3 takes the
// ported e88-e90 chain when the defending team's DF0 and the lineup D78 sum are
// both defined. Otherwise it keeps the rating path (halfCourtAndOneWeight on a
// half-court trip, andOneBucketWeight on transition), which never draws.
// The defensive lineup sum (liveDefMatchupQuality) runs first and takes one
// randInt(5) draw ahead of both indexes; its value is the foul coupling's defQ.
func andOneAndFoulWeights(bh onCourt, offense, defenders []onCourt, def *bundle.Team, lg bucket3League, hca, hcaRaw, hcaScaled, mq float64, halfCourt bool, r *rng.RNG) (andOneW, foulW float64) {
	lg = lg.orStatic()
	defQ := liveDefMatchupQuality(defenders, r)
	ported := false
	if in, ok := bucket3InputsFor(bh, offense, def, lg); ok {
		if e88, ok := bucket3E88(in); ok {
			andOneW = bucket3Weight(e88, mq, hcaRaw, halfCourt, r)
			ported = true
		}
	}
	switch {
	case ported:
	case halfCourt:
		andOneW = halfCourtAndOneWeight(mq, bh, hcaScaled)
	default:
		andOneW = andOneBucketWeight(mq, bh)
	}
	foulW = foulBucketWeightDefQ(bh, offense, defQ, hca, mq, lg.tov, r)
	return andOneW, foulW
}

// andOneBucketRaw is the unfloored and-one stand-in. The half-court caller adds
// the HCA term to it before applying andOneBucketFloor, the JSB order
// (FUN_004e1ba0 97158-97168: local_e88 takes the HCA addend, local_e90 inherits
// it, and only then is local_e90 floored).
func andOneBucketRaw(mq float64, p onCourt) float64 {
	return mq*0.25 + float64(floor1(p.FGP))*andOneMadeRateScale
}

// halfCourtAndOneWeight is the half-court and-one bucket weight: the HCA term
// joins the raw weight first, then andOneBucketFloor applies to the sum
// (FUN_004e1ba0 97165-97168: local_e90 inherits local_e88's +hca, floored
// after). It is the live code-3 (foul) weight on the rating fallback path.
func halfCourtAndOneWeight(mq float64, bh onCourt, hcaScaled float64) float64 {
	return max(andOneBucketRaw(mq, bh)+hcaScaled, andOneBucketFloor)
}

// foulBucketWeight is the faithful JSB 5.60 foul bucket: a symmetric two-arm BASE
// plus the small ±0.2 half-court HCA legs (jsb560_decompiled.c:97116-97173, J15
// Phase 5 2026-07-11). It takes the ball handler, the offense AND defense lineups,
// and the per-team hca delta (±0.2 home/away, 0 for ASG/transition):
//
//	base    = (2.0 − bh.fatigue) · tovRate(bh) − s·hca             // :97126/:97160 leg B, DETERMINISTIC, RAW hca
//	defQ    = Σ_{5 defenders} STL/MIN×44 (capped)                  // defQuality (teamquality.go)
//	offQ    = Σ_{offense} (TOV/MIN×48 − s·hca)                     // offQualityWithHCA, leg C, RAW hca
//	factor  = 1 + (defQ − foulDivisorTeamDefCoef·defQualityCapTeamMult·leagueSTL48)/offQ  // :97163
//	w       = base · factor · (1 − mq/(4·leagueTOV48))             // :97163 coupling, :97164 shrink
//	if w <= 0 { w = rng.Float64()·foulFloor }                      // :97170 floor redraw ONLY
//	return w
//
// HCA legs B/C use the RAW hca (±0.2) — offQ/base are on the faithful CEngine TOV48
// basis (do NOT apply hcaSite2BasisScale, which is for the O(10s) 2pt bucket). Net
// foul is anti-home: leg B (base −hca, ~6% of the ~3.35 base) dominates leg C (offQ
// −hca, a sub-1% shift on the ~1.09 factor) by ~an order of magnitude (measured ≈9.5×,
// TestBucketWeights_FoulBucketHCALegs_DecompilePin), so home draws slightly FEWER
// fouls (ratio ~0.91). leg C's own sign is conditional on sign(defQ − baseline) — it
// is pro-home only for a strong-steal defense — but the defQ cap bounds it far below
// leg B, so the net is anti-home either way. The home MARGIN is carried by the SCORING
// leg (and-one leg D — possession.go), not by fouls. The BASE
// two-arm structure is side-symmetric (Fable-confirmed,
// superseding the ADR-0082 home-deterministic/away-stochastic stand-in); only the
// small ±0.2 delta is home/away-dependent.
//
// The base is DETERMINISTIC (no rng) — the old `U[0, foulFloor)` base was WRONG
// (C2); that draw is now used ONLY by the ≤0 floor-redraw guard below. The coupling
// factor is INCREASING in defQ (a steal-gambling defense fouls MORE, league-
// baselined against foulDivisorTeamDefCoef·defQualityCapTeamMult·leagueSTL48 ≈
// 7.6417) — the old "1 − defQ·(5/6)/offQ" (decreasing, no baseline) was WRONG (C1).
// The `w <= 0 → redraw` guard stays LIVE and REACHABLE, symmetrically: a weak
// coupling (defQ far below baseline relative to offQ) can drive w ≤ 0 on EITHER
// side. offQ > 0 always (floor1 floors TVR at 1, small hca), so the divide is
// guarded; a defensive guard on offQ ≤ 0 returns base only (no factor applied).
//
// The :97164 net-advantage shrink (J18 item 6, ported 2026-07-12) multiplies the
// coupled weight by 1 − mq/(4·leagueTOV48) before the ≤0 redraw check, on both
// param_5 (home/away) paths. Its 5.60 operand is param_6 = FUN_004e3860's return
// (pinned at the :93276-93293 call site: fVar22 → dVar1 → the double arg slot),
// which is matchupQuality — NOT the ODPT netAdvantage, whose O(10s) scale would
// blow past the 4·leagueTOV48 = 13.4126 redraw threshold every possession.
// matchupQuality's Phase 3 sum over the ball handler's lineup is live (pinned to
// capture pl-0016); its Phase 4 accumulator still adds 0 (matchup.go). The
// redraw threshold (mq > 13.4126, J16 §4) stays out of reach for realistic
// rosters, as in 5.60.
func foulBucketWeight(bh onCourt, offense, defenders []onCourt, hca, mq float64, r *rng.RNG) float64 {
	return foulBucketWeightDefQ(bh, offense, defQuality(defenders), hca, mq, leagueTOV48, r)
}

// foulBucketWeightDefQ is foulBucketWeight with defQ supplied by the caller,
// so it holds the FUN_004e3860 foul-bucket body and its floor redraw. The live
// outcome step passes liveDefMatchupQuality's value.
func foulBucketWeightDefQ(bh onCourt, offense []onCourt, defQ, hca, mq, tov48 float64, r *rng.RNG) float64 {
	// leg B (site-2 e80, decompile :97160): the foul BASE is reduced by the RAW s·hca
	// BEFORE the coupling factor. Home (hca>0) → smaller base → home draws FEWER fouls
	// (anti-home). RAW, not scaled: the base is on the faithful CEngine TOV48 basis.
	base := (foulBaseFatigueRef-bh.fatigue)*tovRate(bh) - hca
	// leg C (site-3 offQ, decompile :97159): each offensive player's offQ term loses
	// the RAW s·hca. Home → smaller offQ → factor moves off 1 toward sign(defQ−baseline)
	// (pro-home only for a strong-steal defense). leg B dominates leg C by ~an order of
	// magnitude, so the net is anti-home (ratio ~0.91) regardless of leg C's sign.
	offQ := offQualityWithHCA(offense, hca)
	// :97164 net-advantage shrink (J18 item 6): straight-line in 5.60, so it applies
	// on the defensive offQ ≤ 0 path too. tov48 is the league TOV/48 the
	// bucket-3 chain reads (bucket3League.tov).
	shrink := 1.0 - mq/(4.0*tov48)
	// offQ ≤ 0 is a divide-by-zero guard (unreachable: floor1 ⇒ offQ > 0): base
	// only, no factor, no redraw. Otherwise base takes the coupling factor, and
	// a non-positive weight redraws. Both paths share the one unscaled return.
	if offQ > 0 {
		baseline := foulDivisorTeamDefCoef * defQualityCapTeamMult * leagueSTL48
		base *= 1.0 + (defQ-baseline)/offQ // × factor (:97163)
		if base*shrink <= 0 {
			// faithful floor redraw (:97170) — reachable symmetrically.
			return r.Float64() * foulFloor
		}
	}
	return base * shrink
}

// playerComposites is the per-player composite block that FUN_004cfa50 builds
// on a stack copy of the player record (+0xD60 through +0xE27). The bucket
// weights above read these values back out of the league record after
// FUN_00405970 copies the block across.
type playerComposites struct {
	// ints holds the int32 fields +0xD60, +0xD64, +0xD68 and +0xD80, in that
	// order (2P‰, putback-adjusted 2P‰, FT‰, 3P‰).
	ints [4]int32
	// w84 is the 4-byte word at +0xD84, between the +0xD80 int and the +0xD88
	// double. FUN_00405970 does not copy it.
	w84 uint32
	// dbls holds the doubles at compositeDblOffsets, in that order.
	dbls [21]float64
	// wDF8 is the 8 bytes at +0xDF8, kept as raw bits. The copy moves them whole.
	wDF8 uint64
}

// compositeIntOffsets and compositeDblOffsets name the record offset of each
// playerComposites.ints and playerComposites.dbls slot.
var (
	compositeIntOffsets = [4]int{0xd60, 0xd64, 0xd68, 0xd80}
	compositeDblOffsets = [21]int{
		0xd70, 0xd78, 0xd88, 0xd90, 0xd98, 0xda0, 0xda8, 0xdb0, 0xdb8, 0xdc0, 0xdc8,
		0xdd0, 0xdd8, 0xde0, 0xde8, 0xdf0, 0xe00, 0xe08, 0xe10, 0xe18, 0xe20,
	}
)

// copyPlayerComposites ports FUN_00405970 over the composite block. It copies
// every field from src to dst one by one and returns dst. The word at +0xD84
// keeps dst's earlier value. The routine takes no random draws.
func copyPlayerComposites(dst, src *playerComposites) *playerComposites {
	dst.ints = src.ints
	dst.dbls = src.dbls
	dst.wDF8 = src.wDF8
	return dst
}
