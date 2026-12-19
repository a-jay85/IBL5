package offseason

import (
	"errors"
	"fmt"
	"math"
	"strconv"
	"strings"
)

const (
	// teamBlocks is the number of 30-slot team blocks in slots 1 to 960.
	teamBlocks    = 32
	slotsPerBlock = 30
	// firstFreeAgent starts the 360 free agent slots, which end at
	// lastSavedBlank.
	firstFreeAgent = lastAverageSlot + 1
	// fullRoster is how many players a team keeps in Training Camp.
	fullRoster = 15
)

// The .frn file holds 1000 bytes per team. The team's budget is the number at
// byte 116.
const (
	frnRecordLen = 1000
	offFrnBudget = 116
	widthBudget  = 4
)

// retNames is how many lines of the .ret file JSB reads. Each line is a player's
// name, a space and the player's pid, and an unused line is " 0".
const retNames = 32

// reorderRosters ports the part of Finalize Team Rosters (FUN_0045d9e0) that
// runs before loop B and makes no draw. It empties the slots of players JSB
// drops (FUN_004608c0), then sorts and packs each team block and the free
// agents. FUN_004603a0 releases a team's 16th player and everyone after him into
// the free agents (decompile 45751-45813). Loop B rolls 14 more times for a slot that holds a player, so a player
// in the wrong slot moves every later draw.
//
// An empty frn leaves every player in place, because the team sort needs the
// budgets. An empty ret drops nobody for retiring.
func reorderRosters(ro *roster, frn, ret []byte) error {
	if len(frn) == 0 {
		return nil
	}
	budgets, err := teamBudgets(frn)
	if err != nil {
		return err
	}
	retired := retiredNames(ret)
	values := perGameValues(ro)
	// agents starts with the released players, in team order, as JSB's list does.
	var agents []int
	var kept [][]int
	for team := 1; team <= teamBlocks; team++ {
		first := (team-1)*slotsPerBlock + 1
		if first > lastTeamSlot {
			break // no team owns these slots, and JSB leaves them alone
		}
		var block []rosterKey
		for slot := first; slot < first+slotsPerBlock; slot++ {
			if rollsStats(ro.at(slot), retired) {
				block = append(block, teamSortKey(ro.at(slot), slot, values[slot], budgets[team-1]))
			}
		}
		order := sortTeam(block)
		if len(order) > fullRoster {
			agents = append(agents, order[fullRoster:]...)
			order = order[:fullRoster]
		}
		kept = append(kept, order)
	}
	for slot := firstFreeAgent; slot <= lastSavedBlank; slot++ {
		if rollsStats(ro.at(slot), retired) {
			agents = append(agents, slot)
		}
	}
	sortFreeAgents(agents, func(slot int) float64 { return values[slot] })
	// The free agents go first: a released player is still in his team's slots.
	if err := ro.pack(firstFreeAgent, lastSavedBlank, agents); err != nil {
		return err
	}
	for i, order := range kept {
		first := i*slotsPerBlock + 1
		if err := ro.pack(first, first+slotsPerBlock-1, order); err != nil {
			return err
		}
	}
	return nil
}

// rollsStats reports whether a player keeps a slot through FUN_004608c0, and so
// gets the 14 stat rolls of loop B. A record with no player gets none.
func rollsStats(rec record, retired map[string]bool) bool {
	return rec.named() && playsEnough(rec) && !retired[retirementName(rec)]
}

// playsEnough is the first test of FUN_004608c0. JSB drops a player whose stat
// line is too thin to rate: too few shots or free throws made or tried.
func playsEnough(rec record) bool {
	s := rec.stats()
	// calcRatings writes the ratings, and JSB has not saved any at this point.
	scratch := record(append([]byte(nil), rec...))
	calcRatings(scratch)
	rating := func(i int) int { return scratch.num(offRatings+i*widthRating, widthRating) }
	return rating(0) >= 5 && rating(1) >= 1 && rating(2) >= 5 && s[colFGM] >= 5 && s[colFTM] >= 3
}

// retirementName is the player as FUN_005a07c0 writes him in the .ret file.
func retirementName(rec record) string {
	name := strings.TrimSpace(string(rec[offName : offName+widthName]))
	return name + " " + strconv.Itoa(rec.num(offPid, widthPid))
}

func retiredNames(ret []byte) map[string]bool {
	names := map[string]bool{}
	for i, l := range strings.Split(string(ret), "\r\n") {
		if i == retNames {
			break
		}
		names[strings.TrimSpace(l)] = true
	}
	return names
}

func teamBudgets(frn []byte) ([teamBlocks]int, error) {
	return teamNumbers("frn", frn, offFrnBudget, widthBudget)
}

// teamNumbers reads one number per team from a file of 1000-byte team records. The
// .frn and the .bud both have that shape.
func teamNumbers(file string, data []byte, off, width int) ([teamBlocks]int, error) {
	var out [teamBlocks]int
	for i := range out {
		at := i*frnRecordLen + off
		if len(data) < at+width {
			return out, fmt.Errorf("offseason: %s is %d bytes, too short for team %d", file, len(data), i+1)
		}
		text := strings.TrimSpace(string(data[at : at+width]))
		if text == "" && i*slotsPerBlock >= lastTeamSlot {
			continue // blocks 29 to 32 hold no team in this league
		}
		v, err := strconv.Atoi(text)
		if err != nil {
			return out, fmt.Errorf("offseason: %s number of team %d: %w", file, i+1, err)
		}
		out[i] = v
	}
	return out, nil
}

