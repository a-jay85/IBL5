package offseason

import (
	"bytes"
	"errors"
	"fmt"

	"github.com/a-jay85/IBL5/engine/internal/rng"
	"github.com/a-jay85/IBL5/engine/internal/sim"
)

// The offseason day count JSB passes to FUN_00443d20 comes from the schedule file.
// These two values bound the guess End Season makes without that file. Real
// schedules also give counts below them, such as 183 and 123.
const (
	minOffseasonDays = 195
	maxOffseasonDays = 279
)

// maxSeasonGames is the length of a JSB season.
const maxSeasonGames = 82

// fullCondition is the condition of a player with no injury.
const fullCondition = 100

const (
	lgePhaseOff     = 12002
	lgePhaseCopyOff = 12004
	lgeTeamCountOff = 4002
)

// EndSeason applies JSB's End Season (FUN_00594ba0) to a save. It makes every
// draw JSB makes, in order. A draw source that runs out panics with
// *rng.ExhaustedError, which the caller reads as a draw shortfall.
func EndSeason(in Files, r *rng.RNG) (Files, error) {
	ro, err := parseRoster(in.PLR)
	if err != nil {
		return Files{}, err
	}
	vals, err := loadValuations(in.PLR)
	if err != nil {
		return Files{}, err
	}
	lge := append([]byte(nil), in.LGE...)
	days, err := offseasonDays(ro, in.SCH)
	if err != nil {
		return Files{}, err
	}
	if err := endSeasonConditioning(ro, seasonGames(ro), days, r); err != nil {
		return Files{}, err
	}
	if err := clearSigningFlags(ro); err != nil {
		return Files{}, err
	}
	// The names are taken now: JSB stores each retiree's name and pid as it rolls.
	ret := writeRet(ro, retirePass(ro, vals, r))
	// JSB adds the career stats and sets the team rows before the team pass, while
	// each record still holds the ratings from before development.
	if err := addCareerStats(ro); err != nil {
		return Files{}, err
	}
	// JSB names these rows as it opens the file, so the name checks see the new names.
	nameTeamRowsFromBlockAbove(ro)
	// Nothing in Files reads the name checks. The pinned trace test does.
	if _, err := setTeamCareerGames(ro); err != nil {
		return Files{}, err
	}
	if err := teamPass(ro, lge, in.BUD, r); err != nil {
		return Files{}, fmt.Errorf("offseason: team pass: %w", err)
	}
	if err := errors.Join(ageUp(ro), rateOldLines(ro), copyGroupRatings(ro)); err != nil {
		return Files{}, err
	}
	if err := developPass(ro, lge, r); err != nil {
		return Files{}, err
	}
	// TODO(gap season-end-rolls): the ages go to the new draft prospects, which
	// Files does not hold, so only the draws count here.
	_ = seasonEndRolls(seasonEndRollRecords, r)
	if err := setLgePhase(lge, '3'); err != nil {
		return Files{}, err
	}
	return Files{PLR: ro.bytes(), LGE: lge, RET: ret}, nil
}

// seasonGames is JSB's season length at +0xc9120: the most real-life games any
// player in slots 1 to 960 has, counting only a player with more than two
// real-life minutes a game. FUN_0043c680 works it out at decompile lines
// 29374-29475 when the league loads, so it comes from the .plr. The floor of 1
// keeps a roster with no real-life games from dividing by zero.
//
// backup.LeagueSeasonGames holds the same rule for the game sim's player type.
//
// A wrong value can change the draw count. playingTime sets the new games,
// minutes and turnovers from it, and turnoverFloor draws only for a line short
// of turnovers. One draw more or less there shifts every later draw.
func seasonGames(ro *roster) int {
	most := 1
	for slot := 1; slot <= lastAverageSlot; slot++ {
		rec := ro.at(slot)
		if !rec.named() {
			continue
		}
		if s := rec.stats(); s[colMIN] > 2*s[colGP] {
			most = max(most, s[colGP])
		}
	}
	return most
}

