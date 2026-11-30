package bundle

import (
	"encoding/json"
	"strings"
	"testing"
)

func TestTeamStrategyAdjOmitEmpty(t *testing.T) {
	zero, err := json.Marshal(Team{})
	if err != nil {
		t.Fatalf("marshal zero team: %v", err)
	}
	if strings.Contains(string(zero), "strategy_adj") {
		t.Errorf("zero team marshals a strategy_adj key: %s", zero)
	}

	set, err := json.Marshal(Team{StrategyAdj: 4})
	if err != nil {
		t.Fatalf("marshal team: %v", err)
	}
	if !strings.Contains(string(set), `"strategy_adj":4`) {
		t.Errorf("team with StrategyAdj 4 marshals %s, want \"strategy_adj\":4", set)
	}

	var got Team
	if err := json.Unmarshal([]byte(`{"teamid":1}`), &got); err != nil {
		t.Fatalf("unmarshal: %v", err)
	}
	if got.StrategyAdj != 0 {
		t.Errorf("missing key decodes to %d, want 0", got.StrategyAdj)
	}
}
