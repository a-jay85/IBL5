package sim

import (
	"encoding/json"
	"errors"
	"fmt"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
	"github.com/a-jay85/IBL5/engine/internal/result"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// pl0046In is one capture input: the injury length passed in, the four raw
// draws taken just before the call, the draws the call took, the games missed
// and injury rating on the player's record, and, on record 0 only, the whole
// text table as [weight, min length, max length, text] rows.
type pl0046In struct {
	Length  *int              `json:"length"`
	PreRand []int             `json:"pre_rand"`
	Rand    []int             `json:"rand"`
	Games   *int              `json:"p_injury_138"`
	DF8     *int              `json:"p_df8"`
	Table   []json.RawMessage `json:"table"`
}

type pl0046Out struct {
	Text       *string           `json:"text"`
	Draws      *int              `json:"draws"`
	ReadErrors []json.RawMessage `json:"read_errors"`
}

// pl0046Records decodes every record and fails loudly when a field the tests
// read is missing, so a capture too thin to pin the port blocks them.
func pl0046Records(t *testing.T) ([]pl0046In, []pl0046Out) {
	t.Helper()
	c := jsbtrace.MustLoad(t, "pl-0046.jsonl")
	if len(c.Records) == 0 {
		t.Fatal("capture holds no records")
	}
	ins := make([]pl0046In, len(c.Records))
	outs := make([]pl0046Out, len(c.Records))
	for i, rec := range c.Records {
		if err := json.Unmarshal(rec.In, &ins[i]); err != nil {
			t.Fatalf("record %d: decode in: %v", i, err)
		}
		if err := json.Unmarshal(rec.Out, &outs[i]); err != nil {
			t.Fatalf("record %d: decode out: %v", i, err)
		}
		if err := pl0046Check(ins[i], outs[i]); err != nil {
			t.Fatalf("record %d: %v; port blocked", i, err)
		}
	}
	return ins, outs
}

func pl0046Check(in pl0046In, out pl0046Out) error {
	switch {
	case in.Length == nil:
		return errors.New("capture in carries no length")
	case len(in.PreRand) != 4:
		return fmt.Errorf("capture in carries %d pre_rand draws, want 4", len(in.PreRand))
	case len(in.Rand) == 0:
		return errors.New("capture in carries no rand draws")
	case in.Games == nil || in.DF8 == nil:
		return errors.New("capture in lacks p_injury_138 or p_df8")
	case out.Text == nil || out.Draws == nil:
		return errors.New("capture out lacks text or draws")
	case len(out.ReadErrors) != 0:
		return fmt.Errorf("capture out logs %d read errors, want 0", len(out.ReadErrors))
	}
	return nil
}

// pl0046Lead returns the draws from the selector's code-5 gate up to the text
// draws: the gate, the severity, the games missed and, on an injury long
// enough for the stat-loss routine, its gate.
func pl0046Lead(in pl0046In) []int {
	if *in.Length >= statLossMinSeverity {
		return in.PreRand
	}
	return in.PreRand[1:]
}

func pl0046Replay(t *testing.T, values []int) *rng.RNG {
	t.Helper()
	r, err := rng.NewReplay(values)
	if err != nil {
		t.Fatalf("replay: %v", err)
	}
	return r
}

// TestTracePinnedPl0046InjuryText replays every record's draws through the
// text picker. The text and the draw count must match, and the picker must use
// every draw.
func TestTracePinnedPl0046InjuryText(t *testing.T) {
	ins, outs := pl0046Records(t)
	for i, in := range ins {
		r := pl0046Replay(t, in.Rand)
		text, draws := injuryText(r, injuryTextTable, *in.Length)
		if text != *outs[i].Text || draws != *outs[i].Draws {
			t.Errorf("record %d: got %q after %d draws, capture %q after %d", i, text, draws, *outs[i].Text, *outs[i].Draws)
		}
		if used := len(r.Draws()); used != len(in.Rand) || draws != used {
			t.Errorf("record %d: used %d of %d draws and reported %d", i, used, len(in.Rand), draws)
		}
	}
}

// TestTracePinnedPl0046TableMatchesCapture holds the Go table to the one the
// capture logged, row for row.
func TestTracePinnedPl0046TableMatchesCapture(t *testing.T) {
	ins, _ := pl0046Records(t)
	if len(ins[0].Table) != len(injuryTextTable) {
		t.Fatalf("capture table holds %d rows, Go table %d", len(ins[0].Table), len(injuryTextTable))
	}
	for i, raw := range ins[0].Table {
		var want injuryTextRow
		cols := []any{&want.weight, &want.minLength, &want.maxLength, &want.text}
		if err := json.Unmarshal(raw, &cols); err != nil || len(cols) != 4 {
			t.Fatalf("table row %d: %s: %v", i, raw, err)
		}
		if injuryTextTable[i] != want {
			t.Errorf("table row %d = %+v, capture %+v", i, injuryTextTable[i], want)
		}
	}
	// The picker loops until a row fits, so every length must have one.
	for length := 1; length <= injuryTextMaxLength; length++ {
		fits := false
		for _, row := range injuryTextTable {
			if row.minLength <= length && length <= row.maxLength && row.weight >= 1 && row.weight <= injuryTextMaxWeight {
				fits = true
				break
			}
		}
		if !fits {
			t.Errorf("no row fits injury length %d, so the picker would never stop", length)
		}
	}
}

// pl0046Play is one live possession's result: how it ended, the replayed
// draws, the events, the sweeps it ran, the clock after it and the offense.
type pl0046Play struct {
	outcome possOutcome
	draws   []rng.Draw
	events  []result.Event
	sweeps  [][2]int
	clock   int
	offense *teamState
}

// pl0046Run plays one possession in period 1 with 500 seconds left, every
// player carrying injury rating df8, on the fast-break or half-court path.
func pl0046Run(t *testing.T, values []int, df8 int, fastBreak bool, gt bundle.GameType) pl0046Play {
	t.Helper()
	b := rotationBundle()
	for i := range b.Players {
		b.Players[i].DF8 = df8
	}
	offense, defense := newTeamState(b.Players, 7, false), newTeamState(b.Players, 3, true)
	r := pl0046Replay(t, values)
	gs := withLiveSweep(&gameState{rng: r, period: 1, clock: 500, gameType: gt}, offense, defense)
	p := pl0046Play{offense: offense}
	gs.subSweepTrace = func(period, clock int) { p.sweeps = append(p.sweeps, [2]int{period, clock}) }
	if fastBreak {
		p.outcome = gs.runTransitionPossession(offense, defense, 0, offense.players[0])
	} else {
		p.outcome = possession(gs, offense, defense, 0, possNormal)
	}
	p.draws, p.events, p.clock = r.Draws(), gs.events, gs.clock
	return p
}

// pl0046Stream returns a raw stream and the index of the selector's code-5
// gate draw on the possession's first pick. The gate is the last draw before
// the picker returns.
func pl0046Stream(t *testing.T, fastBreak bool) (values []int, gate int) {
	t.Helper()
	src := rng.New(46)
	values = make([]int, 4000)
	for i := range values {
		values[i] = src.Raw()
	}
	for _, d := range pl0046Run(t, values, 0, fastBreak, bundle.GameTypeRegular).draws {
		gate++
		if d.Caller == "sim.selectOutcome" {
			return values, gate + 1 // the roll, its fallback, then the gate
		}
	}
	t.Fatal("the possession never reached the outcome picker")
	return nil, 0
}

// TestTracePinnedPl0046LiveInjury pins the live call. It puts each record's
// draws, from the code-5 gate to the last text draw, into a live possession at
// the gate's place. The half-court and fast-break paths must both run JSB's
// injury event: the captured severity and games missed on an injury event, the
// same draws from the same sites, one substitution sweep a second later that
// takes the hurt handler off the floor, and the ball kept by the offense.
func TestTracePinnedPl0046LiveInjury(t *testing.T) {
	ins, _ := pl0046Records(t)
	for _, fastBreak := range []bool{false, true} {
		base, gate := pl0046Stream(t, fastBreak)
		for i, in := range ins {
			where := fmt.Sprintf("record %d fast break %v", i, fastBreak)
			lead := pl0046Lead(in)
			values := append([]int(nil), base...)
			copy(values[gate:], append(append([]int(nil), lead...), in.Rand...))
			p := pl0046Run(t, values, *in.DF8, fastBreak, bundle.GameTypeRegular)

			if p.outcome != possRetained || p.clock != 499 {
				t.Fatalf("%s: outcome %v clock %d, want the ball kept and clock 499", where, p.outcome, p.clock)
			}
			if len(p.sweeps) != 1 || p.sweeps[0] != [2]int{1, 499} {
				t.Fatalf("%s: sweeps %v, want one at period 1 clock 499", where, p.sweeps)
			}
			var hurt []result.Event
			for _, e := range p.events {
				switch e.Kind {
				case result.EventInjury:
					hurt = append(hurt, e)
				case result.EventTurnover, result.EventFoul:
					t.Errorf("%s: injury possession logged a %s event", where, e.Kind)
				}
			}
			if len(hurt) != 1 || hurt[0].Severity != *in.Length || hurt[0].GamesMissed != *in.Games || hurt[0].Clock != 500 {
				t.Fatalf("%s: injuries %+v, want one of severity %d for %d games at clock 500", where, hurt, *in.Length, *in.Games)
			}
			pid := hurt[0].PlayerID
			if !p.offense.injured[pid] {
				t.Errorf("%s: handler %d is not marked injured", where, pid)
			}
			for _, op := range p.offense.players {
				if op.PID == pid {
					t.Errorf("%s: injured handler %d is still on the floor", where, pid)
				}
			}

			want := []string{"sim.randInt", "sim.(*gameState).resolveInjury", "sim.(*gameState).resolveInjury"}
			if *in.Length >= statLossMinSeverity {
				want = append(want, "sim.injuryStatLossDraws")
			}
			for range in.Rand {
				want = append(want, "sim.randInt")
			}
			if len(p.draws) <= gate+len(want) {
				t.Fatalf("%s: took %d draws, want more than %d", where, len(p.draws), gate+len(want))
			}
			for k, caller := range want {
				if d := p.draws[gate+k]; d.Caller != caller || d.Value != values[gate+k] || d.API != "raw" {
					t.Fatalf("%s: draw %d = %+v, want raw %d from %s", where, gate+k, d, values[gate+k], caller)
				}
			}
			if d := p.draws[gate+len(want)]; d.Caller != "sim.subSweepRoll" {
				t.Errorf("%s: the draw after the text came from %s, want the substitution sweep", where, d.Caller)
			}
		}
	}
}

// TestInjuryAllStarSkipsText: an All-Star game takes no text draws, so the
// sweep follows the games-missed draw. A severity-1 injury skips them too.
func TestInjuryAllStarSkipsText(t *testing.T) {
	ins, _ := pl0046Records(t)
	lead := pl0046Lead(ins[0])
	for _, tc := range []struct {
		name string
		gt   bundle.GameType
		sev  int
	}{
		{"all-star A", bundle.GameTypeAllStarA, lead[1]},
		{"all-star B", bundle.GameTypeAllStarB, lead[1]},
		{"severity 1", bundle.GameTypeRegular, rng.RawMax * 44 / 100},
	} {
		base, gate := pl0046Stream(t, false)
		copy(base[gate:], []int{lead[0], tc.sev, lead[2]})
		p := pl0046Run(t, base, 5, false, tc.gt)
		if p.outcome != possRetained || len(p.draws) <= gate+3 {
			t.Fatalf("%s: outcome %v after %d draws, want an injury", tc.name, p.outcome, len(p.draws))
		}
		if d := p.draws[gate+3]; d.Caller != "sim.subSweepRoll" {
			t.Errorf("%s: the draw after games missed came from %s, want the substitution sweep", tc.name, d.Caller)
		}
	}
}

// TestInjuryStatLossDraws covers the gate on both sides. The capture holds
// only a failed gate.
func TestInjuryStatLossDraws(t *testing.T) {
	for _, tc := range []struct{ severity, gate, want int }{
		{5, 0, 0}, // below the cutoff
		{6, 0, 10},
		{6, 30405, 1}, // the captured gate
		{99, rng.RawMax, 1},
		{150, rng.RawMax, 1}, // severity is capped at 99
		{50, rng.RawMax / 8, 10},
	} {
		r := pl0046Replay(t, append([]int{tc.gate}, make([]int, 20)...))
		if got := injuryStatLossDraws(r, tc.severity, nil); got != tc.want || len(r.Draws()) != tc.want {
			t.Errorf("severity %d gate %d: reported %d and took %d draws, want %d", tc.severity, tc.gate, got, len(r.Draws()), tc.want)
		}
	}
}

// TestInjuryTextEmptyTable: an empty first text gives "injury" for no draws.
func TestInjuryTextEmptyTable(t *testing.T) {
	r := pl0046Replay(t, []int{1, 2})
	for _, table := range [][]injuryTextRow{nil, {{}}} {
		if text, draws := injuryText(r, table, 3); text != "injury" || draws != 0 || len(r.Draws()) != 0 {
			t.Errorf("got %q after %d draws, want \"injury\" after none", text, draws)
		}
	}
}
