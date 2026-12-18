package backup

import (
	"errors"
	"fmt"
	"strings"
	"testing"
	"testing/iotest"
)

// plrField writes value v left-justified at literal offset off into buf. The
// offsets here are restated independently of plr.go's named constants so the
// test cross-checks the offset map rather than echoing it.
func plrField(buf []byte, off int, v string) {
	copy(buf[off:], v)
}

// newPlrRecord builds a 607-byte player record with the identity + a handful of
// ratings populated at their literal offsets. Unset fields stay spaces (→ 0).
func newPlrRecord(ordinal, pid, tid, age int, name, pos string, ftp, oo, td int) string {
	buf := []byte(strings.Repeat(" ", plrRecordSize))
	plrField(buf, 0, itoaPad(ordinal, 4)) // ordinal
	plrField(buf, 4, name)                // name (left-justified; reader trims)
	plrField(buf, 36, itoaPad(age, 2))    // age
	plrField(buf, 38, itoaPad(pid, 6))    // pid
	plrField(buf, 44, itoaPad(tid, 2))    // tid
	plrField(buf, 50, pos)                // position
	plrField(buf, 137, "1")               // canPlayInGame
	plrField(buf, 564, itoaPad(ftp, 3))   // ratingFTP
	plrField(buf, 591, itoaPad(oo, 2))    // ratingOO
	plrField(buf, 605, itoaPad(td, 2))    // ratingTD
	return string(buf)
}

// itoaPad renders v right-justified in a width-w field, matching the .plr
// space-padded right-justified integer convention.
func itoaPad(v, w int) string {
	return fmt.Sprintf("%*d", w, v)
}

// Row #5: ReadPlr parses fixed-width CRLF records into the expected players and
// slices identity + ratings at the transcribed offsets.
func TestReadPlr_ParsesFields(t *testing.T) {
	hurt := []byte(newPlrRecord(1, 2421, 1, 32, "Magic Johnson", "PG", 86, 6, 8))
	plrField(hurt, 140, itoaPad(12, 4)) // injury games left
	r1 := string(hurt)
	r2 := newPlrRecord(2, 5259, 2, 38, "Dwyane Wade", "SG", 73, 7, 7)
	data := r1 + "\r\n" + r2 + "\r\n"

	players, err := ReadPlr(strings.NewReader(data))
	if err != nil {
		t.Fatalf("ReadPlr: %v", err)
	}
	if len(players) != 2 {
		t.Fatalf("player count = %d, want 2", len(players))
	}
	p := players[0]
	if p.PID != 2421 || p.Name != "Magic Johnson" || p.Pos != "PG" || p.TeamID != 1 || p.Age != 32 {
		t.Errorf("player0 identity = %+v", p)
	}
	if p.RatingFTP != 86 || p.RatingOO != 6 || p.RatingTD != 8 {
		t.Errorf("player0 ratings: FTP=%d OO=%d TD=%d, want 86/6/8", p.RatingFTP, p.RatingOO, p.RatingTD)
	}
	if p.CanPlayInGame != 1 {
		t.Errorf("CanPlayInGame = %d, want 1", p.CanPlayInGame)
	}
	if p.InjuryGames != 12 || players[1].InjuryGames != 0 {
		t.Errorf("InjuryGames = %d/%d, want 12/0", p.InjuryGames, players[1].InjuryGames)
	}
	if players[1].PID != 5259 || players[1].Name != "Dwyane Wade" {
		t.Errorf("player1 = %+v", players[1])
	}
}

// Row #5 (encoding): a CP1252 accented name decodes to UTF-8.
func TestReadPlr_CP1252Name(t *testing.T) {
	// 0xE9 is é in CP1252/Latin-1.
	name := "L\xf3pez" // ó
	rec := newPlrRecord(1, 100, 1, 25, name, "SF", 70, 5, 5)
	players, err := ReadPlr(strings.NewReader(rec + "\r\n"))
	if err != nil {
		t.Fatalf("ReadPlr: %v", err)
	}
	if players[0].Name != "López" {
		t.Errorf("name = %q, want %q", players[0].Name, "López")
	}
}

