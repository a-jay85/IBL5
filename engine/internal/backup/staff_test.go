package backup

import (
	"bytes"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
)

// synthLge builds the smallest .lge that carries both staff option bytes.
func synthLge(coaching, noStaff byte) []byte {
	b := bytes.Repeat([]byte{' '}, 10483)
	b[10432] = coaching
	b[10482] = noStaff
	return b
}

// synthFro builds n space-filled 1000-byte records; set maps a record index to
// the 2-byte staff value written at offset 124 of that record.
func synthFro(n int, set map[int]string) []byte {
	b := bytes.Repeat([]byte{' '}, n*1000)
	for i, v := range set {
		copy(b[i*1000+124:i*1000+126], v)
	}
	return b
}

// cyclingFro builds n records where record i holds i%5+1.
func cyclingFro(n int) []byte {
	set := make(map[int]string, n)
	for i := 0; i < n; i++ {
		set[i] = fmt.Sprintf("%-2d", i%5+1)
	}
	return synthFro(n, set)
}

func TestReadStaffAdjForcedNeutral(t *testing.T) {
	for _, tc := range []struct{ coaching, noStaff byte }{{'1', '1'}, {'0', '1'}} {
		m, err := ReadStaffAdj(bytes.NewReader(synthLge(tc.coaching, tc.noStaff)), nil)
		if err != nil {
			t.Errorf("(%c,%c): err = %v, want nil", tc.coaching, tc.noStaff, err)
		}
		if m != nil {
			t.Errorf("(%c,%c): map = %v, want nil", tc.coaching, tc.noStaff, m)
		}
	}
}

func TestReadStaffAdjOwnStaffRecordMapping(t *testing.T) {
	m, err := ReadStaffAdj(bytes.NewReader(synthLge('0', '0')), bytes.NewReader(cyclingFro(230)))
	if err != nil {
		t.Fatalf("ReadStaffAdj: %v", err)
	}
	if len(m) != 30 {
		t.Errorf("len(m) = %d, want 30", len(m))
	}
	for team, want := range map[int]int{1: 1, 2: 2, 30: 5} {
		if m[team].StrategyAdj != want {
			t.Errorf("m[%d] = %d, want %d", team, m[team].StrategyAdj, want)
		}
	}
}

func TestReadStaffAdjIndividualCoachesErrors(t *testing.T) {
	m, err := ReadStaffAdj(bytes.NewReader(synthLge('1', '0')), bytes.NewReader(cyclingFro(230)))
	if !errors.Is(err, ErrIndividualCoaches) {
		t.Errorf("err = %v, want ErrIndividualCoaches", err)
	}
	if m != nil {
		t.Errorf("map = %v, want nil", m)
	}
}

func TestReadStaffAdjRejectsBadFlags(t *testing.T) {
	for _, tc := range []struct{ coaching, noStaff byte }{{'0', ' '}, {'1', '2'}, {'O', '0'}} {
		_, err := ReadStaffAdj(bytes.NewReader(synthLge(tc.coaching, tc.noStaff)), bytes.NewReader(cyclingFro(230)))
		if !errors.Is(err, ErrBadLgeFlag) {
			t.Errorf("(%q,%q): err = %v, want ErrBadLgeFlag", tc.coaching, tc.noStaff, err)
		}
	}
}

func TestReadStaffAdjValueParsing(t *testing.T) {
	fro := synthFro(206, map[int]string{
		200: "5 ",
		201: " 4",
		202: "  ",
		203: "x5",
		204: "12",
		205: "3x",
	})
	m, err := ReadStaffAdj(bytes.NewReader(synthLge('0', '0')), bytes.NewReader(fro))
	if err != nil {
		t.Fatalf("ReadStaffAdj: %v", err)
	}
	for i, want := range []int{5, 4, 0, 0, 12, 0} {
		team := i + 1
		got, ok := m[team]
		if !ok || got.StrategyAdj != want {
			t.Errorf("m[%d] = %d (present %v), want %d", team, got.StrategyAdj, ok, want)
		}
	}
}

func TestReadStaffAdjMissingFro(t *testing.T) {
	_, err := ReadStaffAdj(bytes.NewReader(synthLge('0', '0')), nil)
	if !errors.Is(err, ErrMissingFro) {
		t.Errorf("err = %v, want ErrMissingFro", err)
	}
}

func TestReadStaffAdjShortFiles(t *testing.T) {
	ownStaff := synthLge('0', '0')
	ragged := append(synthFro(201, nil), bytes.Repeat([]byte{' '}, 7)...)
	for _, tc := range []struct {
		name string
		lge  []byte
		fro  io.Reader
		want error
	}{
		{"short lge", ownStaff[:10482], nil, ErrShortLge},
		{"150-record fro", ownStaff, bytes.NewReader(synthFro(150, nil)), ErrShortFro},
		{"ragged fro", ownStaff, bytes.NewReader(ragged), ErrShortFro},
	} {
		_, err := ReadStaffAdj(bytes.NewReader(tc.lge), tc.fro)
		if !errors.Is(err, tc.want) {
			t.Errorf("%s: err = %v, want %v", tc.name, err, tc.want)
		}
	}
}