// offseasonDays gives the day count to take off each injury counter. JSB counts it
// from the schedule in FUN_0044b9f0 and passes it to FUN_00443d20 at line 181567.
//
// Without a schedule it is a guess. A shorter injury than the guess heals with no
// draw, and a counter inside the guessed span may or may not draw, so it is an
// error. A counter above the span makes no draw, but this takes 195 off it, so it
// can be saved up to 84 higher than JSB would save it.
func offseasonDays(ro *roster, sch []byte) (int, error) {
	if len(sch) == 0 {
		for slot := 0; slot <= maxSlot; slot++ {
			rec := ro.at(slot)
			if !rec.named() {
				continue
			}
			if c := rec.num(offCounter, widthStat); c >= minOffseasonDays && c <= maxOffseasonDays {
				return 0, &UndeterminedDrawsError{Site: "FUN_00443d20", Field: fmt.Sprintf("the offseason day count (slot %d is out %d days)", slot, c)}
			}
		}
		return minOffseasonDays, nil
	}
	return scheduleDays(sch)
}

// rollsConditioning says whether FUN_00443d20 (line 32212) rolls a player's
// condition. It does when the injury counter runs out on the last offseason day,
// and at no other time.
func rollsConditioning(counter, days int) bool {
	return counter == days
}

// endSeasonConditioning takes param days off each player's injury counter, as
// FUN_00443d20 does. A player whose counter lands on exactly 0 takes the
// conditioning roll. The rolled condition has no .plr byte, but a player at full
// condition loses the injury text.
func endSeasonConditioning(ro *roster, seasonGames, param int, r *rng.RNG) error {
	for slot := 0; slot <= maxSlot; slot++ {
		rec := ro.at(slot)
		if !rec.named() {
			continue
		}
		counter := rec.num(offCounter, widthStat)
		condition := fullCondition
		if rollsConditioning(counter, param) {
			condition = sim.ConditioningRoll(rec.num(offStatLine, widthStat), seasonGames, r)
		}
		if condition >= fullCondition {
			copy(rec[offInjury:offInjury+widthInjury], bytes.Repeat([]byte(" "), widthInjury))
		}
		if err := rec.set(offCounter, widthStat, max(counter-param, 0)); err != nil {
			return err
		}
	}
	return nil
}

// addCareerStats adds the season line at bytes 148-207 to the career totals at
// 438-511. It gives the saved totals of all 657 players in the real 06-07_36.
func addCareerStats(ro *roster) error {
	for slot := 1; slot <= lastPlayerSlot; slot++ {
		rec := ro.at(slot)
		if rec == nil {
			continue
		}
		for j := 0; j < statCount; j++ {
			season := rec.num(seasonGPOff+j*widthStat, widthStat)
			if season == 0 {
				continue
			}
			off, width := offCareerGP, widthStat
			if j > 0 {
				off, width = offCareerStats+(j-1)*widthCareer, widthCareer
			}
			if err := rec.set(off, width, rec.num(off, width)+season); err != nil {
				return err
			}
		}
	}
	return nil
}

// clearSigningFlags sets the free agent signing flag to 0 in slots 0 to 1440, as
// the first loop of End Season does (FUN_00594ba0, record +0x6e4).
func clearSigningFlags(ro *roster) error {
	for slot := 0; slot <= lastPlayerSlot; slot++ {
		rec := ro.at(slot)
		if !savedByEndSeason(slot, rec) {
			continue
		}
		if err := rec.set(offSigningFlag, 1, 0); err != nil {
			return err
		}
	}
	return nil
}

// savedByEndSeason reports whether a change to this slot reaches the file.
func savedByEndSeason(slot int, rec record) bool {
	return rec.named() || (rec != nil && slot >= 1 && slot <= lastSavedBlank)
}

// ageUp adds a year to every record in slots 1 to 1440.
func ageUp(ro *roster) error {
	for slot := 1; slot <= 1440; slot++ { // ageUp
		rec := ro.at(slot)
		if !savedByEndSeason(slot, rec) {
			continue
		}
		age := rec.num(offAge, widthAge)
		err := rec.set(offAge, widthAge, age+1)
		if err != nil {
			return err
		}
	}
	return nil
}

// rateOldLines works out the 12 ratings at byte 555 from the stat line each
// record has before development. End Season calls FUN_0043bc50 on every slot,
// empty ones too, right before it copies the group ratings. An empty record has
// no turnovers, so its turnover rating comes out as 99 and the others as 0.
func rateOldLines(ro *roster) error {
	for slot := 1; slot <= lastPlayerSlot; slot++ {
		rec := ro.at(slot)
		if !savedByEndSeason(slot, rec) {
			continue
		}
		if rec.named() {
			calcRatings(rec)
			continue
		}
		if err := rateEmptyRecord(rec); err != nil {
			return err
		}
	}
	return nil
}

