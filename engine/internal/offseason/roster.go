package offseason

import (
	"bytes"
	"fmt"
	"strconv"

	"github.com/a-jay85/IBL5/engine/internal/plrlayout"
)

// Files holds the save files the offseason steps use. They read and write PLR and
// LGE. End Season writes RET. Camp reads FRN and RET, and it returns them empty.
type Files struct {
	PLR, LGE []byte
	// FRN holds each team's budget, which the team sort in Camp weighs pay
	// against. Without it Camp leaves every player in his slot, and the draws
	// line up with JSB's only when no player would have moved.
	FRN []byte
	// RET names the players who retired in End Season. Camp drops them when FRN is
	// set too.
	RET []byte
	// SCH is IBL5.sch, the season's schedule. End Season counts the days of the
	// offseason from it. It is nil when the phase dir has none.
	SCH []byte
	// BUD is IBL5.bud, the teams' money. End Season's team pass rolls only for a team
	// with money in it. Without it, the team's payroll stands in.
	BUD []byte
}

// UndeterminedDrawsError says JSB's draw count at Site depends on Field, which
// Files does not hold. A guessed count would shift every later draw.
type UndeterminedDrawsError struct{ Site, Field string }

func (e *UndeterminedDrawsError) Error() string {
	return fmt.Sprintf("offseason: %s draw count depends on %s, which the save files passed in do not hold", e.Site, e.Field)
}

// offSeasonStatsEnd is the last byte of the season stat block.
const offSeasonStatsEnd = 267

const (
	recordLen = plrlayout.RecordLen
	maxSlot   = 1600
	// lastPlayerSlot ends the slots End Season and Camp treat as players.
	lastPlayerSlot = 1440
	// lastSavedBlank is the last empty record End Season changes in the saved
	// file. JSB ages the ones above it in memory only: in the real 06-07_36
	// save, slots 1321 to 1440 keep their old bytes when they hold no name.
	lastSavedBlank = 1320
)

// Byte offsets in a player record, from the loader FUN_004b04d0.
const (
	offName             = 4
	offAge              = 36
	offPid              = 38
	offTid              = 44
	offPeak             = 46
	offPos              = 50
	offStatLine         = 52
	offGroupRatings     = 112
	offCounter          = 140
	offSeasonStats      = 144
	offTalent           = 268
	offSkill            = 270
	offIntangibles      = 272
	offLoyalty          = 276
	offExp              = 286
	offBird             = 288
	offContractYear     = 290
	offTotalYears       = 292
	offSalary           = 298
	offSigningFlag      = 330
	offTeam             = 331
	offSeasonDigits     = 337
	offSeasonHighs      = 341
	offCareerGP         = 438
	offCareerStats      = 442
	offInjury           = 512
	offConfidence       = 545
	offGamesLost        = 549
	offHeight           = 550
	offWeight           = 552
	offRatings          = 555
	offSavedGroups      = 591
	widthName           = 32
	widthAge            = 2
	widthPid            = 6
	widthPair           = 2
	widthStat           = 4
	widthCareer         = 5
	widthInjury         = 32
	widthConfidence     = 1
	widthWeight         = 3
	widthRating         = 3
	seasonGPOff         = offSeasonStats + widthStat
	statCount           = 15
	groupCount          = 8
	salaryYearZeroShift = 4
)

// record is one player line, patched in place.
type record []byte

// get reads the ASCII number at off.
func (rec record) get(off, width int) (int, error) {
	v, err := strconv.Atoi(string(bytes.TrimSpace(rec[off : off+width])))
	if err != nil {
		return 0, fmt.Errorf("offseason: plr field at %d: %w", off, err)
	}
	return v, nil
}

// num is get for a field parseRoster has already checked.
func (rec record) num(off, width int) int {
	v, err := rec.get(off, width)
	if err != nil {
		panic(err)
	}
	return v
}

// set writes v right-aligned and keeps the field's own pad character. It
// returns an error, and writes nothing, when v does not fit.
func (rec record) set(off, width, v int) error {
	orig := rec[off : off+width]
	s := strconv.Itoa(v)
	if len(s) > width {
		return fmt.Errorf("offseason: plr field at %d: %d does not fit in %d bytes", off, v, width)
	}
	pad := byte(' ')
	if orig[0] == '0' && width > 1 {
		pad = '0'
	}
	for i := 0; i < width-len(s); i++ {
		orig[i] = pad
	}
	copy(orig[width-len(s):], s)
	return nil
}

// named reports whether the record holds a player. JSB fills unused slots with
// records whose name is blank.
func (rec record) named() bool {
	return rec != nil && len(bytes.TrimSpace(rec[offName:offName+widthName])) > 0
}

// line is one CRLF-separated piece of the .plr.
type line struct{ data []byte }

