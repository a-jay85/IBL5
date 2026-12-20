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
// offset key ("i14" is the int at +0x14) to its value. pre holds the record's
// int32 words from +0xD3C up to +0xE28 as the routine finds them.
type pl0007Player struct {
	PID int                `json:"pid"`
	F   map[string]float64 `json:"f"`
	Pre struct {
		W []int64 `json:"w"`
	} `json:"pre"`
}

// pl0007PreBase is the record offset of the first word in a player's pre block,
// and pl0007PreWords the number of words it holds.
const (
	pl0007PreBase  = 0xd3c
	pl0007PreWords = (0xe28 - pl0007PreBase) / 4
)

// pl0007PreWord returns the int32 word at record offset off from a pre block.
func pl0007PreWord(w []int64, off int) uint32 {
	return uint32(int32(w[(off-pl0007PreBase)/4]))
}

// pl0007PreDouble returns the double at record offset off from a pre block:
// the word at off is the low half.
func pl0007PreDouble(w []int64, off int) float64 {
	return math.Float64frombits(uint64(pl0007PreWord(w, off)) | uint64(pl0007PreWord(w, off+4))<<32)
}

// pl0007Prev builds the block already on the record from its pre words. The
// port starts from it, as the routine starts its stack copy from the record.
func pl0007Prev(w []int64) (seasonComposites, error) {
	if len(w) != pl0007PreWords {
		return seasonComposites{}, fmt.Errorf("pre block holds %d words, want %d; port blocked", len(w), pl0007PreWords)
	}
	i := func(off int) int32 { return int32(pl0007PreWord(w, off)) }
	d := func(off int) float64 { return pl0007PreDouble(w, off) }
	return seasonComposites{
		D60: i(0xd60), D64: i(0xd64), D68: i(0xd68), D80: i(0xd80),
		D70: d(0xd70), D78: d(0xd78), D88: d(0xd88), D90: d(0xd90),
		DA0: d(0xda0), DA8: d(0xda8), DB0: d(0xdb0), DB8: d(0xdb8),
		DC0: d(0xdc0), DC8: d(0xdc8), DD0: d(0xdd0), DD8: d(0xdd8),
		DE0: d(0xde0), DE8: d(0xde8), DF0: d(0xdf0),
		DF8: i(0xdf8), DFC: i(0xdfc),
		E00: d(0xe00), E08: d(0xe08), E10: d(0xe10), E18: d(0xe18), E20: d(0xe20),
	}, nil
}

// pl0007Carried returns the output halves the first pass never writes, read
// from the pre block. The test checks that the routine leaves each one as it
// found it.
func pl0007Carried(w []int64) map[string]uint64 {
	f := func(off int) uint64 { return math.Float64bits(pl0007PreDouble(w, off)) }
	i := func(off int) uint64 { return uint64(pl0007PreWord(w, off)) }
	return map[string]uint64{
		"dd40":    f(0xd40),
		"dd48":    f(0xd48),
		"dd50":    f(0xd50),
		"dd68.hi": i(0xd6c),
		"dd80.hi": i(0xd84),
	}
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
	Args      []int           `json:"args"`
	Rand      []int           `json:"rand"`
	League    pl0007League    `json:"league"`
	Teams     []pl0007Team    `json:"teams"`
	TovShrink pl0007TovShrink `json:"tov_shrink"`
}

// pl0007TovShrink is the hook's read of ten players at call time, five per
// side: each one's PID, its +0x1E8 rating as "min", and seven composites.
type pl0007TovShrink struct {
	Sides []struct {
		Side    int                  `json:"side"`
		Players []map[string]float64 `json:"players"`
	} `json:"sides"`
}

