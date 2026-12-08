package sim

// The pre-game substitution ladder that FUN_004cfa50 builds after its season
// composites. For each team and lineup slot it ranks up to ten candidates. The
// substitution sweep reads the ladder later in the game.
//
// The ladder keeps JSB's record layout: record 6*team + slot for team 1..2 and
// slot 1..5 (slot 1 = PG through slot 5 = C), ten entries per record. Records
// with team 0 or slot 0 stay zero.

// ladderEntries is the entry count of one ladder record.
const ladderEntries = 10

// ladderRecords is the record count, three team blocks of six slots each.
const ladderRecords = 18

// ladderEntry is one ladder entry in its record order: the candidate's PID,
// the minutes share (the entry's first double), the ranking score (its second
// double) and the flag byte.
type ladderEntry struct {
	Cand  int
	Min   float64
	Score float64
	Flag  bool
}

// subLadder is the ladder FUN_004cfa50 builds, indexed by record 6*team+slot.
type subLadder [ladderRecords][ladderEntries]ladderEntry

// at returns the record for team t and slot s.
func (l *subLadder) at(t, s int) *[ladderEntries]ladderEntry {
	return &l[6*t+s]
}

// ladderPlayer is one roster line the ladder build reads.
type ladderPlayer struct {
	PID int
	// Named is false for an empty roster line. The build skips such lines.
	Named bool
	// Pos is the two-character position text: "PG", "SG", "SF", "PF" or " C".
	Pos string
	// Depth is the depth-chart value per position, PG to C. The build fills
	// zeros for the player's own and neighboring positions before it ranks.
	Depth [5]int
	// Rating is the per-player value the starter pick reads when the mode
	// word is 1 (the capture's d540). AltRating is the value it reads
	// otherwise. No capture logs AltRating yet.
	Rating    float64
	AltRating float64
	// Composite is the first-pass composite D58 that FUN_004cfa50 writes
	// before the ladder build (the capture's dd58).
	Composite float64
}

// ladderInput is everything the ladder build reads: the mode word and each
// team's roster lines in roster order. Only the first twelve lines rank.
type ladderInput struct {
	Mode  int
	Teams [2][]ladderPlayer
}

// ladderSlotPos is the position text of lineup slots 1..5.
var ladderSlotPos = [6]string{"", "PG", "SG", "SF", "PF", " C"}

// ladderPosIndex maps position text to its depth index, PG = 0 to C = 4.
var ladderPosIndex = map[string]int{"PG": 0, "SG": 1, "SF": 2, "PF": 3, " C": 4}

// ladderNeighbors lists, per depth index, the positions whose players get the
// neighbor default when their depth there is zero.
var ladderNeighbors = [5][2]string{
	{"SG", "SF"},
	{"PG", "SF"},
	{"SG", "PF"},
	{"SF", " C"},
	{"PF", "SF"},
}

// Ladder constants from FUN_004cfa50.
const (
	ladderOwnPosDepth      = 5
	ladderNeighborDepth    = 6
	ladderStarterBase      = 2400.0
	ladderDepthStep        = 240.0
	ladderBonusDepth       = 10
	ladderStarterLift      = 480.0
	ladderBackupLift       = 240.0
	ladderLowComposite     = 12.0
	ladderLowLift          = 144.0
	ladderHighLift         = 192.0
	ladderOtherBackupLift  = 96.0
	ladderPosOnlyLift      = 48.0
	ladderMinuteDrop       = 8.0
	ladderGameMinutes      = 32.0
	ladderStarterScale     = 1.3333333333333333
	ladderBenchScale       = 0.75
	ladderSharedBenchShare = 0.6
	ladderOwnBenchShare    = 1.0
	ladderMaxIndex         = 8
	ladderPosOnlyMaxIndex  = 5
	ladderBenchIndex       = 9
	ladderBenchFillPasses  = 5
	ladderRankedLines      = 12
)

// buildSubLadder ports the ladder build of FUN_004cfa50 and keeps the result
// on the game state for the substitution sweep. It also writes the defaulted
// depth values back into in, as the routine does to the player records.
func (gs *gameState) buildSubLadder(in *ladderInput) *subLadder {
	l := buildSubLadder(in)
	gs.subLadder = l
	return l
}

