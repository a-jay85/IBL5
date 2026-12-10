package sim

import (
	"encoding/json"
	"reflect"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// pl0047Steps names the roll behind each call site number in the capture.
var pl0047Steps = map[int]tradeStep{
	4664548: tradeFirstTeam,
	4664568: tradeSecondTeam,
	4664818: tradeSecondCount,
	4664836: tradeSecondMore,
	4664849: tradeFirstCount,
	4664867: tradeFirstMore,
	4664880: tradeSecondAsk,
	4665033: tradeSecondPick,
	4665235: tradeFirstAsk,
	4665294: tradeFirstPick,
	4694895: tradeSecondSlot,
	4695133: tradeFirstSlot,
}

// pl0047In is one capture input. Draws holds one line per roll JSB took:
// the call site, the die size and the number it gave.
type pl0047In struct {
	Attempts *int     `json:"attempts"`
	Arg3     *int     `json:"arg3"`
	Fb8      *int     `json:"fb8"`
	Teams    *int     `json:"f11110_teams"`
	Flags    []int    `json:"gm_flags"`
	Draws    [][3]int `json:"draws"`
	Rand     []int    `json:"rand"`
}

// pl0047Out is one capture output. F4 is 1 when JSB made a trade, and Ret is 1
// when it did not.
type pl0047Out struct {
	Ret   *int  `json:"ret"`
	F4    *int  `json:"f4"`
	F5    *int  `json:"f5"`
	F6    *int  `json:"f6"`
	TeamA *int  `json:"team_a"`
	TeamB *int  `json:"team_b"`
	Flags []int `json:"gm_flags_after"`
}

type pl0047Record struct {
	in  pl0047In
	out pl0047Out
}

// loadPl0047 decodes every record and fails when a field the tests read is
// missing, or when a record is a kind of run the port does not cover.
func loadPl0047(t *testing.T) []pl0047Record {
	t.Helper()
	c := jsbtrace.MustLoad(t, "pl-0047.jsonl")
	if len(c.Records) == 0 {
		t.Fatal("no records")
	}
	recs := make([]pl0047Record, len(c.Records))
	for i, rec := range c.Records {
		in, out := &recs[i].in, &recs[i].out
		if err := json.Unmarshal(rec.In, in); err != nil {
			t.Fatalf("record %d: decode in: %v", i, err)
		}
		if err := json.Unmarshal(rec.Out, out); err != nil {
			t.Fatalf("record %d: decode out: %v", i, err)
		}
		for _, p := range []*int{
			in.Attempts, in.Arg3, in.Fb8, in.Teams, out.Ret, out.F4, out.F5, out.F6, out.TeamA, out.TeamB,
		} {
			if p == nil {
				t.Fatalf("record %d: a field the test reads is missing", i)
			}
		}
		if len(in.Flags) != *in.Teams || len(out.Flags) != *in.Teams {
			t.Fatalf("record %d: %d and %d team flags, want %d", i, len(in.Flags), len(out.Flags), *in.Teams)
		}
		if len(in.Draws) == 0 || len(in.Rand) != len(in.Draws) {
			t.Fatalf("record %d: %d rolls for %d raw draws", i, len(in.Draws), len(in.Rand))
		}
		if *out.F4 != 0 || *out.Ret != 1 {
			t.Fatalf("record %d: JSB made a trade; the port never makes one", i)
		}
		if *in.Fb8 >= 0 || *in.Arg3 < 1 {
			t.Fatalf("record %d: fb8 = %d, arg3 = %d: not a run the port covers", i, *in.Fb8, *in.Arg3)
		}
	}
	return recs
}

// wantRolls is the capture's list of rolls in the port's own form.
func (rec pl0047Record) wantRolls(t *testing.T) []tradeRoll {
	t.Helper()
	want := make([]tradeRoll, len(rec.in.Draws))
	for i, d := range rec.in.Draws {
		step, ok := pl0047Steps[d[0]]
		if !ok {
			t.Fatalf("roll %d: unknown call site %d", i, d[0])
		}
		want[i] = tradeRoll{step, d[1], d[2]}
	}
	return want
}

// pl0047League builds the league a record ran on. A team's count of draft picks
// is the die size of the roll that picked from them. The capture does not hold
// the rosters, so every trade list gets 12 players who can all be traded. In
// these records JSB took every slot up to 12 and turned down every one past it.
func (rec pl0047Record) league(t *testing.T) tradeLeague {
	t.Helper()
	picks := map[int]int{}
	var first, second int
	set := func(team, n int) {
		if have, ok := picks[team]; ok && have != n {
			t.Fatalf("team %d has %d draft picks and then %d", team, have, n)
		}
		picks[team] = n
	}
	for _, w := range rec.wantRolls(t) {
		switch w.Step {
		case tradeFirstTeam:
			first = w.Result
		case tradeSecondTeam:
			second = w.Result
		case tradeFirstPick:
			set(first, w.N)
		case tradeSecondPick:
			set(second, w.N)
		}
	}
	list := make([]bool, 12)
	for i := range list {
		list[i] = true
	}
	return tradeLeague{
		Teams: *rec.in.Teams,
		Flags: append([]int(nil), rec.in.Flags...),
		Picks: func(team int) int {
			n, ok := picks[team]
			if !ok {
				t.Fatalf("the port rolled for team %d's draft pick; JSB did not", team)
			}
			return n
		},
		List: func(int) []bool { return list },
	}
}

func TestTracePinnedPl0047Trades(t *testing.T) {
	for i, rec := range loadPl0047(t) {
		r, err := rng.NewReplay(rec.in.Rand)
		if err != nil {
			t.Fatalf("record %d: %v", i, err)
		}
		lg := rec.league(t)
		got := makeTrades(*rec.in.Attempts, lg, r)

		want := rec.wantRolls(t)
		for k := 0; k < len(got.Rolls) && k < len(want); k++ {
			if got.Rolls[k] != want[k] {
				t.Fatalf("record %d roll %d: got %+v, want %+v", i, k, got.Rolls[k], want[k])
			}
		}
		if len(got.Rolls) != len(want) {
			t.Errorf("record %d: %d rolls, want %d", i, len(got.Rolls), len(want))
		}
		if n := len(r.Draws()); n != len(rec.in.Rand) {
			t.Errorf("record %d: %d draws, want %d", i, n, len(rec.in.Rand))
		}
		if got.FirstTeam != *rec.out.TeamA || got.SecondTeam != *rec.out.TeamB {
			t.Errorf("record %d: teams %d and %d, want %d and %d",
				i, got.FirstTeam, got.SecondTeam, *rec.out.TeamA, *rec.out.TeamB)
		}
		if got.FirstFlag != (*rec.out.F5 == 1) || got.SecondFlag != (*rec.out.F6 == 1) {
			t.Errorf("record %d: flags %v and %v, want %d and %d",
				i, got.FirstFlag, got.SecondFlag, *rec.out.F5, *rec.out.F6)
		}
		if !reflect.DeepEqual(lg.Flags, rec.out.Flags) {
			t.Errorf("record %d: team flags after %v, want %v", i, lg.Flags, rec.out.Flags)
		}
	}
}

// TestTracePinnedPl0047LivePass runs the exported pass the week replay calls on
// a league whose every team has 12 players. It must take every captured draw.
func TestTracePinnedPl0047LivePass(t *testing.T) {
	var players []bundle.Player
	for team := range tradeTeams {
		for slot := 1; slot <= 12; slot++ {
			players = append(players, bundle.Player{
				Name: "player", Ordinal: team*tradeRosterSlots + slot, RealLifeMIN: 1000, DCCanPlayInGame: 1,
			})
		}
	}
	for i, rec := range loadPl0047(t) {
		if *rec.in.Attempts != tradeTries || *rec.in.Teams != tradeTeams {
			t.Fatalf("record %d: %d tries over %d teams, the live pass runs %d over %d",
				i, *rec.in.Attempts, *rec.in.Teams, tradeTries, tradeTeams)
		}
		r, err := rng.NewReplay(rec.in.Rand)
		if err != nil {
			t.Fatalf("record %d: %v", i, err)
		}
		TradePass(players, 1, r)
		if n := len(r.Draws()); n != len(rec.in.Rand) {
			t.Errorf("record %d: %d draws, want %d", i, n, len(rec.in.Rand))
		}
	}
}

func TestTradeListsFollowRecordOrder(t *testing.T) {
	ok := func(ordinal int) bundle.Player {
		return bundle.Player{Name: "player", Ordinal: ordinal, RealLifeMIN: 1, DCCanPlayInGame: 1}
	}
	hurt := func(ordinal, games int) bundle.Player {
		p := ok(ordinal)
		p.InjuryGames = games
		return p
	}
	blank, rookie, inactive, unsigned := ok(31), ok(34), ok(35), ok(tradeTeams*tradeRosterSlots+1)
	blank.Name = ""
	rookie.RealLifeMIN = 0
	inactive.DCCanPlayInGame = 0
	players := []bundle.Player{ok(36), hurt(33, 3), hurt(32, 2), blank, rookie, inactive, unsigned, ok(30), ok(0)}
	for slot := 61; slot <= 80; slot++ {
		players = append(players, ok(slot))
	}
	got := tradeLists(players, 2)
	want := map[int][]bool{
		1: {true},
		2: {true, false, true},
		3: {true, true, true, true, true, true, true, true, true, true, true, true, true, true, true},
	}
	if !reflect.DeepEqual(got, want) {
		t.Errorf("lists = %v, want %v", got, want)
	}
}

func TestMakeTradesSkipsPlayersOnAShortList(t *testing.T) {
	for _, size := range []int{0, tradeMinList - 1} {
		res := makeTrades(5, tradeLeague{
			Teams: tradeTeams,
			Flags: make([]int, tradeTeams),
			Picks: func(int) int { return 1 },
			List:  func(int) []bool { return make([]bool, size) },
		}, rng.New(1))
		for _, roll := range res.Rolls {
			if roll.Step == tradeFirstSlot || roll.Step == tradeSecondSlot {
				t.Errorf("size %d: rolled for a player", size)
			}
		}
	}
}

func TestPickTradePlayersStopsWhenNobodyIsLeft(t *testing.T) {
	list := []bool{false, true, false, true}
	next, rolls := 0, 0
	pickTradePlayers(4, list, func() int {
		rolls++
		next = next%tradeSlots + 1
		return next
	})
	if rolls != 4 {
		t.Errorf("%d rolls, want 4: the second open player is in slot 4", rolls)
	}
}