// pl0007CheckTovShrink checks that tov_shrink can pin nothing. Its players are
// the on-court players of a live game, and none of them sits on either roster
// the routine rebuilds, so the routine never writes their composites. Every
// composite it logs is 0. A later capture that logs a rostered player, or a
// set composite, fails here, so someone wires it into the pins.
func pl0007CheckTovShrink(t *testing.T, ri int, in pl0007In) {
	t.Helper()
	rostered := map[int]bool{}
	for _, tm := range in.Teams {
		for _, p := range tm.Players {
			rostered[p.PID] = true
		}
	}
	if len(in.TovShrink.Sides) != 2 {
		t.Fatalf("record %d: tov_shrink holds %d sides, want 2", ri, len(in.TovShrink.Sides))
	}
	for _, side := range in.TovShrink.Sides {
		for _, p := range side.Players {
			pid := int(p["pid"])
			if rostered[pid] {
				t.Fatalf("record %d: tov_shrink pid %d sits on a rebuilt roster; pin it", ri, pid)
			}
			for _, k := range []string{"d70", "d78", "d88", "d90", "db0", "db8", "de0"} {
				v, ok := p[k]
				if !ok || v != 0 {
					t.Fatalf("record %d: tov_shrink pid %d %s = %v (logged %v), want a logged 0", ri, pid, k, v, ok)
				}
			}
		}
	}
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
	Ret        *int               `json:"ret"`
	Team1      map[string]float64 `json:"team1"`
	Team2      map[string]float64 `json:"team2"`
	LeagueExit *pl0007League      `json:"league_exit"`
	Players    []pl0007OutPlayer  `json:"players"`
	PlayersT2  []pl0007OutPlayer  `json:"players_t2"`
	ReadErrors []pl0007ReadError  `json:"read_errors"`
}

// pl0007OutKeys lists every top-level output key. The test checks the pinned
// ones and gives the reason for the rest, so a new capture key fails the test
// until someone accounts for it.
var pl0007OutKeys = map[string]string{
	"players":     "pinned per player",
	"players_t2":  "pinned per player",
	"league_exit": "pinned: the routine leaves the league state as it found it",
	"read_errors": "checked: only the team1 and team2 reads may fail, and each failed read leaves its block out",
	"ret":         "unpinned: the port returns nothing",
	"team1":       "pinned when the hook could read it: equals the second side's team block built from the summed roster lines",
	"team2":       "never read yet: the test fails if one appears, since its side is unknown",
	"ladder":      "pinned in package sim by TestTracePinnedPl0007Ladder: buildSubLadder reproduces every entry",
}

// pl0007TeamUnpinned lists the team-block halves the routine never writes, with
// the reason. The capture logs no team block from before the call, so their
// carried values cannot be checked.
var pl0007TeamUnpinned = map[string]string{
	"dd78":    "the routine writes no D78 on the team block",
	"dd80.hi": "the high int32 of the packed pair is no team field the routine writes",
	"dd90":    "the routine writes no D90 on the team block",
	"dd98":    "the routine writes no D98 on the team block",
	"ddb0":    "the routine writes no DB0 on the team block",
	"dde0":    "the routine writes no DE0 on the team block",
	"ddf8.lo": "the routine writes no +0xDF8 code on the team block",
	"ddf8.hi": "the routine writes no +0xDFC energy on the team block",
}

// pl0007TeamPinned returns the port's value for every team-block half the
// routine writes and the capture logs, as raw bits.
func pl0007TeamPinned(t teamComposites) map[string]uint64 {
	f := math.Float64bits
	return map[string]uint64{
		"dd70":    f(t.D70),
		"dd80.lo": uint64(uint32(t.D80)),
		"dd88":    f(t.D88),
		"dda0":    f(t.DA0),
		"dda8":    f(t.DA8),
		"ddb8":    f(t.DB8),
		"ddc0":    f(t.DC0),
		"ddc8":    f(t.DC8),
		"ddd0":    f(t.DD0),
		"ddd8":    f(t.DD8),
		"dde8":    f(t.DE8),
		"ddf0":    f(t.DF0),
	}
}