// buildSubLadder ports the ladder build of FUN_004cfa50.
func buildSubLadder(in *ladderInput) *subLadder {
	l := &subLadder{}
	byPID := map[int]*ladderPlayer{}
	for t := range in.Teams {
		for i := range in.Teams[t] {
			p := &in.Teams[t][i]
			if p.PID != 0 {
				byPID[p.PID] = p
			}
		}
	}
	depth := func(pid, s int) int {
		if p, ok := byPID[pid]; ok {
			return p.Depth[s-1]
		}
		return 0
	}
	composite := func(pid int) float64 {
		if p, ok := byPID[pid]; ok {
			return p.Composite
		}
		return 0
	}

	for t := range in.Teams {
		ladderDefaultDepths(in.Teams[t])
	}

	ranked := func(t int) []ladderPlayer {
		r := in.Teams[t]
		if len(r) > ladderRankedLines {
			r = r[:ladderRankedLines]
		}
		return r
	}

	// Starters: entry 0 of every slot, team 1 then team 2.
	picked := map[int]bool{}
	for t := 1; t <= 2; t++ {
		for s := 1; s <= 5; s++ {
			best, pick, bonus := 0.0, 0, 0.0
			for _, p := range ranked(t - 1) {
				if !p.Named {
					continue
				}
				r := p.AltRating
				if in.Mode == 1 {
					r = p.Rating
				}
				d := p.Depth[s-1]
				lift := float64(r+ladderStarterBase) - float64(float64(d)*ladderDepthStep)
				if lift > best && d > 0 && !picked[p.PID] {
					bonus = float64(ladderBonusDepth-d) * ladderDepthStep
					best = r + bonus
					pick = p.PID
				} else if r > best && p.Pos == ladderSlotPos[s] && !picked[p.PID] {
					best = r
					pick = p.PID
				}
			}
			picked[pick] = true
			e := &l.at(t, s)[0]
			e.Cand = pick
			e.Score = float64(best+ladderStarterLift) - bonus
		}
	}

	used := map[int]bool{}
	share := map[int]float64{}
	for t := 1; t <= 2; t++ {
		roster := ranked(t - 1)
		picked = map[int]bool{}

		// Entry 1: the best backup who plays the slot's position.
		for s := 1; s <= 5; s++ {
			bestA := 0.0
			for _, p := range roster {
				if !p.Named || p.Pos != ladderSlotPos[s] {
					continue
				}
				v := p.Composite + ladderBackupLift
				if !(v > bestA) {
					continue
				}
				d := p.Depth[s-1]
				starter := l.at(t, s)[0].Cand == p.PID
				if ((d > 0 && d < 3) || starter) && !picked[p.PID] {
					e := &l.at(t, s)[1]
					e.Cand = p.PID
					e.Score = v
					picked[p.PID] = true
					bestA = v
				}
			}
		}

		for s := 1; s <= 5; s++ {
			rec := l.at(t, s)
			n := ladderFillSlot(l, rec, roster, t, s)
			ladderSortByScore(rec, n)
			ladderSortByDepth(rec, n, func(pid int) int { return depth(pid, s) })
			for range ladderBenchFillPasses {
				ladderFillBench(l, rec, t, n, used)
			}
		}

		ladderSplitMinutes(l, t, share, composite)
	}
	return l
}

// ladderDefaultDepths gives each player depth 5 at their own position and
// then depth 6 at each neighboring position, where the depth is zero.
func ladderDefaultDepths(roster []ladderPlayer) {
	for i := range roster {
		p := &roster[i]
		if k, ok := ladderPosIndex[p.Pos]; ok && p.Depth[k] == 0 {
			p.Depth[k] = ladderOwnPosDepth
		}
	}
	for i := range roster {
		p := &roster[i]
		for k, nb := range ladderNeighbors {
			if p.Depth[k] == 0 && (p.Pos == nb[0] || p.Pos == nb[1]) {
				p.Depth[k] = ladderNeighborDepth
			}
		}
	}
}

