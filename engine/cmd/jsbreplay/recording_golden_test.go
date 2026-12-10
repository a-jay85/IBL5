package main

import (
	"bufio"
	"bytes"
	"compress/gzip"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"reflect"
	"strings"
	"testing"
)

// goldenRecording is the JSB recording whose 7 Sim Day presses the engine
// replays draw for draw.
const goldenRecording = "rec-20261210-0439"

// recordingDirEnv names the directory of that recording in the private
// jsb-native repo: <jsb-native>/parity/recordings/rec-20261210-0439. Whole-day
// recordings stay there (ADR-0286), so IBL5 commits only what JSB produced: the
// box scores from its .sco, and the count and wrapper order of its draws.
//
//	JSB_RECORDING_DIR=... go test ./cmd/jsbreplay -run RecordingGolden
const recordingDirEnv = "JSB_RECORDING_DIR"

// recordingGolden holds JSB's values only. The engine never writes it, so there
// is no -update flag: a mismatch means the engine left JSB.
type recordingGolden struct {
	Recording string `json:"recording"`
	Days      []struct {
		Day   int `json:"day"`
		Games []struct {
			Draws     int     `json:"draws"`
			FnsSHA256 string  `json:"fns_sha256"` // of the draw wrapper names, newline-joined
			Box       gameBox `json:"box"`
		} `json:"games"`
	} `json:"days"`
}

func loadRecordingGolden(t *testing.T) recordingGolden {
	t.Helper()
	data, err := os.ReadFile(filepath.Join("testdata", goldenRecording+".golden.json"))
	if err != nil {
		t.Fatal(err)
	}
	var g recordingGolden
	if err := json.Unmarshal(data, &g); err != nil {
		t.Fatal(err)
	}
	return g
}

// TestRecordingGoldenAddsUp checks the committed JSB values without the
// recording: every press is there, and each team's player lines sum to the score
// JSB wrote.
func TestRecordingGoldenAddsUp(t *testing.T) {
	g := loadRecordingGolden(t)
	if g.Recording != goldenRecording || len(g.Days) != 7 {
		t.Fatalf("recording %q with %d days, want %q with 7", g.Recording, len(g.Days), goldenRecording)
	}
	for i, d := range g.Days {
		if d.Day != i+1 || len(d.Games) == 0 {
			t.Errorf("entry %d: day %d with %d games", i, d.Day, len(d.Games))
		}
		for k, game := range d.Games {
			points := map[int]int{}
			for _, p := range game.Box.Players {
				points[p.Team] += 2*p.TwoM + 3*p.Thr + p.FTM
			}
			if v, h := points[game.Box.Visitor], points[game.Box.Home]; v != game.Box.VisitorScore || h != game.Box.HomeScore {
				t.Errorf("day %d game %d: players score %d-%d, box says %d-%d",
					d.Day, k, v, h, game.Box.VisitorScore, game.Box.HomeScore)
			}
			if game.Draws == 0 || len(game.FnsSHA256) != 2*sha256.Size {
				t.Errorf("day %d game %d: draws %d, fns_sha256 %q", d.Day, k, game.Draws, game.FnsSHA256)
			}
		}
	}
}

// gunzipInto unpacks src into dir/name and returns the new path.
func gunzipInto(t *testing.T, src, dir, name string) string {
	t.Helper()
	data, err := os.ReadFile(src)
	if err != nil {
		t.Fatal(err)
	}
	zr, err := gzip.NewReader(bytes.NewReader(data))
	if err != nil {
		t.Fatalf("%s: %v", src, err)
	}
	raw, err := io.ReadAll(zr)
	if err != nil {
		t.Fatalf("%s: %v", src, err)
	}
	dst := filepath.Join(dir, name)
	if err := os.WriteFile(dst, raw, 0o644); err != nil {
		t.Fatal(err)
	}
	return dst
}