// pl0007Unpinned lists every player output half the capture cannot pin, with
// the reason. The pl-0007 note in engine/docs/jsb-trace-capture.md carries the
// same list. A key ending in ".hi" is the high int32 of a packed pair.
var pl0007Unpinned = map[string]string{
	"dd58": "needs the two coach-name strings, which the capture lacks; dc_minutes is in the pre block, but every captured player has conditioning 100, so the capture cannot tell the CPU-team branch from the other",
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
		"dd98":    f(c.D98),
		"dda0":    f(c.DA0),
		"dda8":    f(c.DA8),
		"ddb0":    f(c.DB0),
		"ddb8":    f(c.DB8),
		"ddc0":    f(c.DC0),
		"ddc8":    f(c.DC8),
		"ddd0":    f(c.DD0),
		"ddd8":    f(c.DD8),
		"dde0":    f(c.DE0),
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
// +0xDF8 code. Each player's pre block (+0xD3C up to +0xE28 as the routine
// finds it) is the port's prev input, so the fields the routine leaves alone
// (+0xD40, +0xD48, +0xD50, +0xD6C, +0xD84) are pinned to their carried value.
// Every other output half must sit in pl0007Unpinned with its reason, and
// every top-level output key in pl0007OutKeys.
//
// FUN_004cfa50 calls no rand wrapper. The capture logs the draws that sit
// around the call. The test replays them and asserts the port consumes none.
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
		failed := map[string]bool{}
		for _, e := range out.ReadErrors {
			if e.At != "team1" && e.At != "team2" {
				t.Fatalf("record %d: read error at %s: %s", ri, e.At, e.Msg)
			}
			failed[e.At] = true
		}
		for _, blk := range []string{"team1", "team2"} {
			if _, ok := keys[blk]; ok == failed[blk] {
				t.Fatalf("record %d: %s present=%v, read failed=%v", ri, blk, ok, failed[blk])
			}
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
		pl0007CheckTovShrink(t, ri, in)

		for ti, outPlayers := range [][]pl0007OutPlayer{out.Players, out.PlayersT2} {
			tm := in.Teams[ti]
			if len(outPlayers) == 0 || len(outPlayers) != len(tm.Players) {
				t.Fatalf("record %d team %d: %d out players for %d in players; port blocked", ri, tm.Team, len(outPlayers), len(tm.Players))
			}
			lines := map[int]seasonLine{}
			pres := map[int][]int64{}
			transOff := map[int]int{}
			roster := make([]seasonLine, 0, len(tm.Players))
			for _, p := range tm.Players {
				l, err := pl0007Line(p.F)
				if err != nil {
					t.Fatalf("record %d pid %d: %v", ri, p.PID, err)
				}
				to, ok := p.F["i1e8"]
				if !ok {
					t.Fatalf("record %d pid %d: player record lacks i1e8; port blocked", ri, p.PID)
				}
				lines[p.PID] = l
				pres[p.PID] = p.Pre.W
				transOff[p.PID] = int(to)
				roster = append(roster, l)
			}
			team := teamCompositesFor(roster, lg)
			// The hook reads the team block through a pointer it derives from
			// the team index, and that read mostly faults. The one team1 block
			// it did read equals the second side's summed roster bit for bit,
			// so team1 pins side 2. No team2 block has been read yet, so its
			// side is unknown and the test refuses one.
			if out.Team2 != nil {
				t.Fatalf("record %d: capture carries a team2 block; map it to a side before pinning", ri)
			}
			if blk := []map[string]float64{nil, out.Team1}[ti]; blk != nil {
				where := fmt.Sprintf("record %d team block %d", ri, tm.Team)
				pinned += pl0007Compare(t, where, pl0007TeamPinned(team), pl0007Halves(blk), pl0007TeamUnpinned)
			}
			for _, op := range outPlayers {
				l, ok := lines[op.PID]
				if !ok {
					t.Fatalf("record %d team %d: out pid %d has no input record", ri, tm.Team, op.PID)
				}
				prev, err := pl0007Prev(pres[op.PID])
				if err != nil {
					t.Fatalf("record %d pid %d: %v", ri, op.PID, err)
				}
				got := usageShrink(seasonCompositesFor(prev, l, lg), transOff[op.PID], team)
				gotHalves := pl0007Pinned(got)
				for k, v := range pl0007Carried(pres[op.PID]) {
					gotHalves[k] = v
				}
				where := fmt.Sprintf("record %d team %d pid %d", ri, tm.Team, op.PID)
				pinned += pl0007Compare(t, where, gotHalves, pl0007Halves(op.C), pl0007Unpinned)
				pinned += pl0007Compare(t, where+" x", pl0007PinnedX(got), pl0007Bits(op.X), nil)
			}
		}
		if d := r.Draws(); len(d) != 0 {
			t.Fatalf("record %d: port took %d draws, want 0", ri, len(d))
		}
	}
	t.Logf("pinned %d field values over %d capture records", pinned, len(c.Records))
}