// Row #6: a non-numeric value in a numeric field yields ErrBadField; a
// too-short line (< 200 bytes) is skipped, not errored.
func TestReadPlr_BadFieldAndShortLine(t *testing.T) {
	rec := []byte(newPlrRecord(1, 100, 1, 25, "Bad Guy", "PG", 70, 5, 5))
	copy(rec[591:593], "XY") // ratingOO non-numeric
	short := "   1 short line under two hundred bytes"
	data := short + "\r\n" + string(rec) + "\r\n"

	_, err := ReadPlr(strings.NewReader(data))
	if !errors.Is(err, ErrBadField) {
		t.Fatalf("err = %v, want ErrBadField", err)
	}
	if !strings.Contains(err.Error(), "591") {
		t.Errorf("error should name offset 591: %v", err)
	}

	// The short line alone parses to zero players, no error.
	players, err := ReadPlr(strings.NewReader(short + "\r\n"))
	if err != nil {
		t.Fatalf("short-only ReadPlr: %v", err)
	}
	if len(players) != 0 {
		t.Errorf("short-only players = %d, want 0", len(players))
	}
}

// Row #7: version-stability. Phase 0 verified the .plr column offsets are
// IDENTICAL across JSB 5.60 and 5.99 (no version byte exists), so a record laid
// out at these offsets parses regardless of which version produced it. This
// asserts that documented finding: a "5.99-style" record (same offsets,
// different data) reads correctly with no version gate.
func TestReadPlr_VersionStableOffsets(t *testing.T) {
	rec599 := newPlrRecord(1, 7, 1, 29, "Aaron McKie", "PG", 0, 7, 7)
	players, err := ReadPlr(strings.NewReader(rec599 + "\r\n"))
	if err != nil {
		t.Fatalf("ReadPlr: %v", err)
	}
	if len(players) != 1 || players[0].PID != 7 || players[0].Name != "Aaron McKie" {
		t.Fatalf("5.99-layout record parsed as %+v", players)
	}
	if players[0].RatingFTP != 0 || players[0].RatingTD != 7 {
		t.Errorf("ratings FTP=%d TD=%d, want 0/7", players[0].RatingFTP, players[0].RatingTD)
	}
}

// Row #8: empty input and blank/CRLF-only input both yield an empty slice with
// no panic and no spurious player.
func TestReadPlr_EmptyAndBlank(t *testing.T) {
	for name, in := range map[string]string{
		"empty":     "",
		"crlf only": "\r\n\r\n\r\n",
		"spaces":    strings.Repeat(" ", 50) + "\r\n",
	} {
		players, err := ReadPlr(strings.NewReader(in))
		if err != nil {
			t.Errorf("%s: err = %v", name, err)
		}
		if len(players) != 0 {
			t.Errorf("%s: players = %d, want 0", name, len(players))
		}
	}
}

// Row 2: ReadPlr parses the static real-life / previous-season block into
// RealLifeMIN/FGA/FTA/ORB. Offsets restated literally (56/64/72/84) so the test
// cross-checks the map rather than echoing plr.go's constants.
func TestReadPlr_RealLifeBlock(t *testing.T) {
	buf := []byte(newPlrRecord(1, 100, 1, 25, "Volume Shooter", "SG", 75, 6, 5))
	plrField(buf, 56, itoaPad(2520, 4)) // realLifeMIN (the per-48 rate divisor)
	plrField(buf, 64, itoaPad(1400, 4)) // realLifeFGA (total FG attempts)
	plrField(buf, 72, itoaPad(360, 4))  // realLifeFTA
	plrField(buf, 84, itoaPad(120, 4))  // realLifeORB
	plrField(buf, 96, itoaPad(137, 4))  // realLifeSTL
	plrField(buf, 100, itoaPad(205, 4)) // realLifeTVR

	players, err := ReadPlr(strings.NewReader(string(buf) + "\r\n"))
	if err != nil {
		t.Fatalf("ReadPlr: %v", err)
	}
	p := players[0]
	if p.RealLifeMIN != 2520 || p.RealLifeFGA != 1400 || p.RealLifeFTA != 360 || p.RealLifeORB != 120 {
		t.Errorf("real-life block = MIN%d FGA%d FTA%d ORB%d, want 2520/1400/360/120",
			p.RealLifeMIN, p.RealLifeFGA, p.RealLifeFTA, p.RealLifeORB)
	}
	if p.RealLifeSTL != 137 || p.RealLifeTVR != 205 {
		t.Errorf("real-life STL/TVR = %d/%d, want 137/205", p.RealLifeSTL, p.RealLifeTVR)
	}
}