// roster is a parsed .plr. slot indexes the records by their ordinal, so a
// slot with no record is nil and still takes its draws.
type roster struct {
	lines []line
	slot  [maxSlot + 1]*record
	// old is the file the rows came from, when it goes on after the row of slot
	// maxSlot. It is nil for a shorter file. It is read only.
	old []byte
}

// at returns the record in a slot, or nil when the file has none.
func (ro *roster) at(slot int) record {
	if ro.slot[slot] == nil {
		return nil
	}
	return *ro.slot[slot]
}

type field struct{ off, width, count int }

// seasonFields lists the fields Camp sets to 0 for the new season.
var seasonFields = []field{
	{offSeasonStats, widthStat, (offSeasonStatsEnd-offSeasonStats)/widthStat + 1}, // season and playoff stat lines, 144-267
	{offSeasonDigits, 1, 4},         // four one-digit fields, 337-340
	{offSeasonHighs, widthPair, 12}, // season highs, then playoff highs, 341-364
	{offGamesLost, 1, 1},            // 549
}

// checkedFields lists every numeric field the package reads or clears. parseRoster
// reads each one once, so num never meets a bad one later.
var checkedFields = append([]field{
	{offAge, widthAge, 1}, {offPid, widthPid, 1}, {offTid, widthPair, 1}, {offPeak, widthStat, 1},
	{offStatLine, widthStat, statCount}, {offGroupRatings, widthPair, groupCount},
	{offCounter, widthStat, 1},
	{offTalent, widthPair, 5}, {offExp, widthPair, 4},
	{offSalary - salaryYearZeroShift, widthStat, 7}, {offTeam, widthPair, 1},
	{offCareerGP, widthStat, 1}, {offCareerStats, widthCareer, statCount - 1},
	{offConfidence, widthConfidence, 1}, {offHeight, widthPair, 1}, {offWeight, widthWeight, 1},
	{offSavedGroups, widthPair, groupCount},
}, seasonFields...)

// parseRoster splits a .plr into lines and indexes the player records. The
// input is copied, so patches never reach the caller's buffer. The lines after
// the row of slot maxSlot are kept as bytes.
func parseRoster(plr []byte) (*roster, error) {
	ro := &roster{}
	pieces := bytes.Split(plr, []byte("\r\n"))
	// JSB saves one row per slot, 0 to maxSlot, over the old file. What follows is
	// left from older saves and may hold part of an old row, so it is not parsed.
	if len(pieces) > maxSlot+1 {
		ro.old = plr
		pieces = pieces[:maxSlot+1]
	}
	for i, raw := range pieces {
		data := bytes.Clone(raw)
		ro.lines = append(ro.lines, line{data: data})
		n := len(data)
		if n >= 200 && n < recordLen {
			return nil, fmt.Errorf("offseason: plr line %d is %d bytes", i+1, n)
		}
		// The loader FUN_004b04d0 reads a row one byte longer than a record at the
		// record's columns, and the save writes back what it read.
		// TODO(gap team-rows): when such a row reads a height or weight of 0, the
		// loader rolls both in FUN_0057ce80 while it opens the file. A recording of
		// End Season does not hold those draws, so the engine keeps what it read.
		// LoadRollsHeightWeight names those rows, and jsbreplay leaves the two fields
		// out of its compare.
		if n == recordLen+1 {
			fixed, err := rereadAt607(data)
			if err != nil {
				return nil, fmt.Errorf("offseason: plr line %d: %w", i+1, err)
			}
			data = []byte(fixed)
			ro.lines[len(ro.lines)-1].data = data
			n = recordLen
		}
		if n != recordLen {
			continue
		}
		rec := record(data)
		ord, err := rec.get(0, offName)
		if err != nil || ord < 0 || ord > maxSlot {
			return nil, fmt.Errorf("offseason: plr line %d has no slot number from 0 to %d", i+1, maxSlot)
		}
		if ro.slot[ord] != nil {
			return nil, fmt.Errorf("offseason: plr line %d repeats slot %d", i+1, ord)
		}
		for _, f := range checkedFields {
			for k := 0; k < f.count; k++ {
				if _, err := rec.get(f.off+k*f.width, f.width); err != nil {
					return nil, fmt.Errorf("offseason: plr line %d: %w", i+1, err)
				}
			}
		}
		ro.slot[ord] = &rec
	}
	return ro, nil
}

// bytes gives the file JSB would save: the rows, written over the old file from
// its start. JSB does not cut the old file, so bytes past the new rows stay.
func (ro *roster) bytes() []byte {
	out := make([][]byte, 0, len(ro.lines))
	for _, l := range ro.lines {
		out = append(out, l.data)
	}
	rows := bytes.Join(out, []byte("\r\n"))
	if ro.old == nil {
		return rows
	}
	rows = append(rows, "\r\n"...)
	if len(rows) < len(ro.old) {
		rows = append(rows, ro.old[len(rows):]...)
	}
	return rows
}
