package offseason

import (
	"errors"
	"fmt"

	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// Camp applies JSB's Training Camp (FUN_00593eb0) to a save that End Season has
// already run on. It makes every draw JSB makes, in order. A draw source that
// runs out panics with *rng.ExhaustedError.
//
// TODO(gap camp-removal): JSB also drops some players from the file here. No
// rule for who goes is known, so Camp keeps every line.
func Camp(in Files, r *rng.RNG) (Files, error) {
	ro, err := parseRoster(in.PLR)
	if err != nil {
		return Files{}, err
	}
	lge := append([]byte(nil), in.LGE...)
	if err := dropUnsigned(ro); err != nil {
		return Files{}, err
	}
	// JSB works out each player's value when it loads the file, so the
	// confidence pass judges the stat line from before loop B.
	values := perGameValues(ro)
	if err := campLoopB(ro, r); err != nil {
		return Files{}, fmt.Errorf("offseason: finalize rosters: %w", err)
	}
	if err := confidencePass(ro, values, r); err != nil {
		return Files{}, err
	}
	if err := errors.Join(yearsPass(ro), zeroSeasonStats(ro), refreshSavedGroups(ro), expireContracts(ro)); err != nil {
		return Files{}, err
	}
	removeByPID(ro, nil)
	if err := setLgePhase(lge, '0'); err != nil {
		return Files{}, err
	}
	return Files{PLR: ro.bytes(), LGE: lge}, nil
}

// confidenceRoll ports the roll FUN_00414b10 makes for every slot, from 0 to
// the player's loyalty plus 1.
func confidenceRoll(r *rng.RNG, loyalty int) float64 { return uniform(r.Raw(), float64(loyalty+1)) }

// perGameValues gives each slot's value as JSB holds it at +0x340: the four
// defense ratings over 5, for the minutes played, plus the stat line's value,
// per game.
func perGameValues(ro *roster) [maxSlot + 1]float64 {
	var values [maxSlot + 1]float64
	for slot := range values {
		rec := ro.at(slot)
		if !rec.named() {
			continue
		}
		s := rec.stats()
		if s[colGP] == 0 {
			continue
		}
		defense := -20
		for _, g := range groups {
			if g.defense {
				defense += rec.num(offGroupRatings+g.index*widthPair, widthPair)
			}
		}
		values[slot] = (float64(float64(defense)*0.25*float64(s[colMIN])*(1.0/48)) + s.value()) / float64(s[colGP])
	}
	return values
}

// confidencePass ports the confidence part of FUN_00414b10. A player paid more
// than his play is worth tends to gain confidence, and one paid less tends to
// lose it. The same loop takes 95 to 115 days off an injury, more for a low
// intangibles rating. JSB rolls for all 1600 slots, empty ones too.
func confidencePass(ro *roster, values [maxSlot + 1]float64, r *rng.RNG) error {
	for slot := 1; slot <= 1600; slot++ {
		rec := ro.at(slot)
		loyalty := 0
		if rec != nil {
			loyalty = rec.num(offLoyalty, widthPair)
		}
		roll := confidenceRoll(r, loyalty)
		if !rec.named() {
			continue
		}
		pay := float64(currentSalary(rec)) / (values[slot] * 100)
		c := rec.num(offConfidence, widthConfidence)
		if c == 0 {
			c = 5
		}
		if ltn(roll, pay) {
			c++
		} else if roll > pay && roll < 2 {
			c--
		}
		if c > 9 {
			c = 9
		}
		days := max(rec.num(offCounter, widthStat)+(rec.num(offIntangibles, widthPair)-24)*5, 0)
		if err := errors.Join(
			rec.set(offConfidence, widthConfidence, max(c, 1)),
			rec.set(offCounter, widthStat, days),
		); err != nil {
			return err
		}
	}
	return nil
}

// yearsPass adds a bird year for slots 1 to 960 and a year of experience for
// slots 1 to 1440, as FUN_00414b10 does. It goes by slot alone.
//
// TODO(gap camp-fa-slots): JSB moves a dropped player to a free agent slot
// above 960 first, so he gains no bird year. This port leaves him where he is.
func yearsPass(ro *roster) error {
	for slot := 1; slot <= 960; slot++ {
		if err := addYear(ro.at(slot), offBird); err != nil {
			return err
		}
	}
	for slot := range ro.slot[:lastPlayerSlot+1] {
		if slot == 0 {
			continue
		}
		if err := addYear(ro.at(slot), offExp); err != nil {
			return err
		}
	}
	return nil
}

func addYear(rec record, off int) error {
	if !rec.named() {
		return nil
	}
	return rec.set(off, widthPair, rec.num(off, widthPair)+1)
}

// zeroSeasonStats clears last season's stat lines, highs and counters, the
// fields in seasonFields. FUN_00578c30 clears all of them but bytes 339 and 340,
// which FUN_00414b10 clears itself (decompile 9610-9611).
func zeroSeasonStats(ro *roster) error {
	for slot := 0; slot <= maxSlot; slot++ {
		rec := ro.at(slot)
		if rec == nil {
			continue
		}
		for _, f := range seasonFields {
			for k := 0; k < f.count; k++ {
				if err := rec.set(f.off+k*f.width, f.width, 0); err != nil {
					return err
				}
			}
		}
	}
	return nil
}

// refreshSavedGroups copies each player's current group ratings to bytes
// 591-606. FUN_00414b10 calls FUN_0057d260 for this right after it clears the
// season, and it does so for all 1600 slots, past End Season's 1440.
func refreshSavedGroups(ro *roster) error {
	for slot := 1; slot <= maxSlot; slot++ {
		rec := ro.at(slot)
		if !rec.named() {
			continue
		}
		if err := saveGroups(rec); err != nil {
			return err
		}
	}
	return nil
}

// expireContracts clears a contract that has no year left at or after the
// current one, as the loop at 0x414df5 does. JSB keeps the count it makes there
// at +0x7d8, which has no .plr byte.
func expireContracts(ro *roster) error {
	for slot := range ro.slot[:lastPlayerSlot+1] {
		rec := ro.at(slot)
		if slot == 0 || !rec.named() {
			continue
		}
		cy, total := rec.num(offContractYear, widthPair), rec.num(offTotalYears, widthPair)
		remaining := 0
		for year := 1; year <= total; year++ {
			if year >= cy {
				remaining++
			}
		}
		if remaining == 0 {
			if err := errors.Join(rec.set(offContractYear, widthPair, 0), rec.set(offTotalYears, widthPair, 0)); err != nil {
				return err
			}
		}
	}
	return nil
}

// dropUnsigned moves players without a contract to team 0. The rules are
// empirical: they come from comparing a save before and after a real Training
// Camp (2026-12-09-jsb-training-camp-test.md), and no JSB address is known for
// them. They read the contract as Camp finds it.
func dropUnsigned(ro *roster) error {
	for slot := range ro.slot {
		rec := ro.at(slot)
		if !rec.named() {
			continue
		}
		cy, total := rec.num(offContractYear, widthPair), rec.num(offTotalYears, widthPair)
		switch {
		case cy == total: // the last year is over, or there never was one (0 and 0)
		case cy == 1 && total == 0:
		default:
			continue
		}
		if err := errors.Join(rec.set(offTid, widthPair, 0), rec.set(offTeam, widthPair, 0)); err != nil {
			return err
		}
	}
	return nil
}

// removeByPID marks the records of the given players as gone, so bytes leaves
// out their lines.
func removeByPID(ro *roster, pids map[int]bool) {
	for slot := range ro.slot {
		rec := ro.at(slot)
		if rec.named() && pids[rec.num(offPid, widthPid)] {
			ro.lines[ro.lineOf[slot]].removed = true
		}
	}
}
