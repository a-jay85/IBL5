package main

import (
	"bytes"
	"fmt"
	"slices"
	"strconv"
	"strings"

	"github.com/a-jay85/IBL5/engine/internal/offseason"
	"github.com/a-jay85/IBL5/engine/internal/plrlayout"
)

// plrRecordLen is the width of one .plr player record, without its CRLF.
const plrRecordLen = 607

const (
	// plrMinLineLen and plrMaxOrdinal match the cuts in internal/backup/plr.go
	// and PlrLineParser.php.
	plrMinLineLen = 200
	plrMaxOrdinal = 1440
	// plrMaxSlotLen is the widest row without a player that real files hold. JSB
	// pads a number to its column and never cuts it, so a number too long for its
	// column makes the row longer. See plrWideColumns.
	plrMaxSlotLen = plrRecordLen + 2
)

// plrWideColumns names the columns whose numbers outgrow their width in the End
// Season and Camp recordings of 2026-12-16. Each wide row there has one of them:
//   - seasonPlayoffHighPTS, 2 wide, holds a team's 3-digit high (608 bytes).
//   - ratingTVR, 3 wide, holds -740 (608 bytes) or -1270 (609 bytes) after Camp.
//
// Every column after the long number starts 1 or 2 bytes late.
var plrWideColumns = []string{"seasonPlayoffHighPTS", "ratingTVR"}

const (
	kindInt = plrlayout.KindInt
	kindStr = plrlayout.KindStr
	kindRaw = plrlayout.KindRaw
)

type plrField = plrlayout.Field

var plrFields = plrlayout.Fields

// plrUndecoded holds the ranges nobody has decoded: every gap between plrFields
// entries. It is empty because PlrLineParser.php reads all 607 bytes; the ranges
// it reads without knowing their meaning are the unk_ entries in plrFields.
var plrUndecoded = []plrField{}

// plrCompared returns plrFields and plrUndecoded in offset order.
func plrCompared() []plrField {
	all := slices.Concat(plrFields, plrUndecoded)
	slices.SortFunc(all, func(a, b plrField) int { return a.Off - b.Off })
	return all
}

type plrDiffEntry struct {
	PID int `json:"pid"`
	// Slot is the row's ordinal. It is set, with PID 0, on a row that holds no
	// player.
	Slot int `json:"slot,omitempty"`
	// Line counts from 1. It is set, with PID and Slot 0, on a "line" entry, about a
	// line that is neither a player row nor a slot row, and on a "bytes" entry, which
	// can point at any line. It is the JSB file's line number, or the engine file's
	// when only the engine has the line.
	Line   int    `json:"line,omitempty"`
	Field  string `json:"field"`
	JSB    string `json:"jsb"`
	Engine string `json:"engine"`
}

// clip returns the part of rec[off:off+width] that lies inside rec.
func clip(rec []byte, off, width int) []byte {
	if off >= len(rec) {
		return nil
	}
	return rec[off:min(off+width, len(rec))]
}

const (
	// plrShortLine is the longest line an entry quotes whole.
	plrShortLine = 48
	// plrLineWindow is how many bytes of a longer line an entry quotes.
	plrLineWindow = 24
)

// lineText describes a line in a short string: the whole line when it is short,
// else its length and the bytes at from.
func lineText(raw []byte, from int) string {
	if len(raw) <= plrShortLine {
		return strconv.Quote(string(raw))
	}
	return fmt.Sprintf("%d bytes, at %d: %q", len(raw), from, clip(raw, from, plrLineWindow))
}

// lineValues describes two different lines from the first byte where they differ,
// so the two strings differ too.
func lineValues(jsb, eng []byte) (string, string) {
	from := commonPrefix(jsb, eng)
	return lineText(jsb, from), lineText(eng, from)
}

// commonPrefix counts the bytes two lines share before they first differ.
func commonPrefix(a, b []byte) int {
	n := 0
	for n < min(len(a), len(b)) && a[n] == b[n] {
		n++
	}
	return n
}

// plrShift says where a row holds bytes past plrRecordLen: in the column at off.
// Its zero extra means the row has the normal layout.
type plrShift struct{ off, extra int }

