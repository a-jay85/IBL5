// The offseason draw check. It ports the finder's rules (_scan_game in
// jsb-native tools/parity_loop/diverge.py) for one game, game 0, and matches on
// the JSB function only, as the finder does.

package main

import (
	"compress/gzip"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"os"
	"path/filepath"
	"strings"
)

const jsbDrawsName = "jsb_draws.json"

const jsbDrawsGzName = "jsb_draws.json.gz"

const (
	jsbCallersName   = "jsb_callers.json"
	jsbCallersGzName = "jsb_callers.json.gz"
	jsbCallersFormat = "jsb-callers/1"
)

// engDraw is one engine draw as the check sees it.
type engDraw struct {
	fn, caller, api string
	exhausted       bool
}

// drawReport keeps the finder's _report keys so the loop reads one shape.
type drawReport struct {
	Match        bool   `json:"match"`
	Kind         string `json:"kind"`
	Game         int    `json:"game"`
	Index        int    `json:"index"`
	GlobalIndex  int    `json:"global_index"`
	JSBFn        string `json:"jsb_fn"`
	EngineCaller string `json:"engine_caller"`
	EngineFn     string `json:"engine_fn"`
	Target       string `json:"target"`
	Note         string `json:"note"`
	MatchedDraws int    `json:"matched_draws"`
	TotalDraws   int    `json:"total_draws"`
}

// checkDraws compares the engine's draws with JSB's caller log and reports the
// first miss.
func checkDraws(jsb []string, eng []engDraw) drawReport {
	for i := 0; ; i++ {
		if i >= len(eng) && i >= len(jsb) {
			return drawReport{Match: true, MatchedDraws: i, TotalDraws: len(jsb)}
		}
		switch {
		case i >= len(eng):
			return missAt(jsb, eng, i, "missing-draw", "")
		case i >= len(jsb) || eng[i].exhausted:
			return missAt(jsb, eng, i, "extra-draw", "")
		case eng[i].fn == jsb[i]:
			if eng[i].api != "raw" {
				return missAt(jsb, eng, i, "value-use", "")
			}
		case i+1 < len(jsb) && eng[i].fn == jsb[i+1]:
			return missAt(jsb, eng, i, "missing-draw", "")
		case i+1 < len(eng) && eng[i+1].fn == jsb[i]:
			return missAt(jsb, eng, i, "extra-draw", "")
		default:
			return missAt(jsb, eng, i, "value-use", "caller-mismatch")
		}
	}
}

// missAt builds the report for a miss at index i. Its target is the routine to
// work on: the engine's for an extra draw, else JSB's.
func missAt(jsb []string, eng []engDraw, i int, kind, note string) drawReport {
	rep := drawReport{
		Kind: kind, Index: i, GlobalIndex: i, Note: note,
		MatchedDraws: i, TotalDraws: len(jsb),
	}
	if i < len(jsb) {
		rep.JSBFn = jsb[i]
	}
	if i < len(eng) {
		rep.EngineCaller, rep.EngineFn = eng[i].caller, eng[i].fn
	}
	switch {
	case kind != "extra-draw":
		rep.Target = rep.JSBFn
	case rep.EngineFn != "":
		rep.Target = rep.EngineFn
	case i > 0 && i-1 < len(jsb):
		rep.Target = jsb[i-1]
	}
	return rep
}

// engDrawsFrom turns a phase run into the check's input. A run that ran out of
// values ends with the draw the engine still wanted.
func engDrawsFrom(res phaseRun, site func(string) string) []engDraw {
	out := make([]engDraw, 0, len(res.draws)+1)
	for _, d := range res.draws {
		out = append(out, engDraw{fn: site(d.Caller), caller: d.Caller, api: d.API})
	}
	if res.exhausted != nil {
		out = append(out, engDraw{fn: site(res.exhausted.Caller), caller: res.exhausted.Caller, api: res.exhausted.API, exhausted: true})
	}
	return out
}

