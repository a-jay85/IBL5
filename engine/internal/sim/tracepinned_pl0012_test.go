package sim

import (
	"encoding/json"
	"errors"
	"fmt"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// pl0012In is one capture input: the team-pick routine's raw draws, the team
// asking for the board (the offense), and the two league rebound terms the
// gate-1 baseline reads.
type pl0012In struct {
	Rand    []int    `json:"rand"`
	Team    *int     `json:"team"`
	LeagueO *float64 `json:"eng_6818"`
	LeagueD *float64 `json:"eng_6848"`
}

// pl0012Out is one capture output: the team (1 or 2) that wins the board.
type pl0012Out struct {
	Ret *int `json:"ret"`
}

// decodePl0012Record decodes one record and fails loudly when a field the test
// reads is missing, so a capture too thin to pin the port blocks the test.
func decodePl0012Record(inRaw, outRaw json.RawMessage) (pl0012In, pl0012Out, error) {
	var in pl0012In
	var out pl0012Out
	if err := json.Unmarshal(inRaw, &in); err != nil {
		return in, out, fmt.Errorf("decode in: %w", err)
	}
	if err := json.Unmarshal(outRaw, &out); err != nil {
		return in, out, fmt.Errorf("decode out: %w", err)
	}
	switch {
	case len(in.Rand) != 1:
		return in, out, fmt.Errorf("capture in carries %d rand draws, want 1; port blocked", len(in.Rand))
	case in.Team == nil || (*in.Team != 1 && *in.Team != 2):
		return in, out, errors.New("capture in carries no team of 1 or 2; port blocked")
	case in.LeagueO == nil || in.LeagueD == nil:
		return in, out, errors.New("capture in lacks a league rebound term; port blocked")
	case out.Ret == nil || (*out.Ret != 1 && *out.Ret != 2):
		return in, out, errors.New("capture out carries no ret of 1 or 2; port blocked")
	}
	return in, out, nil
}

// TestTracePinnedPl0012TeamPickDraw replays every capture record's draw
// through reboundTeamRollDraw. Per record it asserts the port takes exactly
// one draw, with the captured value, api "raw", caller
// sim.reboundTeamRollDraw, and the FUN_005c6100 label in DrawSites. These
// asserts hold on all 319 records.
//
// The winning team is asserted only where the league baseline alone decides
// it. The capture holds the lineup ids, but no rebound ratings, and its
// energy is null for both real lineups, so the team rebound strengths are
// unknown. The gate-1 value then lies between its value with a zero offense
// (the lowest) and its value with the offense equal to the defense (the
// highest, since the offense is capped at the defense). A roll at or below
// the lowest value must give the offense the board. A roll above the highest
// must give it to the defense. That decides 215 of 319 records. The other 104
// need the team strengths the capture lacks.
func TestTracePinnedPl0012TeamPickDraw(t *testing.T) {
	c := jsbtrace.MustLoad(t, "pl-0012.jsonl")
	decided, offenseWins := 0, 0
	for i, raw := range c.Records {
		in, out, err := decodePl0012Record(raw.In, raw.Out)
		if err != nil {
			t.Fatalf("record %d: %v", i, err)
		}
		r, err := rng.NewReplay(in.Rand)
		if err != nil {
			t.Fatalf("record %d: replay: %v", i, err)
		}
		roll := reboundTeamRollDraw(r)

		d := r.Draws()
		if len(d) != 1 {
			t.Fatalf("record %d: took %d draws, want 1", i, len(d))
		}
		if d[0].API != "raw" || d[0].Value != in.Rand[0] || d[0].Caller != "sim.reboundTeamRollDraw" {
			t.Fatalf("record %d: draw = %+v, want raw %d from sim.reboundTeamRollDraw", i, d[0], in.Rand[0])
		}
		if label := DrawSites[d[0].Caller]; label != "FUN_005c6100" {
			t.Fatalf("record %d: DrawSites[%q] = %q, want FUN_005c6100", i, d[0].Caller, label)
		}

		baseline := *in.LeagueO / (*in.LeagueO + *in.LeagueD) * 100
		low := 100 * gate1Probability(0, 1, baseline)
		high := 100 * gate1Probability(1, 1, baseline)
		lowWins := offenseWinsBoard(roll, low)
		highWins := offenseWinsBoard(roll, high)
		if lowWins != highWins {
			continue
		}
		decided++
		want := 3 - *in.Team
		if lowWins {
			want = *in.Team
			offenseWins++
		}
		if *out.Ret != want {
			t.Fatalf("record %d: raw %d (roll %.4f, gate-1 value %.4f to %.4f), team %d: capture ret %d, port %d",
				i, in.Rand[0], roll, low, high, *in.Team, *out.Ret, want)
		}
	}
	if decided != 215 {
		t.Fatalf("baseline bounds decided %d records, want 215", decided)
	}
	if offenseWins == 0 || offenseWins == decided {
		t.Fatalf("decided records hold %d offense boards of %d, want both outcomes", offenseWins, decided)
	}
}
