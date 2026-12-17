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
)

const jsbDrawsName = "jsb_draws.json"

const jsbDrawsGzName = "jsb_draws.json.gz"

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

// readCallerLog reads the JSB function of every recorded draw from the phase
// dir, plain or gzipped.
func readCallerLog(dir string) ([]string, error) {
	path := filepath.Join(dir, jsbDrawsName)
	data, err := os.ReadFile(path)
	if errors.Is(err, fs.ErrNotExist) {
		path = filepath.Join(dir, jsbDrawsGzName)
		data, err = readGzip(path)
	}
	if err != nil {
		return nil, fmt.Errorf("caller log %q: %w", path, err)
	}
	var games [][][]json.RawMessage
	if err := json.Unmarshal(data, &games); err != nil {
		return nil, fmt.Errorf("parse %q: %w", path, err)
	}
	if len(games) != 1 {
		return nil, fmt.Errorf("%q has %d game lists, want 1", path, len(games))
	}
	fns := make([]string, 0, len(games[0]))
	for i, entry := range games[0] {
		var fn string
		if len(entry) == 0 {
			return nil, fmt.Errorf("%q: entry %d is empty", path, i)
		}
		if err := json.Unmarshal(entry[0], &fn); err != nil {
			return nil, fmt.Errorf("%q: entry %d fn: %w", path, i, err)
		}
		fns = append(fns, fn)
	}
	return fns, nil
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
