package sim

import (
	"bytes"
	"encoding/json"
	"os"
	"os/exec"
	"path/filepath"
	"testing"
)

// The trace-pinned arming gate (tools/postplan-harness/harness/trace_pinned.py) replays
// TestGolden with golden_test.go as this package's only test file. A test that needs a
// helper from another _test.go file lives here, never in golden_test.go.

// #26 — determinism: the same seed must reproduce byte-identical output, and a
// different seed must change it (otherwise the seed flow is dead).
func TestDeterminism(t *testing.T) {
	b := richBundle()
	a1 := encode(t, Simulate(b, 1988))
	a2 := encode(t, Simulate(b, 1988))
	if !bytes.Equal(a1, a2) {
		t.Error("same seed produced different output")
	}
	b3 := encode(t, Simulate(b, 1989))
	if bytes.Equal(a1, b3) {
		t.Error("different seeds produced identical output")
	}
}

// TestGoldenDriverSelfContained compiles this package's tests with every _test.go file
// except golden_test.go deleted through a go build overlay. That is the tree the
// trace-pinned golden replay builds, so a failure here means every clearance would hold.
func TestGoldenDriverSelfContained(t *testing.T) {
	dir, err := os.Getwd()
	if err != nil {
		t.Fatalf("getwd: %v", err)
	}
	tests, err := filepath.Glob(filepath.Join(dir, "*_test.go"))
	if err != nil {
		t.Fatalf("glob: %v", err)
	}
	replace := make(map[string]string, len(tests))
	for _, path := range tests {
		if filepath.Base(path) != "golden_test.go" {
			replace[path] = ""
		}
	}
	if len(replace) == 0 || len(replace) == len(tests) {
		t.Fatalf("want golden_test.go plus other test files in %s, found %d", dir, len(tests))
	}
	raw, err := json.Marshal(map[string]map[string]string{"Replace": replace})
	if err != nil {
		t.Fatalf("marshal overlay: %v", err)
	}
	overlay := filepath.Join(t.TempDir(), "overlay.json")
	if err := os.WriteFile(overlay, raw, 0o600); err != nil {
		t.Fatalf("write overlay: %v", err)
	}
	cmd := exec.Command("go", "test", "-count=1", "-run", "^$", "-overlay="+overlay, ".")
	cmd.Dir = dir
	if out, err := cmd.CombinedOutput(); err != nil {
		t.Fatalf("golden_test.go does not build without the other test files; "+
			"move what it needs into golden_test.go, or move the caller here:\n%s", out)
	}
}
