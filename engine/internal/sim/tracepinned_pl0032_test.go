package sim

import (
	"encoding/json"
	"errors"
	"fmt"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
	"github.com/a-jay85/IBL5/engine/internal/result"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// pl0032In is one capture input: the raw draws, the routine's arguments, the
// shooter's fields it reads, and the shooter's variety row before and after.
// Args holds the stack words in order; index 0 is the same for every shot in
// one game, index 2 is the shot value and index 3 the window span. Slot
// identifies the shooter within the game.
type pl0032In struct {
	Rand         []int  `json:"rand"`
	Args         []int  `json:"args"`
	ShotValue    *int   `json:"p2_double"`
	DFC          *int   `json:"plr_dfc"`
	Consistency  *int   `json:"plr_consistency_1f4"`
	Slot         *int   `json:"plr_id_80"`
	WindowBefore []byte `json:"window_before"`
	WindowAfter  []byte `json:"window_after"`
}

// stackInt reads a capture stack word as a signed 32-bit integer. The capture
// may log a negative argument as its unsigned word (4294967278 for -18).
func stackInt(w int) int { return int(int32(uint32(w))) }

// pl0032Out is one capture output. Only the low byte of Ret is the make flag;
// the upper bytes are leftover compare flags.
type pl0032Out struct {
	Ret *int `json:"ret"`
}

// pl0032Record is one decoded record in the form the port and the asserts use.
type pl0032Record struct {
	rand             []int
	game, slot       int
	shotValue, span  int
	consistency, dfc int
	before, after    shotVarietyRow
	made             bool
}

// decodePl0032Record decodes one record and fails loudly when a field the
// port reads or the test asserts is missing.
func decodePl0032Record(inRaw, outRaw json.RawMessage) (pl0032Record, error) {
	var in pl0032In
	var out pl0032Out
	var rec pl0032Record
	if err := json.Unmarshal(inRaw, &in); err != nil {
		return rec, fmt.Errorf("decode in: %w", err)
	}
	if err := json.Unmarshal(outRaw, &out); err != nil {
		return rec, fmt.Errorf("decode out: %w", err)
	}
	switch {
	case len(in.Rand) == 0:
		return rec, errors.New("capture in carries no rand draw; port blocked")
	case len(in.Args) < 4:
		return rec, fmt.Errorf("capture in carries %d args, want at least 4; port blocked", len(in.Args))
	case in.ShotValue == nil:
		return rec, errors.New("capture in carries no p2_double; port blocked")
	case *in.ShotValue != stackInt(in.Args[2]):
		return rec, fmt.Errorf("capture p2_double %d differs from args[2] %d", *in.ShotValue, in.Args[2])
	case in.DFC == nil:
		return rec, errors.New("capture in carries no plr_dfc; port blocked")
	case in.Consistency == nil:
		return rec, errors.New("capture in carries no plr_consistency_1f4; port blocked")
	case in.Slot == nil:
		return rec, errors.New("capture in carries no plr_id_80; port blocked")
	case len(in.WindowBefore) != shotVarietyRowLen || len(in.WindowAfter) != shotVarietyRowLen:
		return rec, fmt.Errorf("capture windows hold %d/%d bytes, want %d; port blocked",
			len(in.WindowBefore), len(in.WindowAfter), shotVarietyRowLen)
	case out.Ret == nil:
		return rec, errors.New("capture out carries no ret; port blocked")
	}
	low := *out.Ret & 0xFF
	if low != 0 && low != 1 {
		return rec, fmt.Errorf("capture ret low byte %d is not a make flag", low)
	}
	rec.rand = in.Rand
	rec.game = in.Args[0]
	rec.slot = *in.Slot
	rec.shotValue = *in.ShotValue
	rec.span = stackInt(in.Args[3])
	rec.consistency = *in.Consistency
	rec.dfc = *in.DFC
	copy(rec.before[:], in.WindowBefore)
	copy(rec.after[:], in.WindowAfter)
	rec.made = low == 1
	return rec, nil
}

// pl0032WindowFull reports whether every bucket in the record's window is
// non-zero, the condition that resets the window before the roll.
func pl0032WindowFull(rec pl0032Record) bool {
	top := (5-rec.consistency)/2*rec.span - 1
	if top < 3 {
		top = 3
	}
	for i := 0; i <= top; i++ {
		if rec.before[i] == 0 {
			return false
		}
	}
	return true
}

// pl0032Games hands out one gameState per game of a capture. Each game's
// records are contiguous, and args[0] holds the address of the game's state.
// A later game can reuse an earlier game's address (the current capture's
// games 1, 3 and 7 share one), so a new game starts wherever args[0] differs
// from the record before it, not on the first sight of an address.
type pl0032Games struct {
	addr  int
	count int
	cur   *gameState
}

// at returns the gameState for rec, starting a new one at a game boundary.
func (g *pl0032Games) at(rec pl0032Record) *gameState {
	if g.cur == nil || rec.game != g.addr {
		g.cur = &gameState{}
		g.addr = rec.game
		g.count++
	}
	return g.cur
}

// pl0032Captures are the two pl-0032 captures the pinned tests replay. The
// plain name is the current capture, seven games and 1456 records.
// pl0032MultiGameCapture is the earlier capture, kept at IBL5 commit c36b6a1.
// It spans four games and 812 records. Both cover the per-game row reset.
const pl0032MultiGameCapture = "pl-0032-c36b6a1.jsonl"

var pl0032Captures = []string{"pl-0032.jsonl", pl0032MultiGameCapture}

// TestTracePinnedPl0032ShotDecision replays every record of each pl-0032
// capture through shotDecision. Per record it asserts exact equality on every
// raw draw (count and value, including redraws), all 100 bytes of the
// shooter's variety row after the call, and the make flag.
func TestTracePinnedPl0032ShotDecision(t *testing.T) {
	for _, name := range pl0032Captures {
		t.Run(name, func(t *testing.T) { pinPl0032ShotDecision(t, name) })
	}
}

func pinPl0032ShotDecision(t *testing.T, name string) {
	c := jsbtrace.MustLoad(t, name)
	if len(c.Records) == 0 {
		t.Fatal("capture holds no records")
	}
	resets, redraws := 0, 0
	for i, raw := range c.Records {
		rec, err := decodePl0032Record(raw.In, raw.Out)
		if err != nil {
			t.Fatalf("record %d: %v", i, err)
		}
		r, err := rng.NewReplay(rec.rand)
		if err != nil {
			t.Fatalf("record %d: replay: %v", i, err)
		}
		if pl0032WindowFull(rec) {
			resets++
		}
		if len(rec.rand) > 1 {
			redraws++
		}
		row := rec.before
		made := shotDecision(rec.shotValue, rec.span, rec.consistency, rec.dfc, &row, r)

		d := r.Draws()
		if len(d) != len(rec.rand) {
			t.Fatalf("record %d: took %d draws, capture holds %d", i, len(d), len(rec.rand))
		}
		for j := range d {
			if d[j].Value != rec.rand[j] || d[j].API != "raw" {
				t.Fatalf("record %d: draw %d = %+v, want raw %d", i, j, d[j], rec.rand[j])
			}
		}
		if row != rec.after {
			t.Fatalf("record %d: row after = %v, capture %v", i, row, rec.after)
		}
		if made != rec.made {
			t.Fatalf("record %d: made %v, capture %v", i, made, rec.made)
		}
	}
	// A capture may hold no reset record; TestShotDecisionResetKeepsBytesAboveWindow
	// covers the reset on its own.
	if redraws == 0 {
		t.Fatal("no capture record redraws")
	}
	t.Logf("pinned %d capture records (%d resets, %d with redraws)", len(c.Records), resets, redraws)
}

// TestShotDecisionFatigueBelowOne covers a negative dfc, which no capture
// record carries: fatigue drops below 1.0 and turns a make into a miss.
func TestShotDecisionFatigueBelowOne(t *testing.T) {
	// One raw draw of 16384 gives randInt(1000) = 501.
	const draw = 16384
	for _, tc := range []struct {
		dfc  int
		made bool
	}{
		{dfc: 0, made: true},     // fatigue 1.0: 510 ≥ 501
		{dfc: -300, made: false}, // fatigue 0.9: 459 < 501
	} {
		r, err := rng.NewReplay([]int{draw})
		if err != nil {
			t.Fatal(err)
		}
		var row shotVarietyRow
		if got := shotDecision(510, 40, 2, tc.dfc, &row, r); got != tc.made {
			t.Errorf("dfc %d: made %v, want %v", tc.dfc, got, tc.made)
		}
	}
}

// TestShotDecisionResetKeepsBytesAboveWindow covers the reset width: a full
// window clears only its own buckets.
func TestShotDecisionResetKeepsBytesAboveWindow(t *testing.T) {
	var row shotVarietyRow
	for i := 0; i <= 3; i++ { // span 1, consistency 3: top = 0, raised to 3
		row[i] = 1
	}
	row[50] = 1
	r, err := rng.NewReplay([]int{0})
	if err != nil {
		t.Fatal(err)
	}
	shotDecision(500, 1, 3, 0, &row, r)
	want := shotVarietyRow{}
	want[0] = 1
	want[50] = 1
	if row != want {
		t.Fatalf("row = %v, want %v", row, want)
	}
}

// TestTracePinnedPl0032LiveDraw pins the live field-goal make roll. It runs
// every record of each pl-0032 capture through gameState.fieldGoalMade with
// one gameState per game, so each shooter's row is the one fieldGoalMade kept
// from that shooter's earlier shots in the game, never the capture's. Per
// record it asserts the kept row equals the capture's row before the call,
// every draw is a raw draw from sim.randInt whose DrawSites label is
// FUN_0047f5a0 with the capture's value and count, the row after equals the
// capture's, and the make flag matches. Each capture must span at least two
// games, so the per-game row reset stays covered.
func TestTracePinnedPl0032LiveDraw(t *testing.T) {
	for _, name := range pl0032Captures {
		t.Run(name, func(t *testing.T) {
			games := pinPl0032LiveDraw(t, name)
			if games < 2 {
				t.Fatalf("capture spans %d games, want at least 2 to cover the per-game row reset", games)
			}
			t.Logf("pinned %d games", games)
		})
	}
}

// pinPl0032LiveDraw runs one capture through fieldGoalMade and returns the
// number of games it spans.
func pinPl0032LiveDraw(t *testing.T, name string) int {
	c := jsbtrace.MustLoad(t, name)
	if len(c.Records) == 0 {
		t.Fatal("capture holds no records")
	}
	var games pl0032Games
	for i, raw := range c.Records {
		rec, err := decodePl0032Record(raw.In, raw.Out)
		if err != nil {
			t.Fatalf("record %d: %v", i, err)
		}
		r, err := rng.NewReplay(rec.rand)
		if err != nil {
			t.Fatalf("record %d: replay: %v", i, err)
		}
		gs := games.at(rec)
		gs.rng = r
		var kept shotVarietyRow
		if row := gs.shotVariety[rec.slot]; row != nil {
			kept = *row
		}
		if kept != rec.before {
			t.Fatalf("record %d: kept row %v, capture before %v", i, kept, rec.before)
		}
		var shooter onCourt
		shooter.PID = rec.slot
		shooter.Consistency = rec.consistency
		shooter.Stamina = rec.dfc
		made := gs.fieldGoalMade(shooter, float64(rec.shotValue), rec.span)

		d := r.Draws()
		if len(d) != len(rec.rand) {
			t.Fatalf("record %d: took %d draws, capture holds %d", i, len(d), len(rec.rand))
		}
		for j := range d {
			if d[j].API != "raw" || d[j].Value != rec.rand[j] || d[j].Caller != "sim.randInt" {
				t.Fatalf("record %d: draw %d = %+v, want raw %d from sim.randInt", i, j, d[j], rec.rand[j])
			}
			if got := DrawSites[d[j].Caller]; got != "FUN_0047f5a0" {
				t.Fatalf("record %d: DrawSites[%q] = %q, want FUN_0047f5a0", i, d[j].Caller, got)
			}
		}
		if *gs.shotVariety[rec.slot] != rec.after {
			t.Fatalf("record %d: row after = %v, capture %v", i, *gs.shotVariety[rec.slot], rec.after)
		}
		if made != rec.made {
			t.Fatalf("record %d: made %v, capture %v", i, made, rec.made)
		}
	}
	return games.count
}

// TestFieldGoalMadeTruncatesShotValue covers the integer cut of the make
// value: 501.9 becomes 501, which makes against a roll of 501 and misses
// against 502.
func TestFieldGoalMadeTruncatesShotValue(t *testing.T) {
	for _, tc := range []struct {
		draw int
		made bool
	}{
		{draw: 16384, made: true},  // randInt(1000) = 501
		{draw: 16417, made: false}, // randInt(1000) = 502
	} {
		r, err := rng.NewReplay([]int{tc.draw})
		if err != nil {
			t.Fatal(err)
		}
		gs := &gameState{rng: r}
		if got := gs.fieldGoalMade(onCourt{}, 501.9, 40); got != tc.made {
			t.Errorf("draw %d: made %v, want %v", tc.draw, got, tc.made)
		}
	}
}

// TestShotVarietySpanByShotType covers the two span sums: a 2-point attempt
// adds the 2PA/48 rate to the 3PA/48 rate, a 3-point attempt adds the 2-point
// bucket weight instead.
func TestShotVarietySpanByShotType(t *testing.T) {
	var p onCourt
	p.RealLifeMIN = 2400
	p.RealLifeFGA = 1000
	p.RealLife3GA = 250
	p.RealLifeORB = 100
	if got, want := shotVarietySpan(p, result.ShotTwoPoint), int(twoPARate(p)+threePtBucketWeight(p)); got != want || got != 20 {
		t.Errorf("2pt span = %d, want %d (20)", got, want)
	}
	if got, want := shotVarietySpan(p, result.ShotThree), int(twoPtBucketWeight(p)+threePtBucketWeight(p)); got != want {
		t.Errorf("3pt span = %d, want %d", got, want)
	}
	if twoPARate(p) == twoPtBucketWeight(p) {
		t.Fatal("fixture gives equal 2PA/48 and 2-point bucket weight; the test cannot tell the spans apart")
	}
}
