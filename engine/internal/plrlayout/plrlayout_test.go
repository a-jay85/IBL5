package plrlayout

import (
	"slices"
	"testing"
)

func TestFieldsInBoundsAndDisjoint(t *testing.T) {
	sorted := slices.Clone(Fields)
	slices.SortFunc(sorted, func(a, b Field) int { return a.Off - b.Off })
	end := 0
	for _, f := range sorted {
		if f.Width <= 0 {
			t.Errorf("column %s has width %d", f.Name, f.Width)
		}
		if f.Off+f.Width > RecordLen {
			t.Errorf("column %s ends at %d, past the %d-byte record", f.Name, f.Off+f.Width, RecordLen)
		}
		if f.Off < end {
			t.Errorf("column %s starts at %d, inside the column that ends at %d", f.Name, f.Off, end)
		}
		if f.Off > end {
			t.Logf("no column covers bytes %d to %d", end, f.Off-1)
		}
		end = f.Off + f.Width
	}
	if end < RecordLen {
		t.Logf("no column covers bytes %d to %d", end, RecordLen-1)
	}
}
