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
	Slot   int    `json:"slot,omitempty"`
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

// parsePLR splits the rows of a .plr file into player rows, keyed by pid, and
// all other rows, keyed by slot ordinal. End Season writes some of the latter. A
// line without a pid is a slot row from plrRecordLen to plrMaxSlotLen bytes. A real
// file ends with one line of about 23,600 bytes that holds no slot.
func parsePLR(data []byte) (players, slots map[int][]byte, err error) {
	players = make(map[int][]byte)
	slots = make(map[int][]byte)
	for _, line := range bytes.Split(data, []byte("\n")) {
		line = bytes.TrimSuffix(line, []byte("\r"))
		if len(line) < plrMinLineLen {
			continue
		}
		// A value that is not a whole number reads as 0. PHP's (int) cast differs on
		// "12ab", where it keeps the leading 12.
		ordinal, err := strconv.Atoi(strings.TrimSpace(string(clip(line, 0, 4))))
		if err != nil {
			ordinal = 0
		}
		pid, err := strconv.Atoi(strings.TrimSpace(string(clip(line, 38, 6))))
		if err != nil {
			pid = 0
		}
		if pid == 0 || ordinal > plrMaxOrdinal {
			if len(line) < plrRecordLen || len(line) > plrMaxSlotLen {
				continue
			}
			if _, dup := slots[ordinal]; dup {
				return nil, nil, fmt.Errorf("plr: duplicate slot %d", ordinal)
			}
			slots[ordinal] = line
			continue
		}
		if _, dup := players[pid]; dup {
			return nil, nil, fmt.Errorf("plr: duplicate pid %d", pid)
		}
		players[pid] = line
	}
	return players, slots, nil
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

// diffPLR reports every field that differs between the JSB and engine .plr
// files. Player rows come first, ordered by pid and then offset. The other rows
// follow, ordered by slot and then offset.
func diffPLR(jsb, eng []byte) ([]plrDiffEntry, error) {
	jsbPlayers, jsbSlots, err := parsePLR(jsb)
	if err != nil {
		return nil, fmt.Errorf("jsb: %w", err)
	}
	engPlayers, engSlots, err := parsePLR(eng)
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
	return entries, nil
}

// splitLoadRolled takes the height and weight entries of the team rows that JSB
// rolled while it opened pre out of entries. No port can match those values,
// because the recording starts after the file is open. Every other field of those
// rows still counts, and so does a row missing from either file.
func splitLoadRolled(pre []byte, entries []plrDiffEntry) (counted, loadRolled []plrDiffEntry, err error) {
	_, slots, err := parsePLR(pre)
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