// engineDraws returns the draw count and the fns_sha256 of each game in an
// engine_draws.jsonl. A draw past the recorded values fails the test.
func engineDraws(t *testing.T, path string, games int) (counts []int, sums []string) {
	t.Helper()
	data, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	fns := make([][]string, games)
	sc := bufio.NewScanner(bytes.NewReader(data))
	sc.Buffer(nil, 1<<24)
	for sc.Scan() {
		var line struct {
			Game      int    `json:"game"`
			I         int    `json:"i"`
			API       string `json:"api"`
			Fn        string `json:"fn"`
			Caller    string `json:"caller"`
			Exhausted bool   `json:"exhausted"`
		}
		if err := json.Unmarshal(sc.Bytes(), &line); err != nil {
			t.Fatal(err)
		}
		if line.Game < 0 || line.Game >= games {
			t.Fatalf("draw log names game %d of %d", line.Game, games)
		}
		if line.Exhausted || line.API != "raw" {
			t.Errorf("game %d draw %d: exhausted=%v api=%q caller=%s", line.Game, line.I, line.Exhausted, line.API, line.Caller)
		}
		fns[line.Game] = append(fns[line.Game], line.Fn)
	}
	if err := sc.Err(); err != nil {
		t.Fatal(err)
	}
	for _, f := range fns {
		sum := sha256.Sum256([]byte(strings.Join(f, "\n")))
		counts = append(counts, len(f))
		sums = append(sums, hex.EncodeToString(sum[:]))
	}
	return counts, sums
}

// TestRecordingGoldenReplay replays all 7 presses of the JSB recording and
// requires JSB's exact box scores and draw sequence for every game.
func TestRecordingGoldenReplay(t *testing.T) {
	rec := os.Getenv(recordingDirEnv)
	if rec == "" {
		t.Skipf("set %s to jsb-native's parity/recordings/%s to run", recordingDirEnv, goldenRecording)
	}
	if base := filepath.Base(filepath.Clean(rec)); base != goldenRecording {
		t.Fatalf("%s names %q, want the %s directory", recordingDirEnv, base, goldenRecording)
	}
	carried := "" // the energy records the press before left
	for _, d := range loadRecordingGolden(t).Days {
		snap := filepath.Join(rec, "snap", fmt.Sprintf("day%d", d.Day))
		next := filepath.Join(rec, "snap", fmt.Sprintf("day%d", d.Day+1))
		in, out := t.TempDir(), t.TempDir()
		plr := gunzipInto(t, filepath.Join(snap, "IBL5.plr.gz"), in, "league.plr")
		sch := gunzipInto(t, filepath.Join(snap, "IBL5.sch.gz"), in, "league.sch")
		plb := gunzipInto(t, filepath.Join(snap, "IBL5.plb.gz"), in, "league.plb")
		pre := gunzipInto(t, filepath.Join(snap, "IBL5.sco.gz"), in, "pre.sco")
		post := gunzipInto(t, filepath.Join(next, "IBL5.sco.gz"), in, "post.sco")
		replay := gunzipInto(t, filepath.Join(rec, fmt.Sprintf("day%d", d.Day), "replay.json.gz"), in, "replay.json")
		if carried != "" {
			data, err := os.ReadFile(carried)
			if err != nil {
				t.Fatal(err)
			}
			if err := os.WriteFile(filepath.Join(in, energyRecordsFile), data, 0o644); err != nil {
				t.Fatal(err)
			}
		}
		if err := replayDay(plr, sch, plb, pre, post, replay, out); err != nil {
			t.Fatalf("day %d: %v", d.Day, err)
		}
		carried = filepath.Join(out, energyRecordsFile)

		data, err := os.ReadFile(filepath.Join(out, "engine_box.json"))
		if err != nil {
			t.Fatal(err)
		}
		var boxes []gameBox
		if err := json.Unmarshal(data, &boxes); err != nil {
			t.Fatal(err)
		}
		if len(boxes) != len(d.Games) {
			t.Fatalf("day %d: engine played %d games, JSB played %d", d.Day, len(boxes), len(d.Games))
		}
		counts, sums := engineDraws(t, filepath.Join(out, "engine_draws.jsonl"), len(d.Games))
		for k, want := range d.Games {
			if counts[k] != want.Draws || sums[k] != want.FnsSHA256 {
				t.Errorf("day %d game %d: engine draws (%d, %s), JSB (%d, %s)", d.Day, k, counts[k], sums[k], want.Draws, want.FnsSHA256)
			}
			if !reflect.DeepEqual(boxes[k], want.Box) {
				t.Errorf("day %d game %d: box score differs\nengine %+v\nJSB    %+v", d.Day, k, boxes[k], want.Box)
			}
		}
	}
}
