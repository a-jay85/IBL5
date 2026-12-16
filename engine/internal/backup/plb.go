package backup

import (
	"fmt"
	"io"
	"strconv"
	"strings"
)

// .plb depth-chart layout, transcribed from
// ibl5/classes/JsbParser/PlbFileParser.php (the authoritative reader). Each line
// is one team; each 12-char slot is one roster ordinal's depth-chart entry:
//
//	dc_minutes(2) | dc_of(2) | dc_df(2) | dc_oi(2) | dc_di(2) | dc_bh(2)
//
// The five settings after dc_minutes can be negative, as in "-2". Nearly every
// player has them at 0. The sim reads df, oi and di for the defender's game plan
// (internal/sim/defensegameplan.go).
const (
	plbTeamsPerFile = 32
	plbSlotsPerTeam = 30
	plbCharsPerSlot = 12
	// A line shorter than this cannot carry 30 full slots, so it is blank/short
	// padding and skipped — mirrors PlbFileParser::MIN_LINE_LENGTH (30 * 12).
	plbMinLineLen = plbSlotsPerTeam * plbCharsPerSlot // 360
	// Only teams 1..28 are real IBL franchises; lines beyond that are skipped,
	// mirroring PlbImporter's `$teamid > 28` guard.
	plbMaxTeamID = 28
)

// PlbSlot is one player's depth-chart entry: the GM's target minutes and the
// five game plan settings, named for their dc_ columns.
type PlbSlot struct {
	Minutes int // dc_minutes
	Of      int // dc_of, offensive focus
	Df      int // dc_df, defensive focus
	Oi      int // dc_oi, offensive intensity
	Di      int // dc_di, defensive intensity
	Bh      int // dc_bh, ball handling
}

// ReadPlb reads a backup .plb depth-chart file from r and returns a map of
// player ordinal -> depth-chart entry. The ordinal is derived positionally:
// ordinal = (teamID-1)*30 + slotIndex + 1, with teamID = lineIndex + 1. That
// matches PlrParser/PlrOrdinalMap.php, so the result keys join directly onto
// PlrPlayer.Ordinal in ToBundle.
//
// Records are CRLF-separated (matching ReadPlr's convention). A short line
// (< 360 chars) or a line for teamID > 28 is skipped. Every parsed slot yields a
// map entry, including dc_minutes == 0 (a real player may legitimately be
// assigned 0). Every field is a LENIENT cast (empty/non-numeric -> 0), like
// PHP's (int)substr: these are best-effort signals, not identity fields, so a
// malformed field degrades to 0 rather than failing an otherwise-valid
// snapshot. The only error is an io.ReadAll failure.
func ReadPlb(r io.Reader) (map[int]PlbSlot, error) {
	data, err := io.ReadAll(r)
	if err != nil {
		return nil, fmt.Errorf("backup: read .plb: %w", err)
	}
	lines := strings.Split(string(data), "\r\n")

	out := make(map[int]PlbSlot)
	limit := len(lines)
	if limit > plbTeamsPerFile {
		limit = plbTeamsPerFile
	}
	for lineIndex := 0; lineIndex < limit; lineIndex++ {
		line := lines[lineIndex]
		if len(line) < plbMinLineLen {
			continue // blank / short padding row
		}
		teamID := lineIndex + 1
		if teamID > plbMaxTeamID {
			continue
		}
		for slot := 0; slot < plbSlotsPerTeam; slot++ {
			off := slot * plbCharsPerSlot
			ordinal := (teamID-1)*plbSlotsPerTeam + slot + 1
			out[ordinal] = PlbSlot{
				Minutes: plbInt(line, off, 2),
				Of:      plbInt(line, off+2, 2),
				Df:      plbInt(line, off+4, 2),
				Oi:      plbInt(line, off+6, 2),
				Di:      plbInt(line, off+8, 2),
				Bh:      plbInt(line, off+10, 2),
			}
		}
	}
	return out, nil
}

// plbInt slices a 2-char depth-chart field, trims padding, and parses it leniently:
// an empty or non-numeric field yields 0 (matching PHP's (int)substr cast).
// Unlike plrInt it never errors — a malformed depth-chart slot must not fail the
// whole snapshot, since these fields are best-effort signals, not identity.
func plbInt(line string, off, width int) int {
	s := strings.TrimSpace(plrSlice(line, off, width))
	if s == "" {
		return 0
	}
	v, err := strconv.Atoi(s)
	if err != nil {
		return 0
	}
	return v
}