// TestTracePinnedPl0007BundleTwoPtBase pins the live bundle path: firstPass
// builds each player's D64 from a .plr record and the league per-48 table the
// bundle carries. The test fills both from the capture input and checks every
// player's D64 against the captured +0xD64, so the value the sim reads at
// shot time (sim.computeD64Base) is JSB's. It also checks the +0xD70, +0xDB8,
// +0xD78 and +0xD90 composites firstPass hands to the bundle.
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
		recs := pl0007PlrRecords(t, ri, in)
		for _, op := range append(append([]pl0007OutPlayer{}, out.Players...), out.PlayersT2...) {
			p, ok := recs[op.PID]
			if !ok {
				t.Fatalf("record %d: out pid %d has no input record", ri, op.PID)
			}
			want := int(int32(math.Float64bits(op.C["dd60"]) >> 32))
			cp, ok := firstPass(p, lr, in.League.SeasonLen)
			if !ok {
				t.Fatalf("record %d pid %d: firstPass ok = false", ri, op.PID)
			}
			if got := int(cp.D64); got != want {
				t.Fatalf("record %d pid %d: D64 %d, capture D64 %d", ri, op.PID, got, want)
			}
			// The composites ToBundle copies onto the bundle player (bundle.Player
			// D70/DB8/D78/D90) must be JSB's bit for bit too.
			for _, f := range []struct {
				key string
				got float64
			}{{"dd70", cp.D70}, {"ddb8", cp.DB8}, {"dd78", cp.D78}, {"dd90", cp.D90}} {
				if want := op.C[f.key]; math.Float64bits(f.got) != math.Float64bits(want) {
					t.Fatalf("record %d pid %d: firstPass %s = %.17g, capture %.17g", ri, op.PID, f.key, f.got, want)
				}
			}
			n++
		}
	}
	if n == 0 {
		t.Fatal("capture holds no players")
	}
	if c, ok := firstPass(PlrPlayer{RealLifeMIN: 100, RealLifeFGA: 50, RealLifeFGM: 25}, nil, 80); ok || c.D64 != 0 {
		t.Fatalf("firstPass with no league table: ok %v, D64 %v, want false and 0", ok, c.D64)
	}
	t.Logf("checked D64 for %d players", n)
}

// pl0007PlrRecords builds the .plr record of every input player of one capture
// record, keyed by pid, from the season line the capture carries.
func pl0007PlrRecords(t *testing.T, ri int, in pl0007In) map[int]PlrPlayer {
	t.Helper()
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
	return recs
}

// TestTracePinnedPl0007BundleShotBases pins the make rates the shot values
// read off the bundle player. toBundlePlayer sets raw D60 and D80 from the
// season line; applyFirstPass must replace them with the block's projected
// +0xD60 and +0xD80, and set +0xD64 and +0xD68. The test runs that bundle path for every
// captured player and checks all four against the capture.
func TestTracePinnedPl0007BundleShotBases(t *testing.T) {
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
		recs := pl0007PlrRecords(t, ri, in)
		for _, op := range append(append([]pl0007OutPlayer{}, out.Players...), out.PlayersT2...) {
			p, ok := recs[op.PID]
			if !ok {
				t.Fatalf("record %d: out pid %d has no input record", ri, op.PID)
			}
			bp := toBundlePlayer(p, PlbSlot{}, 0, nonMatchedLeagueParams{})
			cp, ok := firstPass(p, lr, in.League.SeasonLen)
			if !ok {
				t.Fatalf("record %d pid %d: firstPass ok = false", ri, op.PID)
			}
			applyFirstPass(&bp, cp)
			d60 := math.Float64bits(op.C["dd60"])
			d68, ok := op.C["dd68"]
			if !ok {
				t.Fatalf("record %d pid %d: capture holds no dd68", ri, op.PID)
			}
			d80 := math.Float64bits(op.C["dd80"])
			for _, f := range []struct {
				name      string
				got, want int
			}{
				{"D60", bp.D60, int(int32(uint32(d60)))},
				{"D64", bp.D64, int(int32(d60 >> 32))},
				{"D68", bp.D68, int(int32(uint32(math.Float64bits(d68))))},
				{"D80", bp.D80, int(int32(uint32(d80)))},
			} {
				if f.got != f.want {
					t.Fatalf("record %d pid %d: bundle %s %d, capture %d", ri, op.PID, f.name, f.got, f.want)
				}
			}
			n++
		}
	}
	if n == 0 {
		t.Fatal("capture holds no players")
	}
	t.Logf("checked D60, D64, D68 and D80 for %d players", n)
}
