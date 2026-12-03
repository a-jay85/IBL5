package sim

import (
	"encoding/json"
	"math"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// pl0034Defender is one defender slot in a capture input.
type pl0034Defender struct {
	Slot   int `json:"slot"`
	Idx    int `json:"idx"`
	Energy int `json:"energy_24"`
}

// pl0034Double is one scaled-roll call: the 8-byte bound as two words, and the
// same bound as a number.
type pl0034Double struct {
	Lo  uint32  `json:"lo"`
	Hi  uint32  `json:"hi"`
	Max float64 `json:"max"`
}

// pl0034In is one capture input: the raw draws, the five defenders, their
// foul-trouble flags, and the scaled roll's bound (the total pick weight).
type pl0034In struct {
	Rand        []int            `json:"rand"`
	Defenders   []pl0034Defender `json:"defenders"`
	FoulTrouble []int            `json:"foul_trouble"`
	RandDouble  []pl0034Double   `json:"rand_double"`
}

// pl0034Out is one capture output: the picked defender slot.
type pl0034Out struct {
	Ret *int `json:"ret"`
}

// pl0034Record is one decoded record, with defenders indexed by slot.
type pl0034Record struct {
	in    pl0034In
	ret   int
	slots [5]pl0034Defender
	total float64
}

// loadPl0034 decodes every record and checks the capture's shape: two draws,
// five distinct slots, five flags, and one roll bound whose two words and
// number agree exactly.
func loadPl0034(t *testing.T) []pl0034Record {
	t.Helper()
	c := jsbtrace.MustLoad(t, "pl-0034.jsonl")
	if len(c.Records) == 0 {
		t.Fatal("capture holds no records")
	}
	recs := make([]pl0034Record, len(c.Records))
	for i, rec := range c.Records {
		var in pl0034In
		var out pl0034Out
		if err := json.Unmarshal(rec.In, &in); err != nil {
			t.Fatalf("record %d: decode in: %v", i, err)
		}
		if err := json.Unmarshal(rec.Out, &out); err != nil {
			t.Fatalf("record %d: decode out: %v", i, err)
		}
		if out.Ret == nil {
			t.Fatalf("record %d: capture output has no ret", i)
		}
		if len(in.Rand) != 2 || len(in.Defenders) != 5 || len(in.FoulTrouble) != 5 || len(in.RandDouble) != 1 {
			t.Fatalf("record %d: %d draws, %d defenders, %d flags, %d bounds; want 2, 5, 5, 1",
				i, len(in.Rand), len(in.Defenders), len(in.FoulTrouble), len(in.RandDouble))
		}
		r := pl0034Record{in: in, ret: *out.Ret}
		var seen [5]bool
		for _, d := range in.Defenders {
			if d.Slot < slotPG || d.Slot > slotC || seen[d.Slot-1] {
				t.Fatalf("record %d: bad or repeated slot %d", i, d.Slot)
			}
			seen[d.Slot-1] = true
			r.slots[d.Slot-1] = d
		}
		rd := in.RandDouble[0]
		r.total = math.Float64frombits(uint64(rd.Hi)<<32 | uint64(rd.Lo))
		if r.total != rd.Max {
			t.Fatalf("record %d: bound words give %v, max says %v", i, r.total, rd.Max)
		}
		recs[i] = r
	}
	return recs
}

// pl0034Coef is the weight one unit of foul rate adds for slot s of a record:
// foulDefenderWeights with that slot's rate set to 1 and every other rate 0.
func pl0034Coef(r pl0034Record, s int) float64 {
	var in [5]foulDefenderInput
	in[s] = foulDefenderInput{
		energy:      float64(r.slots[s].Energy),
		rate:        1,
		foulTrouble: r.in.FoulTrouble[s] != 0,
	}
	cum := foulDefenderWeights(in)
	return cum[5]
}

// pl0034Solver solves each defender's foul rate from the capture's totals.
// The capture logs only each record's total weight, so every record is one
// linear equation in the five defenders' rates. rows holds the reduced system
// with one pivot column per row.
type pl0034Solver struct {
	col  map[int]int
	rows [][]float64
	piv  []int
}

// newPl0034Solver builds the system from every record and reduces it by
// Gauss-Jordan elimination with partial pivoting.
func newPl0034Solver(recs []pl0034Record) *pl0034Solver {
	s := &pl0034Solver{col: map[int]int{}}
	for _, r := range recs {
		for _, d := range r.slots {
			if _, ok := s.col[d.Idx]; !ok {
				s.col[d.Idx] = len(s.col)
			}
		}
	}
	n := len(s.col)
	m := make([][]float64, len(recs))
	for i, r := range recs {
		m[i] = make([]float64, n+1)
		for k, d := range r.slots {
			m[i][s.col[d.Idx]] += pl0034Coef(r, k)
		}
		m[i][n] = r.total
	}
	rank := 0
	for c := 0; c < n; c++ {
		best := -1
		for i := rank; i < len(m); i++ {
			if math.Abs(m[i][c]) > 1e-9 && (best < 0 || math.Abs(m[i][c]) > math.Abs(m[best][c])) {
				best = i
			}
		}
		if best < 0 {
			continue
		}
		m[rank], m[best] = m[best], m[rank]
		pv := m[rank][c]
		for j := range m[rank] {
			m[rank][j] /= pv
		}
		for i := range m {
			if i == rank || m[i][c] == 0 {
				continue
			}
			f := m[i][c]
			for j := range m[i] {
				m[i][j] -= f * m[rank][j]
			}
		}
		s.piv = append(s.piv, c)
		rank++
	}
	s.rows = m[:rank]
	return s
}

// rate returns one solution's rate for player idx: the pivot rows' right-hand
// side, with every free rate set to 0. Only sums the capture pins (see pinned)
// are the same in every solution.
func (s *pl0034Solver) rate(idx int) float64 {
	c := s.col[idx]
	for k, p := range s.piv {
		if p == c {
			return s.rows[k][len(s.col)]
		}
	}
	return 0
}

// pinned reports whether the weighted sum v (one weight per player column,
// plus a spare right-hand-side slot) is fixed by the capture: v must lie in
// the row space, so reducing it by the pivot rows leaves no player weight.
func (s *pl0034Solver) pinned(v []float64) bool {
	v = append([]float64(nil), v...)
	for k, p := range s.piv {
		if f := v[p]; f != 0 {
			for j := range v {
				v[j] -= f * s.rows[k][j]
			}
		}
	}
	for _, x := range v[:len(s.col)] {
		if math.Abs(x) > 1e-7 {
			return false
		}
	}
	return true
}

// inputs builds the port's input for record r from the solved rates.
func (s *pl0034Solver) inputs(r pl0034Record) [5]foulDefenderInput {
	var in [5]foulDefenderInput
	for k, d := range r.slots {
		in[k] = foulDefenderInput{
			energy:      float64(d.Energy),
			rate:        s.rate(d.Idx),
			foulTrouble: r.in.FoulTrouble[k] != 0,
		}
	}
	return in
}

// prefixPinned reports whether the running weights at slots 1 to 4 of record
// r are all fixed by the capture, so the pick can be checked exactly.
func (s *pl0034Solver) prefixPinned(r pl0034Record) bool {
	v := make([]float64, len(s.col)+1)
	for k := 0; k < 4; k++ {
		v[s.col[r.slots[k].Idx]] += pl0034Coef(r, k)
		if !s.pinned(v) {
			return false
		}
	}
	return true
}

// TestTracePinnedPl0034Draws replays every capture record through
// selectDefender. Each record must take exactly the two captured raw draws in
// order: the scaled roll under the FUN_005c6100 label, then the randInt(5)
// default under the FUN_0047f5a0 label. The weights must also reproduce every
// record's total from one foul rate per player, with the 2/3 foul-trouble cut
// and the negative-energy fatigue term, within 1e-9.
func TestTracePinnedPl0034Draws(t *testing.T) {
	recs := loadPl0034(t)
	s := newPl0034Solver(recs)
	for i, r := range recs {
		in := s.inputs(r)
		cum := foulDefenderWeights(in)
		if d := math.Abs(cum[5] - r.total); d > 1e-9 {
			t.Errorf("record %d: total weight %v, capture bound %v (off by %g)", i, cum[5], r.total, d)
		}
		rr, err := rng.NewReplay(r.in.Rand)
		if err != nil {
			t.Fatalf("record %d: %v", i, err)
		}
		slot := selectDefender(in, rr)
		if slot < slotPG || slot > slotC {
			t.Errorf("record %d: pick %d is outside 1..5", i, slot)
		}
		draws := rr.Draws()
		if len(draws) != 2 {
			t.Fatalf("record %d: %d draws, want 2", i, len(draws))
		}
		want := []struct {
			caller, label string
		}{{"sim.selectDefender", "FUN_005c6100"}, {"sim.randInt", "FUN_0047f5a0"}}
		for k, d := range draws {
			if d.API != "raw" || d.Value != r.in.Rand[k] || d.Caller != want[k].caller || DrawSites[d.Caller] != want[k].label {
				t.Errorf("record %d draw %d = %+v (label %q), want raw %d from %s (%s)",
					i, k, d, DrawSites[d.Caller], r.in.Rand[k], want[k].caller, want[k].label)
			}
		}
	}
}

// pl0034PinnedPicks is how many records have every running weight fixed by
// the capture's totals. The others hold a defender whose rate the totals
// cannot separate from a teammate's.
const pl0034PinnedPicks = 113

// TestTracePinnedPl0034Pick checks the picked slot with exact equality on
// every record whose running weights at slots 1 to 4 the capture's totals pin.
// The rates come only from the totals, so the slot is an independent check of
// the roll scale, the band test and the scan order. The other records need a
// capture that logs each defender's foul rate.
func TestTracePinnedPl0034Pick(t *testing.T) {
	recs := loadPl0034(t)
	s := newPl0034Solver(recs)
	checked := 0
	for i, r := range recs {
		if !s.prefixPinned(r) {
			continue
		}
		checked++
		rr, err := rng.NewReplay(r.in.Rand)
		if err != nil {
			t.Fatalf("record %d: %v", i, err)
		}
		if got := selectDefender(s.inputs(r), rr); got != r.ret {
			t.Errorf("record %d: pick %d, capture %d", i, got, r.ret)
		}
	}
	if checked != pl0034PinnedPicks {
		t.Errorf("checked %d records, want %d", checked, pl0034PinnedPicks)
	}
}

// TestSelectDefenderNoBandTakesRandInt pins the default: a zero roll sits in
// no band, since each band is open at its low end, so the randInt(5) draw
// picks the slot.
func TestSelectDefenderNoBandTakesRandInt(t *testing.T) {
	in := [5]foulDefenderInput{{rate: 1}, {rate: 1}, {rate: 1}, {rate: 1}, {rate: 1}}
	raw := 20000 // randInt(5) = int(20000/32768 × 5) + 1 = 4
	r, err := rng.NewReplay([]int{0, raw})
	if err != nil {
		t.Fatal(err)
	}
	if got := selectDefender(in, r); got != 4 {
		t.Errorf("zero roll: pick %d, want the randInt slot 4", got)
	}
}

// TestSelectDefenderLastBandWins pins the scan with no break. A negative rate
// makes the running weight fall, so two bands can hold one roll; the later
// slot wins.
func TestSelectDefenderLastBandWins(t *testing.T) {
	in := [5]foulDefenderInput{{rate: 3}, {rate: -1}, {rate: 2}}
	// cum = 0, 3, 2, 4, 4, 4. A roll of 2.5 sits in (0, 3] and in (2, 4].
	raw := int(2.5 / 4 * (rng.RawMax + 1))
	r, err := rng.NewReplay([]int{raw, 0})
	if err != nil {
		t.Fatal(err)
	}
	if got := selectDefender(in, r); got != 3 {
		t.Errorf("overlapping bands: pick %d, want 3", got)
	}
}

// TestFoulDefenderWeightsFatigueAndTrouble pins the slot weight: energy at or
// above 0 leaves the rate whole, negative energy raises it by −energy/3000,
// and foul trouble cuts it to 2/3.
func TestFoulDefenderWeightsFatigueAndTrouble(t *testing.T) {
	for _, tc := range []struct {
		in   foulDefenderInput
		want float64
	}{
		{foulDefenderInput{energy: 500, rate: 3}, 3},
		{foulDefenderInput{energy: 0, rate: 3}, 3},
		{foulDefenderInput{energy: -300, rate: 3}, 3 * 1.1},
		{foulDefenderInput{energy: 500, rate: 3, foulTrouble: true}, 2},
	} {
		cum := foulDefenderWeights([5]foulDefenderInput{tc.in})
		if math.Abs(cum[5]-tc.want) > 1e-12 {
			t.Errorf("%+v: weight %v, want %v", tc.in, cum[5], tc.want)
		}
	}
}
