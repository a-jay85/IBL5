// Offseason replay: the adapter between jsbreplay and internal/offseason.
//
// Facts about that package this file relies on:
//   - offseason.Files holds five byte fields. PLR and LGE are read and written.
//     FRN and RET are optional inputs of Camp. FRN and SCH are optional inputs
//     of End Season.
//   - offseason.EndSeason is func(Files, *rng.RNG) (Files, error).
//   - offseason.Camp is func(Files, *rng.RNG) (Files, error).
//   - The draw source is *rng.RNG.
//   - offseason.DrawSites maps each draw-taking caller to its JSB FUN_ address.
//     That is the routine that asked for the draw, never the random-number wrapper.

package main

import (
	"bytes"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"io/fs"
	"os"
	"path/filepath"
	"slices"

	"github.com/a-jay85/IBL5/engine/internal/offseason"
	"github.com/a-jay85/IBL5/engine/internal/rng"
	"github.com/a-jay85/IBL5/engine/internal/sim"
)

type phaseFunc func(offseason.Files, *rng.RNG) (offseason.Files, error)

var offseasonPhases = map[string]phaseFunc{
	"end-season": offseason.EndSeason,
	"camp":       offseason.Camp,
}

// offseasonDrawSites maps an offseason caller to its JSB FUN_ address.
var offseasonDrawSites = offseason.DrawSites

var offseasonSiteFn = offseasonSite

// offseasonSite looks in the offseason map first, then sim.DrawSites, because
// an offseason routine may call into the sim package. Most sim values name a
// random-number wrapper, and readCallerLog replaces every wrapper with the routine
// that called it. So a draw that resolves to a wrapper here shows as a miss, and
// its caller then needs its own row in offseason.DrawSites. The sim values that
// are not wrappers can still match.
func offseasonSite(caller string) string {
	if fn := offseasonDrawSites[caller]; fn != "" {
		return fn
	}
	return sim.DrawSites[caller]
}

type phaseRun struct {
	post      offseason.Files
	draws     []rng.Draw
	exhausted *rng.ExhaustedError
}

// runPhase plays one phase on the recorded values. Running out of values
// marks the run exhausted; any other panic propagates, as in replayGame.
func runPhase(fn phaseFunc, pre offseason.Files, values []int) (res phaseRun, err error) {
	rep, err := rng.NewReplay(values)
	if err != nil {
		return phaseRun{}, err
	}
	defer func() {
		if r := recover(); r != nil {
			ex, ok := r.(*rng.ExhaustedError)
			if !ok {
				panic(r)
			}
			res = phaseRun{draws: rep.Draws(), exhausted: ex}
			err = nil
		}
	}()
	post, err := fn(pre, rep)
	if err != nil {
		return phaseRun{}, err
	}
	return phaseRun{post: post, draws: rep.Draws()}, nil
}

const offseasonPhaseFormat = "jsb-offseason-phase/1"

const plrDiffFormat = "jsb-plr-diff/1"

var gameDayFlags = []string{"plr", "sch", "plb", "sco-pre", "sco-post", "replay", "count-games"}

// phaseFile is the part of a phase dir's phase.json this tool reads.
type phaseFile struct {
	Format string `json:"format"`
	Phase  string `json:"phase"`
}

type plrDiff struct {
	Format     string `json:"format"`
	DrawsMatch bool   `json:"draws_match"`
	// Players lists every miss: a field, a missing row, a line outside the rows,
	// or, when there is none of those, the first line whose bytes differ.
	Players []plrDiffEntry `json:"players"`
	// LoadRolled lists the differences that do not count as a miss: the height and
	// weight JSB rolled before the recording started. See splitLoadRolled.
	LoadRolled []plrDiffEntry `json:"load_rolled"`
	// JunkRatings lists the other differences that do not count as a miss: the
	// junk turnover ratings Camp saves in empty slots. See splitJunkRatings.
	// Their extra digits make JSB's rows longer, so JSB covers more of the old file.
	// alignJunkWidth leaves those old bytes out too.
	JunkRatings []plrDiffEntry `json:"junk_ratings"`
}

