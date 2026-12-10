package sim

import (
	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// tempoFactor is the JSB "Gameplay Adjustment Factor" (CEngine+0x63b8). IBL runs
// it at 1.0 (confirmed from IBL5.lge), so possession_time == base_time — neutral
// NBA pace. See 00_MASTER_REFERENCE.md "Gameplay Adjustment Factor / Tempo".
const tempoFactor = 1.0

// Most games store a possession time of 13 seconds, the floor of the base-time
// routine's [13, 16] clamp. A game between two slow teams stores more.
//
// An older binary reading (J24 Phase 0, jsb-native/re-artifacts/
// jsb-J24-pace-dispersion-RE-20260716.md) held that the routine's scale u is
// always 0, so its ratio ran to +inf and clamped to the 16.0 ceiling. The
// captures say otherwise. In capture pl-0018 u sits near 1.0 in all 7 records,
// every ratio lands between 8 and 12.5, and every record stores 13.0. In
// capture pl-0019 the possession-clock update reads a stored time of 13 in all
// 514 records across two games. The pl-0045 recording's fourth day opens with a
// game whose ratio is above the floor: its clock steps fit only a stored time
// near 13.11, which is what the ratio gives.
//
// gameBaseTime runs computeBaseTime when the bundle carries its inputs, as a
// cmd/jsbreplay bundle does. Any other bundle runs the 13.0 floor. Each
// possession still draws its own jittered step (possessionTime). Cross-matchup
// pace dispersion comes mostly from the possession-type mix (steal
// transitions, DRB pushes, half-court jitter). ADR-0085.
//
// At 13.0 the engine runs about 120 possessions per team-game on the pace
// fixture, against about 102 at 16.0. Capture pl-0019 logs about 257 clock
// updates per JSB game, about 21 of them quick-putback steps the game loop does
// not take yet, which fits the faster pace.
const (
	baseTimeLow  = 13.0
	baseTimeHigh = 16.0
	// baseTimeMid is the stored possession time of a bundle without the
	// base-time inputs: the clamp floor every pl-0018 record stores.
	baseTimeMid = baseTimeLow
)

// tempoRates holds one team's seven per-game volume rates that the base-time
// ratio reads.
type tempoRates struct {
	FTComposite float64 // free-throw composite rate
	TwoPA       float64 // 2-point attempt rate
	ThreePA     float64 // 3-point attempt rate
	ORB         float64 // offensive rebound rate
	DRB         float64 // defensive rebound rate
	STL44       float64 // steal rate, scaled by 44
	TVR         float64 // turnover rate
}

// Constants of the base-time ratio, read from the binary's data section.
const (
	baseTimeMinutes   = 2880.0 // numerator constant: 48 minutes in seconds
	baseTimeORBWeight = 0.625
	baseTimeTermScale = 0.2
	baseTimeDefWeight = 1.4000000000000001
	baseTimeArgBScale = 1.25
	baseTimeDefMult   = 4.0
)

// computeBaseTime ports the possession-length routine end to end. It returns
// the per-game possession time and the scale u after the routine's own clamp.
//
// The routine clamps u to at most 1.0, then forms a ratio of both teams' rate
// sums, each term scaled by u. It clamps that ratio to [13, 16], multiplies it
// by (2 − factor), and falls back to 24.0 when the result is below 1 or above
// 24. argA and argB are the routine's two stack doubles. Team 2's terms come
// before team 1's in every sum, matching the routine's addition order. Each
// product is wrapped in float64() so Go cannot fuse it into an FMA.
//
// gameBaseTime is the live caller.
func computeBaseTime(u, argA, argB, factor float64, t1, t2 tempoRates) (pt, uAfter float64) {
	if u > 1.0 {
		u = 1.0
	}
	d3 := float64(float64((t2.ORB+t1.ORB)*u) * baseTimeORBWeight)
	d5 := float64(float64(float64(float64((t2.STL44+t2.DRB)*u)*baseTimeTermScale)+
		float64(float64((t1.STL44+t1.DRB)*u)*baseTimeTermScale)) * baseTimeDefWeight)
	a := float64(argA * u)
	d4 := float64(float64((t2.TVR+t2.ThreePA+t2.TwoPA+t2.FTComposite)*u) +
		float64((t1.TVR+t1.ThreePA+t1.TwoPA+t1.FTComposite)*u))
	d4 = d4 - float64(float64(argB*u)*baseTimeArgBScale) - float64(a*baseTimeTermScale)
	num := (baseTimeMinutes - (d3 + d3)) - float64(d5*baseTimeDefMult)
	den := (d4 + d4) - (((a + a) - d3) - d5)
	bt := num / den
	if bt < baseTimeLow {
		bt = baseTimeLow
	}
	if bt > baseTimeHigh {
		bt = baseTimeHigh
	}
	pt = float64((2.0 - factor) * bt)
	if pt < 1.0 || pt > 24.0 {
		pt = 24.0
	}
	return pt, u
}

// gameBaseTime is the base time of one game. FUN_004d8510 computes it before
// the tip, with the visitor as team 1.
//
// u is the mean of the two teams' league-to-team ratio of real-life minutes per
// game, which FUN_004cfa50 leaves in each team's record. argA and argB come from
// the league per-48 rates. A bundle missing any of these keeps the constant,
// and opts.BaseTimeMid overrides both.
//
// It asks for a factor of 1.0, because possessionTime applies tempoFactor.
func gameBaseTime(b bundle.Bundle, visitor, home *bundle.Team, opts Options) float64 {
	lr := b.LeagueRate48
	if opts.BaseTimeMid != nil || b.LeagueGameMinutes <= 0 || lr == nil ||
		visitor == nil || visitor.Pace == nil || home == nil || home.Pace == nil {
		return resolveBaseTimeMid(opts)
	}
	v, h := visitor.Pace, home.Pace
	u := (b.LeagueGameMinutes/h.GameMinutes + b.LeagueGameMinutes/v.GameMinutes) * 0.5
	argA := float64(lr.TOV*4.5) + float64((lr.PF+lr.FGA)*5.0)
	argB := lr.ORB * 5.0
	pt, _ := computeBaseTime(u, argA, argB, 1.0, paceRates(v), paceRates(h))
	return pt
}

// paceRates names a team block's rates the way the base-time ratio reads them.
func paceRates(p *bundle.TeamPace) tempoRates {
	return tempoRates{
		FTComposite: p.D70, TwoPA: p.D88, ThreePA: p.DA8,
		ORB: p.DB8, DRB: p.DC0, STL44: p.DD0, TVR: p.DD8,
	}
}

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

// lateLeadClockMax is the last second count at which a leading offense redraws
// its clock step (FUN_004d8570, 0x4d879a).
const lateLeadClockMax = 24

// lateLead reports whether the possession starts with JSB's clock-redraw flag
// set: period 4 or later, 24 seconds or less, and the offense ahead by margin.
//
// JSB leaves the flag clear on one branch not ported here. With a lead of 1 to
// 3 it draws randInt(10) against a handler rating (record +0x1d8), and a higher
// draw sends the possession to an intentional foul instead. The parity
// recordings hold no such draw yet.
func lateLead(period, clock, margin int) bool {
	return period >= regulationPeriods && clock <= lateLeadClockMax && margin > 0
}

// lateLeadStep is the step the clock update FUN_004e42e0 takes in place of its
// own when the flag is set: rand_int(21) plus 3, so 4 to 24 seconds. The step
// it replaces is still drawn first.
func lateLeadStep(r *rng.RNG) int {
	return randInt(r, 21) + 3
}

// Possession-event codes the clock update reads. Code 7 is a transition push;
// every other code (6 in practice) takes the half-court step.
const (
	clockCodeHalfCourt = 6
	clockCodePush      = 7
)

// gameClock is the period and clock state the possession-clock update reads
// and writes, plus the two one-byte flags it touches.
type gameClock struct {
	period int
	clock  int
	// forceRedraw makes the update replace its step with a fresh
	// randInt(21)+3 draw, then clears itself.
	forceRedraw bool
	// periodEnded is set when the update runs the clock out and rolls the period.
	periodEnded bool
}

// advanceClock ports the whole possession-clock update (parity row pl-0019).
// It picks one step, subtracts it from the clock, and rolls the period when the
// clock reaches zero or below.
//
//   - quick putback (putback true): randInt(3), so 1, 2 or 3 seconds.
//   - transition push (code 7): transitionPushStep.
//   - anything else: the half-court jitter step. possessionTime gets pt as
//     stored; its tempo scale is the identity at tempoFactor 1.0, and the base
//     time routine never stores a pt outside 1..24.
//
// After the class step, a set forceRedraw replaces the step with
// randInt(21)+3 and clears the flag. A period roll adds one to the period and
// resets the clock to 720 seconds through period 4 and to 300 after it. A quick
// putback that rolls past period 4 onto a fresh 300-second clock is undone: the
// period steps back, the clock is left at 1 second, and periodEnded is cleared.
// It returns the step it took. The routine never reads or writes the fast-break
// flag, so the step class depends only on putback and code.
//
// The game loop does not call this yet. It draws the half-court and push steps
// through the same helpers and runs periods itself. reboundTail draws the
// quick-putback step with the same bound, but the trip that takes it has no
// undo for a putback that runs out the clock after period 4. The game loop sets
// its own forceRedraw as gs.lateLeadRedraw.
func (c *gameClock) advanceClock(putback bool, code int, pt float64, r *rng.RNG) int {
	var step int
	switch {
	case putback:
		step = randInt(r, 3)
	case code == clockCodePush:
		step = transitionPushStep(r)
	default:
		step = possessionTime(pt, r)
	}
	if c.forceRedraw {
		step = lateLeadStep(r)
		c.forceRedraw = false
	}
	c.clock -= step
	if c.clock < 1 {
		c.period++
		if c.period <= regulationPeriods {
			c.clock = quarterSeconds
		} else {
			c.clock = otSeconds
		}
		c.periodEnded = true
	}
	if putback && c.period > regulationPeriods && c.clock == otSeconds {
		c.periodEnded = false
		c.period--
		c.clock = 1
	}
	return step
}