// shiftOf finds the long number in a row wider than plrRecordLen. It reports false
// unless exactly one column of plrWideColumns, read with the extra bytes, is a
// number with no padding.
func shiftOf(rec []byte) (plrShift, bool) {
	extra := len(rec) - plrRecordLen
	if extra <= 0 {
		return plrShift{}, true
	}
	var found []plrShift
	for _, f := range plrFields {
		if !slices.Contains(plrWideColumns, f.Name) {
			continue
		}
		if _, err := strconv.Atoi(string(clip(rec, f.Off, f.Width+extra))); err == nil {
			found = append(found, plrShift{off: f.Off, extra: extra})
		}
	}
	if len(found) != 1 {
		return plrShift{}, false
	}
	return found[0], true
}

// place moves a column to where a row with this shift holds it.
func (s plrShift) place(f plrField) plrField {
	switch {
	case f.Off == s.off:
		f.Width += s.extra
	case f.Off > s.off:
		f.Off += s.extra
	}
	return f
}

func fieldValue(rec []byte, f plrField) string {
	b := clip(rec, f.Off, f.Width)
	if i := bytes.IndexByte(b, 0); i >= 0 {
		b = b[:i]
	}
	s := strings.TrimSpace(string(b))
	if f.Kind == kindInt {
		if n, err := strconv.Atoi(s); err == nil {
			return strconv.Itoa(n)
		}
	}
	return s
}

// plrLine is one line of a .plr file. raw keeps the line ending, so CRLF and a
// bare LF differ. num counts from 1.
type plrLine struct {
	num int
	raw []byte
}

func splitPLR(data []byte) []plrLine {
	var lines []plrLine
	for i, raw := range bytes.SplitAfter(data, []byte("\n")) {
		if len(raw) > 0 {
			lines = append(lines, plrLine{num: i + 1, raw: raw})
		}
	}
	return lines
}

// text returns the line without its line ending.
func (l plrLine) text() []byte {
	return bytes.TrimSuffix(bytes.TrimSuffix(l.raw, []byte("\n")), []byte("\r"))
}

// rowIDs reads a row's slot ordinal and pid. A value that is not a whole number
// reads as 0. PHP's (int) cast differs on "12ab", where it keeps the leading 12.
func rowIDs(row []byte) (ordinal, pid int) {
	ordinal, err := strconv.Atoi(strings.TrimSpace(string(clip(row, 0, 4))))
	if err != nil {
		ordinal = 0
	}
	pid, err = strconv.Atoi(strings.TrimSpace(string(clip(row, 38, 6))))
	if err != nil {
		pid = 0
	}
	return ordinal, pid
}

// parsePLR splits the rows of a .plr file into player rows, keyed by pid, and
// all other rows, keyed by slot ordinal. End Season writes some of the latter. A
// line without a pid is a slot row from plrRecordLen to plrMaxSlotLen bytes. A real
// file ends with one line of about 23,600 bytes that holds no slot. Every line
// that is neither kind goes to skipped, in file order.
func parsePLR(data []byte) (players, slots map[int][]byte, skipped []plrLine, err error) {
	players = make(map[int][]byte)
	slots = make(map[int][]byte)
	for _, l := range splitPLR(data) {
		line := l.text()
		if len(line) < plrMinLineLen {
			skipped = append(skipped, l)
			continue
		}
		ordinal, pid := rowIDs(line)
		if pid == 0 || ordinal > plrMaxOrdinal {
			if len(line) < plrRecordLen || len(line) > plrMaxSlotLen {
				skipped = append(skipped, l)
				continue
			}
			if _, dup := slots[ordinal]; dup {
				return nil, nil, nil, fmt.Errorf("plr: duplicate slot %d", ordinal)
			}
			slots[ordinal] = line
			continue
		}
		if _, dup := players[pid]; dup {
			return nil, nil, nil, fmt.Errorf("plr: duplicate pid %d", pid)
		}
		players[pid] = line
	}
	return players, slots, skipped, nil
}

// unionKeys returns the keys of a and b, sorted, without repeats.
func unionKeys(a, b map[int][]byte) []int {
	keys := make([]int, 0, len(a)+len(b))
	for k := range a {
		keys = append(keys, k)
	}
	for k := range b {
		keys = append(keys, k)
	}
	slices.Sort(keys)
	return slices.Compact(keys)
}