// readCallerLog names the JSB routine behind each of the want recorded draws.
//
// jsb_draws names the function that produced the value. For most draws that is
// a random-number wrapper, while offseason.DrawSites names the routine that
// called the wrapper. So a wrapper draw takes its name from the caller address
// in jsb_callers, and any other draw keeps the name in jsb_draws.
func readCallerLog(dir string, want int) ([]string, error) {
	fns, drawsPath, err := readDrawFns(dir)
	if err != nil {
		return nil, err
	}
	if len(fns) != want {
		return nil, fmt.Errorf("caller log %q has %d draws, replay.json has %d", drawsPath, len(fns), want)
	}
	log, addrs, callersPath, err := readCallerAddrs(dir)
	if err != nil {
		return nil, err
	}
	if len(addrs) != want {
		return nil, fmt.Errorf("caller log %q has %d draws, replay.json has %d", callersPath, len(addrs), want)
	}
	wrappers := make(map[string]bool, len(log.Wrappers))
	for _, w := range log.Wrappers {
		wrappers["FUN_"+strings.TrimPrefix(w, "0x")] = true
	}
	for i, fn := range fns {
		if !wrappers[fn] {
			continue
		}
		if addrs[i] == nil {
			return nil, fmt.Errorf("caller log %q: draw %d came through wrapper %s but has no caller address", callersPath, i, fn)
		}
		fns[i] = routineAt(*addrs[i])
	}
	return fns, nil
}

// readDrawFns reads the function that produced each recorded draw.
func readDrawFns(dir string) ([]string, string, error) {
	data, path, err := readPlainOrGzip(dir, jsbDrawsName, jsbDrawsGzName)
	if err != nil {
		return nil, path, err
	}
	var games [][][]json.RawMessage
	if err := json.Unmarshal(data, &games); err != nil {
		return nil, path, fmt.Errorf("parse %q: %w", path, err)
	}
	if len(games) != 1 {
		return nil, path, fmt.Errorf("%q has %d game lists, want 1", path, len(games))
	}
	fns := make([]string, 0, len(games[0]))
	for i, entry := range games[0] {
		var fn string
		if len(entry) == 0 {
			return nil, path, fmt.Errorf("%q: entry %d is empty", path, i)
		}
		if err := json.Unmarshal(entry[0], &fn); err != nil {
			return nil, path, fmt.Errorf("%q: entry %d fn: %w", path, i, err)
		}
		fns = append(fns, fn)
	}
	return fns, path, nil
}

// callersFile is jsb_callers.json: the random-number wrappers, and for each draw
// an address inside the routine that called one. The address is null for a draw
// that did not go through a wrapper.
type callersFile struct {
	Format   string     `json:"format"`
	Wrappers []string   `json:"wrappers"`
	Games    [][]*int64 `json:"games"`
}

func readCallerAddrs(dir string) (callersFile, []*int64, string, error) {
	data, path, err := readPlainOrGzip(dir, jsbCallersName, jsbCallersGzName)
	if err != nil {
		return callersFile{}, nil, path, err
	}
	var log callersFile
	if err := json.Unmarshal(data, &log); err != nil {
		return callersFile{}, nil, path, fmt.Errorf("parse %q: %w", path, err)
	}
	if log.Format != jsbCallersFormat {
		return callersFile{}, nil, path, fmt.Errorf("%q has format %q, want %q", path, log.Format, jsbCallersFormat)
	}
	if len(log.Games) != 1 {
		return callersFile{}, nil, path, fmt.Errorf("%q has %d game lists, want 1", path, len(log.Games))
	}
	return log, log.Games[0], path, nil
}

// readPlainOrGzip reads dir/plain, or dir/zipped when there is no plain file. It
// also returns the path it used.
func readPlainOrGzip(dir, plain, zipped string) ([]byte, string, error) {
	path := filepath.Join(dir, plain)
	data, err := os.ReadFile(path)
	if errors.Is(err, fs.ErrNotExist) {
		path = filepath.Join(dir, zipped)
		data, err = readGzip(path)
	}
	if err != nil {
		return nil, path, fmt.Errorf("caller log %q: %w", path, err)
	}
	return data, path, nil
}

func readGzip(path string) (data []byte, err error) {
	f, err := os.Open(path)
	if err != nil {
		return nil, err
	}
	defer func() { err = errors.Join(err, f.Close()) }()
	zr, err := gzip.NewReader(f)
	if err != nil {
		return nil, err
	}
	return io.ReadAll(zr)
}
