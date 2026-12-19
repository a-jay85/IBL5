package sim

import (
	"encoding/json"
	"reflect"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
	"github.com/a-jay85/IBL5/engine/internal/result"
)

// pl0049Player is one captured league record: the injury rating as a pass
// started, and the games left to miss as it ended.
type pl0049Player struct{ pid, team, slot, rating, daysAfter int }

// loadPl0049Ratings gives each pass's players, by team (1 to 28) and in record
// order.
func loadPl0049Ratings(t *testing.T) []map[int][]pl0049Player {
	t.Helper()
	var passes []map[int][]pl0049Player
	for i, rec := range jsbtrace.MustLoad(t, "pl-0049.jsonl").Records {
		var in struct {
			Rec    string `json:"rec"`
			PID    *int   `json:"ordinal_140"`
			Team   *int   `json:"team_6f4"`
			Slot   *int   `json:"slot"`
			Rating *int   `json:"injury_rating_df8"`
		}
		var out struct {
			DaysAfter *int `json:"days_after"`
		}
		if err := json.Unmarshal(rec.In, &in); err != nil {
			t.Fatalf("record %d: decode in: %v", i, err)
		}
		if err := json.Unmarshal(rec.Out, &out); err != nil {
			t.Fatalf("record %d: decode out: %v", i, err)
		}
		if in.Rec == "pass" {
			passes = append(passes, map[int][]pl0049Player{})
			continue
		}
		if in.PID == nil || in.Team == nil || in.Slot == nil || in.Rating == nil || out.DaysAfter == nil || len(passes) == 0 {
			t.Fatalf("record %d: a field the test reads is missing", i)
		}
		if *in.PID == 0 || *in.Team < 0 {
			continue
		}
		team, pass := *in.Team+1, passes[len(passes)-1]
		pass[team] = append(pass[team], pl0049Player{*in.PID, team, *in.Slot, *in.Rating, *out.DaysAfter})
	}
	return passes
}

// TestSeasonTracePinnedPl0049Ratings plays a game for each team that had one between
// two captured passes, and checks every injury rating the second pass read. A
// team had one when any of its ratings moved. A player JSB did not dress keeps
// his, and the test gives him a game rating no player has, so dressing him
// shows. A rating already from 2 to 5 may be a game rating, so it stays as is.
func TestSeasonTracePinnedPl0049Ratings(t *testing.T) {
	const noRating = -1
	passes := loadPl0049Ratings(t)
	played, kept := 0, 0
	for n := 1; n < len(passes); n++ {
		for team, before := range passes[n-1] {
			after := passes[n][team]
			if len(after) != len(before) {
				t.Fatalf("pass %d team %d: %d players, then %d", n, team, len(before), len(after))
			}
			moved, still := 0, 0
			var players []bundle.Player
			ratings, want := map[int]int{}, map[int]int{}
			for i, p := range before {
				if after[i].pid != p.pid {
					t.Fatalf("pass %d team %d: PID %d became %d", n, team, p.pid, after[i].pid)
				}
				ratings[p.pid], want[p.pid] = p.rating, after[i].rating
				game := after[i].rating
				switch {
				case game != p.rating:
					moved++
				case game < 2 || game > 5:
					still++
					game = noRating
				}
				players = append(players, bundle.Player{
					PID: p.pid, Name: "x", TeamID: team, Ordinal: p.slot,
					DCCanPlayInGame: 1, DF8: game, InjuryGames: p.daysAfter,
				})
			}
			if moved == 0 {
				continue
			}
			played++
			kept += still
			pr := NewSeason(SeasonInputs{Players: players, Ratings: ratings})
			pr.addGame(result.GameResult{HomeTeamID: team}, players)
			if !reflect.DeepEqual(pr.ratings, want) {
				t.Errorf("pass %d team %d: ratings %v, want %v", n+1, team, pr.ratings, want)
			}
		}
	}
	if played == 0 || kept == 0 {
		t.Errorf("%d games and %d players left undressed, want some of each", played, kept)
	}
}
