package backup

import (
	"encoding/json"
	"math"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
)

// TestTracePinnedPl0046LiveInjuryRating pins the bundle DF8 that the live
// injury gate and severity read. For every player the pl-0007 capture rebuilt,
// the bundle path (firstPass, then applyFirstPass) must give the +0xDF8 value
// JSB wrote. Every pl-0046 player whom pl-0007 rebuilt must also carry the
// rating JSB read when that player was hurt.
func TestTracePinnedPl0046LiveInjuryRating(t *testing.T) {
	live := map[int]int{}
	c := jsbtrace.MustLoad(t, "pl-0007.jsonl")
	for ri, rec := range c.Records {
		var in pl0007In
		var out pl0007Out
		if err := json.Unmarshal(rec.In, &in); err != nil {
			t.Fatalf("pl-0007 record %d: decode in: %v", ri, err)
		}
		if err := json.Unmarshal(rec.Out, &out); err != nil {
			t.Fatalf("pl-0007 record %d: decode out: %v", ri, err)
		}
		lr := &bundle.LeagueRate48{PF: in.League.PF48, TOV: in.League.TOV48, FTA: in.League.FTA48}
		recs := pl0007PlrRecords(t, ri, in)
		for _, op := range append(append([]pl0007OutPlayer{}, out.Players...), out.PlayersT2...) {
			cp, ok := firstPass(recs[op.PID], lr, in.League.SeasonLen)
			if !ok {
				t.Fatalf("pl-0007 record %d pid %d: firstPass ok = false", ri, op.PID)
			}
			var bp bundle.Player
			applyFirstPass(&bp, cp)
			raw, ok := op.C["ddf8"]
			if !ok {
				t.Fatalf("pl-0007 record %d pid %d: capture holds no ddf8", ri, op.PID)
			}
			if want := int(int32(math.Float64bits(raw))); bp.DF8 != want {
				t.Errorf("pl-0007 record %d pid %d: DF8 %d, capture %d", ri, op.PID, bp.DF8, want)
			}
			live[op.PID] = bp.DF8
		}
	}
	if len(live) == 0 {
		t.Fatal("pl-0007 rebuilt no players")
	}

	joined := 0
	for ri, rec := range jsbtrace.MustLoad(t, "pl-0046.jsonl").Records {
		var in struct {
			Player *int `json:"player_4c1c"`
			DF8    *int `json:"p_df8"`
		}
		if err := json.Unmarshal(rec.In, &in); err != nil || in.Player == nil || in.DF8 == nil {
			t.Fatalf("pl-0046 record %d lacks player_4c1c or p_df8: %v", ri, err)
		}
		got, ok := live[*in.Player]
		if !ok {
			continue
		}
		joined++
		if got != *in.DF8 {
			t.Errorf("pl-0046 record %d player %d: DF8 %d, capture %d", ri, *in.Player, got, *in.DF8)
		}
	}
	t.Logf("checked %d ratings, %d of them on a hurt player", len(live), joined)
}