// savedGroupOrder gives, for each two-byte field from byte 591, the index of
// the rating at byte 112 it copies: the four offense ratings, then the four
// defense ratings.
var savedGroupOrder = [groupCount]int{0, 2, 4, 6, 1, 3, 5, 7}

// copyGroupRatings copies the eight ratings at bytes 112-127 to 591-606 before
// development changes them, as FUN_0057d260 does.
func copyGroupRatings(ro *roster) error {
	for slot := 1; slot <= lastPlayerSlot; slot++ {
		rec := ro.at(slot)
		if !savedByEndSeason(slot, rec) {
			continue
		}
		if err := saveGroups(rec); err != nil {
			return err
		}
	}
	return nil
}

// saveGroups copies one record's ratings at bytes 112-127 to 591-606.
func saveGroups(rec record) error {
	for i, src := range savedGroupOrder {
		v := rec.num(offGroupRatings+src*widthPair, widthPair)
		if err := rec.set(offSavedGroups+i*widthPair, widthPair, v); err != nil {
			return err
		}
	}
	return nil
}

// setLgePhase writes the season phase digit at bytes 12002 and 12004.
func setLgePhase(lge []byte, v byte) error {
	if len(lge) <= 12004 {
		return fmt.Errorf("offseason: lge is %d bytes, too short for the phase digits", len(lge))
	}
	for _, off := range []int{lgePhaseOff, lgePhaseCopyOff} {
		if lge[off] < '0' || lge[off] > '9' {
			return fmt.Errorf("offseason: lge byte %d is %q, not a digit", off, lge[off])
		}
	}
	lge[lgePhaseOff], lge[lgePhaseCopyOff] = v, v
	return nil
}

// teamCount reads the number of teams in the league, at lge bytes 4002-4003.
func teamCount(lge []byte) (int, error) {
	if len(lge) < lgeTeamCountOff+widthPair {
		return 0, fmt.Errorf("offseason: lge is %d bytes, too short for the team count", len(lge))
	}
	n, err := record(lge).get(lgeTeamCountOff, widthPair)
	if err != nil || n < 1 {
		return 0, fmt.Errorf("offseason: lge holds no team count at byte %d", lgeTeamCountOff)
	}
	return n, nil
}

// Team rows fill slots 1441 to 1504: two blocks of 32 rows after the last
// player slot, 1440.
const (
	firstTeamRowSlot = 1441
	lastTeamRowSlot  = 1504
	teamRowBlock     = 32
)

// nameCheck is the blank-name test on one slot. compare is 0 when the name is
// blank, which skips the slot, and 1 when the slot holds a name.
type nameCheck struct{ slot, compare int }

// checkName runs the blank-name test on a slot. A slot with no record is blank.
func checkName(ro *roster, slot int) nameCheck {
	c := nameCheck{slot: slot}
	if ro.at(slot).named() {
		c.compare = 1
	}
	return c
}

// setTeamCareerGames ports the two loops of FUN_0051b150 over the name checks.
// The first loop checks slots 0 to 1440 and gives back each result in order. JSB
// works out per-game averages there for each named player, but they have no .plr
// byte, so this port keeps only the checks. The second loop sets the career games
// of every named team row to 1. Neither loop makes a draw.
func setTeamCareerGames(ro *roster) ([]nameCheck, error) {
	players := make([]nameCheck, 0, lastPlayerSlot+1)
	for slot := 0; slot <= lastPlayerSlot; slot++ {
		players = append(players, checkName(ro, slot))
	}
	for slot := firstTeamRowSlot; slot <= lastTeamRowSlot; slot++ {
		if checkName(ro, slot).compare == 0 {
			continue
		}
		if err := ro.at(slot).set(offCareerGP, widthStat, 1); err != nil {
			return nil, fmt.Errorf("offseason: team row %d career games: %w", slot, err)
		}
	}
	return players, nil
}

// nameTeamRowsFromBlockAbove ports how JSB names rows 1473 to 1504 after the
// rows 32 slots earlier. A row whose source row is not indexed keeps its name.
func nameTeamRowsFromBlockAbove(ro *roster) {
	for slot := firstTeamRowSlot + teamRowBlock; slot <= lastTeamRowSlot; slot++ {
		dst, src := ro.at(slot), ro.at(slot-teamRowBlock)
		if dst == nil || src == nil {
			continue
		}
		copy(dst[offName:offName+widthName], src[offName:offName+widthName])
	}
}