// diffRecord appends an entry for every field that differs between two rows.
// id supplies the PID and Slot of each entry. When a wide row's long number cannot
// be found, its columns cannot be read, so the two rows are compared whole.
func diffRecord(entries []plrDiffEntry, id plrDiffEntry, jr, er []byte) []plrDiffEntry {
	js, jsbOK := shiftOf(jr)
	es, engOK := shiftOf(er)
	if !jsbOK || !engOK {
		if !bytes.Equal(jr, er) {
			id.Field, id.JSB, id.Engine = "row", string(jr), string(er)
			if max(len(jr), len(er)) > plrMaxSlotLen {
				id.JSB, id.Engine = lineValues(jr, er)
			}
			entries = append(entries, id)
		}
		return entries
	}
	for _, f := range plrCompared() {
		jv, ev := fieldValue(jr, js.place(f)), fieldValue(er, es.place(f))
		if jv != ev {
			id.Field, id.JSB, id.Engine = f.Name, jv, ev
			entries = append(entries, id)
		}
	}
	return entries
}

// diffSkipped appends an entry for every line that differs between two lists of
// skipped lines. It first matches the longest common run of equal lines, so one
// inserted line gives one entry and does not shift the lines after it.
func diffSkipped(entries []plrDiffEntry, jsb, eng []plrLine) []plrDiffEntry {
	// common[i][j] counts the lines jsb[i:] and eng[j:] share, in order.
	common := make([][]int, len(jsb)+1)
	for i := range common {
		common[i] = make([]int, len(eng)+1)
	}
	for i := len(jsb) - 1; i >= 0; i-- {
		for j := len(eng) - 1; j >= 0; j-- {
			if bytes.Equal(jsb[i].raw, eng[j].raw) {
				common[i][j] = common[i+1][j+1] + 1
			} else {
				common[i][j] = max(common[i+1][j], common[i][j+1])
			}
		}
	}
	for i, j := 0, 0; i < len(jsb) || j < len(eng); i, j = i+1, j+1 {
		gapJ, gapE := i, j
		for i < len(jsb) || j < len(eng) {
			if i < len(jsb) && j < len(eng) && bytes.Equal(jsb[i].raw, eng[j].raw) {
				break
			}
			if j == len(eng) || (i < len(jsb) && common[i+1][j] >= common[i][j+1]) {
				i++
			} else {
				j++
			}
		}
		entries = gapEntries(entries, jsb[gapJ:i], eng[gapE:j])
	}
	return entries
}

// gapEntries reports the lines between two matched lines. It pairs them from the
// end, so the two files' trailers meet when JSB dropped the lines before its own.
func gapEntries(entries []plrDiffEntry, jsb, eng []plrLine) []plrDiffEntry {
	n := max(len(jsb), len(eng))
	for k := 0; k < n; k++ {
		j, e := k-(n-len(jsb)), k-(n-len(eng))
		d := plrDiffEntry{Field: "line", JSB: "absent", Engine: "absent"}
		switch {
		case e < 0:
			d.Line, d.JSB = jsb[j].num, lineText(jsb[j].raw, 0)
		case j < 0:
			d.Line, d.Engine = eng[e].num, lineText(eng[e].raw, 0)
		default:
			d.Line = jsb[j].num
			d.JSB, d.Engine = lineValues(jsb[j].raw, eng[e].raw)
		}
		entries = append(entries, d)
	}
	return entries
}

