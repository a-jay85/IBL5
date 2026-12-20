package offseason

import (
	"bytes"
	"fmt"

	"github.com/a-jay85/IBL5/engine/internal/plrlayout"
)

// The loader reads one 4-wide number here. The column table splits it into two
// 2-wide entries.
const (
	loadSalaryOff   = offSalary - salaryYearZeroShift
	loadSalaryWidth = widthStat
)

// The 2-wide high-game columns of a row start at the first of these and end ahead of
// the second. A team's points do not fit, so a team row grows here.
const (
	offHighsStart = offSeasonHighs
	offHighsEnd   = 365
)

// rereadAt607 ports how the loader FUN_004b04d0 reads a row one byte longer
// than a record. It reads every number column at its 607-byte offset the way
// C atoi does, and the save writes each number back right-aligned.
func rereadAt607(row []byte) (record, error) {
	if len(row) != recordLen+1 {
		return nil, fmt.Errorf("reread wants a %d-byte row, got %d", recordLen+1, len(row))
	}
	out := record(bytes.Clone(row[:recordLen]))
	for _, f := range plrlayout.Fields {
		if f.Kind != plrlayout.KindInt {
			continue
		}
		switch f.Off {
		case loadSalaryOff:
			f.Width = loadSalaryWidth
		case loadSalaryOff + 2:
			continue
		}
		v := cAtoi(row[f.Off : f.Off+f.Width])
		// set picks its pad from the first byte of the column, and here that
		// byte is from the misaligned read. Blank the column so it pads with
		// spaces. Bytes 337-340 are four one-digit fields under two 2-wide
		// columns, so a blank byte there would not parse. Leave those two.
		if f.Off < offSeasonDigits || f.Off >= offSeasonHighs {
			copy(out[f.Off:f.Off+f.Width], bytes.Repeat([]byte{' '}, f.Width))
		}
		if err := out.set(f.Off, f.Width, v); err != nil {
			return nil, fmt.Errorf("column %s: %w", f.Name, err)
		}
	}
	// JSB saves these six bytes from one byte further on when the extra byte sits
	// ahead of them, as it does on a team row. A post-Camp slot with a -740 rating
	// at 585 has its extra byte behind them, so they are in place already.
	if shiftUnk544(row) {
		copy(out[544:550], row[545:551])
	}
	return out, nil
}

// extraByteAt gives the column of the number that made a 608-byte row one byte too
// long. The loader FUN_004b04d0 (line 77027) reads at fixed columns and does not look
// for it, so this works it out from the digits. Two kinds of number overflow: a
// rating of -100 or less in a 3-wide column, and a high game of 100 or more in a
// 2-wide one. With neither it gives the length of the row.
func extraByteAt(row []byte) int {
	for off := offRatings; off < offSavedGroups; off += widthRating {
		if row[off] == '-' && isDigits(row[off+1:off+1+widthRating]) {
			return off
		}
	}
	for off := offHighsStart; off < offHighsEnd; off += widthPair {
		if row[off] != '0' && isDigits(row[off:off+widthPair+1]) {
			return off
		}
	}
	return len(row)
}

// shiftUnk544 says whether the extra byte pushed bytes 544-549 one to the right.
// JSB moved them back in all 863 team rows of the save archive that shrank to 607
// bytes by the next save and still held the same values.
func shiftUnk544(row []byte) bool {
	return extraByteAt(row) < 544
}

// LoadRollsHeightWeight reports whether JSB rolls the height and weight of this
// pre-phase .plr row while it opens the file. It does so on a team row one byte
// longer than a record whose 607-column read gives a height or weight of 0. A
// recording starts after the file is open, so it holds none of those draws.
func LoadRollsHeightWeight(row []byte) bool {
	if len(row) != recordLen+1 {
		return false
	}
	slot := cAtoi(row[:offName])
	if slot < firstTeamRowSlot || slot > lastTeamRowSlot {
		return false
	}
	return cAtoi(row[offHeight:offHeight+widthPair]) == 0 ||
		cAtoi(row[offWeight:offWeight+widthWeight]) == 0
}

// isDigits reports whether every byte of b is a digit.
func isDigits(b []byte) bool {
	for _, c := range b {
		if c < '0' || c > '9' {
			return false
		}
	}
	return true
}

// cAtoi parses b the way C atoi does: skip leading blanks, take one optional
// sign, then read digits up to the first byte that is not a digit. A field
// with no digits reads 0.
func cAtoi(b []byte) int {
	i := 0
	for i < len(b) && (b[i] == ' ' || b[i] == '\t') {
		i++
	}
	neg := false
	if i < len(b) && (b[i] == '-' || b[i] == '+') {
		neg = b[i] == '-'
		i++
	}
	v := 0
	for ; i < len(b) && b[i] >= '0' && b[i] <= '9'; i++ {
		v = v*10 + int(b[i]-'0')
	}
	if neg {
		return -v
	}
	return v
}
