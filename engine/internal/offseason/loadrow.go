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
	// recorded End Season shows it on all 16 rows. The reason is unknown.
	copy(out[544:550], row[545:551])
	return out, nil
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
