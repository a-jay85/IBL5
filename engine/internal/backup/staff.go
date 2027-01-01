package backup

import (
	"errors"
	"fmt"
	"io"
	"os"
	"strconv"
	"strings"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
)

// Staff options and file layout, pinned from
// jsb-native/jsb_560/decompiled/jsb560_decompiled.c (D).
const (
	lgeCoachingByte  = 10432 // .lge option: 1 = individual coaches (FUN_004b9220)
	lgeNoStaffByte   = 10482 // .lge option: 1 = do not use team scouting and coaching
	froRecordSize    = 1000  // .fro record size (FUN_004ba7d0, D:80898)
	froTeamBase      = 200   // team N reads record 200+N-1: (idx*3-600)*0x168 = (idx-200)*0x438 (D:81489-81490)
	froOffOutside    = 118   // +0x120
	froOffDrive      = 120   // +0x124
	froOffPost       = 122   // +0x128
	froStrategyOff   = 124   // +0x12c, 2 ASCII bytes, space padded (D:81272-81274)
	froDefOutside    = 126   // +0x130
	froDefDrive      = 128   // +0x134
	froDefPost       = 130   // +0x138
	froDefTransition = 132   // +0x13c
)

// Staff-file errors. Each one names an input the engine cannot model faithfully.
var (
	ErrShortLge          = errors.New("backup: .lge too short for the staff options at bytes 10432/10482")
	ErrBadLgeFlag        = errors.New("backup: .lge staff option byte is not '0' or '1'")
	ErrIndividualCoaches = errors.New("backup: .lge selects individual coaches (10432=1, 10482=0); its team mapping is untraced")
	ErrMissingFro        = errors.New("backup: .lge selects own team staff but no .fro was supplied")
	ErrShortFro          = errors.New("backup: .fro is not whole 1000-byte records or lacks the team records from 200")
)

// StaffRecord is one team's raw staff values from its .fro record. A blank or
// non-numeric field reads as 0, which moves nothing.
type StaffRecord struct {
	StrategyAdj int              // +0x12c, the break roll
	Ratings     bundle.TeamStaff // +0x120..+0x128 and +0x130..+0x13c
}

// ReadStaffAdj returns team ID -> the raw staff values JSB's possession code
// reads. A nil map means every team is neutral: byte 10482 is '1', so JSB
// replaces every coach with the default coach (value 3) at 0x4bc894. fro may
// be nil; it is read only when the league uses its own team staff (0,0).
func ReadStaffAdj(lge, fro io.Reader) (map[int]StaffRecord, error) {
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
	m := make(map[int]StaffRecord)
	for idx := froTeamBase; (idx+1)*froRecordSize <= len(froBytes); idx++ {
		team := idx - froTeamBase + 1
		rec := froBytes[idx*froRecordSize : (idx+1)*froRecordSize]
		m[team] = StaffRecord{
			StrategyAdj: froValue(rec, froStrategyOff),
			Ratings: bundle.TeamStaff{
				OO:       froValue(rec, froOffOutside),
				DriveOff: froValue(rec, froOffDrive),
				PO:       froValue(rec, froOffPost),
				OD:       froValue(rec, froDefOutside),
				DD:       froValue(rec, froDefDrive),
				PD:       froValue(rec, froDefPost),
				TD:       froValue(rec, froDefTransition),
			},
		}
	}
	return m, nil
}

func isLgeFlag(c byte) bool { return c == '0' || c == '1' }

// froValue reads one 2-byte staff field. A blank or non-numeric field is 0.
func froValue(rec []byte, off int) int {
	v, err := strconv.Atoi(strings.TrimSpace(string(rec[off : off+2])))
	if err != nil {
		return 0
	}
	return v
}

// applyStaff copies one team's staff values onto t. A nil map leaves t neutral.
// A non-nil map without the team is an error: the league uses its own staff
// but the .fro has no record for a scheduled team.
func applyStaff(t *bundle.Team, m map[int]StaffRecord) error {
	if m == nil {
		return nil
	}
	rec, ok := m[t.TeamID]
	if !ok {
		return fmt.Errorf("backup: team %d has no .fro staff record: %w", t.TeamID, ErrShortFro)
	}
	t.StrategyAdj = rec.StrategyAdj
	t.Staff = &rec.Ratings
	return nil
}

// ReadStaffAdjFiles is ReadStaffAdj over file paths. An empty lgePath means the
// snapshot carries no .lge, so every team stays neutral. An empty froPath is
// passed on as a nil reader.
func ReadStaffAdjFiles(lgePath, froPath string) (map[int]StaffRecord, error) {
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