// diffPLR reports every field that differs between the JSB and engine .plr
// files. Player rows come first, ordered by pid and then offset. The other rows
// follow, ordered by slot and then offset. The skipped lines come last, in file
// order.
func diffPLR(jsb, eng []byte) ([]plrDiffEntry, error) {
	jsbPlayers, jsbSlots, jsbSkipped, err := parsePLR(jsb)
	if err != nil {
		return nil, fmt.Errorf("jsb: %w", err)
	}
	engPlayers, engSlots, engSkipped, err := parsePLR(eng)
	if err != nil {
		return nil, fmt.Errorf("engine: %w", err)
	}

	entries := make([]plrDiffEntry, 0)
	for _, pid := range unionKeys(jsbPlayers, engPlayers) {
		jr, inJSB := jsbPlayers[pid]
		er, inEng := engPlayers[pid]
		switch {
		case !inEng:
			entries = append(entries, plrDiffEntry{PID: pid, Field: "player", JSB: "present", Engine: "absent"})
		case !inJSB:
			entries = append(entries, plrDiffEntry{PID: pid, Field: "player", JSB: "absent", Engine: "present"})
		default:
			entries = diffRecord(entries, plrDiffEntry{PID: pid}, jr, er)
		}
	}
	for _, slot := range unionKeys(jsbSlots, engSlots) {
		jr, inJSB := jsbSlots[slot]
		er, inEng := engSlots[slot]
		switch {
		case !inEng:
			entries = append(entries, plrDiffEntry{Slot: slot, Field: "row", JSB: "present", Engine: "absent"})
		case !inJSB:
			entries = append(entries, plrDiffEntry{Slot: slot, Field: "row", JSB: "absent", Engine: "present"})
		default:
			entries = diffRecord(entries, plrDiffEntry{Slot: slot}, jr, er)
		}
	}
	return diffSkipped(entries, jsbSkipped, engSkipped), nil
}

// splitLoadRolled takes the height and weight entries of the team rows that JSB
// rolled while it opened pre out of entries. No port can match those values,
// because the recording starts after the file is open. Every other field of those
// rows still counts, and so does a row missing from either file.
func splitLoadRolled(pre []byte, entries []plrDiffEntry) (counted, loadRolled []plrDiffEntry, err error) {
	_, slots, _, err := parsePLR(pre)
	if err != nil {
		return nil, nil, fmt.Errorf("pre: %w", err)
	}
	counted, loadRolled = make([]plrDiffEntry, 0, len(entries)), make([]plrDiffEntry, 0)
	for _, d := range entries {
		if d.PID == 0 && (d.Field == "heightInches" || d.Field == "weight") &&
			offseason.LoadRollsHeightWeight(slots[d.Slot]) {
			loadRolled = append(loadRolled, d)
			continue
		}
		counted = append(counted, d)
	}
	return counted, loadRolled, nil
}

// junkTurnover holds the two turnover ratings JSB saves in a slot no team owns.
var junkTurnover = map[string]bool{"-1270": true, "-740": true}

// splitJunkRatings takes the turnover entries of the empty slots no team owns,
// 841 to 960, out of entries. Training Camp saves one of two junk numbers there
// and the port saves an empty record's 99. No player has that rating. Any other
// field, slot or value still counts, and so does a row that holds a player.
//
// TODO(gap camp-empty-blocks): it is not known how JSB makes the two numbers. They
// are not constants in the decompile. In the recorded Camp -1270 goes with 0 saved
// games and -740 with 1, but real saves after a Camp hold 99 in those slots.
func splitJunkRatings(entries []plrDiffEntry) (counted, junk []plrDiffEntry) {
	counted, junk = make([]plrDiffEntry, 0, len(entries)), make([]plrDiffEntry, 0)
	for _, d := range entries {
		if d.PID == 0 && offseason.OwnerlessSlot(d.Slot) && d.Field == "ratingTVR" &&
			junkTurnover[d.JSB] && d.Engine == "99" {
			junk = append(junk, d)
			continue
		}
		counted = append(counted, d)
	}
	return counted, junk
}

const (
	// plrRows is how many rows JSB saves: one for each slot from 0 to 1600.
	plrRows = 1601
	// plrTVRWidth is the width of the ratingTVR column.
	plrTVRWidth = 3
)

// rowsEnd returns the offset where the last row's line ends. It reports false for a
// file with fewer rows than JSB saves.
func rowsEnd(data []byte) (int, bool) {
	lines := splitPLR(data)
	if len(lines) < plrRows {
		return 0, false
	}
	end := 0
	for _, l := range lines[:plrRows] {
		end += len(l.raw)
	}
	return end, true
}

