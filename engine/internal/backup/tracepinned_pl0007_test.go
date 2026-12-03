package backup

import (
	"encoding/json"
	"fmt"
	"math"
	"sort"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// pl0007Player is one player record in a capture input. f maps a record
// offset key ("i14" is the int at +0x14) to its value.
type pl0007Player struct {
	PID int                `json:"pid"`
	F   map[string]float64 `json:"f"`
}

type pl0007Team struct {
	Team    int            `json:"team"`
	Players []pl0007Player `json:"players"`
}

// pl0007League is the engine-object state the first pass reads: the league
// PF/48, TOV/48 and FTA/48 doubles, the league 2PA/48 baseline, the season
// length, the game type and the engine mode field.
type pl0007League struct {
	PF48       float64 `json:"pf48"`
	TOV48      float64 `json:"tov48"`
	FTA48      float64 `json:"fta48"`
	Baseline   float64 `json:"baseline"`
	SeasonLen  int     `json:"season_len"`
	GameType   int     `json:"game_type"`
	EnergyMode int     `json:"energy_mode"`
}

// pl0007In is one capture input: the stack arguments, the raw draws logged
// over the call, the league state and the two teams' player records.
type pl0007In struct {
	Args   []int        `json:"args"`
	Rand   []int        `json:"rand"`
	League pl0007League `json:"league"`
	Teams  []pl0007Team `json:"teams"`
}

// pl0007OutPlayer is one player in a capture output. c maps "d" plus a record
// offset to the 8 bytes there, read as a double. A key that covers two int32
// fields carries them packed: the low word is the field at the key's offset.
// x holds six fields read one by one at their own width.
type pl0007OutPlayer struct {
	PID int                `json:"pid"`
	C   map[string]float64 `json:"c"`
	X   map[string]float64 `json:"x"`
}

type pl0007ReadError struct {
	At  string `json:"at"`
	Msg string `json:"msg"`
}

type pl0007Out struct {
	Ret        *int              `json:"ret"`
	LeagueExit *pl0007League     `json:"league_exit"`
	Players    []pl0007OutPlayer `json:"players"`
	PlayersT2  []pl0007OutPlayer `json:"players_t2"`
	ReadErrors []pl0007ReadError `json:"read_errors"`
}

// pl0007OutKeys lists every top-level output key. The test checks the pinned
// ones and gives the reason for the rest, so a new capture key fails the test
// until someone accounts for it.
var pl0007OutKeys = map[string]string{
	"players":     "pinned per player",
	"players_t2":  "pinned per player",
	"league_exit": "pinned: the routine leaves the league state as it found it",
	"read_errors": "checked: only the team2 read may fail",
	"ret":         "unpinned: the port returns nothing",
	"team1":       "unpinned: the team-rate second pass is not ported, and the block reads all zero in 6 of 7 records",
	"team2":       "unpinned: the team-rate second pass is not ported, and the hook fails to read it in 5 of 7 records",
}

// pl0007Unpinned lists every player output half the capture cannot pin, with
// the reason. The pl-0007 note in engine/docs/jsb-trace-capture.md carries the
// same list. A key ending in ".hi" is the high int32 of a packed pair.
var pl0007Unpinned = map[string]string{
	"dd40":    "carried from the earlier record; the capture input holds no prior block",
	"dd48":    "carried from the earlier record; the capture input holds no prior block",
	"dd50":    "carried from the earlier record; the capture input holds no prior block",
	"dd58":    "needs dc_minutes (+0xD3C) and the two coach-name strings; the capture input holds neither",
	"dd68.hi": "carried from the earlier record; the capture input holds no prior block",
	"dd80.hi": "carried from the earlier record; the capture input holds no prior block",
	"dd98":    "written by the second pass, which is not ported",
	"dde0":    "shrunk by the second pass, which is not ported",
}

func pl0007Line(f map[string]float64) (seasonLine, error) {
	keys := []string{"i14", "i18", "i144", "i148", "i14c", "i150", "i154", "i158", "i15c", "i160", "i164", "i168", "i16c", "i170", "i174", "i178", "i17c"}
	v := make([]int, len(keys))
	for i, k := range keys {
		x, ok := f[k]
		if !ok {
			return seasonLine{}, fmt.Errorf("player record lacks %s; port blocked", k)
		}
		v[i] = int(x)
	}
	return seasonLine{
		Confidence: v[0], Conditioning: v[1], GP: v[2], MIN: v[3],
		FGM: v[4], FGA: v[5], FTM: v[6], FTA: v[7], TGM: v[8], TGA: v[9],
		ORB: v[10], REB: v[11], AST: v[12], STL: v[13], TOV: v[14], BLK: v[15], PF: v[16],
	}, nil
}

// pl0007CompositeLeague maps the captured league state onto the port's input.
// The engine mode field equal to 2 narrows the +0xDF8 code to [2, 5].
func pl0007CompositeLeague(l pl0007League) compositeLeague {
	return compositeLeague{
		Foul:              leagueFoulTable{PF48: l.PF48, TOV48: l.TOV48, FTA48: l.FTA48},
		SeasonGames:       l.SeasonLen,
		DF8ClampTwoToFive: l.EnergyMode == 2,
	}
}

// pl0007Pinned returns the port's value for every output half the capture
// pins, as raw bits keyed like pl0007Unpinned.
func pl0007Pinned(c seasonComposites) map[string]uint64 {
	f := math.Float64bits
	i := func(v int32) uint64 { return uint64(uint32(v)) }
	return map[string]uint64{
		"dd60.lo": i(c.D60),
		"dd60.hi": i(c.D64),
		"dd68.lo": i(c.D68),
		"dd70":    f(c.D70),
		"dd78":    f(c.D78),
		"dd80.lo": i(c.D80),
		"dd88":    f(c.D88),
		"dd90":    f(c.D90),
		"dda0":    f(c.DA0),
		"dda8":    f(c.DA8),
		"ddb0":    f(c.DB0),
		"ddb8":    f(c.DB8),
		"ddc0":    f(c.DC0),
		"ddc8":    f(c.DC8),
		"ddd0":    f(c.DD0),
		"ddd8":    f(c.DD8),
		"dde8":    f(c.DE8),
		"ddf0":    f(c.DF0),
		"ddf8.lo": i(c.DF8),
		"ddf8.hi": i(c.DFC),
		"de00":    f(c.E00),
		"de08":    f(c.E08),
		"de10":    f(c.E10),
		"de18":    f(c.E18),
		"de20":    f(c.E20),
	}
}

// pl0007PinnedX returns the port's value for each field of the x block. The
// int fields compare as their int value, the doubles bit for bit.
func pl0007PinnedX(c seasonComposites) map[string]uint64 {
	f := math.Float64bits
	i := func(v int32) uint64 { return math.Float64bits(float64(v)) }
	return map[string]uint64{
		"d60": i(c.D60), "d64": i(c.D64), "d68": i(c.D68),
		"d70": f(c.D70), "d78": f(c.D78), "d90": f(c.D90),
	}
}

// pl0007Halves splits each captured key into the halves the test compares:
// the four packed int pairs into .lo and .hi, every other key whole.
func pl0007Halves(c map[string]float64) map[string]uint64 {
	out := make(map[string]uint64, len(c)+4)
	for k, v := range c {
		b := math.Float64bits(v)
		switch k {
		case "dd60", "dd68", "dd80", "ddf8":
			out[k+".lo"] = b & 0xffffffff
			out[k+".hi"] = b >> 32
		default:
			out[k] = b
		}
	}
	return out
}

func pl0007Bits(c map[string]float64) map[string]uint64 {
	out := make(map[string]uint64, len(c))
	for k, v := range c {
		out[k] = math.Float64bits(v)
	}
	return out
}

// pl0007Compare checks want against got key by key. A key in want that got
// lacks must sit in unpinned; a key in got that want lacks fails. It returns
// the number of values compared.
func pl0007Compare(t *testing.T, where string, got, want map[string]uint64, unpinned map[string]string) int {
	t.Helper()
	keys := make([]string, 0, len(want))
	for k := range want {
		keys = append(keys, k)
	}
	sort.Strings(keys)
	n := 0
	for _, k := range keys {
		g, isPinned := got[k]
		if !isPinned {
			if _, known := unpinned[k]; !known {
				t.Fatalf("%s: out key %s is neither pinned nor listed as unpinned", where, k)
			}
			continue
		}
		if g != want[k] {
			t.Fatalf("%s: %s bits %#x, capture %#x", where, k, g, want[k])
		}
		n++
	}
	for k := range got {
		if _, ok := want[k]; !ok {
			t.Fatalf("%s: capture out lacks pinned key %s; port blocked", where, k)
		}
	}
	return n
}

// TestTracePinnedPl0007SeasonComposites replays every capture record through
// seasonCompositesFor, the first-pass port of FUN_004cfa50, and asserts bit
// equality on every output field the capture input determines, for both
// teams' players. The league state in the input feeds the foul-drawing rate,
// the D90 and D78 composites built on it, the 2pt base at +0xD64 and the
// +0xDF8 code. Every other output half must sit in pl0007Unpinned with its
// reason, and every top-level output key in pl0007OutKeys.
//
// FUN_004cfa50 calls no rand wrapper. The test still replays the captured
// draws and asserts the port consumes none of them.
func TestTracePinnedPl0007SeasonComposites(t *testing.T) {
	c := jsbtrace.MustLoad(t, "pl-0007.jsonl")
	if len(c.Records) == 0 {
		t.Fatal("capture holds no records")
	}
	pinned := 0
	for ri, rec := range c.Records {
		var in pl0007In
		var out pl0007Out
		var keys map[string]json.RawMessage
		if err := json.Unmarshal(rec.In, &in); err != nil {
			t.Fatalf("record %d: decode in: %v", ri, err)
		}
		if err := json.Unmarshal(rec.Out, &out); err != nil {
			t.Fatalf("record %d: decode out: %v", ri, err)
		}
		if err := json.Unmarshal(rec.Out, &keys); err != nil {
			t.Fatalf("record %d: decode out keys: %v", ri, err)
		}
		for k := range keys {
			if _, ok := pl0007OutKeys[k]; !ok {
				t.Fatalf("record %d: out key %s is not accounted for", ri, k)
			}
		}
		for _, e := range out.ReadErrors {
			if e.At != "team2" {
				t.Fatalf("record %d: read error at %s: %s", ri, e.At, e.Msg)
			}
		}
		if _, ok := keys["team2"]; !ok && len(out.ReadErrors) == 0 {
			t.Fatalf("record %d: out lacks team2 with no read error", ri)
		}
		if out.LeagueExit == nil || *out.LeagueExit != in.League {
			t.Fatalf("record %d: league_exit %+v, in league %+v", ri, out.LeagueExit, in.League)
		}
		pinned += 7
		if len(in.Teams) != 2 {
			t.Fatalf("record %d: capture in carries %d teams, want 2", ri, len(in.Teams))
		}
		r, err := rng.NewReplay(in.Rand)
		if err != nil {
			t.Fatalf("record %d: replay: %v", ri, err)
		}
		lg := pl0007CompositeLeague(in.League)

		for ti, outPlayers := range [][]pl0007OutPlayer{out.Players, out.PlayersT2} {
			tm := in.Teams[ti]
			if len(outPlayers) == 0 || len(outPlayers) != len(tm.Players) {
				t.Fatalf("record %d team %d: %d out players for %d in players; port blocked", ri, tm.Team, len(outPlayers), len(tm.Players))
			}
			lines := map[int]seasonLine{}
			for _, p := range tm.Players {
				l, err := pl0007Line(p.F)
				if err != nil {
					t.Fatalf("record %d pid %d: %v", ri, p.PID, err)
				}
				lines[p.PID] = l
			}
			for _, op := range outPlayers {
				l, ok := lines[op.PID]
				if !ok {
					t.Fatalf("record %d team %d: out pid %d has no input record", ri, tm.Team, op.PID)
				}
				got := seasonCompositesFor(seasonComposites{}, l, lg)
				where := fmt.Sprintf("record %d team %d pid %d", ri, tm.Team, op.PID)
				pinned += pl0007Compare(t, where, pl0007Pinned(got), pl0007Halves(op.C), pl0007Unpinned)
				pinned += pl0007Compare(t, where+" x", pl0007PinnedX(got), pl0007Bits(op.X), nil)
			}
		}
		if d := r.Draws(); len(d) != 0 {
			t.Fatalf("record %d: port took %d draws, want 0", ri, len(d))
		}
	}
	t.Logf("pinned %d field values over %d capture records", pinned, len(c.Records))
}

// TestTracePinnedPl0007BundleTwoPtBase pins the live bundle path: twoPtBase
// builds each player's D64 from a .plr record and the league per-48 table the
// bundle carries. The test fills both from the capture input and checks every
// player's D64 against the captured +0xD64, so the value the sim reads at
// shot time (sim.computeD64Base) is JSB's.
func TestTracePinnedPl0007BundleTwoPtBase(t *testing.T) {
	c := jsbtrace.MustLoad(t, "pl-0007.jsonl")
	n := 0
	for ri, rec := range c.Records {
		var in pl0007In
		var out pl0007Out
		if err := json.Unmarshal(rec.In, &in); err != nil {
			t.Fatalf("record %d: decode in: %v", ri, err)
		}
		if err := json.Unmarshal(rec.Out, &out); err != nil {
			t.Fatalf("record %d: decode out: %v", ri, err)
		}
		lr := &bundle.LeagueRate48{PF: in.League.PF48, TOV: in.League.TOV48, FTA: in.League.FTA48}
		recs := map[int]PlrPlayer{}
		for _, tm := range in.Teams {
			for _, p := range tm.Players {
				l, err := pl0007Line(p.F)
				if err != nil {
					t.Fatalf("record %d pid %d: %v", ri, p.PID, err)
				}
				recs[p.PID] = PlrPlayer{
					PID: p.PID, Confidence: l.Confidence, Conditioning: l.Conditioning,
					RealLifeGP: l.GP, RealLifeMIN: l.MIN,
					RealLifeFGM: l.FGM, RealLifeFGA: l.FGA, RealLifeFTM: l.FTM, RealLifeFTA: l.FTA,
					RealLife3GM: l.TGM, RealLife3GA: l.TGA, RealLifeORB: l.ORB, RealLifeREB: l.REB,
					RealLifeAST: l.AST, RealLifeSTL: l.STL, RealLifeTVR: l.TOV, RealLifeBLK: l.BLK, RealLifePF: l.PF,
				}
			}
		}
		for _, op := range append(append([]pl0007OutPlayer{}, out.Players...), out.PlayersT2...) {
			p, ok := recs[op.PID]
			if !ok {
				t.Fatalf("record %d: out pid %d has no input record", ri, op.PID)
			}
			want := int(int32(math.Float64bits(op.C["dd60"]) >> 32))
			if got := twoPtBase(p, lr); got != want {
				t.Fatalf("record %d pid %d: twoPtBase %d, capture D64 %d", ri, op.PID, got, want)
			}
			n++
		}
	}
	if n == 0 {
		t.Fatal("capture holds no players")
	}
	if got := twoPtBase(PlrPlayer{RealLifeMIN: 100, RealLifeFGA: 50, RealLifeFGM: 25}, nil); got != 0 {
		t.Fatalf("twoPtBase with no league table = %d, want 0", got)
	}
	t.Logf("checked D64 for %d players", n)
}
