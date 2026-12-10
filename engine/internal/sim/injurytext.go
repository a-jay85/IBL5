package sim

import "github.com/a-jay85/IBL5/engine/internal/rng"

// injuryTextMaxLength caps the injury length before the picker reads the table.
const injuryTextMaxLength = 99

// injuryTextMaxWeight is the highest row weight the picker keeps, and the bound
// of its weight draw.
const injuryTextMaxWeight = 10

// injuryText ports FUN_004fb610 (parity row pl-0046), which picks the words for
// an injury. Each try draws a table row and then a number from 1 to 10. The row
// is kept when the injury length falls in its range, the number is at most its
// weight, and its weight is 10 or less. Otherwise both draws run again. It
// returns the text and how many draws it took. A table that starts with an empty
// text gives "injury" and draws nothing.
func injuryText(r *rng.RNG, table []injuryTextRow, length int) (string, int) {
	if len(table) == 0 || table[0].text == "" {
		return "injury", 0
	}
	length = min(length, injuryTextMaxLength)
	for draws := 2; ; draws += 2 {
		row := table[randInt(r, len(table))-1]
		keep := randInt(r, injuryTextMaxWeight)
		if row.minLength <= length && length <= row.maxLength &&
			keep <= row.weight && row.weight <= injuryTextMaxWeight {
			return row.text, draws
		}
	}
}
