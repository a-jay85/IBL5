package sim

import (
	"os"
	"path/filepath"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// loadFixtureBundle reads testdata/bundle.json the way TestGolden does.
func loadFixtureBundle(t *testing.T) bundle.Bundle {
	t.Helper()
	in, err := os.ReadFile(filepath.Join("testdata", "bundle.json"))
	if err != nil {
		t.Fatalf("read fixture: %v", err)
	}
	b, err := bundle.Decode(in)
	if err != nil {
		t.Fatalf("decode fixture: %v", err)
	}
	return b
}

// TestGameStartPassZeroConfidenceDraw pins what a confidence of 0 does to the
// settings draw. The normal sim has no confidence column, so every player's
// confidence is 0 and his Ball draw is scaled to 0. The pinned values were
// captured from the unchanged code.
func TestGameStartPassZeroConfidenceDraw(t *testing.T) {
	b := loadFixtureBundle(t)
	r := rng.New(1988)
	got, err := GameStartPass(b.Players, b.Schedule[0], map[int]int{}, r)
	if err != nil {
		t.Fatalf("GameStartPass: %v", err)
	}
	if len(got) != 10 {
		t.Fatalf("settings for %d players, want 10", len(got))
	}
	for pid, d := range got {
		if d.Ball != 0 {
			t.Errorf("player %d Ball = %v at confidence 0, want 0", pid, d.Ball)
		}
	}
	if next := r.Raw(); next != 23218 {
		t.Errorf("next raw draw = %d, want %d", next, 23218)
	}
}
