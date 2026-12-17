package main

import (
	"bytes"
	"compress/gzip"
	"encoding/json"
	"errors"
	"io/fs"
	"os"
	"path/filepath"
	"reflect"
	"slices"
	"strconv"
	"strings"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/offseason"
	"github.com/a-jay85/IBL5/engine/internal/rng"
	"github.com/a-jay85/IBL5/engine/internal/sim"
)

func TestOffseasonPhasesWireRealPorts(t *testing.T) {
	for name, want := range map[string]phaseFunc{
		"end-season": offseason.EndSeason,
		"camp":       offseason.Camp,
	} {
		got := offseasonPhases[name]
		if reflect.ValueOf(got).Pointer() != reflect.ValueOf(want).Pointer() {
			t.Errorf("offseasonPhases[%q] is not the real port", name)
		}
	}
}

func TestOffseasonSiteLookup(t *testing.T) {
	const own = "offseason.retireRoll"
	want, ok := offseasonDrawSites[own]
	if !ok {
		t.Fatalf("%q is not in the offseason draw sites", own)
	}
	if got := offseasonSite(own); got != want {
		t.Errorf("offseasonSite(%q) = %q, want %q", own, got, want)
	}
	found := false
	for caller, fn := range sim.DrawSites {
		if _, both := offseasonDrawSites[caller]; both || fn == "" {
			continue
		}
		found = true
		if got := offseasonSite(caller); got != fn {
			t.Errorf("offseasonSite(%q) = %q, want the sim value %q", caller, got, fn)
		}
		break
	}
	if !found {
		t.Fatal("no sim draw site outside the offseason map")
	}
	if got := offseasonSite("offseason.noSuchRoll"); got != "" {
		t.Errorf("offseasonSite of an unknown caller = %q, want empty", got)
	}
}

func stubTakeA(r *rng.RNG) { r.Raw() }

func stubTakeB(r *rng.RNG) { r.Raw() }

// stubPhase takes one draw at each of two sites, then raises every player's age
// by one.
func stubPhase(in offseason.Files, r *rng.RNG) (offseason.Files, error) {
	stubTakeA(r)
	stubTakeB(r)
	plr := slices.Clone(in.PLR)
	for _, line := range bytes.Split(plr, []byte("\n")) {
		if len(line) < plrRecordLen {
			continue
		}
		age, err := strconv.Atoi(strings.TrimSpace(string(line[36:38])))
		if err != nil {
			return offseason.Files{}, err
		}
		copy(line[36:38], strconv.Itoa(age+1))
	}
	return offseason.Files{PLR: plr, LGE: in.LGE}, nil
}

func stubSite(caller string) string {
	switch {
	case strings.HasSuffix(caller, "stubTakeA"):
		return "FUN_A"
	case strings.HasSuffix(caller, "stubTakeB"):
		return "FUN_B"
	}
	return ""
}

func useStubPhase(t *testing.T) {
	t.Helper()
	phases, site := offseasonPhases, offseasonSiteFn
	offseasonPhases = map[string]phaseFunc{"end-season": stubPhase, "camp": stubPhase}
	offseasonSiteFn = stubSite
	t.Cleanup(func() { offseasonPhases, offseasonSiteFn = phases, site })
}

// twoPlayers builds a two-player .plr with the given ages. A second age of ""
// leaves player 2 out.
func twoPlayers(t *testing.T, age1, age2 string) []byte {
	t.Helper()
	recs := [][]byte{plrRecord(t, map[string]string{"ordinal": "1", "name": "One", "age": age1, "pid": "1"})}
	if age2 != "" {
		recs = append(recs, plrRecord(t, map[string]string{"ordinal": "2", "name": "Two", "age": age2, "pid": "2"}))
	}
	return plrFile(recs...)
}

func writeFile(t *testing.T, path string, data []byte) {
	t.Helper()
	if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(path, data, 0o644); err != nil {
		t.Fatal(err)
	}
}

func writeJSONFile(t *testing.T, path string, v any) {
	t.Helper()
	data, err := json.Marshal(v)
	if err != nil {
		t.Fatal(err)
	}
	writeFile(t, path, data)
}

func callerLog(fns []string) [][][]any {
	entries := make([][]any, 0, len(fns))
	for _, fn := range fns {
		entries = append(entries, []any{fn, 0})
	}
	return [][][]any{entries}
}

