package sim

import (
	"encoding/json"
	"reflect"
	"slices"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// pl0049Records is how many records the capture holds: one for the pass over
// the league, then one for each of its 961 record slots.
const pl0049Records = 962

// pl0049Pass is the record for the whole pass.
type pl0049Pass struct {
	In struct {
		Rec      string  `json:"rec"`
		Phase    *int    `json:"phase_d935c"`
		Injuries *int    `json:"injuries_d9400"`
		Table    [][]int `json:"table"` // weight, shortest and longest injury
		Rand     []int   `json:"rand"`
	}
	Out struct {
		Rolled        *int  `json:"rolled"`
		Hurt          []any `json:"hurt"`
		InjuriesAfter *int  `json:"injuries_after"`
	}
}

// pl0049Slot is the record for one league record slot.
type pl0049Slot struct {
	In struct {
		Rec    string `json:"rec"`
		Slot   *int   `json:"slot"`
		PID    *int   `json:"ordinal_140"` // 0 on an empty slot
		Days   *int   `json:"days_138"`    // games left to miss
		Team   *int   `json:"team_6f4"`    // 0 to 27, or -1 for none
		Rating *int   `json:"injury_rating_df8"`
		Rand   []int  `json:"rand"`
	}
	Out struct {
		Order     *int `json:"order"`    // which roll of the pass, or 0 for none
		Severity  *int `json:"severity"` // null when JSB does not roll
		DaysAfter *int `json:"days_after"`
	}
}

// loadPl0049 decodes the capture and fails when a field the test reads is
// missing.
func loadPl0049(t *testing.T) (pl0049Pass, []pl0049Slot) {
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

	var pass pl0049Pass
	decode(0, &pass.In, &pass.Out)
	need(0, pass.In.Phase, pass.In.Injuries, pass.Out.Rolled, pass.Out.InjuriesAfter)
	if pass.In.Rec != "pass" || *pass.In.Phase != 0 || pass.Out.Hurt == nil {
		t.Fatalf("record 0 is a %q in phase %d, want a regular-season pass", pass.In.Rec, *pass.In.Phase)
	}
	slots := make([]pl0049Slot, len(c.Records)-1)
	for k := range slots {
		in, out := &slots[k].In, &slots[k].Out
		decode(k+1, in, out)
		need(k+1, in.Slot, in.PID, in.Days, in.Team, in.Rating, out.Order, out.DaysAfter)
		if in.Rec != "slot" || *in.Slot != k {
			t.Fatalf("record %d is %q %d, want slot %d", k+1, in.Rec, *in.Slot, k)
		}
		if owner := (k - 1) / tradeRosterSlots; *in.PID != 0 && *in.Team != owner {
			t.Fatalf("record %d: slot %d is on team %d, want %d", k+1, k, *in.Team, owner)
		}
	}
	return pass, slots
}

// TestTracePinnedPl0049Pass runs the pass the week replay calls over the
// captured league. It runs it on the first slot, then the first two, and so
// on, so each record shows whether its own slot rolled, and when.
func TestTracePinnedPl0049Pass(t *testing.T) {
	pass, slots := loadPl0049(t)
	var players []bundle.Player
	ratings := map[int]int{}
	rolls := 0
	for k, s := range slots {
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
		var taken []int
		if len(draws) > rolls {
			order, severity = rolls+1, new(int)
			for _, d := range draws[rolls:] {
				taken = append(taken, d.Value)
			}
		}
		rolls = len(draws)
		for _, in := range hurt {
			if in.PID == p.PID {
				*severity, days = in.Severity, in.Games
			}
		}

		if order != *s.Out.Order || days != *s.Out.DaysAfter {
			t.Errorf("slot %d: roll %d and %d games out, want %d and %d", k, order, days, *s.Out.Order, *s.Out.DaysAfter)
		}
		if !reflect.DeepEqual(severity, s.Out.Severity) {
			t.Errorf("slot %d: severity %v, want %v", k, severity, s.Out.Severity)
		}
		if !slices.Equal(taken, s.In.Rand) {
			t.Errorf("slot %d: draws %v, want %v", k, taken, s.In.Rand)
		}
		if k < len(slots)-1 {
			continue
		}
		if rolls != *pass.Out.Rolled || rolls != len(pass.In.Rand) {
			t.Errorf("the pass took %d rolls on %d draws, want %d", rolls, len(pass.In.Rand), *pass.Out.Rolled)
		}
		if len(hurt) != len(pass.Out.Hurt) {
			t.Errorf("the pass hurt %v, want %v", hurt, pass.Out.Hurt)
		}
		if got := *pass.In.Injuries + len(hurt); got != *pass.Out.InjuriesAfter {
			t.Errorf("%d injuries in the league after, want %d", got, *pass.Out.InjuriesAfter)
		}
	}
}

// TestTracePinnedPl0049Table checks the weights and lengths in the injury text
// table JSB had loaded.
func TestTracePinnedPl0049Table(t *testing.T) {
	pass, _ := loadPl0049(t)
	var got [][]int
	for _, row := range injuryTextTable {
		got = append(got, []int{row.weight, row.minLength, row.maxLength})
	}
	if !reflect.DeepEqual(got, pass.In.Table) {
		t.Errorf("the injury text table differs from the %d captured rows", len(pass.In.Table))
	}
}
