package sim

import "testing"

// --- matrix #9: foulThreshold phase table + Q4 / OT boundary ----------------

func TestFoulThreshold_PhaseTable(t *testing.T) {
	cases := []struct {
		period, clock, want int
	}{
		{1, 720, 2},
		{2, 720, 3},
		{3, 720, 4},
		{4, 301, 5}, // Q4 with > 5:00 left
		{4, 300, 6}, // final 5:00 → hold to 6th foul
		{4, 0, 6},
		{5, 300, 6}, // overtime
	}
	for _, c := range cases {
		if got := foulThreshold(c.period, c.clock); got != c.want {
			t.Errorf("foulThreshold(%d, %d) = %d, want %d", c.period, c.clock, got, c.want)
		}
	}
}

// The pick test is FUN_004e4450's own table, read from the binary.
func TestFoulPickThreshold(t *testing.T) {
	cases := []struct{ period, clock, want int }{
		{1, 720, 1}, {2, 720, 2}, {3, 720, 3},
		{4, 301, 4}, {4, 300, 5}, {5, 300, 5},
	}
	for _, c := range cases {
		if got := foulPickThreshold(c.period, c.clock); got != c.want {
			t.Errorf("foulPickThreshold(%d, %d) = %d, want %d", c.period, c.clock, got, c.want)
		}
	}
}