// runOffseasonCmd checks the flags of offseason mode and returns the exit code.
func runOffseasonCmd(fs *flag.FlagSet, phase, phaseDir, outDir string, stdout io.Writer, warn func(string, ...any)) int {
	set := map[string]bool{}
	fs.Visit(func(f *flag.Flag) { set[f.Name] = true })
	for _, name := range gameDayFlags {
		if set[name] {
			warn("-offseason does not take -%s", name)
			return exitUsage
		}
	}
	fn, ok := offseasonPhases[phase]
	if !ok {
		warn("unknown -offseason value %q (want end-season or camp)", phase)
		return exitUsage
	}
	for _, r := range []struct{ name, val string }{{"phase-dir", phaseDir}, {"out", outDir}} {
		if r.val == "" {
			warn("missing -%s", r.name)
			return exitUsage
		}
	}
	if err := runOffseason(fn, offseasonSiteFn, phase, phaseDir, outDir, stdout); err != nil {
		warn("%v", err)
		return exitInput
	}
	return exitOK
}

// runOffseason replays one recorded phase dir. It writes the engine's draw log
// and the .plr compare to outDir and prints the draw report to stdout.
func runOffseason(fn phaseFunc, site func(string) string, phase, dir, outDir string, stdout io.Writer) error {
	pf, err := readPhaseFile(filepath.Join(dir, "phase.json"))
	if err != nil {
		return err
	}
	if pf.Phase != phase {
		return fmt.Errorf("phase.json names phase %q, -offseason names %q", pf.Phase, phase)
	}

	pre, err := loadPhaseFiles(dir)
	if err != nil {
		return err
	}
	postPLR, err := os.ReadFile(filepath.Join(dir, "post", "IBL5.plr"))
	if err != nil {
		return err
	}
	// The compare does not use post/IBL5.lge, but a phase dir without it is
	// incomplete.
	if _, err := os.ReadFile(filepath.Join(dir, "post", "IBL5.lge")); err != nil {
		return err
	}

	rf, err := readReplay(filepath.Join(dir, "replay.json"))
	if err != nil {
		return err
	}
	if len(rf.Games) != 1 {
		return fmt.Errorf("offseason replay has %d value lists, want 1", len(rf.Games))
	}
	values := rf.Games[0]
	jsbFns, err := readCallerLog(dir, len(values))
	if err != nil {
		return err
	}

	res, err := runPhase(fn, pre, values)
	if err != nil {
		return fmt.Errorf("replay %s: %w", phase, err)
	}

	var draws bytes.Buffer
	if err := writeDrawLinesWith(&draws, 0, values, gameOut{Draws: res.draws, Exhausted: res.exhausted}, site); err != nil {
		return err
	}

	rep := checkDraws(jsbFns, engDrawsFrom(res, site))
	// An exhausted run made no .plr, so it reports the draw miss alone.
	entries, loadRolled, junk := make([]plrDiffEntry, 0), make([]plrDiffEntry, 0), make([]plrDiffEntry, 0)
	if res.exhausted == nil {
		engPLR := res.post.PLR
		if phase == "camp" {
			if engPLR, err = alignJunkWidth(pre.PLR, postPLR, engPLR); err != nil {
				return err
			}
		}
		if entries, err = diffPLR(postPLR, engPLR); err != nil {
			return err
		}
		if entries, loadRolled, err = splitLoadRolled(pre.PLR, entries); err != nil {
			return err
		}
		if phase == "camp" {
			entries, junk = splitJunkRatings(entries)
		}
		// An empty players list must mean the files match, byte for byte, outside the
		// columns in the other two lists. A list of "line" entries alone must mean the
		// same of the rows.
		entries = addByteDiff(entries, postPLR, engPLR, slices.Concat(loadRolled, junk))
	}

	// Write only after every check passed, so a refused run leaves no files.
	if err := os.MkdirAll(outDir, 0o755); err != nil {
		return fmt.Errorf("create %q: %w", outDir, err)
	}
	if err := os.WriteFile(filepath.Join(outDir, "engine_draws.jsonl"), draws.Bytes(), 0o644); err != nil {
		return err
	}
	diff := plrDiff{Format: plrDiffFormat, DrawsMatch: rep.Match, Players: entries, LoadRolled: loadRolled, JunkRatings: junk}
	if err := writeJSON(filepath.Join(outDir, "plr_diff.json"), diff); err != nil {
		return err
	}
	return json.NewEncoder(stdout).Encode(rep)
}

