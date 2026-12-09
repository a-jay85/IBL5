package sim

import (
	"os"
	"path/filepath"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/result"
)

// TestEveryFoulCarriesSite runs the golden fixture from its golden seed
// upward and checks the J27 pass-3 foul-site tag: no EventFoul in any scanned
// run is left at FoulSiteUnknown, and one run holds both a 2pt shooting foul
// and a non-shooting foul, so the callers pass distinct sites rather than one
// constant. The seed is scanned rather than hardcoded because any RNG-shifting
// engine change reshuffles which seed holds both sites. Before backlog#2143
// (each period opens with the team JSB picks) the golden seed held no 2pt
// shooting foul and the test pinned seed+4; that seed lost its non-shooting
// foul, and the golden seed now holds both.
func TestEveryFoulCarriesSite(t *testing.T) {
	in, err := os.ReadFile(filepath.Join("testdata", "bundle.json"))
	if err != nil {
		t.Fatalf("read fixture: %v", err)
	}
	b, err := bundle.Decode(in)
	if err != nil {
		t.Fatalf("decode fixture: %v", err)
	}
	const maxOffset = 50
	wantSites := []result.FoulSite{result.FoulSiteShootingTwo, result.FoulSiteNonShooting}
	var lastCounts map[result.FoulSite]int
	for off := uint64(0); off <= maxOffset; off++ {
		res := Simulate(b, b.Seed+off)
		counts := map[result.FoulSite]int{}
		fouls := 0
		for _, g := range res.Games {
			for _, e := range g.Events {
				if e.Kind != result.EventFoul {
					continue
				}
				fouls++
				counts[e.FoulSite]++
			}
		}
		if fouls == 0 {
			t.Fatalf("golden fixture emitted no fouls at seed+%d", off)
		}
		if n := counts[result.FoulSiteUnknown]; n != 0 {
			t.Errorf("seed+%d: %d of %d fouls carry FoulSiteUnknown", off, n, fouls)
		}
		lastCounts = counts
		all := true
		for _, want := range wantSites {
			if counts[want] == 0 {
				all = false
			}
		}
		if all {
			t.Logf("seed+%d holds every wanted site (counts %v)", off, counts)
			return
		}
	}
	t.Errorf("no run in seed+0..seed+%d holds both %s and %s (last counts %v)",
		maxOffset, wantSites[0], wantSites[1], lastCounts)
}

// TestFoulSiteFor pins the flag-to-site mapping resolveFoulShot applies.
func TestFoulSiteFor(t *testing.T) {
	cases := []struct {
		name                              string
		shooting, andOne, threePt, forced bool
		want                              result.FoulSite
	}{
		{"forced late-game foul", false, false, false, true, result.FoulSiteLateGame},
		{"fouled missed 3", true, false, true, false, result.FoulSiteShootingThree},
		{"and-one", true, true, false, false, result.FoulSiteAndOne},
		{"2pt shooting foul", true, false, false, false, result.FoulSiteShootingTwo},
		{"non-shooting foul", false, false, false, false, result.FoulSiteNonShooting},
	}
	for _, c := range cases {
		if got := foulSiteFor(c.shooting, c.andOne, c.threePt, c.forced); got != c.want {
			t.Errorf("%s: foulSiteFor = %s, want %s", c.name, got, c.want)
		}
	}
}

// TestFoulSiteTagsMadeTwoAndOne pins the J27 rate-port split of the two
// and-one sites. A foul from the half-court made-2pt roll (andOneMadeTwoCut)
// carries FoulSiteAndOneMadeTwo, and FoulSiteAndOne is left only for the made-3
// four-point play (threePtShot). Transition shots carry OriginTransition, so a made-2 roll
// and-one after a non-transition make can only come from the half-court call
// in possession.go.
func TestFoulSiteTagsMadeTwoAndOne(t *testing.T) {
	in, err := os.ReadFile(filepath.Join("testdata", "bundle.json"))
	if err != nil {
		t.Fatalf("read fixture: %v", err)
	}
	b, err := bundle.Decode(in)
	if err != nil {
		t.Fatalf("decode fixture: %v", err)
	}
	var halfCourtMadeTwo, bucket int
	for i := uint64(0); i < 100; i++ {
		for _, g := range Simulate(b, b.Seed+i).Games {
			var lastMake *result.Event
			for j := range g.Events {
				e := &g.Events[j]
				if e.Kind == result.EventShotMake {
					lastMake = e
				}
				if e.Kind != result.EventFoul {
					continue
				}
				switch e.FoulSite {
				case result.FoulSiteAndOneMadeTwo:
					if lastMake != nil && lastMake.Origin != result.OriginTransition {
						halfCourtMadeTwo++
					}
				case result.FoulSiteAndOne:
					if lastMake == nil || lastMake.ShotType != result.ShotThree {
						bucket++
					}
				}
			}
		}
	}
	if halfCourtMadeTwo == 0 {
		t.Errorf("no half-court made-2 roll and-one tagged %s over 100 seeds", result.FoulSiteAndOneMadeTwo)
	}
	// The live map has no and-one bucket: code 3 is the foul handler, so a
	// FoulSiteAndOne foul must follow a made 3 (the four-point play).
	if bucket != 0 {
		t.Errorf("%d fouls tagged %s after a non-3 make over 100 seeds, want 0 (no and-one bucket in the live map)", bucket, result.FoulSiteAndOne)
	}
}
