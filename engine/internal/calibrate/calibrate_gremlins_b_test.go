package calibrate

import (
	"bytes"
	"strings"
	"testing"
)

// Kills freeze.go:270:16 CONDITIONALS_BOUNDARY: a<=numArms would index
// armNames[numArms] for a mask with bit numArms set.
func TestGremBMaskNamesIgnoresBitsPastNumArms(t *testing.T) {
	if got := maskNames(1 << numArms); got != nil {
		t.Errorf("maskNames(1<<numArms) = %v, want nil", got)
	}
	got := maskNames(1<<numArms | 1)
	if len(got) != 1 || got[0] != "ORB" {
		t.Errorf("maskNames(17) = %v, want [ORB]", got)
	}
}

// Kills research.go:262:15 and 265:23 CONDITIONALS_NEGATION and
// research.go:280:25 ARITHMETIC_BASE.
func TestGremBRunResearchBaselineOptions(t *testing.T) {
	var seen []Options
	walk := func(_ string, o Options, _ func(*Options)) (map[string]float64, error) {
		seen = append(seen, o)
		return map[string]float64{}, nil
	}
	if _, err := runResearch("", Options{Runs: 5, SampleStride: 3, Seed: 100}, walk); err != nil {
		t.Fatal(err)
	}
	if len(seen) < 2 {
		t.Fatalf("want >= 2 baseline walks, got %d", len(seen))
	}
	if seen[0].Runs != 5 || seen[0].SampleStride != 3 || seen[0].Seed != 100 {
		t.Errorf("baseline 1 opts = %+v, want Runs 5 stride 3 seed 100", seen[0])
	}
	if seen[1].Runs != 5 || seen[1].SampleStride != 3 || seen[1].Seed != 101 {
		t.Errorf("baseline 2 opts = %+v, want Runs 5 stride 3 seed 101", seen[1])
	}

	seen = nil
	if _, err := runResearch("", Options{Runs: 0, SampleStride: 0, Seed: 7}, walk); err != nil {
		t.Fatal(err)
	}
	if seen[0].Runs != 1 || seen[0].SampleStride != 1 {
		t.Errorf("zero opts normalised to %+v, want Runs 1 stride 1", seen[0])
	}
}

// Kills research.go:339:33 CONDITIONALS_BOUNDARY: with ties in |Delta| the
// comparator must be strict so equal keys keep input order.
func TestGremBWriteResearchReportTieKeepsOrder(t *testing.T) {
	rep := ResearchReport{Points: []LeveragePoint{
		{StandInID: "first", Value: 1, Term: "t", Delta: 0.5, NoiseFloor: 0.1, AboveNoise: true},
		{StandInID: "second", Value: 1, Term: "t", Delta: -0.5, NoiseFloor: 0.1, AboveNoise: true},
	}}
	var buf bytes.Buffer
	WriteResearchReport(&buf, rep)
	lines := strings.Split(strings.TrimSpace(buf.String()), "\n")
	if len(lines) != 2 {
		t.Fatalf("want 2 lines, got %d", len(lines))
	}
	if !strings.HasPrefix(lines[0], "first ") || !strings.HasPrefix(lines[1], "second ") {
		t.Errorf("tie order changed: %q", lines)
	}
}