// TestReadPlrEmptySlots: only pid-0 rows in records 1-960 come back, with
// their real-life block. Offsets restated literally (52/56/100).
func TestReadPlrEmptySlots(t *testing.T) {
	player := newPlrRecord(1, 100, 1, 25, "Real Player", "SG", 75, 6, 5)
	slot := []byte(newPlrRecord(2, 0, 1, 0, "", "", 0, 0, 0))
	plrField(slot, 52, itoaPad(1, 4))  // GP
	plrField(slot, 56, itoaPad(1, 4))  // MIN
	plrField(slot, 100, itoaPad(1, 4)) // TVR
	late := newPlrRecord(961, 0, 1, 0, "", "", 0, 0, 0)
	data := player + "\r\n" + string(slot) + "\r\n" + late + "\r\n"

	rows, err := ReadPlrEmptySlots(strings.NewReader(data))
	if err != nil {
		t.Fatalf("ReadPlrEmptySlots: %v", err)
	}
	if len(rows) != 1 {
		t.Fatalf("got %d rows, want 1 (pid 100 and ordinal 961 skipped): %+v", len(rows), rows)
	}
	r := rows[0]
	if r.Ordinal != 2 || r.RecordIndex != 2 || r.RealLifeGP != 1 || r.RealLifeMIN != 1 || r.RealLifeTVR != 1 {
		t.Errorf("row = ord %d rec %d GP %d MIN %d TVR %d, want 2/2/1/1/1",
			r.Ordinal, r.RecordIndex, r.RealLifeGP, r.RealLifeMIN, r.RealLifeTVR)
	}

	bad := []byte(newPlrRecord(3, 0, 1, 0, "", "", 0, 0, 0))
	copy(bad[100:104], "1x  ")
	if _, err := ReadPlrEmptySlots(strings.NewReader(string(bad) + "\r\n")); !errors.Is(err, ErrBadField) {
		t.Errorf("bad TVR: err = %v, want ErrBadField", err)
	}
}

// TestReadPlr_RealLifeSTLTVR_BlankZero: blank STL/TVR columns (all-spaces) parse to 0, no error.
func TestReadPlr_RealLifeSTLTVR_BlankZero(t *testing.T) {
	buf := []byte(newPlrRecord(1, 100, 1, 25, "Rookie", "PG", 70, 5, 5))
	// Leave offsets 96/100 as spaces (newPlrRecord fills with spaces) — blank field → 0.

	players, err := ReadPlr(strings.NewReader(string(buf) + "\r\n"))
	if err != nil {
		t.Fatalf("ReadPlr: %v", err)
	}
	p := players[0]
	if p.RealLifeSTL != 0 || p.RealLifeTVR != 0 {
		t.Errorf("blank STL/TVR should be 0, got STL=%d TVR=%d", p.RealLifeSTL, p.RealLifeTVR)
	}
}

// TestReadPlr_RealLifeSTLTVR_BadField: non-numeric STL field returns ErrBadField, nil record.
func TestReadPlr_RealLifeSTLTVR_BadField(t *testing.T) {
	buf := []byte(newPlrRecord(1, 100, 1, 25, "Bad STL", "PG", 70, 5, 5))
	copy(buf[96:100], "12x4") // non-numeric at offset 96

	_, err := ReadPlr(strings.NewReader(string(buf) + "\r\n"))
	if !errors.Is(err, ErrBadField) {
		t.Fatalf("err = %v, want ErrBadField", err)
	}
	if !strings.Contains(err.Error(), "96") {
		t.Errorf("error should name offset 96: %v", err)
	}
}

