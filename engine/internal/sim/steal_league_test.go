package sim

import (
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
)

// TestBucket3LeagueStealRate pins where the live league STL/48 comes from: the
// bundle's row when it carries one, stealCapLeagueSTL48 otherwise.
func TestBucket3LeagueStealRate(t *testing.T) {
	const live = 2.042110881516443
	lr := &bundle.LeagueRate48{PF: 4, TOV: 3, FTA: 6, FGA: 25, STL: live}
	if got := bucket3LeagueFor(lr).stealRate(); got != live {
		t.Errorf("stealRate = %v, want the bundle's %v", got, live)
	}
	lr.STL = 0
	for name, lg := range map[string]bucket3League{
		"no STL row": bucket3LeagueFor(lr), "no bundle row": bucket3LeagueFor(nil), "zero value": {},
	} {
		if got := lg.stealRate(); got != stealCapLeagueSTL48 {
			t.Errorf("%s: stealRate = %v, want %v", name, got, stealCapLeagueSTL48)
		}
	}
}
