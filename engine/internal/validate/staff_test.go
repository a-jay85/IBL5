package validate

import (
	"bytes"
	"errors"
	"os"
	"path/filepath"
	"reflect"
	"strings"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/backup"
	"github.com/a-jay85/IBL5/engine/internal/bundle"
)

// writeSynthLge writes synth.lge with the two staff option bytes set.
func writeSynthLge(t *testing.T, dir string, coaching, noStaff byte) {
	t.Helper()
	b := bytes.Repeat([]byte{' '}, 10483)
	b[10432] = coaching
	b[10482] = noStaff
	if err := os.WriteFile(filepath.Join(dir, "synth.lge"), b, 0o644); err != nil {
		t.Fatalf("write .lge: %v", err)
	}
}

// writeSynthFro writes synth.fro giving team 3 value 5 and team 7 value 1.
func writeSynthFro(t *testing.T, dir string) {
	t.Helper()
	b := bytes.Repeat([]byte{' '}, 230*1000)
	copy(b[202*1000+124:], "5 ")
	copy(b[206*1000+124:], "1 ")
	if err := os.WriteFile(filepath.Join(dir, "synth.fro"), b, 0o644); err != nil {
		t.Fatalf("write .fro: %v", err)
	}
}

// readOnlyTriple reads the single synthetic triple in dir.
func readOnlyTriple(t *testing.T, dir string) (bundle.Bundle, error) {
	t.Helper()
	triples, err := findTriples(dir)
	if err != nil {
		t.Fatalf("findTriples: %v", err)
	}
	b, _, _, err := readTriple(triples[0], bundle.GameTypeRegular)
	return b, err
}

func TestReadTripleStaffAdj(t *testing.T) {
	dir := t.TempDir()
	buildCorpus(t, dir, true, testRuns, 2000)
	writeSynthLge(t, dir, '0', '0')
	writeSynthFro(t, dir)

	b, err := readOnlyTriple(t, dir)
	if err != nil {
		t.Fatalf("readTriple: %v", err)
	}
	got := map[int]int{}
	for _, tm := range b.Teams {
		got[tm.TeamID] = tm.StrategyAdj
	}
	if got[3] != 5 {
		t.Errorf("team 3 StrategyAdj = %d, want 5", got[3])
	}
	if got[7] != 1 {
		t.Errorf("team 7 StrategyAdj = %d, want 1", got[7])
	}
}

func TestReadTripleStaffAdjMissingFro(t *testing.T) {
	dir := t.TempDir()
	buildCorpus(t, dir, true, testRuns, 2000)
	writeSynthLge(t, dir, '0', '0')

	if _, err := readOnlyTriple(t, dir); !errors.Is(err, backup.ErrMissingFro) {
		t.Errorf("readTriple err = %v, want backup.ErrMissingFro", err)
	}
}

func TestValidateCorpusMissingLgeReported(t *testing.T) {
	dir := t.TempDir()
	const seed = 2000
	buildCorpus(t, dir, true, testRuns, seed)

	rep, err := ValidateCorpus(dir, testRuns, seed, bundle.GameTypeRegular)
	if err != nil {
		t.Fatalf("ValidateCorpus: %v", err)
	}
	if want := []string{"synth"}; !reflect.DeepEqual(rep.MissingLge, want) {
		t.Errorf("MissingLge = %v, want %v", rep.MissingLge, want)
	}
	if !rep.Pass {
		t.Error("Pass = false, want true: a missing .lge must not fail the report")
	}
	var out strings.Builder
	WriteReport(&out, rep)
	if !strings.Contains(out.String(), "MISSING_LGE stem=synth") {
		t.Errorf("report lacks the MISSING_LGE line:\n%s", out.String())
	}

	unsched, err := ValidateUnscheduled(dir, testRuns, seed, bundle.GameTypeRegular)
	if err != nil {
		t.Fatalf("ValidateUnscheduled: %v", err)
	}
	if len(unsched.MissingLge) != 1 {
		t.Errorf("unscheduled MissingLge = %v, want one entry", unsched.MissingLge)
	}

	writeSynthLge(t, dir, '1', '1')
	rep, err = ValidateCorpus(dir, testRuns, seed, bundle.GameTypeRegular)
	if err != nil {
		t.Fatalf("ValidateCorpus with .lge: %v", err)
	}
	if len(rep.MissingLge) != 0 {
		t.Errorf("MissingLge = %v, want empty", rep.MissingLge)
	}
	out.Reset()
	WriteReport(&out, rep)
	if strings.Contains(out.String(), "MISSING_LGE") {
		t.Errorf("report holds a MISSING_LGE line with a .lge present:\n%s", out.String())
	}
}