// rosterKey is what the team sort reads of one player.
type rosterKey struct {
	slot int
	pos  string
	key  float64
	// prospect marks a young player with room to grow. JSB never leaves one out.
	prospect bool
}

// teamSortKey rates a player for the team sort. It starts from the player's
// value per game, takes 1% off per year past 28, and adds growth room for a
// younger player. The last step adds the gap between the value and the pay left
// on the contract, which weighs more on a small budget.
func teamSortKey(rec record, slot int, perGame float64, budget int) rosterKey {
	age, peak := rec.num(offAge, widthAge), rec.num(offPeak, widthStat)
	talent, skill := rec.num(offTalent, widthPair), rec.num(offSkill, widthPair)
	potential := talent + skill + rec.num(offIntangibles, widthPair)

	v := perGame * (float64(potential+100-9) * 0.01)
	v *= math.Min(1, 1-float64(float64(age-28)*0.01))
	v *= float64(float64(28-min(age, 28))*3*0.01*float64(skill+1+talent+1)*0.25*0.5) + 1

	cy, total := rec.num(offContractYear, widthPair), rec.num(offTotalYears, widthPair)
	pay := 0
	for year := max(cy, 1); year <= min(total, 6); year++ {
		pay += rec.num(offSalary+(year-1)*widthStat, widthStat)
	}
	gap := math.Abs(float64(float64(total-cy+1)*v) - float64(float64(pay)*0.01))
	return rosterKey{
		slot: slot, pos: string(rec[offPos : offPos+widthPair]),
		key:      v + float64(gap*400/float64(budget)),
		prospect: peak-age >= 7 && potential > 11,
	}
}

// teamRounds are the passes the team sort makes: two players at each position,
// then up to ten more at any position.
var teamRounds = []struct {
	pos   string
	picks int
}{{"PG", 2}, {"SG", 2}, {"SF", 2}, {"PF", 2}, {" C", 2}, {"", 10}}

// sortTeam returns the slots of one team block in JSB's new order. Each pick
// takes the highest key left. In the last round a prospect beats every key, and
// the last prospect on the list wins over the ones before.
func sortTeam(block []rosterKey) []int {
	var order []int
	used := map[int]bool{}
	for _, round := range teamRounds {
		for n := 0; n < round.picks; n++ {
			best, bestKey := 0, -9999999.0
			for _, p := range block {
				switch {
				case used[p.slot] || (round.pos != "" && p.pos != round.pos):
				case round.pos == "" && p.prospect:
					best, bestKey = p.slot, 9999999
				case p.key > bestKey:
					best, bestKey = p.slot, p.key
				}
			}
			if best == 0 {
				break
			}
			used[best] = true
			order = append(order, best)
		}
	}
	return order
}

// sortFreeAgents sorts slots from the highest value down. It is JSB's own swap
// loop, kept as it is because it decides the order of equal players.
func sortFreeAgents(slots []int, value func(slot int) float64) {
	for i := range slots {
		for j := range slots {
			if value(slots[j]) < value(slots[i]) {
				slots[i], slots[j] = slots[j], slots[i]
			}
		}
	}
}

// emptySlot is what JSB saves from byte 4 on for a slot whose player it moved or
// dropped. emptyOut fills in the fields that go by slot.
const emptySlot = "                                22     0 0  27     0   1   0   0   0   0   0" +
	"   0   0   0   0   0   0   0   0 1 1 1 1 1 1 1 1 1 100000150   0   0   0   0" +
	"   0   0   0   0   0   0   0   0   0   0   0   0   0   0   0   0   0   0   0" +
	"   0   0   0   0   0   0   0   0   0 3 3 3 3 3 3 3 3 3 0 0 0 0   0   0   0  " +
	" 0   0   0   01111 0 00 0-1-10000 0 0 0 0 0 0 0 0 0 0 0 0     0     0     0 " +
	"    0     0     0     0     0     0     0     0     0    0    0    0    0   " +
	" 0    0    0    0    0    0    0    0    0    0    0                        " +
	"        051000 0  0  0  0  0  0  0  0  0  0  0  0 99  0 1 1 1 1 1 1 1 1"

// offLastTeam holds the team number less one, and an unsigned slot has -1.
const offLastTeam = 333

func emptyOut(rec record, slot int) error {
	copy(rec[offName:], emptySlot)
	if slot > lastAverageSlot {
		return nil
	}
	team := (slot-1)/slotsPerBlock + 1
	return errors.Join(
		rec.set(offTid, widthPair, team), rec.set(offTeam, widthPair, team),
		rec.set(offLastTeam, widthPair, team-1),
	)
}

// pack writes the records of the given slots into first, first+1 and so on, and
// empties the slots left over up to last.
func (ro *roster) pack(first, last int, order []int) error {
	moved := make([][]byte, len(order))
	for i, slot := range order {
		moved[i] = append([]byte(nil), ro.at(slot)[offName:]...)
	}
	for slot := first; slot <= last; slot++ {
		rec := ro.at(slot)
		i := slot - first
		switch {
		case i < len(moved) && rec == nil:
			return fmt.Errorf("offseason: plr has no record for slot %d", slot)
		case i < len(moved):
			copy(rec[offName:], moved[i])
		case rec != nil:
			if err := emptyOut(rec, slot); err != nil {
				return err
			}
		}
	}
	return nil
}
