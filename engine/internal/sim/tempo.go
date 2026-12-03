package sim

import "github.com/a-jay85/IBL5/engine/internal/rng"

// tempoFactor is the JSB "Gameplay Adjustment Factor" (CEngine+0x63b8). IBL runs
// it at 1.0 (confirmed from IBL5.lge), so possession_time == base_time — neutral
// NBA pace. See 00_MASTER_REFERENCE.md "Gameplay Adjustment Factor / Tempo".
const tempoFactor = 1.0

// base_time is CONSTANT per matchup in JSB 5.60 — the composite ratio is dead code.
//
// Binary-verified 2026-07-17 (J24 Phase 0; full proof chain in jsb-native/
// re-artifacts/jsb-J24-pace-dispersion-RE-20260716.md §8): FUN_004e4150's every
// composite/param term is multiplied by u = CEngine+0x38, and u is unconditionally
// 0.0 — its single writer (FUN_004cfa50 epilogue, VA 0x4d4e5a-0x4d4e79) averages two
// stack doubles whose ONLY writers are the prologue zero-stores (VA 0x4cfb90-0x4cfbab;
// exhaustive modrm scan of 0x4cfa50-0x4d5100). With u = 0 the ratio evaluates
// 2880 / 0 → +inf (x87 masked div-by-zero) → clamped to the 16.0 ceiling, every call.
// So ALL cross-matchup pace dispersion — Var(lnPOSS) ≈ 0.000721 and the positive
// Cov(lnPOSS,lnPPS) in the archives — comes from the possession-type MIX (steal
// transitions, DRB pushes, half-court jitter), the J24 Phases 2-4 port, NOT from a
// roster-dependent base_time. This retired the ADR-0042 additive teamBaseTime
// stand-in (offVolumeScale/defRatingScale channel): it modeled dispersion 5.60 does
// not have.
//
// The [13,16] clamp bounds below are FUN_004e4150's (00_MASTER_REFERENCE.md); with
// u = 0 only the 16.0 ceiling is reachable — 16.0 is the FAITHFUL constant center.
//
// J24 PHASE 5 NO-GO (2026-07-17, archive smoke runs=4 stride=4, seed 20240601):
// the faithful 16.0 could NOT be installed. With the Phase 2-4 fast-class mix
// live, mean pace at 16.0 lands 114.68 poss/g (real ~104.6, gate [103.5,105.5])
// because the engine's fast-class share is ~29% of possessions (implied
// half-court weight 0.706 from the {13.65, 16.0} pace pair) vs real ~11.5%
// (~24 transition markers / ~209 possessions). Var(lnPOSS) also stayed at
// ~0.00027 (target ≥ 0.0006) and Cov(lnPOSS,lnPPS) stayed negative (−0.000049
// vs real +0.000241) — the mix ports the step CLASSES faithfully but their
// ARMING RATES are the engine's own steal/transition-gate rates, which fire
// ~2.5× the real share. Closing that share gap (and the CEngine+0x30 redraw
// flag + the +0x12c strategy_adj sub-step, since ported from the .fro file) was the J24 residual; the
// provisional center walks back to the faithful 16.0 when it closes. ADR-0085.
//
// J25 RESOLUTION (2026-07-24): superseded. The NO-GO smoke above (114.68 poss/g at
// base_time 16.0, 132.14 at 13.65) was taken on a pre-2026-07-22 engine state; only
// post-2026-07-22 corrected pace readings are valid input, so no pace figure in that
// block may be reused as a live reading. The walkback proceeds on the u=0 faithfulness
// proof rather than on a pace target. Live value is now 16.0.
const (
	baseTimeLow  = 13.0
	baseTimeHigh = 16.0
	baseTimeMid  = 16.0 // FAITHFUL center (J25 walkback from the provisional 17.7).
	// With u = CEngine+0x38 = 0.0 the FUN_004e4150 composite base_time ratio is dead
	// code, so base_time collapses to the constant ceiling of the faithful [13,16]
	// band: baseTimeMid coincides with baseTimeHigh BY CONSTRUCTION — the u=0 proof's
	// conclusion, not a coincidence. Installed on faithfulness grounds alone: the
	// fast-class arming-share gap is still open, and this constant is NOT a lever on
	// it (measured — see the "Do NOT re-open" list in
	// a-jay85/IBL5-backlog (label: jsb-native)).
)

