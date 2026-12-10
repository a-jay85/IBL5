package sim

import (
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/result"
)

// The player in the pass-target slot gets the assist on a first-trip basket.
// No pass, or a putback, gives none.
func TestAssistGoesToPassTarget(t *testing.T) {
	cases := []struct {
		name             string
		passTarget, trip int
		want             int
	}{
		{"pass to SG", slotSG, 0, 1},
		{"no pass", 0, 0, 0},
		{"putback", slotSG, 1, 0},
	}
	for _, tc := range cases {
		offense := &teamState{teamID: 7, players: []onCourt{
			{Player: bundle.Player{PID: 11}, slot: slotPG},
			{Player: bundle.Player{PID: 12}, slot: slotSG},
		}}
		gs := &gameState{assistPID: 99} // stale from an earlier trip
		gs.setAssister(offense, tc.passTarget, tc.trip)
		gs.creditMadeFieldGoal(offense, offense.players[0], result.ShotTwoPoint, result.OriginInitial, 0)
		boxes, _ := aggregateBoxes(gs.events,
			rosterMeta{teamID: 7, players: []playerMeta{{PID: 11}, {PID: 12}}},
			rosterMeta{teamID: 3, isHome: true})
		if boxes[0].GameAST != 0 || boxes[1].GameAST != tc.want {
			t.Errorf("%s: assists = %d, %d, want 0, %d", tc.name, boxes[0].GameAST, boxes[1].GameAST, tc.want)
		}
	}
}