// Row 3: ReadPlr parses the per-player in-season GP/DRB/AST (the Branch-B team-rate
// inputs) at the transcribed offsets 148/184/188, independently of plr.go's constants.
func TestReadPlr_SeasonBlock(t *testing.T) {
	buf := []byte(newPlrRecord(1, 100, 1, 25, "Rebounder", "C", 70, 5, 5))
	plrField(buf, 148, itoaPad(70, 4))  // season GP
	plrField(buf, 184, itoaPad(420, 4)) // season DRB
	plrField(buf, 188, itoaPad(210, 4)) // season AST

	players, err := ReadPlr(strings.NewReader(string(buf) + "\r\n"))
	if err != nil {
		t.Fatalf("ReadPlr: %v", err)
	}
	p := players[0]
	if p.SeasonGP != 70 || p.SeasonDRB != 420 || p.SeasonAST != 210 {
		t.Errorf("season block = GP%d DRB%d AST%d, want 70/420/210", p.SeasonGP, p.SeasonDRB, p.SeasonAST)
	}
}

// Row 5 (negative-path): a non-numeric season field yields ErrBadField naming the
// offset — the same guard every numeric field uses, now over the season block.
func TestReadPlr_SeasonBadField(t *testing.T) {
	buf := []byte(newPlrRecord(1, 100, 1, 25, "Bad Season", "PG", 70, 5, 5))
	copy(buf[184:188], "ZZZZ") // season DRB non-numeric

	_, err := ReadPlr(strings.NewReader(string(buf) + "\r\n"))
	if !errors.Is(err, ErrBadField) {
		t.Fatalf("err = %v, want ErrBadField", err)
	}
	if !strings.Contains(err.Error(), "184") {
		t.Errorf("error should name offset 184: %v", err)
	}
}

// TestReadPlr_RecordIndex pins RecordIndex to the 1-based position of a
// player's line in the RAW file — counting every CRLF-separated line,
// including a too-short padding row and a pid==0 team-summary row that never
// become a PlrPlayer — NOT the post-filter position among appended players
// and NOT the Ordinal roster-slot field. This is the FUN_004385f0 league-
// table scan boundary computeLeagueShotBaseline (assemble.go) gates on.
func TestReadPlr_RecordIndex(t *testing.T) {
	short := "   1 short line under two hundred bytes"                       // line 1: skipped, still a record
	teamRow := newPlrRecord(0, 0, 1, 0, "", "", 0, 0, 0)                     // line 2: pid==0, skipped
	r1 := newPlrRecord(999, 100, 1, 25, "First Real Player", "PG", 70, 5, 5) // line 3
	r2 := newPlrRecord(1, 200, 1, 30, "Second Real Player", "SG", 60, 4, 4)  // line 4
	data := short + "\r\n" + teamRow + "\r\n" + r1 + "\r\n" + r2 + "\r\n"

	players, err := ReadPlr(strings.NewReader(data))
	if err != nil {
		t.Fatalf("ReadPlr: %v", err)
	}
	if len(players) != 2 {
		t.Fatalf("player count = %d, want 2", len(players))
	}
	// r1 is the 3rd raw line (short + teamRow precede it) -> RecordIndex 3,
	// despite carrying Ordinal 999 -- the two must NOT be conflated.
	if players[0].RecordIndex != 3 {
		t.Errorf("player0 RecordIndex = %d, want 3 (short line + team row both count)", players[0].RecordIndex)
	}
	if players[0].Ordinal != 999 {
		t.Errorf("player0 Ordinal = %d, want 999 (unchanged by RecordIndex)", players[0].Ordinal)
	}
	// r2 is the 4th raw line -> RecordIndex 4, despite carrying Ordinal 1.
	if players[1].RecordIndex != 4 {
		t.Errorf("player1 RecordIndex = %d, want 4", players[1].RecordIndex)
	}
	if players[1].Ordinal != 1 {
		t.Errorf("player1 Ordinal = %d, want 1 (unchanged by RecordIndex)", players[1].Ordinal)
	}
}