// possessionTime is the integer seconds ONE POSSESSION removes from the game
// clock. pt = (2.0 − factor) × base_time is the same per-game constant as
// before (at factor 1.0, pt == base_time; out-of-range pt clamps to the JSB
// 24.0 fallback) — but unlike the retired deterministic round-half-up of pt
// itself, each CALL now draws its OWN jittered step from pt, so possessions
// within a game no longer share one shared length.
//
// HALF-COURT JITTER (J24 Phase 2, the clock routine's half-court step class,
// code 6; full derivation in jsb-native/re-artifacts/
// jsb-J24-pace-dispersion-RE-20260716.md):
//
//	step = round-half-up(pt/2 + U[0,pt))
//
// U[0,pt) is JSB's uniform helper: raw × 1/32768 × pt on one raw rand() draw.
// Round-half-up copies JSB's __ftol truncation plus 1 when the fraction is at
// least 0.5 (J23). When the step lands on trunc(pt) (about 1/pt of draws), JSB
// redraws ONCE with rand_int(21)+3. rand_int returns 1..bound (randInt), so the
// redraw lands in {4..24}. That single redraw may land back on trunc(pt) again;
// the binary does not loop.
//
// The jitter draw comes from FUN_005c6100 and reads r.Raw(), so a replay logs
// api "raw" under the wrapper label the JSB draw log uses. The redraw goes
// through randInt, which carries rand_int's own label.
//
// OPEN RE SUB-STEP: the binary also forces this redraw on a CEngine+0x30 flag.
// The WRITER is now identified (J17b, objdump 2026-07-20, jsb-native/re-artifacts/
// jsb-J17-forcing-gate-RE-20260720.md): three direct movb $imm8,0x30(esi) sites
// at VA 0x4d88a0/0x4d88cf (=1 when the possessing team is leading and forcedMake
// is off) and 0x4d88d5 (=0 default). The READER (this quick-redraw path) is still
// unported and this port defaults the flag false — porting it changes the late-
// game pace model, so it is DEFERRED to J24 (same surface as J24 residual (2)) to
// be designed + re-validated against the pace gates alongside the fast-class
// share gap. See the NO-GO block above.
func possessionTime(baseTime float64, r *rng.RNG) int {
	// Ports the half-court step of the possession-clock update FUN_004e42e0
	// (jsb560_decompiled.c:98386-98438); the 0.5 threshold is _DAT_00669ef0,
	// confirmed from the raw .rdata bytes 0x3fe0000000000000.
	pt := (2.0 - tempoFactor) * baseTime
	if pt < 1.0 || pt > 24.0 {
		pt = 24.0 // JSB out-of-range fallback
	}
	u := float64(float64(r.Raw()) * (1.0 / (rng.RawMax + 1)) * pt)
	x := float64(pt/2.0 + u)
	step := int(x)
	if x-float64(step) >= 0.5 {
		step++
	}
	if step == int(pt) {
		// trunc(pt) hit: single redraw, no loop.
		step = randInt(r, 21) + 3
	}
	return step
}

// transitionPushStep ports the code-7 (transition push) step of the
// possession-clock update FUN_004e42e0: rand_int(3) plus 2, so 3, 4 or 5
// seconds. The draw goes through randInt, which carries rand_int's own label.
// The older engine drew IntN(3)+2, a {2,3,4} stand-in that read rand_int as
// 0-based.
func transitionPushStep(r *rng.RNG) int {
	return randInt(r, 3) + 2
}
