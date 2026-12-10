package sim

import (
	"encoding/json"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// pl0011LineupPlayer is one on-court player as the capture saw it. Side 1 and
// side 2 each list five players, in slot order (k = slot − 1).
type pl0011LineupPlayer struct {
	Side int     `json:"side"`
	K    int     `json:"k"`
	PID  int     `json:"pid"`
	DE0  float64 `json:"de0"`
}

// pl0011NQDefender is one lineup entry the net-advantage routine walked.
type pl0011NQDefender struct {
	K    int     `json:"k"`
	PID  int     `json:"pid"`
	X350 float64 `json:"x350"`
	XDC8 float64 `json:"xdc8"`
}

// pl0011NQ holds the net-advantage routine's inputs: the ball handler's slot
// (mode), the pass slot (def_slot), the handler's energy and composite, the
// phase-4 term, the league AST/48 table by slot, and the lineup it walked.
type pl0011NQ struct {
	Mode       int                `json:"mode"`
	DefSlot    int                `json:"def_slot"`
	Side       int                `json:"side"`
	Handler24  int                `json:"handler_24"`
	Handler210 int                `json:"handler_210"`
	Eng33F0    float64            `json:"eng_33f0"`
	Eng6880    []float64          `json:"eng_6880"`
	Defenders  []pl0011NQDefender `json:"defenders"`
}

// pl0011Formula holds the selector's intermediate values for one record.
type pl0011Formula struct {
	W3          float64 `json:"w3"`
	W4          float64 `json:"w4"`
	Ratio       float64 `json:"ratio"`
	NetAdvQuart float64 `json:"net_adv_scaled"`
	SumD78      float64 `json:"sum_d78"`
	OffQ        float64 `json:"ret_4e3f80"`
	DefQ        float64 `json:"ret_4e3d90"`
	K68A8       float64 `json:"k_68a8"`
	K68D8       float64 `json:"k_68d8"`
}

// pl0011WeightsIn is the part of a pl-0011 record the w3/w4/net_adv rebuild reads.
type pl0011WeightsIn struct {
	Rand      []int                `json:"rand"`
	Band      []float64            `json:"band_weights"`
	ShotClock int                  `json:"shot_clock"`
	HCA       int                  `json:"hca"`
	NetAdv    float64              `json:"net_adv"`
	Eng33E4   int                  `json:"eng_33e4"`
	HandlerID int                  `json:"handler_pid"`
	Handler   map[string]float64   `json:"handler_fields"`
	Lineup    []pl0011LineupPlayer `json:"lineup_players"`
	Eng       map[string]float64   `json:"eng_fields"`
	NQ        pl0011NQ             `json:"nq_inputs"`
	Sums      struct {
		Sum3 float64 `json:"d90_db0_de0"`
		D78  float64 `json:"d78"`
	} `json:"sums"`
	Other struct {
		DF0 float64 `json:"df0"`
	} `json:"other_player"`
	Formula pl0011Formula `json:"formula"`
}

// TestTracePinnedPl0011Weights rebuilds the code-3 weight (w3), the code-4
// weight (w4) and the net advantage term by term from each record's captured
// inputs, and requires every value to equal the capture bit for bit:
//
//   - net_adv: matchupQualityParts over the captured lineup, pass slot, handler
//     composite and league AST/48 table.
//   - offQ: offQualityWithHCA over the handler side's five DE0 values.
//   - w3: bucket3E88 then bucket3Weight from the captured sums, including the
//     floor redraw when the raw weight is not positive.
//   - w4: foulBucketWeightDefQ fed the captured defQ, net_adv, hca and league
//     TOV/48, with the handler's live energy and DE0.
func TestTracePinnedPl0011Weights(t *testing.T) {
	c := jsbtrace.MustLoad(t, "pl-0011.jsonl")
	if len(c.Records) == 0 {
		t.Fatal("capture holds no records")
	}
	var homeSide, awaySide, w3Redraws int
	for i, rec := range c.Records {
		requireKeys(t, i, "in", rec.In, "hca", "net_adv", "eng_33e4", "handler_pid", "handler_fields",
			"lineup_players", "eng_fields", "nq_inputs", "sums", "other_player", "formula", "rand", "band_weights", "shot_clock")
		var in pl0011WeightsIn
		if err := json.Unmarshal(rec.In, &in); err != nil {
			t.Fatalf("record %d: decode in: %v", i, err)
		}
		f := in.Formula
		side := in.Eng33E4
		if side != 1 && side != 2 || in.NQ.Side != side {
			t.Fatalf("record %d: handler side %d, nq side %d", i, side, in.NQ.Side)
		}
		if in.HCA != 1 {
			t.Fatalf("record %d: hca flag %d; every capture record carries 1, half-court and fast break alike", i, in.HCA)
		}
		if side == 2 {
			homeSide++
		} else {
			awaySide++
		}
		// The signed per-team delta: side 2 takes +0.2, side 1 takes −0.2.
		hca := float64(side*2-3) * in.Eng["0x18b58"]
		energy := int(in.Handler["0x24"])

		// The league rates the selector reads equal the engine constants the
		// port uses: 5·STL48 is stealCapLeagueSTL48·5, and 5·TOV48 is k_68d8.
		stl := stealCapLeagueSTL48
		if in.Eng["0x68a8"] != stl || f.K68A8 != stl*defQualityCapTeamMult {
			t.Fatalf("record %d: league STL48 %v (×5 = %v), engine %v", i, in.Eng["0x68a8"], f.K68A8, stl)
		}
		tov48 := in.Eng["0x68d8"]
		if f.K68D8 != tov48*defQualityCapTeamMult {
			t.Fatalf("record %d: k_68d8 %v != 5·%v", i, f.K68D8, tov48)
		}

		// net_adv: the handler side's lineup in slot order, the pass slot, the
		// handler's composite (+0x210) and the league AST/48 table by slot.
		var leagueAST [6]float64
		if len(in.NQ.Eng6880) != 5 || len(in.NQ.Defenders) != 5 {
			t.Fatalf("record %d: eng_6880 has %d entries, lineup %d", i, len(in.NQ.Eng6880), len(in.NQ.Defenders))
		}
		copy(leagueAST[1:], in.NQ.Eng6880)
		nqLineup := make([]onCourt, 0, 5)
		for _, d := range in.NQ.Defenders {
			nqLineup = append(nqLineup, onCourt{
				Player: bundle.Player{PID: d.PID, NonMatchedTerm: d.X350, DefAST48: d.XDC8},
				slot:   d.K + 1,
			})
		}
		nqBH := onCourt{Player: bundle.Player{PID: in.HandlerID, FGP: in.NQ.Handler210}, slot: in.NQ.Mode, energy: in.NQ.Handler24}
		if _, _, got := matchupQualityParts(nqBH, in.NQ.DefSlot, nqLineup, leagueAST, in.NQ.Eng33F0); got != in.NetAdv {
			t.Fatalf("record %d: net_adv = %v, capture = %v", i, got, in.NetAdv)
		}
		if got := in.NetAdv * d90MakeShareQuarter; got != f.NetAdvQuart {
			t.Fatalf("record %d: net_adv·0.25 = %v, capture = %v", i, got, f.NetAdvQuart)
		}

		// offQ: the handler side's five DE0 values in slot order.
		var offense []onCourt
		var bh onCourt
		found := false
		for _, p := range in.Lineup {
			if p.Side != side {
				continue
			}
			if p.DE0 == 0 {
				t.Fatalf("record %d: pid %d has DE0 0; tovRate would fall back to the rating", i, p.PID)
			}
			oc := onCourt{Player: bundle.Player{PID: p.PID, DE0: p.DE0}, slot: p.K + 1}
			if p.PID == in.HandlerID {
				oc.energy = energy
				bh = oc
				found = true
			}
			offense = append(offense, oc)
		}
		if !found || len(offense) != 5 {
			t.Fatalf("record %d: handler found %v, offense %d players", i, found, len(offense))
		}
		if bh.DE0 != in.Handler["0xde0"] {
			t.Fatalf("record %d: handler DE0 %v, handler_fields %v", i, bh.DE0, in.Handler["0xde0"])
		}
		if got := offQualityWithHCA(offense, hca); got != f.OffQ {
			t.Fatalf("record %d: offQ = %v, capture = %v", i, got, f.OffQ)
		}
		if got := bucket3E88Initial(float64(energy)); got != f.Ratio {
			t.Fatalf("record %d: fatigue = %v, capture = %v", i, got, f.Ratio)
		}

		// The selector computes w3 first, then w4, and each may redraw once. The
		// stream's first draw belongs to the defensive lineup sum, so the
		// replay starts after it.
		if len(in.Rand) < 2 || len(in.Band) != 4 {
			t.Fatalf("record %d: %d draws, %d band weights", i, len(in.Rand), len(in.Band))
		}
		r, err := rng.NewReplay(in.Rand[1:])
		if err != nil {
			t.Fatalf("record %d: replay: %v", i, err)
		}

		// w3: the e88 chain from the captured sums, then the half-court hca and
		// the net-advantage quarter. formula.w3 is the value before the floor
		// redraw; a non-positive one must redraw to the band's code-3 weight.
		if in.Sums.D78 != f.SumD78 {
			t.Fatalf("record %d: sums.d78 %v, formula.sum_d78 %v", i, in.Sums.D78, f.SumD78)
		}
		b3 := bucket3Inputs{
			energy:     float64(energy),
			bhD78:      in.Handler["0xd78"],
			lineupD78:  in.Sums.D78,
			lineupSum3: in.Sums.Sum3,
			defDF0:     in.Other.DF0,
			league:     bucket3League{pf: in.Eng["0x6938"], tov: tov48, fta: in.Eng["0x6728"], fga: in.Eng["0x6668"]},
		}
		e88, ok := bucket3E88(b3)
		if !ok {
			t.Fatalf("record %d: bucket3E88 not defined (lineup D78 %v)", i, in.Sums.D78)
		}
		if got := float64(in.NetAdv*d90MakeShareQuarter) + (e88 + hca); got != f.W3 {
			t.Fatalf("record %d: raw w3 = %v, capture = %v", i, got, f.W3)
		}
		wantW3 := f.W3
		if f.W3 <= 0 {
			wantW3 = in.Band[2]
			w3Redraws++
		}
		if got := bucket3Weight(e88, in.NetAdv, hca, true, r); got != wantW3 {
			t.Fatalf("record %d: w3 = %v, want %v", i, got, wantW3)
		}

		// w4: no capture record redraws it, so off the shot-clock path its value
		// is the band's code-4 weight too. The shot-clock path rescales the band
		// weight after this step.
		if in.ShotClock == 0 && in.Band[3] != f.W4 {
			t.Fatalf("record %d: band w4 %v, formula w4 %v", i, in.Band[3], f.W4)
		}
		if got := foulBucketWeightDefQ(bh, offense, f.DefQ, hca, in.NetAdv, tov48, r); got != f.W4 {
			t.Fatalf("record %d: w4 = %v, capture = %v", i, got, f.W4)
		}
	}
	// Both hca signs must appear, or the ±0.2 leg is pinned on one side only.
	if homeSide == 0 || awaySide == 0 {
		t.Errorf("records by handler side: side 2 %d, side 1 %d; want both", homeSide, awaySide)
	}
	if w3Redraws == 0 {
		t.Error("no record redraws w3, so the floor redraw is unpinned")
	}
}
