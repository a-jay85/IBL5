package main

import (
	"bytes"
	"encoding/json"
	"strings"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/rng"
)

func TestDrawLineCarriesFingerprint(t *testing.T) {
	out := gameOut{Draws: []rng.Draw{
		{
			API: "raw", Value: 11, Caller: "sim.a",
			Chain: []string{"sim.a", "sim.b", "sim.c"},
			State: map[string]any{"clock": 700, "bands": []float64{0.5, 0.25, 0.125, 0.125}},
		},
		{API: "raw", Value: 12, Caller: "sim.a"},
	}}
	var buf bytes.Buffer
	if err := writeDrawLines(&buf, 3, []int{11, 12}, out); err != nil {
		t.Fatal(err)
	}
	lines := strings.Split(strings.TrimSpace(buf.String()), "\n")
	if len(lines) != 2 {
		t.Fatalf("lines = %d, want 2:\n%s", len(lines), buf.String())
	}
	var first map[string]any
	if err := json.Unmarshal([]byte(lines[0]), &first); err != nil {
		t.Fatal(err)
	}
	chain, ok := first["chain"].([]any)
	if !ok || len(chain) != 3 || chain[0] != "sim.a" || chain[2] != "sim.c" {
		t.Fatalf("chain = %v, want [sim.a sim.b sim.c]", first["chain"])
	}
	st, ok := first["st"].(map[string]any)
	if !ok || st["clock"] != float64(700) {
		t.Fatalf("st = %v, want clock 700", first["st"])
	}
	if b, ok := st["bands"].([]any); !ok || len(b) != 4 {
		t.Fatalf("st.bands = %v, want 4 weights", st["bands"])
	}
	if strings.Contains(lines[1], `"chain"`) || strings.Contains(lines[1], `"st"`) {
		t.Fatalf("empty fingerprint not omitted: %s", lines[1])
	}
	var second map[string]any
	if err := json.Unmarshal([]byte(lines[1]), &second); err != nil {
		t.Fatal(err)
	}
	for _, k := range []string{"game", "i", "api", "n", "v", "caller", "fn"} {
		if _, ok := second[k]; !ok {
			t.Fatalf("line 2 lost key %q: %s", k, lines[1])
		}
	}
}
