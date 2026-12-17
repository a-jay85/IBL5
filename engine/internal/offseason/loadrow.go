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

// offPlayoffHighPTS is the column where a team row holds its 3-digit number.
const offPlayoffHighPTS = 355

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
	// JSB saves these six bytes from one byte further on in the row. The
	// recorded End Season shows it on all 16 team rows. Their extra byte comes
	// from a 3-digit playoff high in a 2-wide column, ahead of these six bytes.
	// Other long rows, such as the post-Camp slots with a -740 rating at 585,
	// have these bytes in place already.
	if isDigits(row[offPlayoffHighPTS : offPlayoffHighPTS+widthPair+1]) {
		copy(out[544:550], row[545:551])
	}
	return out, nil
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
