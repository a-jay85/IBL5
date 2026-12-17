package offseason

import (
	"fmt"
	"maps"
	"strings"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// buildFRN makes a .frn that holds only each team's budget.
func buildFRN(budget string) []byte {
	team := strings.Repeat(" ", offFrnBudget) + fmt.Sprintf("%4s", budget)
	return []byte(strings.Repeat(fmt.Sprintf("%-1000s", team), teamBlocks))
}

// pidsBySlot lists the players left in the roster by slot.
func pidsBySlot(ro *roster) map[int]int {
	got := map[int]int{}
	for slot := range ro.slot {
		if rec := ro.at(slot); rec.named() {
			got[slot] = rec.num(offPid, widthPid)
		}
	}
	return got
}

func TestReorderRostersSortsAndPacks(t *testing.T) {
	at := func(slot, pid int, pos string, points int) player {
		p := starter(slot, pid, 28, 28)
		p.pos, p.stats[colFGM] = pos, points
		return p
	}
	thin := at(5, 5, "PG", 4) // too few shots made to rate
	retired := at(6, 6, "PG", 500)
	retired.name = "Old Star"
	prospect := at(7, 7, "PG", 100)
	prospect.age, prospect.peak = 20, 28
	prospect.talent, prospect.skill, prospect.intangibles = 5, 5, 5
	var blanks []player
	for _, slot := range []int{8, 9, 10, 963, 964, 1320, 1321, 850} {
		blanks = append(blanks, player{slot: slot, age: 40})
	}
	ro := buildRoster(t, append(blanks,
		at(1, 1, "C", 400), at(2, 2, "PG", 350), at(3, 3, "PG", 450), at(4, 4, "PG", 400),
		thin, retired, prospect,
		at(961, 61, "SF", 300), at(962, 62, "SF", 500), at(1300, 63, "SF", 400))...)
	if err := reorderRosters(ro, buildFRN("9999"), []byte("Old Star 6\r\n 0\r\n")); err != nil {
		t.Fatal(err)
	}
	// Two point guards come first, then the center, then the rest of the block.
	// The prospect goes ahead of the third guard in the last round.
	want := map[int]int{1: 3, 2: 4, 3: 1, 4: 7, 5: 2, 961: 62, 962: 63, 963: 61}
	if got := pidsBySlot(ro); !maps.Equal(got, want) {
		t.Errorf("players by slot = %v, want %v", got, want)
	}
	for slot, age := range map[int]int{6: 22, 10: 22, 964: 22, 1320: 22, 1321: 40, 850: 40} {
		if got := ro.at(slot).num(offAge, widthAge); got != age {
			t.Errorf("empty slot %d has age %d, want %d", slot, got, age)
		}
	}
	if team, last := ro.at(6).num(offTid, widthPair), ro.at(6).num(offLastTeam, widthPair); team != 1 || last != 0 {
		t.Errorf("empty slot 6 is on team %d with %d before it, want 1 and 0", team, last)
	}
	if team := ro.at(964).num(offTid, widthPair); team != 0 {
		t.Errorf("empty free agent slot is on team %d, want 0", team)
	}
}

func TestReorderRostersNeedsBudgets(t *testing.T) {
	ro := buildRoster(t, starter(2, 2, 25, 28), player{slot: 1})
	if err := reorderRosters(ro, nil, nil); err != nil || !ro.at(2).named() {
		t.Errorf("err = %v with no .frn, want nil and the player left in slot 2", err)
	}
	for name, frn := range map[string][]byte{"short": buildFRN("100")[:5000], "not a number": buildFRN("abc"), "blank": buildFRN("    ")} {
		if err := reorderRosters(ro, frn, nil); err == nil {
			t.Errorf("%s: want an error", name)
		}
		if _, err := Camp(Files{PLR: ro.bytes(), LGE: buildLGE(), FRN: frn}, rng.New(1)); err == nil {
			t.Errorf("%s: want an error from Camp", name)
		}
	}
}

func TestReorderRostersMissingRecord(t *testing.T) {
	// Slot 1 has no line, so the player in slot 2 has nowhere to go.
	ro := buildRoster(t, starter(2, 2, 25, 28))
	if err := reorderRosters(ro, buildFRN("100"), nil); err == nil {
		t.Error("want an error for a block with no record in slot 1")
	}
}

// TestLoopBSavesRollForEmptySlot pins that an empty slot keeps its slot roll as
// its games played, up to slot 1320.
func TestLoopBSavesRollForEmptySlot(t *testing.T) {
	ro := buildRoster(t, player{slot: 1}, player{slot: 1320}, player{slot: 1321})
	if err := campLoopB(ro, replay(t, 1440, raw(0.75))); err != nil {
		t.Fatal(err)
	}
	for slot, want := range map[int]int{1: 1, 1320: 1, 1321: 0} {
		if got := ro.at(slot).stats()[colGP]; got != want {
			t.Errorf("empty slot %d has %d games, want %d", slot, got, want)
		}
	}
}

func TestRateTeamRows(t *testing.T) {
	ro := buildRoster(t, starter(1441, 0, 25, 28), player{slot: 1469}, starter(1505, 0, 25, 28))
	if err := rateTeamRows(ro); err != nil {
		t.Fatal(err)
	}
	for slot, want := range map[int]int{1441: 0, 1469: 50, 1505: 50} {
		if got := ro.at(slot).num(offRatings, widthRating); got != want {
			t.Errorf("slot %d has a first rating of %d, want %d", slot, got, want)
		}
	}
}