// alignJunkWidth returns the engine file without the old bytes that JSB's junk
// turnover ratings cover. JSB saves its rows over the old file, and each junk
// number is longer than its column, so JSB's rows end later than the engine's and
// overwrite more of the old file. The bytes come out only when the junk numbers
// explain the whole gap and the engine kept the old file's bytes there. Otherwise
// the engine file comes back whole, and the compare reports the lines.
func alignJunkWidth(pre, jsb, eng []byte) ([]byte, error) {
	entries, err := diffPLR(jsb, eng)
	if err != nil {
		return nil, err
	}
	_, junk := splitJunkRatings(entries)
	extra := 0
	for _, d := range junk {
		extra += len(d.JSB) - plrTVRWidth
	}
	jsbEnd, jsbOK := rowsEnd(jsb)
	engEnd, engOK := rowsEnd(eng)
	if extra == 0 || !jsbOK || !engOK || jsbEnd > min(len(pre), len(eng)) {
		return eng, nil
	}
	if jsbEnd-engEnd != extra {
		return eng, nil
	}
	if !bytes.Equal(eng[engEnd:jsbEnd], pre[engEnd:jsbEnd]) {
		return eng, nil
	}
	return slices.Concat(eng[:engEnd], eng[jsbEnd:]), nil
}

// byteDiff reports the first line whose bytes differ between the two files. It
// leaves out the columns named in listed, the entries splitLoadRolled and
// splitJunkRatings took out. diffPLR compares values, so it misses number
// padding, bytes after a NUL, a record row's line ending and the row order.
func byteDiff(jsb, eng []byte, listed []plrDiffEntry) (plrDiffEntry, bool) {
	return lineByteDiff(splitPLR(jsb), splitPLR(eng), listed)
}

// lineByteDiff is byteDiff over lines the caller picked, paired in order.
func lineByteDiff(jl, el []plrLine, listed []plrDiffEntry) (plrDiffEntry, bool) {
	names := make(map[int][]string)
	for _, d := range listed {
		names[d.Slot] = append(names[d.Slot], d.Field)
	}
	for i := 0; i < max(len(jl), len(el)); i++ {
		var jLine, eLine plrLine
		var j, e []byte
		var jAt, eAt []int
		if i < len(jl) {
			jLine = jl[i]
			j, jAt = unlistedBytes(jLine, names)
		}
		if i < len(el) {
			eLine = el[i]
			e, eAt = unlistedBytes(eLine, names)
		}
		if !bytes.Equal(j, e) {
			num := jLine.num
			if i >= len(jl) {
				num = eLine.num
			}
			// The entry quotes the whole line, so its offset must count the listed
			// columns that the compare cut out.
			from := commonPrefix(j, e)
			return plrDiffEntry{Line: num, Field: "bytes",
				JSB:    lineText(jLine.raw, rawOffset(jAt, from, len(jLine.raw))),
				Engine: lineText(eLine.raw, rawOffset(eAt, from, len(eLine.raw)))}, true
		}
	}
	return plrDiffEntry{}, false
}

// rowLines returns the lines parsePLR reads as rows. diffPLR has parsed both
// files by the time this runs, so parsePLR cannot fail here.
func rowLines(data []byte) []plrLine {
	_, _, skipped, _ := parsePLR(data)
	return slices.DeleteFunc(splitPLR(data), func(l plrLine) bool {
		return slices.ContainsFunc(skipped, func(s plrLine) bool { return s.num == l.num })
	})
}

// rawOffset maps an offset in the cut bytes of a line back to the line. An offset
// past the cut bytes is the end of the line.
func rawOffset(at []int, i, end int) int {
	if i < len(at) {
		return at[i]
	}
	return end
}

// unlistedBytes returns a line without the columns named for its slot, and the
// offset in the line of each byte it kept. A player row and a line that holds no
// slot come back whole.
func unlistedBytes(l plrLine, names map[int][]string) (out []byte, at []int) {
	keep := func(off int, b []byte) {
		out = append(out, b...)
		for i := range b {
			at = append(at, off+i)
		}
	}
	row := l.text()
	ordinal, pid := rowIDs(row)
	listed := names[ordinal]
	if len(listed) == 0 || (pid != 0 && ordinal <= plrMaxOrdinal) ||
		len(row) < plrRecordLen || len(row) > plrMaxSlotLen {
		keep(0, l.raw)
		return out, at
	}
	shift, ok := shiftOf(row)
	if !ok {
		keep(0, l.raw)
		return out, at
	}
	for _, f := range plrCompared() {
		if slices.Contains(listed, f.Name) {
			continue
		}
		f = shift.place(f)
		keep(f.Off, clip(row, f.Off, f.Width))
	}
	keep(len(row), l.raw[len(row):])
	return out, at
}
