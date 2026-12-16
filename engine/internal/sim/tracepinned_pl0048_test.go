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

// pl0048In is one capture input: the player, their team (0 to 27), their
// injury rating and games left to miss, and the raw draws JSB took. Pass is the
// league date, counted from 1, PassOrder is the roll's place in it, and Record
// is the player's league record number.
//
// A date's first roll also holds how many named players JSB looked at and the
// ones it skipped as still hurt. Each skipped one is a league record, a PID, the
// games left to miss and a team (0 to 27).
type pl0048In struct {
	PhaseFlag *int  `json:"phase_flag"`
	Rating    *int  `json:"injury_rating_df8"`
	Days      *int  `json:"days_138"`
	PID       *int  `json:"pid_140"`
	Slot      *int  `json:"slot_6f4"`
	Rand      []int `json:"rand"`

	Pass        *int    `json:"pass"`
	PassOrder   *int    `json:"pass_order"`
	Record      *int    `json:"record"`
	PassNamed   *int    `json:"pass_named"`
	PassSkipped [][]int `json:"pass_skipped"`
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
	if len(c.Records) == 0 {
		t.Fatal("capture holds no records")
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
			in.PhaseFlag, in.Rating, in.Days, in.PID, in.Slot, in.Pass, in.PassOrder, in.Record,
			out.Ret, out.Roll, out.DaysAfter, out.DaysArg,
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

// pl0048Passes splits the rolls into league dates and fails when a date's rolls
// are out of order or its first one lacks the skip list.
func pl0048Passes(t *testing.T, recs []pl0048Record) [][]pl0048Record {
	t.Helper()
	var passes [][]pl0048Record
	for i, rec := range recs {
		if *rec.in.Pass == len(passes)+1 {
			if rec.in.PassNamed == nil || rec.in.PassSkipped == nil {
				t.Fatalf("record %d: date %d opens without its named count or skip list", i, *rec.in.Pass)
			}
			passes = append(passes, nil)
		}
		k := len(passes) - 1
		if *rec.in.Pass != k+1 || *rec.in.PassOrder != len(passes[k])+1 {
			t.Fatalf("record %d: date %d roll %d is out of order", i, *rec.in.Pass, *rec.in.PassOrder)
		}
		passes[k] = append(passes[k], rec)
	}
	return passes
}

// pl0048League puts a date's players on the league records JSB had them on: the
// ones it rolled for and the ones it skipped as still hurt. healed is the count
// of games healed so far. It adds one player of each other kind JSB skips and
// hands the list back in reverse, so only a sort by record gets it right.
func pl0048League(t *testing.T, pass []pl0048Record, healed int) (players []bundle.Player, ratings map[int]int) {
	t.Helper()
	ratings = map[int]int{}
	for _, rec := range pass {
		players = append(players, bundle.Player{
			PID: *rec.in.PID, Name: "x", TeamID: *rec.in.Slot + 1, Ordinal: *rec.in.Record, InjuryGames: healed,
		})
		ratings[*rec.in.PID] = *rec.in.Rating
	}
	for _, s := range pass[0].in.PassSkipped {
		if len(s) != 4 {
			t.Fatalf("skipped player %v does not have 4 values", s)
		}
		players = append(players, bundle.Player{
			PID: s[1], Name: "still hurt", TeamID: s[3] + 1, Ordinal: s[0], InjuryGames: healed + s[2],
		})
	}
	if got, want := len(players), *pass[0].in.PassNamed; got != want {
		t.Fatalf("date %d: %d players rolled or skipped, want the %d named ones", *pass[0].in.Pass, got, want)
	}
	players = append(players,
		bundle.Player{PID: -1, Ordinal: 60},
		bundle.Player{PID: -2, Name: "no record"},
		bundle.Player{PID: -3, Name: "free agent", Ordinal: practiceLastRecord + 1},
	)
	slices.Reverse(players)
	return players, ratings
}

// pl0048StandIns is the shortest run of raw draws that gets the pass from an
// injury to the next player. The capture holds no draws for the stat loss or
// the injury's words. An injury big enough for a stat loss fails its gate, and
// the words come from the first row that fits.
func pl0048StandIns(t *testing.T, severity int) []int {
	t.Helper()
	size := min(severity, injuryTextMaxLength)
	var raws []int
	if size >= statLossMinSeverity {
		raws = append(raws, rng.RawMax)
	}
	n := len(injuryTextTable)
	for i, row := range injuryTextTable {
		if row.minLength <= size && size <= row.maxLength {
			// The middle of row i's share of the raws, then a keep roll of 1.
			return append(raws, (2*i+1)*(rng.RawMax+1)/(2*n), 0)
		}
	}
	t.Fatalf("no injury text fits severity %d", severity)
	return nil
}

// TestTracePinnedPl0048Pass runs the pass the week replay calls over every
// captured league date. It must roll for the players JSB rolled for, in JSB's
// order, and hurt the ones JSB hurt. A player it hurts must then sit out the
// dates JSB had them sit out.
func TestTracePinnedPl0048Pass(t *testing.T) {
	passes := pl0048Passes(t, loadPl0048(t))
	injuries, satOut := 0, 0
	outUntil := map[int]int{} // the healed count at which a hurt player is back, by PID
	for k, pass := range passes {
		healed := k + 1
		players, ratings := pl0048League(t, pass, healed)
		for _, p := range players {
			back, ok := outUntil[p.PID]
			if !ok {
				continue
			}
			if left := max(back-healed, 0); p.InjuryGames-healed != left {
				t.Errorf("date %d: player %d has %d games left in JSB, want %d", k+1, p.PID, p.InjuryGames-healed, left)
			}
			if back > healed {
				satOut++
			} else {
				delete(outUntil, p.PID)
			}
		}

		var values []int
		var want []PracticeInjury
		for _, rec := range pass {
			values = append(values, rec.in.Rand...)
			if *rec.out.Ret > 0 {
				want = append(want, PracticeInjury{PID: *rec.in.PID, Severity: *rec.out.Ret, Games: *rec.out.DaysAfter})
				values = append(values, pl0048StandIns(t, *rec.out.Ret)...)
			}
		}
		r, err := rng.NewReplay(values)
		if err != nil {
			t.Fatalf("date %d: %v", k+1, err)
		}
		got := PracticeInjuryPass(players, ratings, healed, r)
		if !slices.Equal(got, want) {
			t.Errorf("date %d: hurt %v, want %v", k+1, got, want)
		}
		if n := len(r.Draws()); n != len(values) {
			t.Errorf("date %d: %d draws, want %d", k+1, n, len(values))
		}
		for _, inj := range got {
			outUntil[inj.PID] = healed + inj.Games
		}
		injuries += len(got)
	}
	if injuries == 0 {
		t.Error("no league date has an injury; the hurt path went unchecked")
	}
	if satOut == 0 {
		t.Error("no hurt player sat out a later date; the carry went unchecked")
	}
	t.Logf("checked %d league dates, %d injuries, %d dates sat out", len(passes), injuries, satOut)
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
