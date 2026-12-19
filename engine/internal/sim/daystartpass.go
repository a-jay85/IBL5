package sim

import (
	"fmt"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// dayStartBlockLen is the number of ints in the per-record block that the
// day-start pass copies out of each league record and writes back.
const dayStartBlockLen = 18

// dayStartBlock is one record's copied block.
type dayStartBlock [dayStartBlockLen]int

// dayStartScaledPass ports the draw at the head of JSB's game settings pass,
// whose draws come from FUN_005c6100. For each record, in order, it copies the
// block out, takes one raw draw scaled by that record's scale, and writes the
// block back unchanged. It returns the written-back blocks and the scaled draws.
// It draws through r.Raw() so a replay logs api "raw", the form the JSB draw log
// matches. GameStartPass calls it at the head of every game cmd/jsbreplay
// replays; the live game sim does not call it.
func dayStartScaledPass(blocks []dayStartBlock, scales []int, r *rng.RNG) ([]dayStartBlock, []float64, error) {
	if len(blocks) != len(scales) {
		return nil, nil, fmt.Errorf("day-start pass: %d blocks but %d scales", len(blocks), len(scales))
	}
	back := make([]dayStartBlock, len(blocks))
	draws := make([]float64, len(blocks))
	for i := range blocks {
		b := blocks[i]
		draws[i] = scaledDraw(float64(r.Raw())/float64(rng.RawMax+1), float64(scales[i]))
		back[i] = b
	}
	return back, draws, nil
}

// GameStartPassDraws is the number of draws the game-start pass takes when no
// player has a rebound focus: one per slot of the game list, 2 teams x 30 slots.
const GameStartPassDraws = 2 * franchiseRecords

// GameStartPass takes the draws of JSB's game settings pass, FUN_004e4e90. JSB
// runs it at the end of its pre-game rate build, before the base time and the
// tip-off energies. It walks the game list: the visitor's game roster from slot
// 0, the home team's from slot 30. An empty slot still takes its one draw.
// confidence is each player's Confidence (+0x14) by PID, the scale of his draw.
// The result holds the draws of every listed player by PID, for
// Options.SettingsDraws. Season.PlayGame calls it before every game.
func GameStartPass(players []bundle.Player, g bundle.Game, confidence map[int]int, r *rng.RNG) (map[int]SettingsDraw, error) {
	out := make(map[int]SettingsDraw)
	for _, teamID := range [...]int{g.VisitorTeamID, g.HomeTeamID} {
		roster := GameRoster(players, teamID)
		for slot := range franchiseRecords {
			var p bundle.Player
			if slot < len(roster) {
				p = roster[slot]
			}
			_, draws, err := dayStartScaledPass([]dayStartBlock{{}}, []int{confidence[p.PID]}, r)
			if err != nil {
				return nil, err
			}
			d := SettingsDraw{Ball: draws[0]}
			d.OffBoard = boardFocusFactor(p.DCOf, r)
			d.DefBoard = boardFocusFactor(p.DCDf, r)
			if slot < len(roster) {
				out[p.PID] = d
			}
		}
	}
	return out, nil
}
