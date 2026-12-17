package offseason

import (
	"slices"
	"testing"
)

func TestSeasonEndRollsDrawCount(t *testing.T) {
	low, high := raw(0), raw(0.999)
	// second is a raw value whose roll from 1 to 5 is 2, the lowest that stops.
	second := raw(0.3)
	for _, c := range []struct {
		name string
		vals []int
		age  int
	}{
		{"first roll kept, lowest", []int{low, second}, 27},
		{"first roll kept, highest", []int{high, high}, 29},
		{"second roll, lowest", []int{high, low, low, second}, 26},
		{"second roll, highest", []int{low, low, high, high}, 30},
		{"fourth roll, lowest", []int{high, low, high, low, high, low, low, second}, 24},
		{"fourth roll, highest", []int{low, low, low, low, low, high, high, high}, 32},
		{"fifth roll, lowest", []int{high, low, high, low, high, high, high, low, low}, 23},
		{"fifth roll, highest", []int{low, low, low, low, low, low, low, low, high}, 33},
	} {
		t.Run(c.name, func(t *testing.T) {
			r := replayOf(t, c.vals...)
			if got := seasonEndRolls(1, r); !slices.Equal(got, []int{c.age}) {
				t.Errorf("ages = %v, want [%d]", got, c.age)
			}
			if got := len(r.Draws()); got != len(c.vals) {
				t.Errorf("took %d draws, want %d", got, len(c.vals))
			}
			wantExhausted(t, func() { seasonEndRolls(1, replayOf(t, c.vals[:len(c.vals)-1]...)) })
		})
	}

	// Every prospect at its shortest and at its longest.
	for _, c := range []struct{ val, draws int }{{high, 2}, {low, 9}} {
		total := c.draws * seasonEndRollRecords
		r := replay(t, total, c.val)
		if got := len(seasonEndRolls(seasonEndRollRecords, r)); got != 96 {
			t.Errorf("%d ages, want 96", got)
		}
		if got := len(r.Draws()); got != total {
			t.Errorf("took %d draws, want %d", got, total)
		}
		wantExhausted(t, func() { seasonEndRolls(seasonEndRollRecords, replay(t, total-1, c.val)) })
	}
}