// writePhaseDir writes one recorded phase dir in the jsb-offseason-phase/1
// layout.
func writePhaseDir(t *testing.T, phase string, prePLR, postPLR []byte, values []int, fns []string) string {
	t.Helper()
	dir := t.TempDir()
	writeJSONFile(t, filepath.Join(dir, "phase.json"), phaseFile{Format: offseasonPhaseFormat, Phase: phase})
	writeFile(t, filepath.Join(dir, "pre", "IBL5.plr"), prePLR)
	writeFile(t, filepath.Join(dir, "pre", "IBL5.lge"), []byte("lge\r\n"))
	writeFile(t, filepath.Join(dir, "post", "IBL5.plr"), postPLR)
	writeFile(t, filepath.Join(dir, "post", "IBL5.lge"), []byte("lge\r\n"))
	writeJSONFile(t, filepath.Join(dir, "replay.json"), replayFile{Format: replayFormat, Games: [][]int{values}})
	writeJSONFile(t, filepath.Join(dir, jsbDrawsName), callerLog(fns))
	return dir
}

// matchingPhaseDir is a phase dir the stub phase reproduces exactly.
func matchingPhaseDir(t *testing.T) string {
	t.Helper()
	return writePhaseDir(t, "end-season", twoPlayers(t, "25", "30"), twoPlayers(t, "26", "31"),
		[]int{1, 2}, []string{"FUN_A", "FUN_B"})
}

// wantNoOutput fails when a run that was refused still wrote an output file.
func wantNoOutput(t *testing.T, out string) {
	t.Helper()
	for _, name := range []string{"plr_diff.json", "engine_draws.jsonl"} {
		if _, err := os.Stat(filepath.Join(out, name)); !errors.Is(err, fs.ErrNotExist) {
			t.Errorf("%s exists or cannot be checked: %v", name, err)
		}
	}
}

func TestRunOffseasonUsage(t *testing.T) {
	useStubPhase(t)
	dir := matchingPhaseDir(t)
	cases := []struct {
		name string
		args func(out string) []string
		want string
	}{
		{"unknown_phase", func(out string) []string {
			return []string{"-offseason", "draft", "-phase-dir", dir, "-out", out}
		}, "unknown -offseason value"},
		{"missing_phase_dir", func(out string) []string {
			return []string{"-offseason", "end-season", "-out", out}
		}, "missing -phase-dir"},
		{"missing_out", func(string) []string {
			return []string{"-offseason", "end-season", "-phase-dir", dir}
		}, "missing -out"},
		{"mixes_game_day_flag", func(out string) []string {
			return []string{"-offseason", "end-season", "-phase-dir", dir, "-out", out, "-plr", "x.plr"}
		}, "does not take -plr"},
		{"mixes_count_games", func(out string) []string {
			return []string{"-offseason", "end-season", "-phase-dir", dir, "-out", out, "-count-games"}
		}, "does not take -count-games"},
		{"phase_dir_without_offseason", func(out string) []string {
			return []string{"-phase-dir", dir, "-out", out}
		}, "unknown -offseason value"},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			out := t.TempDir()
			var stdout, stderr bytes.Buffer
			if code := run(c.args(out), &stdout, &stderr); code != exitUsage {
				t.Fatalf("exit %d, want %d: %s", code, exitUsage, stderr.String())
			}
			if !strings.Contains(stderr.String(), c.want) {
				t.Errorf("stderr %q does not name %q", stderr.String(), c.want)
			}
			wantNoOutput(t, out)
		})
	}
}

