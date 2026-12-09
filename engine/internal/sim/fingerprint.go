package sim

import "sort"

// fingerprintFields is the engine side of the contract in
// engine/docs/jsb-trace-capture.md § State fingerprint.
var fingerprintFields = []string{"clock", "period", "score_v", "score_h", "off",
	"oncourt_v", "oncourt_h", "energy_v", "energy_h"}

// fingerprint returns the game state a replay draw logs. It only reads g, vis
// and home. off is 0 for the visitor and 1 for home, and is left out until the
// first possession sets g.offense.
func fingerprint(g *gameState, vis, home *teamState) map[string]any {
	pv, ev := onCourtPIDs(vis)
	ph, eh := onCourtPIDs(home)
	st := map[string]any{
		"clock":     g.clock,
		"period":    g.period,
		"score_v":   vis.score,
		"score_h":   home.score,
		"oncourt_v": pv,
		"oncourt_h": ph,
		"energy_v":  ev,
		"energy_h":  eh,
	}
	switch g.offense {
	case nil:
	case home:
		st["off"] = 1
	default:
		st["off"] = 0
	}
	return st
}

// onCourtPIDs returns t's on-court PIDs in ascending order and each player's
// energy in that same order.
func onCourtPIDs(t *teamState) ([]int, []int) {
	ps := append([]onCourt(nil), t.players...)
	sort.Slice(ps, func(i, j int) bool { return ps[i].PID < ps[j].PID })
	pids := make([]int, len(ps))
	energy := make([]int, len(ps))
	for i, p := range ps {
		pids[i] = p.PID
		energy[i] = p.energy
	}
	return pids, energy
}
