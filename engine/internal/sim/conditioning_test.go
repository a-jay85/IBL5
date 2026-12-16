package sim

import (
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/rng"
)

func TestConditioningRoll(t *testing.T) {
	cases := []struct {
		name          string
		games, season int
		values        []int
		want, nDraws  int
	}{
		{"under the share of games", 20, 40, []int{16383, 0}, 100, 1},
		{"at the share of games", 20, 40, []int{16384, 0}, 91, 2},
		{"top second draw", 20, 40, []int{16384, 32767}, 100, 2},
		{"no games and no season", 0, 0, []int{0, 16384}, 96, 2},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			for name, roll := range map[string]func(int, int, *rng.RNG) int{
				"practice": ConditioningRoll, "playoff": PlayoffConditioningRoll,
			} {
				r, err := rng.NewReplay(tc.values)
				if err != nil {
					t.Fatal(err)
				}
				if got := roll(tc.games, tc.season, r); got != tc.want {
					t.Errorf("%s condition = %d, want %d", name, got, tc.want)
				}
				if n := len(r.Draws()); n != tc.nDraws {
					t.Errorf("%s: %d draws, want %d", name, n, tc.nDraws)
				}
			}
		})
	}
}