// addByteDiff appends the first byte difference when no entry names a row. A
// "line" entry already reports a line outside the rows, so beside one only the
// rows are compared.
func addByteDiff(entries []plrDiffEntry, jsb, eng []byte, listed []plrDiffEntry) []plrDiffEntry {
	if len(entries) == 0 {
		if d, ok := byteDiff(jsb, eng, listed); ok {
			entries = append(entries, d)
		}
	} else if onlyLineEntries(entries) {
		if d, ok := lineByteDiff(rowLines(jsb), rowLines(eng), listed); ok {
			entries = append(entries, d)
		}
	}
	return entries
}

// onlyLineEntries reports whether there are entries and every one is a "line" entry.
func onlyLineEntries(entries []plrDiffEntry) bool {
	return len(entries) > 0 && !slices.ContainsFunc(entries, func(d plrDiffEntry) bool { return d.Field != "line" })
}

// loadPhaseFiles reads the files a phase starts from. A phase dir must have the
// .plr and .lge. A missing .frn, .ret, .sch or .bud gives a nil field.
//
// The .bud comes only from pre/. End Season empties the money it is read for, so the
// copy in save/ may hold 0 where the phase started from a real number.
func loadPhaseFiles(dir string) (offseason.Files, error) {
	prePLR, err := os.ReadFile(filepath.Join(dir, "pre", "IBL5.plr"))
	if err != nil {
		return offseason.Files{}, err
	}
	preLGE, err := os.ReadFile(filepath.Join(dir, "pre", "IBL5.lge"))
	if err != nil {
		return offseason.Files{}, err
	}
	preFRN, err := readSaveFile(dir, "IBL5.frn")
	if err != nil {
		return offseason.Files{}, err
	}
	preRET, err := readSaveFile(dir, "IBL5.ret")
	if err != nil {
		return offseason.Files{}, err
	}
	preSCH, err := readSaveFile(dir, "IBL5.sch")
	if err != nil {
		return offseason.Files{}, err
	}
	preBUD, err := os.ReadFile(filepath.Join(dir, "pre", "IBL5.bud"))
	if err != nil && !errors.Is(err, fs.ErrNotExist) {
		return offseason.Files{}, err
	}
	return offseason.Files{PLR: prePLR, LGE: preLGE, FRN: preFRN, RET: preRET, SCH: preSCH, BUD: preBUD}, nil
}

// readSaveFile reads an optional file of a phase dir. It looks in pre/ first. An
// older recording has only the .plr and .lge there, so it looks in save/ next, the
// copy taken after the phase, which the phase may have changed. It returns nil when
// both lack the file.
func readSaveFile(dir, name string) ([]byte, error) {
	for _, sub := range []string{"pre", "save"} {
		data, err := os.ReadFile(filepath.Join(dir, sub, name))
		if !errors.Is(err, fs.ErrNotExist) {
			return data, err
		}
	}
	return nil, nil
}

func readPhaseFile(path string) (phaseFile, error) {
	data, err := os.ReadFile(path)
	if err != nil {
		return phaseFile{}, fmt.Errorf("open %q: %w", path, err)
	}
	var pf phaseFile
	if err := json.Unmarshal(data, &pf); err != nil {
		return phaseFile{}, fmt.Errorf("parse %q: %w", path, err)
	}
	if pf.Format != offseasonPhaseFormat {
		return phaseFile{}, fmt.Errorf("phase format %q, want %q", pf.Format, offseasonPhaseFormat)
	}
	return pf, nil
}
