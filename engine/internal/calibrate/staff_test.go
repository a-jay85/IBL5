package calibrate

import (
	"bytes"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestExtractTripleStaffMembers(t *testing.T) {
	root := t.TempDir()
	entries := fullTriple()
	entries["IBL5.lge"] = "lge-bytes"
	entries["ibl5.FRO"] = "fro-bytes"
	zipPath := filepath.Join(root, "with-staff.zip")
	makeZip(t, zipPath, entries)

	out := t.TempDir()
	found, err := extractTriple(zipPath, out)
	if err != nil {
		t.Fatalf("extractTriple: %v", err)
	}
	if !found {
		t.Error("found = false, want true")
	}
	for _, name := range []string{"IBL5.lge", "IBL5.fro"} {
		if _, err := os.Stat(filepath.Join(out, name)); err != nil {
			t.Errorf("%s not extracted: %v", name, err)
		}
	}

	// The staff members are optional: a bare triple still qualifies.
	bare := filepath.Join(root, "bare.zip")
	makeZip(t, bare, fullTriple())
	found, err = extractTriple(bare, t.TempDir())
	if err != nil {
		t.Fatalf("extractTriple bare: %v", err)
	}
	if !found {
		t.Error("bare triple: found = false, want true")
	}
}

func TestLoadSeasonBundleStaffError(t *testing.T) {
	// (1,0) selects individual coaches, which the reader rejects.
	lge := bytes.Repeat([]byte{' '}, 10483)
	lge[10432] = '1'
	lge[10482] = '0'
	entries := fullTriple()
	entries["IBL5.lge"] = string(lge)
	zipPath := filepath.Join(t.TempDir(), "individual-coaches.zip")
	makeZip(t, zipPath, entries)

	_, skip := loadSeasonBundle(zipPath)
	if skip == nil {
		t.Fatal("skip = nil, want a staff-options skip")
	}
	if got := fmt.Sprintf("%+v", *skip); !strings.Contains(got, "staff options") {
		t.Errorf("skip = %s, want a reason containing %q", got, "staff options")
	}
}
