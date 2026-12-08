package sim

import "testing"

// ladderComposite takes the game-plan minutes when set, else real-life
// minutes per game, else 0.
func TestLadderComposite(t *testing.T) {
	cases := []struct {
		dc, min, gp int
		want        float64
	}{
		{30, 2000, 80, 30},
		{0, 2000, 80, 25},
		{0, 2000, 0, 0},
	}
	for _, c := range cases {
		if got := ladderComposite(c.dc, c.min, c.gp); got != c.want {
			t.Errorf("ladderComposite(%d, %d, %d) = %v, want %v", c.dc, c.min, c.gp, got, c.want)
		}
	}
}
