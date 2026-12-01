package backup

import (
	"errors"
	"fmt"
	"io"
	"os"
	"strconv"
	"strings"
)

// Staff options and file layout, pinned from
// jsb-native/jsb_560/decompiled/jsb560_decompiled.c (D).
const (
	lgeCoachingByte = 10432 // .lge option: 1 = individual coaches (FUN_004b9220)
	lgeNoStaffByte  = 10482 // .lge option: 1 = do not use team scouting and coaching
	froRecordSize   = 1000  // .fro record size (FUN_004ba7d0, D:80898)
	froTeamBase     = 200   // team N reads record 200+N-1: (idx*3-600)*0x168 = (idx-200)*0x438 (D:81489-81490)
	froStrategyOff  = 124   // +0x12c, 2 ASCII bytes, space padded (D:81272-81274)
)

// Staff-file errors. Each one names an input the engine cannot model faithfully.
var (
	ErrShortLge          = errors.New("backup: .lge too short for the staff options at bytes 10432/10482")
	ErrBadLgeFlag        = errors.New("backup: .lge staff option byte is not '0' or '1'")
	ErrIndividualCoaches = errors.New("backup: .lge selects individual coaches (10432=1, 10482=0); its team mapping is untraced")
	ErrMissingFro        = errors.New("backup: .lge selects own team staff but no .fro was supplied")
	ErrShortFro          = errors.New("backup: .fro is not whole 1000-byte records or lacks the team records from 200")
)

// ReadStaffAdj returns team ID -> the raw +0x12c staff value JSB's break roll
// reads. A nil map means every team is neutral: byte 10482 is '1', so JSB
// replaces every coach with the default coach (value 3) at 0x4bc894. fro may
// be nil; it is read only when the league uses its own team staff (0,0).
func ReadStaffAdj(lge, fro io.Reader) (map[int]int, error) {
	lgeBytes, err := io.ReadAll(lge)
	if err != nil {
		return nil, fmt.Errorf("backup: read .lge: %w", err)
	}
	if len(lgeBytes) <= lgeNoStaffByte {
		return nil, ErrShortLge
	}
	if !isLgeFlag(lgeBytes[lgeCoachingByte]) || !isLgeFlag(lgeBytes[lgeNoStaffByte]) {
		return nil, fmt.Errorf("%w: got %q,%q", ErrBadLgeFlag, lgeBytes[lgeCoachingByte], lgeBytes[lgeNoStaffByte])
	}
	if lgeBytes[lgeNoStaffByte] == '1' {
		return nil, nil
	}
	if lgeBytes[lgeCoachingByte] == '1' {
		return nil, ErrIndividualCoaches
	}
	if fro == nil {
		return nil, ErrMissingFro
	}
	froBytes, err := io.ReadAll(fro)
	if err != nil {
		return nil, fmt.Errorf("backup: read .fro: %w", err)
	}
	if len(froBytes)%froRecordSize != 0 || len(froBytes) < (froTeamBase+1)*froRecordSize {
		return nil, ErrShortFro
	}
	m := make(map[int]int)
	for idx := froTeamBase; (idx+1)*froRecordSize <= len(froBytes); idx++ {
		team := idx - froTeamBase + 1
		off := idx*froRecordSize + froStrategyOff
		raw := froBytes[off : off+2]
		v, perr := strconv.Atoi(strings.TrimSpace(string(raw)))
		if perr != nil {
			v = 0
		}
		m[team] = v
	}
	return m, nil
}

func isLgeFlag(c byte) bool { return c == '0' || c == '1' }

// strategyAdjFor returns one team's raw staff value. A nil map is neutral (0).
// A non-nil map without the team is an error: the league uses its own staff
// but the .fro has no record for a scheduled team.
func strategyAdjFor(m map[int]int, teamID int) (int, error) {
	if m == nil {
		return 0, nil
	}
	v, ok := m[teamID]
	if !ok {
		return 0, fmt.Errorf("backup: team %d has no .fro staff record: %w", teamID, ErrShortFro)
	}
	return v, nil
}

// ReadStaffAdjFiles is ReadStaffAdj over file paths. An empty lgePath means the
// snapshot carries no .lge, so every team stays neutral. An empty froPath is
// passed on as a nil reader.
func ReadStaffAdjFiles(lgePath, froPath string) (map[int]int, error) {
	if lgePath == "" {
		return nil, nil
	}
	lge, err := os.Open(lgePath)
	if err != nil {
		return nil, fmt.Errorf("backup: open %q: %w", lgePath, err)
	}
	defer func() { _ = lge.Close() }()
	var fro io.Reader
	if froPath != "" {
		f, err := os.Open(froPath)
		if err != nil {
			return nil, fmt.Errorf("backup: open %q: %w", froPath, err)
		}
		defer func() { _ = f.Close() }()
		fro = f
	}
	m, err := ReadStaffAdj(lge, fro)
	if err != nil {
		return nil, fmt.Errorf("backup: staff options from %q: %w", lgePath, err)
	}
	return m, nil
}
