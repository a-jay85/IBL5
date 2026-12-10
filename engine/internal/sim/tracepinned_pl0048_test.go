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

// pl0048Records is how many rolls the capture holds, from three league dates.
const pl0048Records = 1079

// pl0048In is one capture input: the player, their team (0 to 27), their
// injury rating and games left to miss, and the raw draws JSB took.
type pl0048In struct {
	PhaseFlag *int  `json:"phase_flag"`
	Rating    *int  `json:"injury_rating_df8"`
	Days      *int  `json:"days_138"`
	PID       *int  `json:"pid_140"`
	Slot      *int  `json:"slot_6f4"`
	Rand      []int `json:"rand"`
}

// pl0048Out is one capture output. The two days fields are the games to miss,
// on the player and as handed back to the caller. JSB leaves both at their old
// value when the player is fine.
type pl0048Out struct {
	Ret       *int `json:"ret"`
	Roll      *int `json:"roll_ftol"`
	DaysAfter *int `json:"days_138_after"`
	DaysArg   *int `json:"days_arg_after"`
}

type pl0048Record struct {
	in  pl0048In
	out pl0048Out
}

// loadPl0048 decodes every record and fails when a field the tests read is
// missing, or when a record is a kind of roll the port does not cover.
func loadPl0048(t *testing.T) []pl0048Record {
	t.Helper()
	c := jsbtrace.MustLoad(t, "pl-0048.jsonl")
	if len(c.Records) != pl0048Records {
		t.Fatalf("%d records, want %d", len(c.Records), pl0048Records)
	}
	recs := make([]pl0048Record, len(c.Records))
	for i, rec := range c.Records {
		in, out := &recs[i].in, &recs[i].out
		if err := json.Unmarshal(rec.In, in); err != nil {
			t.Fatalf("record %d: decode in: %v", i, err)
		}
		if err := json.Unmarshal(rec.Out, out); err != nil {
			t.Fatalf("record %d: decode out: %v", i, err)
		}
		for _, p := range []*int{
			in.PhaseFlag, in.Rating, in.Days, in.PID, in.Slot, out.Ret, out.Roll, out.DaysAfter, out.DaysArg,
		} {
			if p == nil {
				t.Fatalf("record %d: a field the test reads is missing", i)
			}
		}
		if len(in.Rand) == 0 {
			t.Fatalf("record %d: no draws", i)
		}
		if *in.Days != 0 {
			t.Fatalf("record %d: the player was already out %d games", i, *in.Days)
		}
	}
	return recs
}

func TestTracePinnedPl0048Roll(t *testing.T) {
	hurt := 0
	for i, rec := range loadPl0048(t) {
		r, err := rng.NewReplay(rec.in.Rand)
		if err != nil {
			t.Fatalf("record %d: %v", i, err)
		}
		roll, severity, games := practiceInjuryRoll(r, *rec.in.Rating, *rec.in.PhaseFlag > 0)
		got := []int{roll, severity, games, games, len(r.Draws())}
		want := []int{*rec.out.Roll, *rec.out.Ret, *rec.out.DaysAfter, *rec.out.DaysArg, len(rec.in.Rand)}
		if !reflect.DeepEqual(got, want) {
			t.Errorf("record %d: roll, severity, games, games handed back, draws = %v, want %v", i, got, want)
		}
		if severity > 0 {
			hurt++
		}
	}
	if hurt == 0 {
		t.Error("no captured roll hurt a player, so the test never reached the second draw")
	}
}

// pl0048Passes splits the rolls into league dates. JSB goes through the teams
// in order, so a lower team number starts the next date.
func pl0048Passes(recs []pl0048Record) [][]pl0048Record {
	var passes [][]pl0048Record
	last := 0
	for i, rec := range recs {
		if i == 0 || *rec.in.Slot < last {
			passes = append(passes, nil)
		}
		last = *rec.in.Slot
		passes[len(passes)-1] = append(passes[len(passes)-1], rec)
	}
	return passes
}

