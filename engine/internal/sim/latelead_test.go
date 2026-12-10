package sim

import "testing"

func TestLateLead(t *testing.T) {
	for _, tc := range []struct {
		period, clock, margin int
		want                  bool
	}{
		{4, 24, 1, true},
		{5, 3, 12, true},
		{4, 25, 1, false},
		{3, 10, 8, false},
		{4, 10, 0, false},
		{4, 10, -2, false},
	} {
		if got := lateLead(tc.period, tc.clock, tc.margin); got != tc.want {
			t.Errorf("lateLead(%d, %d, %d) = %v, want %v", tc.period, tc.clock, tc.margin, got, tc.want)
		}
	}
}