// ladderFillSlot fills entries 2 and up of one slot and returns the entry
// count.
func ladderFillSlot(l *subLadder, rec *[ladderEntries]ladderEntry, roster []ladderPlayer, t, s int) int {
	idx := 2
	for _, p := range roster {
		if !p.Named {
			continue
		}
		if rec[0].Cand == p.PID && p.Pos == ladderSlotPos[s] {
			continue
		}
		free := true
		for o := 1; o <= 5; o++ {
			if o != s && l.at(t, o)[1].Cand == p.PID {
				free = false
			}
		}
		d := p.Depth[s-1]
		c := p.Composite
		switch {
		case d > 0 && idx <= ladderMaxIndex:
			e := &rec[idx]
			e.Cand = p.PID
			if d < ladderOwnPosDepth {
				e.Flag = true
			}
			if free {
				switch {
				case d >= ladderOwnPosDepth:
					e.Score = c
				case c < ladderLowComposite:
					e.Score = c + ladderLowLift
				default:
					e.Score = c + ladderHighLift
				}
			} else if d < ladderOwnPosDepth {
				e.Score = c + ladderOtherBackupLift
			}
			idx++
		case p.Pos == ladderSlotPos[s] && free && idx <= ladderPosOnlyMaxIndex:
			e := &rec[idx]
			e.Cand = p.PID
			if c < ladderLowComposite {
				e.Score = c
			} else {
				e.Score = c + ladderPosOnlyLift
			}
			idx++
		}
	}
	return idx
}

// ladderSortByScore moves higher scores ahead among entries 1..n-1.
func ladderSortByScore(rec *[ladderEntries]ladderEntry, n int) {
	for i := 1; i < n; i++ {
		for j := 1; j < i; j++ {
			if rec[j].Score < rec[i].Score {
				rec[i], rec[j] = rec[j], rec[i]
			}
		}
	}
}

// ladderSortByDepth moves lower slot depths ahead among entries 2..n-1, for
// candidates with a depth at the slot.
func ladderSortByDepth(rec *[ladderEntries]ladderEntry, n int, depth func(pid int) int) {
	for i := 1; i < n; i++ {
		for j := 1; j < i; j++ {
			if i == 1 || j == 1 {
				continue
			}
			a, b := depth(rec[i].Cand), depth(rec[j].Cand)
			if a > 0 && b > 0 && a < b {
				rec[i], rec[j] = rec[j], rec[i]
			}
		}
	}
}

// ladderFillBench picks entry 9: the last ranked candidate who is no slot's
// starter or first backup and is not already on another slot's bench.
func ladderFillBench(l *subLadder, rec *[ladderEntries]ladderEntry, t, n int, used map[int]bool) {
	bench := &rec[ladderBenchIndex]
	last := 0
	if n > 2 {
		for k := 2; k < n; k++ {
			c := rec[k].Cand
			last = c
			ok := !used[c]
			for o := 1; o <= 5; o++ {
				if l.at(t, o)[0].Cand == c || l.at(t, o)[1].Cand == c {
					ok = false
				}
			}
			if ok {
				if bench.Cand > 0 {
					used[bench.Cand] = false
				}
				bench.Cand = c
			}
		}
	}
	if bench.Cand == 0 {
		bench.Cand = rec[0].Cand
	}
	used[last] = true
}

// ladderSplitMinutes sets the starter and bench minute shares of team t.
func ladderSplitMinutes(l *subLadder, t int, left map[int]float64, composite func(pid int) float64) {
	for s := 1; s <= 5; s++ {
		rec := l.at(t, s)
		left[rec[0].Cand] = composite(rec[0].Cand)
		left[rec[1].Cand] = composite(rec[1].Cand)
	}
	for s := 1; s <= 5; s++ {
		rec := l.at(t, s)
		left[rec[0].Cand] -= ladderMinuteDrop
		left[rec[1].Cand] -= ladderMinuteDrop
	}
	for s := 1; s <= 5; s++ {
		rec := l.at(t, s)
		base := ladderGameMinutes - left[rec[0].Cand]
		c := rec[2].Cand
		for o := 1; o <= 5; o++ {
			if l.at(t, o)[0].Cand == c {
				l.at(t, o)[0].Min = left[c] - base
			}
		}
	}
	for s := 1; s <= 5; s++ {
		rec := l.at(t, s)
		v := rec[0].Min
		if v == 0 {
			v = left[rec[0].Cand]
		}
		rest := ladderGameMinutes - v
		rec[0].Min = float64(v * ladderStarterScale)
		rec[2].Min = float64(rest * ladderBenchScale)
	}
	acc := map[int]float64{}
	for s := 1; s <= 5; s++ {
		rec := l.at(t, s)
		f := ladderOwnBenchShare
		if rec[3].Flag {
			f = ladderSharedBenchShare
		}
		c := rec[2].Cand
		if acc[rec[0].Cand] > 0 {
			rec[0].Min -= float64(f * acc[rec[0].Cand])
		} else if acc[c] > 0 {
			rec[0].Min -= float64(f * acc[c])
		}
		acc[rec[0].Cand] += float64(f * rec[0].Min)
		acc[c] += float64(f * rec[2].Min)
	}
}