func TestRunOffseasonInputErrors(t *testing.T) {
	useStubPhase(t)
	cases := []struct {
		name  string
		spoil func(t *testing.T, dir string)
		want  string
	}{
		{"phase_mismatch", func(t *testing.T, dir string) {
			writeJSONFile(t, filepath.Join(dir, "phase.json"), phaseFile{Format: offseasonPhaseFormat, Phase: "camp"})
		}, `names phase "camp"`},
		{"bad_format", func(t *testing.T, dir string) {
			writeJSONFile(t, filepath.Join(dir, "phase.json"), phaseFile{Format: "jsb-offseason-phase/9", Phase: "end-season"})
		}, "phase format"},
		{"missing_caller_log", func(t *testing.T, dir string) {
			if err := os.Remove(filepath.Join(dir, jsbDrawsName)); err != nil {
				t.Fatal(err)
			}
		}, "caller log"},
		{"two_game_lists", func(t *testing.T, dir string) {
			one := callerLog([]string{"FUN_A", "FUN_B"})
			writeJSONFile(t, filepath.Join(dir, jsbDrawsName), append(one, one...))
		}, "2 game lists"},
		{"log_length_mismatch", func(t *testing.T, dir string) {
			writeJSONFile(t, filepath.Join(dir, jsbDrawsName), callerLog([]string{"FUN_A"}))
		}, "caller log has 1 draws"},
		{"missing_post_plr", func(t *testing.T, dir string) {
			if err := os.Remove(filepath.Join(dir, "post", "IBL5.plr")); err != nil {
				t.Fatal(err)
			}
		}, "IBL5.plr"},
		{"repeated_post_pid", func(t *testing.T, dir string) {
			rec := plrRecord(t, map[string]string{"ordinal": "1", "pid": "1"})
			writeFile(t, filepath.Join(dir, "post", "IBL5.plr"), plrFile(rec, rec))
		}, "duplicate pid 1"},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			dir, out := matchingPhaseDir(t), t.TempDir()
			c.spoil(t, dir)
			var stdout, stderr bytes.Buffer
			args := []string{"-offseason", "end-season", "-phase-dir", dir, "-out", out}
			if code := run(args, &stdout, &stderr); code != exitInput {
				t.Fatalf("exit %d, want %d: %s", code, exitInput, stderr.String())
			}
			if !strings.Contains(stderr.String(), c.want) {
				t.Errorf("stderr %q does not name %q", stderr.String(), c.want)
			}
			wantNoOutput(t, out)
		})
	}
}

// offseasonResult is what one successful offseason run leaves behind.
type offseasonResult struct {
	out    string
	diff   plrDiff
	raw    map[string]json.RawMessage
	report drawReport
}

func runOffseasonDir(t *testing.T, dir string) offseasonResult {
	t.Helper()
	res := offseasonResult{out: t.TempDir()}
	var stdout, stderr bytes.Buffer
	args := []string{"-offseason", "end-season", "-phase-dir", dir, "-out", res.out}
	if code := run(args, &stdout, &stderr); code != exitOK {
		t.Fatalf("exit %d, want %d: %s", code, exitOK, stderr.String())
	}
	data, err := os.ReadFile(filepath.Join(res.out, "plr_diff.json"))
	if err != nil {
		t.Fatal(err)
	}
	for _, v := range []any{&res.diff, &res.raw} {
		if err := json.Unmarshal(data, v); err != nil {
			t.Fatalf("plr_diff.json: %v", err)
		}
	}
	if err := json.Unmarshal(stdout.Bytes(), &res.report); err != nil {
		t.Fatalf("stdout %q: %v", stdout.String(), err)
	}
	return res
}

func compactJSON(t *testing.T, raw json.RawMessage) string {
	t.Helper()
	var b bytes.Buffer
	if err := json.Compact(&b, raw); err != nil {
		t.Fatal(err)
	}
	return b.String()
}

func TestOffseasonMatchingPhase(t *testing.T) {
	useStubPhase(t)
	res := runOffseasonDir(t, matchingPhaseDir(t))
	if got := compactJSON(t, res.raw["format"]); got != `"jsb-plr-diff/1"` {
		t.Errorf("format = %s", got)
	}
	if got := compactJSON(t, res.raw["draws_match"]); got != "true" {
		t.Errorf("draws_match = %s, want true", got)
	}
	if got := compactJSON(t, res.raw["players"]); got != "[]" {
		t.Errorf("players = %s, want []", got)
	}
	if !res.report.Match {
		t.Errorf("report = %+v, want a match", res.report)
	}
}

func TestOffseasonReportsChangedField(t *testing.T) {
	useStubPhase(t)
	dir := writePhaseDir(t, "end-season", twoPlayers(t, "25", "30"), twoPlayers(t, "26", "32"),
		[]int{1, 2}, []string{"FUN_A", "FUN_B"})
	res := runOffseasonDir(t, dir)
	want := []plrDiffEntry{{PID: 2, Field: "age", JSB: "32", Engine: "31"}}
	if !slices.Equal(res.diff.Players, want) {
		t.Errorf("players = %+v, want %+v", res.diff.Players, want)
	}
}

