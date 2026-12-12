package sim

import (
	"encoding/json"
	"reflect"
	"slices"
	"strings"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

const (
	// pl0049Records is how many records the capture holds. Each pass over the
	// league has one for the pass and then one for each of its record slots.
	pl0049Records = pl0049Passes * (1 + pl0049Slots)
	pl0049Passes  = 13
	pl0049Slots   = 961
)

// pl0049Pass is the record for one whole pass.
type pl0049Pass struct {
	In struct {
		Rec      string  `json:"rec"`
		Pass     *int    `json:"pass"`
		Phase    *int    `json:"phase_d935c"`
		Injuries *int    `json:"injuries_d9400"`
		Table    [][]int `json:"table"` // weight, shortest and longest injury
		Rand     []int   `json:"rand"`
	}
	Out struct {
		Rolled        *int    `json:"rolled"`
		Hurt          [][]int `json:"hurt"` // slot, severity and games out
		InjuriesAfter *int    `json:"injuries_after"`
	}
	slots []pl0049Slot
}

// pl0049Slot is the record for one league record slot. Out's Text and the
// fields after it are there only when the pass hurt the player.
type pl0049Slot struct {
	In struct {
		Rec    string `json:"rec"`
		Pass   *int   `json:"pass"`
		Slot   *int   `json:"slot"`
		PID    *int   `json:"ordinal_140"` // 0 on an empty slot
		Days   *int   `json:"days_138"`    // games left to miss
		Team   *int   `json:"team_6f4"`    // 0 to 27, or -1 for none
		Rating *int   `json:"injury_rating_df8"`
		Stats  []int  `json:"stats_14c_17c_1d0_1ec"`
		Rand   []int  `json:"rand"`
	}
	Out struct {
		Order     *int `json:"order"`    // which roll of the pass, or 0 for none
		Severity  *int `json:"severity"` // null when JSB does not roll
		DaysAfter *int `json:"days_after"`

		Text        *string `json:"text"`
		LossArg     *int    `json:"loss_arg"` // the severity the stat loss gets
		StatsBefore []int   `json:"stats_before"`
		StatsAfter  []int   `json:"stats_after"`
	}
}

// loadPl0049 decodes the capture's passes and fails when a field the tests
// read is missing.
func loadPl0049(t *testing.T) []pl0049Pass {
	t.Helper()
	c := jsbtrace.MustLoad(t, "pl-0049.jsonl")
	if len(c.Records) != pl0049Records {
		t.Fatalf("%d records, want %d", len(c.Records), pl0049Records)
	}
	decode := func(i int, in, out any) {
		if err := json.Unmarshal(c.Records[i].In, in); err != nil {
			t.Fatalf("record %d: decode in: %v", i, err)
		}
		if err := json.Unmarshal(c.Records[i].Out, out); err != nil {
			t.Fatalf("record %d: decode out: %v", i, err)
		}
	}
	need := func(i int, fields ...*int) {
		for _, f := range fields {
			if f == nil {
				t.Fatalf("record %d: a field the test reads is missing", i)
			}
		}
	}

	passes := make([]pl0049Pass, pl0049Passes)
	for n := range passes {
		pass, at := &passes[n], n*(1+pl0049Slots)
		decode(at, &pass.In, &pass.Out)
		need(at, pass.In.Pass, pass.In.Phase, pass.In.Injuries, pass.Out.Rolled, pass.Out.InjuriesAfter)
		if pass.In.Rec != "pass" || *pass.In.Pass != n+1 || *pass.In.Phase != 0 || pass.Out.Hurt == nil {
			t.Fatalf("record %d is %q %d in phase %d, want regular-season pass %d",
				at, pass.In.Rec, *pass.In.Pass, *pass.In.Phase, n+1)
		}
		pass.slots = make([]pl0049Slot, pl0049Slots)
		for k := range pass.slots {
			i := at + 1 + k
			in, out := &pass.slots[k].In, &pass.slots[k].Out
			decode(i, in, out)
			need(i, in.Pass, in.Slot, in.PID, in.Days, in.Team, in.Rating, out.Order, out.DaysAfter)
			if in.Rec != "slot" || *in.Pass != n+1 || *in.Slot != k {
				t.Fatalf("record %d is %q %d of pass %d, want slot %d of pass %d", i, in.Rec, *in.Slot, *in.Pass, k, n+1)
			}
			if owner := (k - 1) / tradeRosterSlots; *in.PID != 0 && *in.Team != owner {
				t.Fatalf("record %d: slot %d is on team %d, want %d", i, k, *in.Team, owner)
			}
			if out.Severity != nil && *out.Severity > 0 {
				need(i, out.LossArg)
				if out.Text == nil || len(in.Stats) == 0 || len(out.StatsBefore) == 0 || len(out.StatsAfter) == 0 {
					t.Fatalf("record %d: an injury field the test reads is missing", i)
				}
			}
		}
	}
	return passes
}

// TestTracePinnedPl0049Pass runs the pass the week replay calls over each
// captured league. It runs it on the first slot, then the first two, and so
// on, so each record shows whether its own slot rolled, and when.
func TestTracePinnedPl0049Pass(t *testing.T) {
	for _, pass := range loadPl0049(t) {
		checkPl0049Pass(t, pass)
	}
}

func checkPl0049Pass(t *testing.T, pass pl0049Pass) {
	t.Helper()
	n := *pass.In.Pass
	var players []bundle.Player
	ratings := map[int]int{}
	rolls, taken := 0, 0 // players rolled for, and draws taken, so far
	gotHurt := [][]int{}
	for k, s := range pass.slots {
		p := bundle.Player{PID: *s.In.PID, Ordinal: *s.In.Slot, TeamID: *s.In.Team + 1, InjuryGames: *s.In.Days}
		if p.PID != 0 {
			p.Name = "x"
			ratings[p.PID] = *s.In.Rating
		}
		players = append(players, p)
		r, err := rng.NewReplay(pass.In.Rand)
		if err != nil {
			t.Fatal(err)
		}
		hurt := PracticeInjuryPass(players, ratings, 0, r)
		draws := r.Draws()

		order, days := 0, p.InjuryGames
		var severity *int
		var own []int
		for _, d := range draws[taken:] {
			own = append(own, d.Value)
		}
		if len(own) > 0 {
			rolls++
			order, severity = rolls, new(int)
		}
		taken = len(draws)
		if len(hurt) > len(gotHurt) {
			in := hurt[len(hurt)-1]
			if in.PID != p.PID {
				t.Fatalf("pass %d slot %d: the pass hurt PID %d, not its own %d", n, k, in.PID, p.PID)
			}
			*severity, days = in.Severity, in.Games
			gotHurt = append(gotHurt, []int{k, in.Severity, in.Games})
		}

		if order != *s.Out.Order || days != *s.Out.DaysAfter {
			t.Errorf("pass %d slot %d: roll %d and %d games out, want %d and %d", n, k, order, days, *s.Out.Order, *s.Out.DaysAfter)
		}
		if !reflect.DeepEqual(severity, s.Out.Severity) {
			t.Errorf("pass %d slot %d: severity %v, want %v", n, k, severity, s.Out.Severity)
		}
		if !slices.Equal(own, s.In.Rand) {
			t.Errorf("pass %d slot %d: draws %v, want %v", n, k, own, s.In.Rand)
		}
	}
	if rolls != *pass.Out.Rolled || taken != len(pass.In.Rand) {
		t.Errorf("pass %d: %d rolls on %d draws, want %d on %d", n, rolls, taken, *pass.Out.Rolled, len(pass.In.Rand))
	}
	if !reflect.DeepEqual(gotHurt, pass.Out.Hurt) {
		t.Errorf("pass %d: hurt %v, want %v", n, gotHurt, pass.Out.Hurt)
	}
	if got := *pass.In.Injuries + len(gotHurt); got != *pass.Out.InjuriesAfter {
		t.Errorf("pass %d: %d injuries in the league after, want %d", n, got, *pass.Out.InjuriesAfter)
	}
}

// TestTracePinnedPl0049Injuries replays each captured injury alone: its size,
// its stat loss and its words.
func TestTracePinnedPl0049Injuries(t *testing.T) {
	injuries := 0
	for _, pass := range loadPl0049(t) {
		for k, s := range pass.slots {
			if s.Out.Severity == nil || *s.Out.Severity == 0 {
				continue
			}
			injuries++
			n := *pass.In.Pass
			r, err := rng.NewReplay(s.In.Rand)
			if err != nil {
				t.Fatal(err)
			}
			_, severity, _ := practiceInjuryRoll(r, *s.In.Rating, *pass.In.Phase > 0)
			size := min(severity, injuryTextMaxLength)
			if size != *s.Out.LossArg {
				t.Errorf("pass %d slot %d: the stat loss gets severity %d, want %d", n, k, size, *s.Out.LossArg)
			}
			lost := injuryStatLossDraws(r, size, nil) > 1
			if !slices.Equal(s.In.Stats, s.Out.StatsBefore) {
				t.Fatalf("pass %d slot %d: the capture's two copies of the stats differ", n, k)
			}
			if !lost && !slices.Equal(s.Out.StatsBefore, s.Out.StatsAfter) {
				t.Errorf("pass %d slot %d: the port keeps stats that JSB cut", n, k)
			}
			// The capture read 32 bytes, so it holds what follows the text too.
			want, _, _ := strings.Cut(*s.Out.Text, "\ufffd")
			if got := practiceInjuryText(r, injuryTextTable, size); got != want {
				t.Errorf("pass %d slot %d: text %q, want %q", n, k, got, want)
			}
			if got := len(r.Draws()); got != len(s.In.Rand) {
				t.Errorf("pass %d slot %d: %d draws, want %d", n, k, got, len(s.In.Rand))
			}
		}
	}
	if injuries == 0 {
		t.Error("the capture holds no injury")
	}
}

// TestTracePinnedPl0049Table checks the weights and lengths in the injury text
// table JSB had loaded.
func TestTracePinnedPl0049Table(t *testing.T) {
	var got [][]int
	for _, row := range injuryTextTable {
		got = append(got, []int{row.weight, row.minLength, row.maxLength})
	}
	for _, pass := range loadPl0049(t) {
		if !reflect.DeepEqual(got, pass.In.Table) {
			t.Errorf("pass %d: the injury text table differs from the %d captured rows", *pass.In.Pass, len(pass.In.Table))
		}
	}
}
