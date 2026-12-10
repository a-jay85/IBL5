package sim

import (
	"errors"
	"sort"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// Faithful substitution sweep. For each team on auto-sub it walks the five
// lineup slots and picks who plays each one. Every slot reads a ladder of
// candidates JSB builds before the sweep: the period starter, the backup, three
// sorted alternates and the final starter. Every slot takes five foul-trouble
// rolls, one per candidate, and some take a minutes roll and up to two gate
// rolls on top.
//
// subSweep is the pure port. Its draws and blowout flag match every record of
// capture pl-0035, and its picks match every record that reaches neither
// unported tail. The live engine runs it through runSubSweep (sublive.go),
// which feeds each slot from the pre-game ladder in gameState.subLadder.

const (
	// subSweepRollScale turns a raw draw into a fraction of one.
	subSweepRollScale = 1.0 / 32768
	// subSweepTroubleClear is the roll at or below which a candidate's foul
	// trouble clears for this sweep.
	subSweepTroubleClear = 0.0
	// subSweepAlt2Share and subSweepAlt3Share scale the second alternate's
	// minutes target into the bars the minutes roll must clear to pick the
	// second and third alternates.
	subSweepAlt2Share = 2.0 / 3.0
	subSweepAlt3Share = 8.0 / 9.0
	// subSweepGate is the gate roll at or below which an alternate is passed
	// over.
	subSweepGate = 0.9
	// subSweepFoulOut is the foul count that always marks foul trouble.
	subSweepFoulOut = 6
)

// errSubSweepBenchScan and errSubSweepSwap mark the two tails that follow a
// team's five slots. Neither draws, so subSweep finishes every slot's draws
// before it returns either error. The bench scan, for a slot no candidate could
// fill, is teamState.benchScan. It reads the full roster, which subSweep does
// not take. The position swap, which runs after the bench scan or under the
// blowout flag, is sweepPositionSwap. It reads per-player ratings that capture
// pl-0035 does not log. subSweep leaves both to the caller.
var (
	errSubSweepBenchScan = errors.New("sim: sweep left a slot empty; the caller must run the bench scan")
	errSubSweepSwap      = errors.New("sim: blowout flag set; the caller must run the position swap")
)

// sweepCand is one candidate in a slot's ladder.
type sweepCand struct {
	PID      int
	Energy   int
	Fouls    int
	Injury   int
	TakenIdx int // index into the team's taken flags
}

// sweepSlot is one lineup slot's ladder and settings.
type sweepSlot struct {
	Starter, Backup            sweepCand // period starter and backup
	Alt1, Alt2, Alt3           sweepCand // sorted alternates; PID 0 means none
	Final                      sweepCand // final starter
	StarterTarget, Alt2Target  float64   // minutes targets of the starter and second candidate
	ModeStarter, ModeAlternate int       // 1 skips the starter shortcut / the third-alternate gate roll
}

// subSweepInput is the game state the sweep reads.
type subSweepInput struct {
	Period, Clock  int
	Score1, Score2 int
	Garbage        bool    // blowout flag on entry
	AutoSub        [2]bool // visitor, home
	Slots          [2][5]sweepSlot
}

// sweepRoll records one draw: which roll, for which team and slot (1-based),
// the scale it took, and the taken flags set when it was drawn.
type sweepRoll struct {
	Site  string
	Team  int
	Slot  int
	Scale float64
	Taken []int
}

// subSweepResult holds the picked player per slot (0 for a team not on
// auto-sub), the blowout flag on exit, and the draw log.
type subSweepResult struct {
	Picks   [2][5]int
	Garbage bool
	Rolls   []sweepRoll
}

// subSweepRoll is the sweep's one draw helper: a raw draw scaled to [0, scale).
// Its draws come from FUN_005c6100 and read r.Raw().
func subSweepRoll(r *rng.RNG, scale float64) float64 {
	return float64(r.Raw()) * subSweepRollScale * scale
}

// sweepFoulTroubleStarter is the starter's and backup's foul-trouble test.
func sweepFoulTroubleStarter(fouls, period, el int) bool {
	return (fouls > 1 && period == 1) ||
		(fouls > 2 && el > 720 && el < 1441) ||
		(fouls > 3 && el > 1440 && el < 2161) ||
		(fouls > 4 && el > 2160 && el < 2581)
}

// sweepFoulTroubleAlt is the alternates' and final starter's test. Its last
// window has no upper end.
func sweepFoulTroubleAlt(fouls, period, el int) bool {
	return (fouls > 1 && period == 1) ||
		(fouls > 2 && el > 720 && el < 1441) ||
		(fouls > 3 && el > 1440 && el < 2161) ||
		(fouls > 4 && el > 2579)
}

// subSweep runs the sweep's draws. It returns an error when a tail must follow:
// see errSubSweepBenchScan and errSubSweepSwap.
func subSweep(r *rng.RNG, in subSweepInput) (subSweepResult, error) {
	res := subSweepResult{Garbage: blowoutFlag(in.Period, in.Clock, in.Score1, in.Score2, in.Garbage)}
	el := gameElapsedSeconds(in.Period, in.Clock)
	emptySlot := false
	for team := 0; team < 2; team++ {
		if !in.AutoSub[team] {
			continue
		}
		taken := map[int]bool{}
		onCourt := map[int]bool{}
		for _, s := range in.Slots[team] {
			onCourt[s.Starter.PID] = true
		}
		for slot := 0; slot < 5; slot++ {
			sw := slotSweep{r: r, taken: taken, period: in.Period, el: el, team: team + 1, slot: slot + 1, log: &res.Rolls}
			pick, ok := sw.run(in.Slots[team][slot], res.Garbage, onCourt)
			if !ok {
				// The bench scan runs after the team's five slots and draws
				// nothing, so the remaining slots still take their draws.
				emptySlot = true
				continue
			}
			res.Picks[team][slot] = pick.PID
			taken[pick.TakenIdx] = true
		}
	}
	if emptySlot {
		return res, errSubSweepBenchScan
	}
	if res.Garbage {
		return res, errSubSweepSwap
	}
	return res, nil
}

// slotSweep carries one slot's shared state through its rolls.
type slotSweep struct {
	r      *rng.RNG
	taken  map[int]bool
	period int
	el     int
	team   int
	slot   int
	log    *[]sweepRoll
}

func (s *slotSweep) roll(site string, scale float64) float64 {
	t := make([]int, 0, len(s.taken))
	for k, v := range s.taken {
		if v {
			t = append(t, k)
		}
	}
	sort.Ints(t)
	*s.log = append(*s.log, sweepRoll{Site: site, Team: s.team, Slot: s.slot, Scale: scale, Taken: t})
	return subSweepRoll(s.r, scale)
}

func (s *slotSweep) isTaken(c sweepCand) bool { return s.taken[c.TakenIdx] }

// trouble takes one foul-trouble roll: a roll at or below the clear mark
// clears the trouble, and six fouls always set it.
func (s *slotSweep) trouble(site string, inTrouble bool, fouls int) bool {
	if s.roll(site, 1) <= subSweepTroubleClear {
		inTrouble = false
	}
	if fouls == subSweepFoulOut {
		inTrouble = true
	}
	return inTrouble
}

// run picks the slot's player. It reports false when no candidate fits.
//
//nolint:gocyclo,gocognit // one decision tree, kept in the source's order so a draw never moves
func (s *slotSweep) run(sl sweepSlot, garbage bool, onCourt map[int]bool) (sweepCand, bool) {
	var pick sweepCand
	picked := false
	set := func(c sweepCand) { pick, picked = c, true }

	starter, final, backup := sl.Starter, sl.Final, sl.Backup
	alt1 := sl.Alt1
	if alt1.PID == 0 {
		alt1 = starter
	}
	alt2 := sl.Alt2
	if alt2.PID == 0 {
		alt2 = alt1
	}
	alt3 := sl.Alt3
	if alt3.PID == 0 {
		alt3 = alt2
	}
	if garbage {
		for _, c := range []sweepCand{final, alt3, alt2, alt1} {
			if !onCourt[c.PID] {
				starter = c
				break
			}
		}
	}
	if starter.PID == 0 {
		starter = alt1
	}

	backupOut := backup.Injury > 0 || backup.Energy < 0
	backupFouls := sweepFoulTroubleStarter(backup.Fouls, s.period, s.el) || backup.Fouls == subSweepFoulOut

	out0 := starter.Injury > 0 || starter.Energy < 0
	foul0 := s.trouble("d1", sweepFoulTroubleStarter(starter.Fouls, s.period, s.el), starter.Fouls)
	out1 := alt1.Injury > 0 || alt1.Energy < 0
	foul1 := s.trouble("d2", sweepFoulTroubleAlt(alt1.Fouls, s.period, s.el), alt1.Fouls)
	out2 := alt2.Injury > 0 || alt2.Energy < 0
	foul2 := s.trouble("d3", sweepFoulTroubleAlt(alt2.Fouls, s.period, s.el), alt2.Fouls)
	out3 := alt3.Injury > 0 || alt3.Energy < 0
	foul3 := s.trouble("d4", sweepFoulTroubleAlt(alt3.Fouls, s.period, s.el), alt3.Fouls)
	outF := final.Energy < 0 || final.Injury > 0
	foulF := s.trouble("d5", backup.Energy < 0 || sweepFoulTroubleAlt(final.Fouls, s.period, s.el), final.Fouls)

	bad0 := s.isTaken(starter) || foul0 || out0
	bad1 := s.isTaken(alt1) || foul1 || out1
	bad2 := s.isTaken(alt2) || foul2 || out2
	bad3 := s.isTaken(alt3) || foul3 || out3
	badF := s.isTaken(final) || foulF || outF

	el := s.el
	rotation := (el < 1200 || el > 1440) && el < 2580
	periodStart := el < 241 || (el > 1379 && el < 1681)

	minutesPath := false
	switch {
	case periodStart && !foul0 && !out0 && !s.isTaken(starter):
		set(starter)
	case rotation || backupFouls || backupOut || s.isTaken(backup) || garbage:
		if rotation || bad0 || !garbage || starter.PID == 0 {
			minutesPath = true
		} else {
			set(starter)
		}
	default:
		set(backup)
	}
	if !minutesPath {
		return pick, picked
	}

	d := s.roll("d6", sl.StarterTarget+sl.Alt2Target)
	t0 := sl.StarterTarget
	if t0 < 0 {
		t0 = 0
	}
	bar2 := sl.Alt2Target*subSweepAlt2Share + t0
	bar3 := sl.Alt2Target*subSweepAlt3Share + t0
	done := false
	noneFits := false
	if sl.ModeStarter != 1 {
		if s.isTaken(starter) || t0 <= d || foul0 || out0 {
			if bad1 {
				if !bad0 {
					set(starter)
					done = true
				}
			} else {
				set(alt1)
				done = true
			}
		} else {
			set(starter)
			done = true
		}
	}
	if !done {
		switch {
		case !(d < bar3 || foul3 || out3 || (sl.ModeAlternate != 1 && s.roll("d7a", 1) <= subSweepGate) || s.isTaken(alt3)):
			set(alt3)
		case !(d < bar2 || foul2 || out2 || (sl.ModeStarter != 1 && s.roll("d7b", 1) <= subSweepGate) || s.isTaken(alt2)):
			set(alt2)
		case !(d < t0 || bad1):
			set(alt1)
		case !bad0:
			set(starter)
		case !(d < bar3 || bad3):
			set(alt3)
		case !bad2:
			set(alt2)
		case !bad3:
			set(alt3)
		case badF:
			noneFits = true
		default:
			set(final)
		}
	}

	allBad := bad3 && bad2 && badF && bad1 && bad0
	if allBad || noneFits || !picked {
		switch {
		// The starter's check reads the backup's fouls and injury.
		case !s.isTaken(starter) && backup.Fouls < subSweepFoulOut && backup.Injury == 0:
			set(starter)
		case !s.isTaken(alt1) && alt1.Fouls < subSweepFoulOut && alt1.Injury == 0:
			set(alt1)
		case !s.isTaken(alt2) && alt2.Fouls < subSweepFoulOut && alt2.Injury == 0:
			set(alt2)
		case !s.isTaken(alt3) && alt3.Fouls < subSweepFoulOut && alt3.Injury == 0:
			set(alt3)
		case !s.isTaken(final) && final.Fouls < subSweepFoulOut && final.Injury == 0:
			set(final)
		}
	}
	return pick, picked
}

// sweepPositionSwap ports the sweep's position swap (0x4e0152 to 0x4e0283). It
// compares three adjacent slot pairs in order and swaps a pair in place:
//
//   - 1 and 2, when slot 1's assists per turnover (+0xDC8 / +0xDD8) are lower.
//     JSB branches on the unordered compare too, so a 0/0 ratio swaps.
//   - 3 and 4, when slot 4's block rate (+0xDE8) is lower.
//   - 4 and 5, when slot 5's defensive rebound rate (+0xDC0) is lower.
func sweepPositionSwap(p *[5]bundle.Player) {
	if !(p[0].DefAST48/p[0].DD8 >= p[1].DefAST48/p[1].DD8) {
		p[0], p[1] = p[1], p[0]
	}
	if p[3].DE8 < p[2].DE8 {
		p[2], p[3] = p[3], p[2]
	}
	if p[4].DC0 < p[3].DC0 {
		p[3], p[4] = p[4], p[3]
	}
}
