package sim

import (
	"encoding/json"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
)

// Counts printed by the Phase 1 jq run over both pl-0010 captures.
const (
	pl0010PlayNormalRecords    = 1902 // play type 1, normal possession
	pl0010PlayGameStartRecords = 9    // play type 6, first call of a game
)

// TestPl0010CapturesHoldNoPriorHandler pins that headless JSB passes prior
// handler 0 to every ball-handler pick. FUN_004d8570 overwrites the held
// handler +0x4c1c from lineup entry +0x63a8 at the top of every normal call
// (92937-92939), and only UI code sets +0x63a8 (25608). A non-zero prior here
// means a capture took the UI path that a-jay85/IBL5-backlog#2005 covers, and
// the engine's take-and-drop of the game-start pick in simGame would need
// revisiting. The two files are named on purpose; never glob the directory.
func TestPl0010CapturesHoldNoPriorHandler(t *testing.T) {
	names := []string{"pl-0010.jsonl", "pl-0010-d322a86.jsonl"}
	byPlay := map[int]int{}
	for _, name := range names {
		c := jsbtrace.MustLoad(t, name)
		if len(c.Records) == 0 {
			t.Fatalf("%s: capture holds no records", name)
		}
		for i, rec := range c.Records {
			var in struct {
				PrevHandler *int `json:"prev_handler"`
				PlayType    *int `json:"play_type"`
			}
			if err := json.Unmarshal(rec.In, &in); err != nil {
				t.Fatalf("%s record %d: decode in: %v", name, i, err)
			}
			if in.PrevHandler == nil || in.PlayType == nil {
				t.Fatalf("%s record %d: missing prev_handler or play_type", name, i)
			}
			if *in.PrevHandler != 0 {
				t.Errorf("%s record %d (play %d): prev_handler %d, want 0", name, i, *in.PlayType, *in.PrevHandler)
			}
			byPlay[*in.PlayType]++
		}
	}
	if byPlay[1] != pl0010PlayNormalRecords {
		t.Errorf("play type 1 records = %d, want %d", byPlay[1], pl0010PlayNormalRecords)
	}
	if byPlay[6] != pl0010PlayGameStartRecords {
		t.Errorf("play type 6 records = %d, want %d", byPlay[6], pl0010PlayGameStartRecords)
	}
}