// Row 3: a non-numeric real-life field yields ErrBadField naming the offset
// (boundary — the same guard every numeric field uses, now over the new block).
func TestReadPlr_RealLifeBadField(t *testing.T) {
	buf := []byte(newPlrRecord(1, 100, 1, 25, "Bad RL", "PG", 70, 5, 5))
	plrField(buf, 56, itoaPad(2520, 4))
	copy(buf[64:68], "XXXX") // realLifeFGA non-numeric

	_, err := ReadPlr(strings.NewReader(string(buf) + "\r\n"))
	if !errors.Is(err, ErrBadField) {
		t.Fatalf("err = %v, want ErrBadField", err)
	}
	if !strings.Contains(err.Error(), "64") {
		t.Errorf("error should name offset 64: %v", err)
	}
}

// TestParsePlr_RealLifePF: PF reads from bytes 108-111 (PlrLineParser.php:82
// substr(line,108,4)) and leaves BLK at 104-107 untouched. The PF literal 5 is
// the second record's value (Magic Johnson) in the current-season IBL5.plr.
func TestParsePlr_RealLifePF(t *testing.T) {
	buf := []byte(newPlrRecord(1, 100, 1, 25, "Magic Johnson", "PG", 80, 6, 5))
	plrField(buf, 104, itoaPad(19, 4)) // realLifeBLK
	plrField(buf, 108, itoaPad(5, 4))  // realLifePF

	players, err := ReadPlr(strings.NewReader(string(buf) + "\r\n"))
	if err != nil {
		t.Fatalf("ReadPlr: %v", err)
	}
	p := players[0]
	if p.RealLifePF != 5 {
		t.Errorf("RealLifePF = %d, want 5 (bytes 108-111)", p.RealLifePF)
	}
	if p.RealLifeBLK != 19 {
		t.Errorf("RealLifeBLK = %d, want 19 (bytes 104-107 unaffected by PF)", p.RealLifeBLK)
	}
}

// minutesRecord is a .plr record with only the fields the league minutes sum
// reads.
func minutesRecord(ordinal, pid, gp, min int) string {
	buf := []byte(newPlrRecord(ordinal, pid, 1, 0, "", "", 0, 0, 0))
	plrField(buf, 52, itoaPad(gp, 4))
	plrField(buf, 56, itoaPad(min, 4))
	return string(buf)
}

// TestReadLeagueGameMinutes: the sum takes the first 12 of each franchise's 30
// records up to record 960, and empty slots (pid 0) count what they hold.
func TestReadLeagueGameMinutes(t *testing.T) {
	lines := []string{
		minutesRecord(0, 9, 900, 9000), // before the first franchise
		minutesRecord(1, 101, 40, 1000),
		minutesRecord(12, 0, 1, 1), // empty slot, still counted
		minutesRecord(13, 102, 900, 9000),
		minutesRecord(30, 103, 900, 9000),
		minutesRecord(31, 104, 59, 1499),
		minutesRecord(942, 105, 10, 250),
		minutesRecord(960, 106, 900, 9000),
		minutesRecord(961, 107, 900, 9000), // first slot, past the last franchise
		"   2 short",
	}
	got, err := ReadLeagueGameMinutes(strings.NewReader(strings.Join(lines, "\r\n")))
	if err != nil {
		t.Fatal(err)
	}
	if want := 2750.0 / 110.0; got != want {
		t.Errorf("minutes per game = %v, want %v", got, want)
	}
	if got, err := ReadLeagueGameMinutes(strings.NewReader(minutesRecord(1, 0, 0, 1))); err != nil || got != 0 {
		t.Errorf("no games: %v, %v, want 0", got, err)
	}
}

func TestReadLeagueGameMinutes_Errors(t *testing.T) {
	for _, off := range []int{0, 52, 56} {
		buf := []byte(minutesRecord(1, 101, 40, 1000))
		plrField(buf, off, "XXXX")
		if _, err := ReadLeagueGameMinutes(strings.NewReader(string(buf))); !errors.Is(err, ErrBadField) {
			t.Errorf("bad field at %d: err = %v, want ErrBadField", off, err)
		}
	}
	if _, err := ReadLeagueGameMinutes(iotest.ErrReader(errors.New("disk gone"))); err == nil {
		t.Error("a failed read gives no error")
	}
}
