package sim

import (
	"sort"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

func TestFingerprintKeysMatchContract(t *testing.T) {
	vis := &teamState{players: []onCourt{
		{Player: bundle.Player{PID: 9}, energy: 40},
		{Player: bundle.Player{PID: 3}, energy: 50},
	}}
	home := &teamState{isHome: true, score: 12, players: []onCourt{{Player: bundle.Player{PID: 5}, energy: 60}}}
	g := &gameState{clock: 600, period: 2, offense: home}
	st := fingerprint(g, vis, home)
	var got []string
	for k := range st {
		got = append(got, k)
	}
	want := append([]string(nil), fingerprintFields...)
	sort.Strings(got)
	sort.Strings(want)
	if len(got) != len(want) {
		t.Fatalf("keys = %v, want %v", got, want)
	}
	for i := range want {
		if got[i] != want[i] {
			t.Fatalf("keys = %v, want %v", got, want)
		}
	}
	if pv := st["oncourt_v"].([]int); pv[0] != 3 || pv[1] != 9 {
		t.Fatalf("oncourt_v = %v, want ascending [3 9]", pv)
	}
	if ev := st["energy_v"].([]int); ev[0] != 50 || ev[1] != 40 {
		t.Fatalf("energy_v = %v, want PID order [50 40]", ev)
	}
	if st["off"] != 1 || st["score_h"] != 12 || st["clock"] != 600 || st["period"] != 2 {
		t.Fatalf("st = %v", st)
	}
	g.offense = nil
	if _, ok := fingerprint(g, vis, home)["off"]; ok {
		t.Fatal("off present before the first possession")
	}
	g.offense = vis
	if fingerprint(g, vis, home)["off"] != 0 {
		t.Fatal("off for the visitor, want 0")
	}
}

func TestFingerprintBandsEveryRollPass(t *testing.T) {
	// Shot-clock rescale: w4' = (w2/w1)*w4 = (1/2)*4 = 2, total 6.
	// Pass 1: raw 0 -> roll 0 -> 2pt, which a shot-clock trip rejects.
	// Pass 2: raw 16384 -> roll 3.0 -> 3pt, accepted. Then the gate roll.
	in := outcomeInputs{twoPtWeight: 2, threePtWeight: 1, foulWeight: 1, turnoverWeight: 4}
	r, err := rng.NewReplay([]int{0, 100, 16384, 100, 32767})
	if err != nil {
		t.Fatal(err)
	}
	if got := selectOutcome(in, false, true, false, false, r); got != outcome3pt {
		t.Fatalf("code = %d, want 3pt", got)
	}
	d := r.Draws()
	if len(d) != 5 {
		t.Fatalf("draws = %d, want 5 (two passes of roll+fallback, then the gate)", len(d))
	}
	want := []float64{2, 1, 1, 2}
	for i, x := range d {
		b, has := x.State["bands"]
		if i == 0 || i == 2 {
			w, ok := b.([]float64)
			if !ok || len(w) != 4 {
				t.Fatalf("roll draw %d bands = %v, want %v", i, b, want)
			}
			for j := range want {
				if w[j] != want[j] {
					t.Fatalf("roll draw %d bands = %v, want %v", i, w, want)
				}
			}
			continue
		}
		if has {
			t.Fatalf("draw %d carries bands %v, want none", i, b)
		}
	}
}
