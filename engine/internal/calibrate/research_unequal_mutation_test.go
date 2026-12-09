package calibrate

import (
	"math"
	"path/filepath"
	"testing"
)

// synthSchBytesUnequal is synthSchBytes plus two team-5 vs team-3 games in the
// second slot of the first two date groups, so team 3 plays 8 games, team 7 plays
// 6 and team 5 plays 2.
func synthSchBytesUnequal() string {
	buf := []byte(synthSchBytes())
	for d := 0; d < 2; d++ {
		slot := (31+d)*16 + 1
		copy(buf[slot*10:], "0503"+"0     ")
	}
	return string(buf)
}

// Teams with different game counts: per-game means (sum / games) must divide by
// each team's own game count.
func TestResearchWalkUnequalGameCountsTerms(t *testing.T) {
	root := t.TempDir()
	makeZip(t, filepath.Join(root, "s1", "s1_08_reg-sim01.zip"), map[string]string{
		"IBL5.plr": synthPlrBytesTeams([]struct{ id, fgp int }{{3, 50}, {7, 44}, {5, 47}}),
		"IBL5.sch": synthSchBytesUnequal(),
		"IBL5.sco": "sco",
	})
	// Seed 10 fails, so only the seed-9 run reaches the terms.
	calls := useFakeResearchSim(t, 10)
	terms, err := researchWalk(root, Options{Runs: 2, SampleStride: 1, Seed: 9}, func(*Options) {})
	if err != nil {
		t.Fatalf("researchWalk: %v", err)
	}
	if len(*calls) != 2 {
		t.Errorf("sim calls = %d, want 2", len(*calls))
	}
	want := map[string]float64{
		"cov_poss_pps":           -0.00034697426460753326,
		"cov_shots_per_poss_pps": -0.00010098644698202802,
		"non_steal_to_share":     0.2647058823529412,
		"steal_share":            0.1323529411764706,
	}
	for k, v := range want {
		if math.Abs(terms[k]-v) > 1e-9 {
			t.Errorf("%s = %v, want %v", k, terms[k], v)
		}
	}
}