func TestOffseasonReportsDrawMismatch(t *testing.T) {
	useStubPhase(t)
	dir := writePhaseDir(t, "end-season", twoPlayers(t, "25", "30"), twoPlayers(t, "26", "31"),
		[]int{1, 2}, []string{"FUN_B", "FUN_A"})
	res := runOffseasonDir(t, dir)
	if res.diff.DrawsMatch {
		t.Error("draws_match = true, want false")
	}
	r := res.report
	if r.Kind != "missing-draw" || r.Index != 0 || r.JSBFn != "FUN_B" || r.EngineFn != "FUN_A" {
		t.Errorf("report = %+v, want missing-draw at 0, jsb FUN_B, engine FUN_A", r)
	}
}

func TestOffseasonReportsRemovedPlayer(t *testing.T) {
	useStubPhase(t)
	dir := writePhaseDir(t, "end-season", twoPlayers(t, "25", "30"), twoPlayers(t, "26", ""),
		[]int{1, 2}, []string{"FUN_A", "FUN_B"})
	res := runOffseasonDir(t, dir)
	want := plrDiffEntry{PID: 2, Field: "player", JSB: "absent", Engine: "present"}
	if !slices.Contains(res.diff.Players, want) {
		t.Errorf("players = %+v, want it to hold %+v", res.diff.Players, want)
	}
}

func TestOffseasonExhaustionIsExtraDraw(t *testing.T) {
	useStubPhase(t)
	dir := writePhaseDir(t, "end-season", twoPlayers(t, "25", "30"), twoPlayers(t, "26", "31"),
		[]int{1}, []string{"FUN_A"})
	res := runOffseasonDir(t, dir)
	r := res.report
	if r.Kind != "extra-draw" || r.Index != 1 || r.EngineFn != "FUN_B" {
		t.Errorf("report = %+v, want extra-draw at 1, engine FUN_B", r)
	}
	if res.diff.DrawsMatch {
		t.Error("draws_match = true, want false")
	}
	if got := compactJSON(t, res.raw["players"]); got != "[]" {
		t.Errorf("players = %s, want []", got)
	}
}

func TestOffseasonDrawLogIsGameZero(t *testing.T) {
	useStubPhase(t)
	res := runOffseasonDir(t, matchingPhaseDir(t))
	data, err := os.ReadFile(filepath.Join(res.out, "engine_draws.jsonl"))
	if err != nil {
		t.Fatal(err)
	}
	lines := strings.Split(strings.TrimSpace(string(data)), "\n")
	if len(lines) != 2 {
		t.Fatalf("draw log has %d lines, want 2: %s", len(lines), data)
	}
	for i, fn := range []string{"FUN_A", "FUN_B"} {
		dec := json.NewDecoder(strings.NewReader(lines[i]))
		dec.DisallowUnknownFields()
		var line drawLine
		if err := dec.Decode(&line); err != nil {
			t.Fatalf("line %d: %v", i, err)
		}
		if line.Game != 0 || line.I != i || line.Fn != fn {
			t.Errorf("line %d = %+v, want game 0, i %d, fn %s", i, line, i, fn)
		}
	}
}

func TestOffseasonReadsGzipCallerLog(t *testing.T) {
	useStubPhase(t)
	dir := matchingPhaseDir(t)
	plain := filepath.Join(dir, jsbDrawsName)
	data, err := os.ReadFile(plain)
	if err != nil {
		t.Fatal(err)
	}
	var zipped bytes.Buffer
	zw := gzip.NewWriter(&zipped)
	if _, err := zw.Write(data); err != nil {
		t.Fatal(err)
	}
	if err := zw.Close(); err != nil {
		t.Fatal(err)
	}
	// The literal name, so a wrong constant in the reader shows.
	writeFile(t, filepath.Join(dir, "jsb_draws.json.gz"), zipped.Bytes())
	if err := os.Remove(plain); err != nil {
		t.Fatal(err)
	}
	if res := runOffseasonDir(t, dir); !res.diff.DrawsMatch {
		t.Errorf("draws_match = false, report %+v", res.report)
	}
}