func TestReadStaffAdjFiles(t *testing.T) {
	dir := t.TempDir()
	lgePath := filepath.Join(dir, "IBL5.lge")
	froPath := filepath.Join(dir, "IBL5.fro")
	if err := os.WriteFile(lgePath, synthLge('0', '0'), 0o600); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(froPath, cyclingFro(230), 0o600); err != nil {
		t.Fatal(err)
	}

	m, err := ReadStaffAdjFiles("", "")
	if err != nil {
		t.Errorf("empty paths: err = %v, want nil", err)
	}
	if m != nil {
		t.Errorf("empty paths: map = %v, want nil", m)
	}

	if _, err := ReadStaffAdjFiles(lgePath, ""); !errors.Is(err, ErrMissingFro) {
		t.Errorf("empty fro path: err = %v, want ErrMissingFro", err)
	}
	if _, err := ReadStaffAdjFiles(filepath.Join(dir, "absent.lge"), froPath); err == nil {
		t.Error("nonexistent .lge path: err = nil, want an error")
	}
	if _, err := ReadStaffAdjFiles(lgePath, filepath.Join(dir, "absent.fro")); err == nil {
		t.Error("nonexistent .fro path: err = nil, want an error")
	}

	m, err = ReadStaffAdjFiles(lgePath, froPath)
	if err != nil {
		t.Fatalf("ReadStaffAdjFiles: %v", err)
	}
	if m[2].StrategyAdj != 2 {
		t.Errorf("m[2] = %d, want 2", m[2].StrategyAdj)
	}
}

// staffBundleInputs is a two-team roster and a one-game schedule.
func staffBundleInputs() ([]PlrPlayer, []SchGame) {
	players := []PlrPlayer{{Ordinal: 1, PID: 11, TeamID: 1, Name: "a"}, {Ordinal: 2, PID: 22, TeamID: 2, Name: "b"}}
	sched := []SchGame{{VisitorTeamID: 1, HomeTeamID: 2}}
	return players, sched
}

func TestToBundleCarriesStrategyAdj(t *testing.T) {
	players, sched := staffBundleInputs()
	for _, tc := range []struct {
		name  string
		adj   map[int]StaffRecord
		want0 int
		want1 int
	}{
		{"own staff", map[int]StaffRecord{1: {StrategyAdj: 5}, 2: {StrategyAdj: 1}}, 5, 1},
		{"nil map", nil, 0, 0},
	} {
		b, err := ToBundle(players, sched, AssembleOptions{Staff: tc.adj})
		if err != nil {
			t.Fatalf("%s: ToBundle: %v", tc.name, err)
		}
		if b.Teams[0].StrategyAdj != tc.want0 {
			t.Errorf("%s: Teams[0].StrategyAdj = %d, want %d", tc.name, b.Teams[0].StrategyAdj, tc.want0)
		}
		if b.Teams[1].StrategyAdj != tc.want1 {
			t.Errorf("%s: Teams[1].StrategyAdj = %d, want %d", tc.name, b.Teams[1].StrategyAdj, tc.want1)
		}
	}
}

func TestToBundleStrategyAdjMissingTeamErrors(t *testing.T) {
	players, sched := staffBundleInputs()
	_, err := ToBundle(players, sched, AssembleOptions{Staff: map[int]StaffRecord{1: {StrategyAdj: 5}}})
	if !errors.Is(err, ErrShortFro) {
		t.Errorf("err = %v, want ErrShortFro", err)
	}
}

// readOneStaff reads team 1 from a .fro whose first team record holds fields.
func readOneStaff(t *testing.T, fields map[int]string) StaffRecord {
	t.Helper()
	fro := synthFro(201, nil)
	for off, v := range fields {
		copy(fro[200*1000+off:200*1000+off+2], v)
	}
	m, err := ReadStaffAdj(bytes.NewReader(synthLge('0', '0')), bytes.NewReader(fro))
	if err != nil {
		t.Fatalf("ReadStaffAdj: %v", err)
	}
	return m[1]
}

func TestReadStaffAdjReadsRatingFields(t *testing.T) {
	got := readOneStaff(t, map[int]string{
		116: "99", 118: "11", 120: "12", 122: "13", 124: "14",
		126: "15", 128: "16", 130: "17", 132: "18", 134: "99",
	})
	want := StaffRecord{StrategyAdj: 14, Ratings: bundle.TeamStaff{OO: 11, DriveOff: 12, PO: 13, OD: 15, DD: 16, PD: 17, TD: 18}}
	if got != want {
		t.Errorf("record = %+v, want %+v", got, want)
	}
}

func TestReadStaffAdjRatingNearMiss(t *testing.T) {
	got := readOneStaff(t, map[int]string{118: "x5", 122: "3x", 126: "5 ", 128: " 4", 130: "12", 132: "--"})
	want := StaffRecord{Ratings: bundle.TeamStaff{OD: 5, DD: 4, PD: 12}}
	if got != want {
		t.Errorf("record = %+v, want %+v", got, want)
	}
}

func TestToBundleCarriesStaffRatings(t *testing.T) {
	players, sched := staffBundleInputs()
	one, two := bundle.TeamStaff{OD: 5, TD: 1}, bundle.TeamStaff{OO: 2, PD: 4}
	b, err := ToBundle(players, sched, AssembleOptions{Staff: map[int]StaffRecord{1: {Ratings: one}, 2: {Ratings: two}}})
	if err != nil {
		t.Fatalf("ToBundle: %v", err)
	}
	for i, want := range []bundle.TeamStaff{one, two} {
		if got := b.Teams[i].Staff; got == nil || *got != want {
			t.Errorf("Teams[%d].Staff = %+v, want %+v", i, got, want)
		}
	}
	neutral, err := ToBundle(players, sched, AssembleOptions{})
	if err != nil {
		t.Fatalf("ToBundle without staff: %v", err)
	}
	for i := range neutral.Teams {
		if neutral.Teams[i].Staff != nil {
			t.Errorf("Teams[%d].Staff = %+v, want nil without a staff map", i, neutral.Teams[i].Staff)
		}
	}
}