// pl0048League puts a date's players on their teams' league records, in the
// order JSB rolled for them. It adds one player of each kind JSB skips and
// hands the list back in reverse, so only a sort by record gets it right.
func pl0048League(pass []pl0048Record) (players []bundle.Player, ratings map[int]int) {
	ratings = map[int]int{}
	onTeam := map[int]int{}
	for _, rec := range pass {
		slot := *rec.in.Slot
		onTeam[slot]++
		players = append(players, bundle.Player{
			PID: *rec.in.PID, Name: "x", TeamID: slot + 1, Ordinal: slot*tradeRosterSlots + onTeam[slot], InjuryGames: 1,
		})
		ratings[*rec.in.PID] = *rec.in.Rating
	}
	players = append(players,
		bundle.Player{PID: -1, Name: "still hurt", Ordinal: 30, InjuryGames: 2},
		bundle.Player{PID: -2, Ordinal: 60},
		bundle.Player{PID: -3, Name: "no record"},
		bundle.Player{PID: -4, Name: "free agent", Ordinal: practiceLastRecord + 1},
	)
	slices.Reverse(players)
	return players, ratings
}

// TestTracePinnedPl0048Pass runs the pass the week replay calls. The capture
// does not hold the stat and text draws that follow an injury, so a date with
// one is checked up to it.
func TestTracePinnedPl0048Pass(t *testing.T) {
	passes := pl0048Passes(loadPl0048(t))
	if len(passes) != 3 {
		t.Fatalf("%d league dates, want 3", len(passes))
	}
	injuries := 0
	for k, pass := range passes {
		players, ratings := pl0048League(pass)
		var values []int
		var want []PracticeInjury
		for _, rec := range pass {
			values = append(values, rec.in.Rand...)
			if *rec.out.Ret > 0 {
				want = append(want, PracticeInjury{PID: *rec.in.PID, Severity: *rec.out.Ret, Games: *rec.out.DaysAfter})
				break
			}
		}
		captured := len(values)
		if len(want) > 0 {
			injuries++
			// Raw 32767 rolls no one hurt. The text picker needs real variety.
			src := rng.New(48)
			for range 10000 {
				values = append(values, src.Raw())
			}
			for range len(pass) {
				values = append(values, rng.RawMax)
			}
		}
		r, err := rng.NewReplay(values)
		if err != nil {
			t.Fatalf("date %d: %v", k, err)
		}
		got := PracticeInjuryPass(players, ratings, 1, r)
		if len(want) == 0 {
			if len(got) != 0 {
				t.Errorf("date %d: hurt %v, want no one", k, got)
			}
			if n := len(r.Draws()); n != captured {
				t.Errorf("date %d: %d draws, want %d", k, n, captured)
			}
			continue
		}
		if len(got) == 0 || got[0] != want[0] {
			t.Errorf("date %d: hurt %v, want %v first", k, got, want[0])
		}
		if c := r.Draws()[captured].Caller; c != "sim.injuryStatLossDraws" {
			t.Errorf("date %d: the draw after the injury is from %s, want the stat loss", k, c)
		}
	}
	if injuries != 1 {
		t.Errorf("%d dates with an injury, want 1", injuries)
	}
}

func TestPracticeInjuryText(t *testing.T) {
	table := []injuryTextRow{
		{weight: 10, minLength: 2, maxLength: 4, text: "back"},
		{weight: 13, minLength: 1, maxLength: 3, text: "flu"},
	}
	// Raw values that roll row 2, then 4 (above 13 less 10), then row 2 and 3.
	raws := []int{16384, 9831, 16384, 9830}
	r, err := rng.NewReplay(raws)
	if err != nil {
		t.Fatal(err)
	}
	if got := practiceInjuryText(r, table, 1); got != "flu" || len(r.Draws()) != len(raws) {
		t.Errorf("text %q after %d draws, want flu after %d", got, len(r.Draws()), len(raws))
	}
}
