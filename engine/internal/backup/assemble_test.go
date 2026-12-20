package backup

import (
	"encoding/json"
	"errors"
	"fmt"
	"math"
	"reflect"
	"strings"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/sim"
)

// makePlayer builds a PlrPlayer eligible for the lineup (CanPlayInGame=1) with
// one position depth set and modest ratings so a smoke sim produces real play.
func makePlayer(pid, tid, pgd, sgd, sfd, pfd, cd int) PlrPlayer {
	return PlrPlayer{
		Ordinal: pid, PID: pid, TeamID: tid, Name: fmt.Sprintf("P%d", pid), Pos: "PG",
		CanPlayInGame: 1, PGDepth: pgd, SGDepth: sgd, SFDepth: sfd, PFDepth: pfd, CDepth: cd,
		RatingFGA: 60, RatingFGP: 50, RatingFTA: 40, RatingFTP: 75, Rating3GA: 20, Rating3GP: 35,
		RatingORB: 40, RatingDRB: 50, RatingAST: 50, RatingSTL: 40, RatingTVR: 30, RatingBLK: 30,
		RatingOO: 5, RatingOD: 5, RatingDO: 5, RatingDD: 5, RatingPO: 5, RatingPD: 5, RatingTO: 5, RatingTD: 5,
	}
}

// teamRoster returns 5 players for a team, one per position slot.
func teamRoster(tid int) []PlrPlayer {
	base := tid * 100
	return []PlrPlayer{
		makePlayer(base+1, tid, 1, 0, 0, 0, 0),
		makePlayer(base+2, tid, 0, 1, 0, 0, 0),
		makePlayer(base+3, tid, 0, 0, 1, 0, 0),
		makePlayer(base+4, tid, 0, 0, 0, 1, 0),
		makePlayer(base+5, tid, 0, 0, 0, 0, 1),
	}
}

// Row #10: ToBundle populates Players/Schedule/Teams, builds date from the
// .sch-derived Month/Day, and stamps the caller-supplied (default regular=2)
// game type in bundle.GameType wire form.
func TestToBundle_Assembles(t *testing.T) {
	players := append(teamRoster(1), teamRoster(2)...)
	sched := []SchGame{{VisitorTeamID: 1, HomeTeamID: 2, Month: 11, Day: 2, Played: true}}

	b, err := ToBundle(players, sched, AssembleOptions{LeagueID: 5, Seed: 42})
	if err != nil {
		t.Fatalf("ToBundle: %v", err)
	}
	if len(b.Players) != 10 {
		t.Errorf("players = %d, want 10", len(b.Players))
	}
	if len(b.Schedule) != 1 {
		t.Fatalf("schedule = %d, want 1", len(b.Schedule))
	}
	if len(b.Teams) != 2 || b.Teams[0].TeamID != 1 || b.Teams[1].TeamID != 2 {
		t.Errorf("teams = %+v, want sorted [1,2]", b.Teams)
	}
	if b.LeagueID != 5 || b.Seed != 42 {
		t.Errorf("league/seed = %d/%d, want 5/42", b.LeagueID, b.Seed)
	}
	g := b.Schedule[0]
	if g.Date != "11-02" {
		t.Errorf("date = %q, want 11-02", g.Date)
	}
	if g.GameType != bundle.GameTypeRegular {
		t.Errorf("game_type = %d, want %d (default regular)", g.GameType, bundle.GameTypeRegular)
	}
	// Mapping spot-check: r_drive_off <- ratingDO, r_trans_off <- ratingTO.
	if b.Players[0].DriveOff != 5 || b.Players[0].TransOff != 5 || b.Players[0].FTP != 75 {
		t.Errorf("player0 mapped ratings = %+v", b.Players[0])
	}

	// Explicit non-default game type is honored.
	bp, err := ToBundle(players, sched, AssembleOptions{GameType: bundle.GameTypePlayoff})
	if err != nil {
		t.Fatalf("ToBundle playoff: %v", err)
	}
	if bp.Schedule[0].GameType != bundle.GameTypePlayoff {
		t.Errorf("playoff game_type = %d, want %d", bp.Schedule[0].GameType, bundle.GameTypePlayoff)
	}
}

// Row #11: the assembled bundle round-trips through json.Marshal -> bundle.Decode
// identically AND drives sim.Simulate to a structurally-valid result.
func TestToBundle_RoundTripAndSimulate(t *testing.T) {
	players := append(teamRoster(1), teamRoster(2)...)
	sched := []SchGame{{VisitorTeamID: 1, HomeTeamID: 2, Month: 11, Day: 2, Played: true}}
	b, err := ToBundle(players, sched, AssembleOptions{LeagueID: 1, Seed: 7})
	if err != nil {
		t.Fatalf("ToBundle: %v", err)
	}

	raw, err := json.Marshal(b)
	if err != nil {
		t.Fatalf("Marshal: %v", err)
	}
	decoded, err := bundle.Decode(raw)
	if err != nil {
		t.Fatalf("Decode: %v", err)
	}
	if !reflect.DeepEqual(b, decoded) {
		t.Errorf("round-trip mismatch:\n got %+v\nwant %+v", decoded, b)
	}

	res := sim.Simulate(b, 7)
	if len(res.Games) != 1 {
		t.Fatalf("sim games = %d, want 1", len(res.Games))
	}
	// Structurally valid: the game produced player box scores for both teams.
	if len(res.Games[0].PlayerBoxes) == 0 {
		t.Errorf("sim produced no player boxes")
	}
}

// Row 5 (characterization): a PlrPlayer with no real-life sums assembles to bundle
// RealLife*==0 — locks the zero mapping across the struct change (the no-reference
// case the engine falls back to the rating stand-in for).
func TestToBundle_NoRealLife_Zero(t *testing.T) {
	players := append(teamRoster(1), teamRoster(2)...) // makePlayer sets no real-life sums
	sched := []SchGame{{VisitorTeamID: 1, HomeTeamID: 2, Month: 11, Day: 2, Played: true}}

	b, err := ToBundle(players, sched, AssembleOptions{})
	if err != nil {
		t.Fatalf("ToBundle: %v", err)
	}
	for _, p := range b.Players {
		if p.RealLifeMIN != 0 || p.RealLifeFGA != 0 || p.RealLifeFTA != 0 || p.RealLifeORB != 0 {
			t.Fatalf("player %d real-life not zero: %+v", p.PID, p)
		}
	}
}

// Row 6: populated real-life sums on the PlrPlayer map straight through to
// bundle.Player.RealLife* by field.
func TestToBundle_RealLifeWired(t *testing.T) {
	roster := teamRoster(1)
	roster[0].RealLifeMIN = 2520
	roster[0].RealLifeFGA = 1400
	roster[0].RealLifeFTA = 360
	roster[0].RealLifeORB = 120
	players := append(roster, teamRoster(2)...)
	sched := []SchGame{{VisitorTeamID: 1, HomeTeamID: 2, Month: 11, Day: 2, Played: true}}

	b, err := ToBundle(players, sched, AssembleOptions{})
	if err != nil {
		t.Fatalf("ToBundle: %v", err)
	}
	var got bundle.Player
	for _, p := range b.Players {
		if p.PID == roster[0].PID {
			got = p
		}
	}
	if got.RealLifeMIN != 2520 || got.RealLifeFGA != 1400 || got.RealLifeFTA != 360 || got.RealLifeORB != 120 {
		t.Errorf("wired real-life = MIN%d FGA%d FTA%d ORB%d, want 2520/1400/360/120",
			got.RealLifeMIN, got.RealLifeFGA, got.RealLifeFTA, got.RealLifeORB)
	}
}

// Rows 6 & 7: ToBundle aggregates each team's per-player season DRB/AST over its
// Σ season GP into bundle.Team.DRBRate=(ΣDRB/ΣGP)×48 / ASTRate=(ΣAST/ΣGP)×44 (the
// faithful JSB accumulation — NOT a team-summary record). A team with ΣGP==0 gets
// rate 0 (no divide-by-zero / NaN).
func TestToBundle_TeamRates(t *testing.T) {
	// Team 1: give two players season stats; the rest 0.
	roster1 := teamRoster(1)
	roster1[0].SeasonGP, roster1[0].SeasonDRB, roster1[0].SeasonAST = 40, 200, 120
	roster1[1].SeasonGP, roster1[1].SeasonDRB, roster1[1].SeasonAST = 20, 100, 40
	// Team 2: all season stats 0 → ΣGP==0 → rates 0.
	roster2 := teamRoster(2)

	players := append(roster1, roster2...)
	sched := []SchGame{{VisitorTeamID: 1, HomeTeamID: 2, Month: 11, Day: 2, Played: true}}
	b, err := ToBundle(players, sched, AssembleOptions{})
	if err != nil {
		t.Fatalf("ToBundle: %v", err)
	}

	var t1, t2 bundle.Team
	for _, tm := range b.Teams {
		switch tm.TeamID {
		case 1:
			t1 = tm
		case 2:
			t2 = tm
		}
	}
	// ΣGP=60, ΣDRB=300, ΣAST=160 → DRBRate=(300/60)×48=240, ASTRate=(160/60)×44≈117.33.
	wantDRB := 300.0 / 60.0 * 48.0
	wantAST := 160.0 / 60.0 * 44.0
	if math.Abs(t1.DRBRate-wantDRB) > 1e-9 || math.Abs(t1.ASTRate-wantAST) > 1e-9 {
		t.Errorf("team1 rates = DRB%.4f AST%.4f, want %.4f/%.4f", t1.DRBRate, t1.ASTRate, wantDRB, wantAST)
	}
	if t2.DRBRate != 0 || t2.ASTRate != 0 {
		t.Errorf("team2 (ΣGP=0) rates = DRB%v AST%v, want 0/0", t2.DRBRate, t2.ASTRate)
	}
}

// TestToBundlePlayer_RealLifeSTLTVR_Mapping: RealLifeSTL/TVR map through assembler correctly;
// rating fields are not cross-wired into the real-life fields.
func TestToBundlePlayer_RealLifeSTLTVR_Mapping(t *testing.T) {
	roster := teamRoster(1)
	roster[0].RealLifeSTL = 110
	roster[0].RealLifeTVR = 150
	// Distinct rating values so we can prove no cross-wiring.
	roster[0].RatingSTL = 45
	roster[0].RatingTVR = 55
	players := append(roster, teamRoster(2)...)
	sched := []SchGame{{VisitorTeamID: 1, HomeTeamID: 2, Month: 11, Day: 2, Played: true}}

	b, err := ToBundle(players, sched, AssembleOptions{})
	if err != nil {
		t.Fatalf("ToBundle: %v", err)
	}
	var got bundle.Player
	for _, p := range b.Players {
		if p.PID == roster[0].PID {
			got = p
		}
	}
	if got.RealLifeSTL != 110 || got.RealLifeTVR != 150 {
		t.Errorf("RealLifeSTL/TVR = %d/%d, want 110/150", got.RealLifeSTL, got.RealLifeTVR)
	}
	// Isolation: real-life sums must not equal the rating (they are different sources).
	if got.RealLifeSTL == got.STL {
		t.Errorf("RealLifeSTL (%d) must not equal STL rating (%d) — cross-wiring!", got.RealLifeSTL, got.STL)
	}
	if got.RealLifeTVR == got.TVR {
		t.Errorf("RealLifeTVR (%d) must not equal TVR rating (%d) — cross-wiring!", got.RealLifeTVR, got.TVR)
	}
}

// TestToBundlePlayer_RealLifeSTLTVR_EndToEnd: ReadPlr → toBundlePlayer carries
// STL(96)/TVR(100) columns all the way to bundle.Player fields.
func TestToBundlePlayer_RealLifeSTLTVR_EndToEnd(t *testing.T) {
	buf := []byte(newPlrRecord(1, 100, 1, 25, "Defender", "SG", 70, 5, 5))
	plrField(buf, 56, itoaPad(2000, 4)) // RealLifeMIN (> 0 so guard passes)
	plrField(buf, 96, itoaPad(110, 4))  // RealLifeSTL
	plrField(buf, 100, itoaPad(150, 4)) // RealLifeTVR
	plrField(buf, 137, "1")             // CanPlayInGame

	parsed, err := ReadPlr(strings.NewReader(string(buf) + "\r\n"))
	if err != nil {
		t.Fatalf("ReadPlr: %v", err)
	}
	bp := toBundlePlayer(parsed[0], PlbSlot{}, 0, nonMatchedLeagueParams{})
	if bp.RealLifeSTL != 110 || bp.RealLifeTVR != 150 {
		t.Errorf("end-to-end RealLifeSTL/TVR = %d/%d, want 110/150", bp.RealLifeSTL, bp.RealLifeTVR)
	}
}

// --- J9: faithful league 2PA/48 baseline (FUN_004385f0 port), over RAW .plr
// records (RecordIndex-gated), NOT the assembled bundle player list ----------

// mkBaselinePlr builds a minimal PlrPlayer carrying only the fields
// computeLeagueShotBaseline reads: the raw-record scan gate (RecordIndex,
// Name) and the real-life rate inputs (RealLifeGP/MIN/FGA/3GA).
func mkBaselinePlr(recordIndex int, name string, gp, min, fga, tga int) PlrPlayer {
	return PlrPlayer{
		RecordIndex: recordIndex, Name: name,
		RealLifeGP: gp, RealLifeMIN: min, RealLifeFGA: fga, RealLife3GA: tga,
	}
}

// TestComputeLeagueShotBaseline pins the faithful computation on a synthetic
// fixture: the RecordIndex ≤ 959 scan boundary (959 included, 960 excluded),
// the non-empty-name gate, the MIN > 2×GP inclusion gate (strict >, so
// MIN == 2×GP is excluded), the ratio-of-accumulated-sums arithmetic
// (explicitly NOT the mean of per-player rates — the decompile write loop,
// jsb560_decompiled.c:27124-27175, divides pre-accumulated sums), the
// 2PA = FGA − 3GA subtraction, and the empty-population zero result (the
// engine-side constant fallback is sim/shotdecision.go's concern, not this
// function's — see TestShotBaselineOrFallback in the sim package).
func TestComputeLeagueShotBaseline(t *testing.T) {
	// Two qualifying players with DIFFERENT per-minute rates plus one gated-out
	// player whose huge rate would poison the result if the gate leaked.
	//   A: GP 70, MIN 2400 (> 140) — 2PA = 1000 − 200 = 800  → rate 16.0/48min
	//   B: GP 80, MIN 1200 (> 160) — 2PA = 700 − 100  = 600  → rate 24.0/48min
	//   C: GP 60, MIN 120 (NOT > 120 — boundary MIN == 2×GP fails a strict >),
	//      2PA = 119 (would shift the sums if included)
	base := []PlrPlayer{
		mkBaselinePlr(1, "A", 70, 2400, 1000, 200),
		mkBaselinePlr(2, "B", 80, 1200, 700, 100),
		mkBaselinePlr(3, "C", 60, 120, 119, 0),
	}

	// Ratio of sums: (800+600)/(2400+1200) × 48 = 1400/3600 × 48 = 18.666…
	want := 1400.0 / 3600.0 * 48.0
	got := computeLeagueShotBaseline(base)
	if math.Abs(got-want) > 1e-12 {
		t.Errorf("computeLeagueShotBaseline = %v, want %v (ratio of sums)", got, want)
	}
	// Mean of per-player rates would be (16+24)/2 = 20.0 — must NOT match.
	meanOfRates := (800.0/2400.0*48.0 + 600.0/1200.0*48.0) / 2.0
	if math.Abs(got-meanOfRates) < 1e-9 {
		t.Errorf("computeLeagueShotBaseline = %v equals the mean of per-player rates %v — must be the ratio of accumulated sums", got, meanOfRates)
	}

	// MIN==2×GP boundary gate: flipping C to qualifying (MIN 121 > 120) must
	// change the result — proves the strict-> gate, not an off-by-one artifact.
	incl := make([]PlrPlayer, len(base))
	copy(incl, base)
	incl[2] = mkBaselinePlr(3, "C", 60, 121, 119, 0)
	if inc := computeLeagueShotBaseline(incl); math.Abs(inc-got) < 1e-9 {
		t.Errorf("gate fixture too weak: including C (MIN 121 > 120) left the baseline at %v", inc)
	}

	// RecordIndex scan boundary: a record at 959 is IN the scan; the identical
	// record at 960 is OUT — the FUN_004385f0 league-select loop bound.
	at959 := append(append([]PlrPlayer{}, base...), mkBaselinePlr(959, "D", 70, 2400, 1000, 200))
	at960 := append(append([]PlrPlayer{}, base...), mkBaselinePlr(960, "D", 70, 2400, 1000, 200))
	got959 := computeLeagueShotBaseline(at959)
	got960 := computeLeagueShotBaseline(at960)
	if math.Abs(got959-got960) < 1e-9 {
		t.Errorf("RecordIndex 959 vs 960 gave the same baseline (%v == %v) — scan boundary not enforced", got959, got960)
	}
	if math.Abs(got960-got) > 1e-9 {
		t.Errorf("RecordIndex 960 leaked into the sum: got %v, want unchanged base %v", got960, got)
	}
	// (959 should differ from base since D is a qualifying additional record.)
	if math.Abs(got959-got) < 1e-9 {
		t.Error("RecordIndex 959 fixture too weak: record D did not affect the baseline")
	}

	// Empty-name gate: a record within the scan with no name is excluded even
	// though its stats would otherwise qualify.
	noName := append(append([]PlrPlayer{}, base...), mkBaselinePlr(4, "", 70, 2400, 1000, 200))
	if got4 := computeLeagueShotBaseline(noName); math.Abs(got4-got) > 1e-9 {
		t.Errorf("empty-name record leaked into the sum: got %v, want unchanged base %v", got4, got)
	}

	// Empty population → 0 (never leagueBaselineFallback — that constant is the
	// sim package's concern, applied by shotBaselineOrFallback on a zero field).
	if got := computeLeagueShotBaseline(nil); got != 0 {
		t.Errorf("nil population baseline = %v, want 0", got)
	}
	allZero := []PlrPlayer{mkBaselinePlr(1, "E", 0, 0, 0, 0), mkBaselinePlr(2, "F", 0, 0, 0, 0)}
	if got := computeLeagueShotBaseline(allZero); got != 0 {
		t.Errorf("all-zero population baseline = %v, want 0", got)
	}
	// Qualifying minutes but zero attempts (degenerate Σ2PA) → 0, never a zero
	// divisor downstream in shotValue2pt.
	noShots := []PlrPlayer{mkBaselinePlr(1, "G", 10, 500, 0, 0)}
	if got := computeLeagueShotBaseline(noShots); got != 0 {
		t.Errorf("zero-attempt population baseline = %v, want 0", got)
	}
}

// TestToBundle_LeagueShotBaseline confirms ToBundle wires computeLeagueShotBaseline's
// result onto the assembled bundle's LeagueShotBaseline field — the end-to-end
// path gameloop.go's gs.shotBaseline = b.LeagueShotBaseline depends on. teamRoster's
// makePlayer sets no real-life sums, so an unwired roster assembles to the
// empty-population zero (the sim-side fallback then applies via
// shotBaselineOrFallback, not exercised here).
func TestToBundle_LeagueShotBaseline(t *testing.T) {
	players := append(teamRoster(1), teamRoster(2)...)
	sched := []SchGame{{VisitorTeamID: 1, HomeTeamID: 2, Month: 11, Day: 2, Played: true}}

	b, err := ToBundle(players, sched, AssembleOptions{})
	if err != nil {
		t.Fatalf("ToBundle: %v", err)
	}
	if b.LeagueShotBaseline != 0 {
		t.Errorf("LeagueShotBaseline = %v, want 0 (no roster player has real-life sums wired)", b.LeagueShotBaseline)
	}

	roster := teamRoster(1)
	roster[0].RecordIndex = 1
	roster[0].RealLifeGP, roster[0].RealLifeMIN, roster[0].RealLifeFGA, roster[0].RealLife3GA = 70, 2400, 1000, 200
	players2 := append(roster, teamRoster(2)...)
	b2, err := ToBundle(players2, sched, AssembleOptions{})
	if err != nil {
		t.Fatalf("ToBundle: %v", err)
	}
	want := 800.0 / 2400.0 * 48.0
	if math.Abs(b2.LeagueShotBaseline-want) > 1e-9 {
		t.Errorf("LeagueShotBaseline = %v, want %v", b2.LeagueShotBaseline, want)
	}
}

// Row #12: an unknown team and empty inputs are typed errors, not silent empty
// bundles.
func TestToBundle_Errors(t *testing.T) {
	players := teamRoster(1)

	// Schedule references team 99 which has no roster.
	_, err := ToBundle(players, []SchGame{{VisitorTeamID: 1, HomeTeamID: 99, Month: 11, Day: 2}}, AssembleOptions{})
	if !errors.Is(err, ErrUnknownTeam) {
		t.Errorf("unknown team: err = %v, want ErrUnknownTeam", err)
	}

	_, err = ToBundle(nil, []SchGame{{VisitorTeamID: 1, HomeTeamID: 2}}, AssembleOptions{})
	if !errors.Is(err, bundle.ErrEmptyRoster) {
		t.Errorf("empty roster: err = %v, want ErrEmptyRoster", err)
	}

	_, err = ToBundle(players, nil, AssembleOptions{})
	if !errors.Is(err, bundle.ErrNoSchedule) {
		t.Errorf("empty schedule: err = %v, want ErrNoSchedule", err)
	}
}

// Row 6 (characterization): with a nil Depth map (no .plb), every assembled
// player's DCMinutes falls back to 0 — locks the historical behavior across the
// toBundlePlayer signature change.
func TestToBundle_NoPlb_ZeroMinutes(t *testing.T) {
	players := append(teamRoster(1), teamRoster(2)...)
	sched := []SchGame{{VisitorTeamID: 1, HomeTeamID: 2, Month: 11, Day: 2}}
	b, err := ToBundle(players, sched, AssembleOptions{}) // nil Depth
	if err != nil {
		t.Fatalf("ToBundle: %v", err)
	}
	for _, p := range b.Players {
		if p.DCMinutes != 0 {
			t.Errorf("player pid=%d DCMinutes = %d, want 0 (no .plb)", p.PID, p.DCMinutes)
		}
	}
}

// Row 7: a populated Depth map sets Player.DCMinutes and the five game plan
// settings by Ordinal (missing ordinal -> 0), AND every assembled player's Stamina is the +0xDFC tip-off
// energy tipoffEnergy(GP, MIN) from its real-life GP and MIN.
func TestToBundle_StaminaAndMinutes(t *testing.T) {
	players := append(teamRoster(1), teamRoster(2)...)
	// Give two players real-life GP/MIN so Stamina is checked off the zero-GP path:
	// MPG 30 -> 636 and MPG 16 -> the 480 floor.
	players[0].RealLifeGP, players[0].RealLifeMIN = 10, 300
	players[1].RealLifeGP, players[1].RealLifeMIN = 82, 1312
	sched := []SchGame{{VisitorTeamID: 1, HomeTeamID: 2, Month: 11, Day: 2}}
	// teamRoster's makePlayer sets Ordinal == PID; team1 -> 101..105, team2 -> 201..205.
	depth := map[int]PlbSlot{
		101: {Minutes: 40, Of: 1, Df: 2, Oi: -1, Di: -2, Bh: 3},
		102: {Minutes: 16}, 201: {Minutes: 38},
	}
	b, err := ToBundle(players, sched, AssembleOptions{Depth: depth})
	if err != nil {
		t.Fatalf("ToBundle: %v", err)
	}
	byPID := map[int]bundle.Player{}
	for _, p := range b.Players {
		byPID[p.PID] = p
	}
	for pid, want := range map[int]int{101: 40, 102: 16, 201: 38, 105: 0 /* no map entry */} {
		if got := byPID[pid].DCMinutes; got != want {
			t.Errorf("pid %d DCMinutes = %d, want %d", pid, got, want)
		}
	}
	settings := func(p bundle.Player) [5]int { return [5]int{p.DCOf, p.DCDf, p.DCOi, p.DCDi, p.DCBh} }
	for pid, want := range map[int][5]int{101: {1, 2, -1, -2, 3}, 102: {}, 105: {}} {
		if got := settings(byPID[pid]); got != want {
			t.Errorf("pid %d of/df/oi/di/bh = %v, want %v", pid, got, want)
		}
	}
	srcByPID := map[int]PlrPlayer{}
	for _, src := range players {
		srcByPID[src.PID] = src
	}
	for _, p := range b.Players {
		src, ok := srcByPID[p.PID]
		if !ok {
			t.Fatalf("assembled pid=%d has no source PlrPlayer", p.PID)
		}
		if want := tipoffEnergy(src.RealLifeGP, src.RealLifeMIN); p.Stamina != want {
			t.Errorf("player pid=%d Stamina = %d, want tipoffEnergy(GP, MIN) = %d", p.PID, p.Stamina, want)
		}
	}
	for pid, want := range map[int]int{101: 636, 102: 480} {
		if got := byPID[pid].Stamina; got != want {
			t.Errorf("pid %d Stamina = %d, want %d", pid, got, want)
		}
	}
}

// Row 5: a Depth map carrying an ordinal that matches no player is harmless —
// the orphan key is ignored and real players still map correctly.
func TestToBundle_PlbOrdinalNoMatch(t *testing.T) {
	players := append(teamRoster(1), teamRoster(2)...)
	sched := []SchGame{{VisitorTeamID: 1, HomeTeamID: 2, Month: 11, Day: 2}}
	depth := map[int]PlbSlot{9999: {Minutes: 30}, 101: {Minutes: 22}} // ordinal 9999 matches no player
	b, err := ToBundle(players, sched, AssembleOptions{Depth: depth})
	if err != nil {
		t.Fatalf("ToBundle with orphan ordinal: %v", err)
	}
	var found bool
	for _, p := range b.Players {
		if p.PID == 101 {
			found = true
			if p.DCMinutes != 22 {
				t.Errorf("pid 101 DCMinutes = %d, want 22", p.DCMinutes)
			}
		}
		if p.DCMinutes == 30 {
			t.Errorf("orphan ordinal 9999 leaked onto pid=%d", p.PID)
		}
	}
	if !found {
		t.Fatal("pid 101 missing from assembled bundle")
	}
}

// Row #13: ReadPlr/ReadSch/ToBundle are pure — identical bytes produce
// byte-identical structs and bundles across runs (no map-order or time leak).
func TestToBundle_Deterministic(t *testing.T) {
	// Build a .plr with players on teams 1 and 2, and a .sch referencing both.
	var plr strings.Builder
	ord := 1
	for tid := 1; tid <= 2; tid++ {
		for i := 0; i < 3; i++ {
			plr.WriteString(newPlrRecord(ord, tid*100+i, tid, 25, fmt.Sprintf("P%d", ord), "PG", 70, 5, 5))
			plr.WriteString("\r\n")
			ord++
		}
	}
	plrData := plr.String()

	sch := []byte(strings.Repeat(" ", schFileSize))
	putSlot(sch, 0, "0102099101") // visitor 1, home 02, 99-101
	schData := string(sch)

	assemble := func() bundle.Bundle {
		players, err := ReadPlr(strings.NewReader(plrData))
		if err != nil {
			t.Fatalf("ReadPlr: %v", err)
		}
		games, err := ReadSch(strings.NewReader(schData))
		if err != nil {
			t.Fatalf("ReadSch: %v", err)
		}
		b, err := ToBundle(players, games, AssembleOptions{LeagueID: 1, Seed: 99})
		if err != nil {
			t.Fatalf("ToBundle: %v", err)
		}
		return b
	}

	b1, b2 := assemble(), assemble()
	if !reflect.DeepEqual(b1, b2) {
		t.Errorf("non-deterministic assembly:\n b1=%+v\n b2=%+v", b1, b2)
	}
	// Teams must be in sorted id order regardless of roster/schedule order.
	if len(b1.Teams) != 2 || b1.Teams[0].TeamID != 1 || b1.Teams[1].TeamID != 2 {
		t.Errorf("teams = %+v, want sorted [1,2]", b1.Teams)
	}
}

// Row 9: a bundle.Bundle JSON without the "league_blk48" field decodes cleanly
// and yields LeagueBlk48==0 (zero-value default).
func TestBundle_MissingLeagueBlk48_DecodesZero(t *testing.T) {
	raw := []byte(`{"league_id":1,"seed":1,"teams":[],"players":[],"schedule":[]}`)
	var b bundle.Bundle
	if err := json.Unmarshal(raw, &b); err != nil {
		t.Fatalf("json.Unmarshal: %v", err)
	}
	if b.LeagueBlk48 != 0 {
		t.Errorf("LeagueBlk48 = %v on missing field, want 0", b.LeagueBlk48)
	}
}

// Row 11: D-field zero-guards — DE8=0 when MIN=0; D80=0 when 3GA=0; D60=D64=0 when 2PA=0.
func TestToBundlePlayer_DFieldZeroGuards(t *testing.T) {
	sched := []SchGame{{VisitorTeamID: 1, HomeTeamID: 2, Month: 11, Day: 2, Played: true}}

	assemble := func(p0 PlrPlayer) bundle.Player {
		t.Helper()
		players := append([]PlrPlayer{p0}, teamRoster(2)...)
		b, err := ToBundle(players, sched, AssembleOptions{})
		if err != nil {
			t.Fatalf("ToBundle: %v", err)
		}
		for _, p := range b.Players {
			if p.PID == p0.PID {
				return p
			}
		}
		t.Fatal("assembled player not found")
		return bundle.Player{}
	}

	// DE8=0 when MIN=0: BLK/MIN is undefined; guard must yield 0, not Inf.
	p0 := teamRoster(1)[0]
	p0.RealLifeMIN = 0
	p0.RealLifeBLK = 50 // would produce Inf without the MIN guard
	if got := assemble(p0).DE8; got != 0 {
		t.Errorf("MIN=0: DE8=%v, want 0", got)
	}

	// D80=0 when 3GA=0: no 3pt attempts means no 3pt make rate.
	p1 := teamRoster(1)[0]
	p1.PID += 100
	p1.RealLife3GA = 0
	p1.RealLife3GM = 0
	if got := assemble(p1).D80; got != 0 {
		t.Errorf("3GA=0: D80=%v, want 0", got)
	}

	// D60=0 when 2PA=0 (FGA==3GA: all attempts are 3-pointers).
	p2 := teamRoster(1)[0]
	p2.PID += 200
	p2.RealLifeFGA = 400
	p2.RealLife3GA = 400 // 2PA = FGA-3GA = 0
	p2.RealLifeFGM = 180
	p2.RealLife3GM = 180
	got2 := assemble(p2)
	if got2.D60 != 0 {
		t.Errorf("2PA=0: D60=%v, want 0", got2.D60)
	}

	// DD0=DD8=0 when MIN=0: the steal roll then uses its rating stand-in.
	p3 := teamRoster(1)[0]
	p3.PID += 300
	p3.RealLifeMIN = 0
	p3.RealLifeSTL, p3.RealLifeTVR = 50, 50
	if got := assemble(p3); got.DD0 != 0 || got.DD8 != 0 || got.DF0 != 0 {
		t.Errorf("MIN=0: DD0=%v DD8=%v DF0=%v, want 0", got.DD0, got.DD8, got.DF0)
	}
}

// The defender pick's DF0 is the Confidence-projected (PF − TOV/10)/MIN×48,
// the value seasonCompositesFor writes. The two lines below are lineup players
// in the pl-0034 capture, which logs each defender's rate. Confidence 9 gives
// 2 − f = 0.98, so 142 fouls project to 139 and 175 turnovers to 171: 122
// over 2275 minutes. Confidence 5 gives f = 1, so the counts stay whole.
func TestToBundlePlayer_DefenderPickFoulRate(t *testing.T) {
	for _, tc := range []struct {
		conf, pf, tov, min int
		want               float64
	}{
		{9, 142, 175, 2275, 2.574065934065934},
		{5, 235, 104, 1800, 6},
	} {
		p := teamRoster(1)[0]
		p.Confidence, p.Conditioning = tc.conf, 100
		p.RealLifeMIN, p.RealLifePF, p.RealLifeTVR = tc.min, tc.pf, tc.tov
		got := toBundlePlayer(p, PlbSlot{}, 0, nonMatchedLeagueParams{})
		c := seasonCompositesFor(seasonComposites{}, plrSeasonLine(p), compositeLeague{})
		if got.DF0 != tc.want || c.DF0 != tc.want {
			t.Errorf("%+v: bundle DF0=%v, seasonCompositesFor DF0=%v, capture %v", tc, got.DF0, c.DF0, tc.want)
		}
	}
}

// The steal roll's DD0 and DD8 are the Confidence-projected STL/MIN×44 and
// TOV/MIN×48, the same values seasonCompositesFor writes (pinned against the
// pl-0007 capture). Confidence 9 with conditioning 100 gives f = 1.02, so 78
// steals project to int(79.56) = 79 and 134 turnovers to int(131.32) = 131.
func TestToBundlePlayer_StealRollRatesProjected(t *testing.T) {
	p := teamRoster(1)[0]
	p.Confidence, p.Conditioning = 9, 100
	p.RealLifeMIN, p.RealLifeSTL, p.RealLifeTVR = 1850, 78, 134
	got := toBundlePlayer(p, PlbSlot{}, 0, nonMatchedLeagueParams{})
	c := seasonCompositesFor(seasonComposites{}, plrSeasonLine(p), compositeLeague{})
	if got.DD0 != c.DD0 || got.DD8 != c.DD8 {
		t.Errorf("bundle DD0=%v DD8=%v, seasonCompositesFor DD0=%v DD8=%v", got.DD0, got.DD8, c.DD0, c.DD8)
	}
	if want := float64(79) / 1850 * 44; got.DD0 != want {
		t.Errorf("DD0 = %v, want 79/1850×44 = %v", got.DD0, want)
	}
	if want := float64(131) / 1850 * 48; got.DD8 != want {
		t.Errorf("DD8 = %v, want 131/1850×48 = %v", got.DD8, want)
	}
}

// Row 12: computeLeagueBlk48 returns 0 on an empty qualifying population.
func TestComputeLeagueBlk48_EmptyReturnsZero(t *testing.T) {
	// All players have RecordIndex > 959 → none qualify.
	players := []PlrPlayer{
		{RecordIndex: 960, Name: "A", RealLifeGP: 10, RealLifeMIN: 30, RealLifeBLK: 5},
		{RecordIndex: 961, Name: "B", RealLifeGP: 10, RealLifeMIN: 30, RealLifeBLK: 5},
	}
	if got := computeLeagueBlk48(players); got != 0 {
		t.Errorf("empty qualifying pop: got %v, want 0", got)
	}
	// All players have empty Name → none qualify.
	players2 := []PlrPlayer{
		{RecordIndex: 1, Name: "", RealLifeGP: 10, RealLifeMIN: 30, RealLifeBLK: 5},
	}
	if got := computeLeagueBlk48(players2); got != 0 {
		t.Errorf("empty-name pop: got %v, want 0", got)
	}
}

// --- J24 matchupQuality Phase 3/4: NonMatchedTerm deferral + DefAST48 +
// computeLeagueAST48ByPos --------------------------------------------------

// TestNonMatchedTerm_MinGate_Zero: the synthetic roster carries no real-life
// stats (RealLifeMIN=0), so every assembled player's NonMatchedTerm is 0 via
// the FUN_00561c00 MIN gate — the faithful no-data degrade, replacing the
// pre-J25 deferred-zero contract.
func TestNonMatchedTerm_MinGate_Zero(t *testing.T) {
	players := append(teamRoster(1), teamRoster(2)...)
	sched := []SchGame{{VisitorTeamID: 1, HomeTeamID: 2, Month: 11, Day: 2, Played: true}}
	b, err := ToBundle(players, sched, AssembleOptions{})
	if err != nil {
		t.Fatalf("ToBundle: %v", err)
	}
	for _, p := range b.Players {
		if p.NonMatchedTerm != 0 {
			t.Errorf("player %d NonMatchedTerm = %v, want 0 (MIN gate)", p.PID, p.NonMatchedTerm)
		}
	}
}

// TestNonMatchedTerm_Computed: hand-derived +0x350 value for a single-player
// league (the player IS the league, so the ten params come from its own
// totals). Worked by hand from the J25 formula — NOT by re-running the code:
// M=1000 → p2=31.2 p3=9.6 p4=7.2 p6=4.8 p7=9.6 p8=12 p9=3.84 p10=5.76
// p11=1.92; Prod=612.5 over 1000 MIN + 255 empty first-eight slots →
// p5=23.426294820717132; A_num=575 → A48=27.6; B=14.8; C=16.0;
// term = (27.6−p5) − 14.8 + 16.0 = 5.373705179282868. Locks the +C sign (a −C
// misread flips it negative) and the full A/B/C shape.
func TestNonMatchedTerm_Computed(t *testing.T) {
	pl := PlrPlayer{
		Ordinal: 1, RecordIndex: 1, Name: "NM Fixture",
		Confidence: 5, Conditioning: 100, // projection factor 1.0
		RealLifeGP: 50, RealLifeMIN: 1000,
		RealLifeFGM: 400, RealLifeFGA: 800,
		RealLifeFTM: 150, RealLifeFTA: 200,
		RealLife3GM: 50, RealLife3GA: 150,
		RealLifeORB: 100, RealLifeREB: 300,
		RealLifeAST: 250, RealLifeSTL: 80,
		RealLifeTVR: 120, RealLifeBLK: 40,
	}
	lp := computeLeagueNonMatchedParams([]PlrPlayer{pl}, nil)
	if math.Abs(lp.Prod48-29400.0/1255) > 1e-9 || math.Abs(lp.TwoPA48-31.2) > 1e-9 {
		t.Fatalf("league params: Prod48 = %v (want 23.4263), TwoPA48 = %v (want 31.2)", lp.Prod48, lp.TwoPA48)
	}
	if got, want := computeNonMatchedTerm(pl, lp), 28.8-29400.0/1255; math.Abs(got-want) > 1e-9 {
		t.Errorf("NonMatchedTerm = %v, want %v", got, want)
	}

	// p5 reads only each team's first eight slots; the other nine ignore the slot.
	bench := pl
	bench.Ordinal = 9
	bench.RealLifeFGM = 700
	if got := computeLeagueNonMatchedParams([]PlrPlayer{pl, bench}, nil).Prod48; math.Abs(got-29400.0/1255) > 1e-9 {
		t.Errorf("slot 9 leaked into Prod48: %v", got)
	}

	// Records beyond the 1-960 scan never feed the param bank.
	out := pl
	out.RecordIndex = leagueShotBaselineMaxRecordIndex + 1
	if lp := computeLeagueNonMatchedParams([]PlrPlayer{out}, nil); lp != (nonMatchedLeagueParams{}) {
		t.Errorf("out-of-scan record leaked into params: %+v", lp)
	}
}

// TestLeagueNonMatchedParams_EmptySlotRows: p5 sums an empty slot's own row.
// Worked by hand: the TestNonMatchedTerm_Computed player gives Prod 612.5 over
// 1000 MIN. Slot 2's row (MIN 1, TVR 1) adds production −0.75 and 1 minute.
// Slot 3's row (MIN 1, TVR 0) adds 0 and 1 minute. Slot 9's row sits past the
// first eight and adds nothing. The other 253 first-eight slots have no row
// and add 1 minute each. p5 = 611.75 / 1255 × 48 = 29364/1255.
func TestLeagueNonMatchedParams_EmptySlotRows(t *testing.T) {
	pl := PlrPlayer{
		Ordinal: 1, RecordIndex: 1, Name: "NM Fixture",
		RealLifeGP: 50, RealLifeMIN: 1000,
		RealLifeFGM: 400, RealLifeFGA: 800,
		RealLifeFTM: 150, RealLifeFTA: 200,
		RealLife3GM: 50, RealLife3GA: 150,
		RealLifeORB: 100, RealLifeREB: 300,
		RealLifeAST: 250, RealLifeSTL: 80,
		RealLifeTVR: 120, RealLifeBLK: 40,
	}
	empty := []PlrPlayer{
		{Ordinal: 2, RecordIndex: 2, RealLifeGP: 1, RealLifeMIN: 1, RealLifeTVR: 1},
		{Ordinal: 3, RecordIndex: 3, RealLifeMIN: 1},
		{Ordinal: 9, RecordIndex: 9, RealLifeMIN: 1, RealLifeTVR: 1},
	}
	lp := computeLeagueNonMatchedParams([]PlrPlayer{pl}, empty)
	if math.Abs(lp.Prod48-29364.0/1255) > 1e-9 {
		t.Errorf("Prod48 = %v, want 29364/1255 = %v", lp.Prod48, 29364.0/1255)
	}
	// The other nine params never read empty rows.
	if math.Abs(lp.TwoPA48-31.2) > 1e-9 || math.Abs(lp.TOV48-5.76) > 1e-9 {
		t.Errorf("TwoPA48 = %v (want 31.2), TOV48 = %v (want 5.76)", lp.TwoPA48, lp.TOV48)
	}
}

// TestDefAST48_KnownStats (P3a): DefAST48 = RealLifeAST/RealLifeMIN×48 for a
// player with known real-life AST/MIN.
func TestDefAST48_KnownStats(t *testing.T) {
	roster := teamRoster(1)
	roster[0].RealLifeMIN = 2000
	roster[0].RealLifeAST = 300 // 300/2000×48 = 7.2
	players := append(roster, teamRoster(2)...)
	sched := []SchGame{{VisitorTeamID: 1, HomeTeamID: 2, Month: 11, Day: 2, Played: true}}
	b, err := ToBundle(players, sched, AssembleOptions{})
	if err != nil {
		t.Fatalf("ToBundle: %v", err)
	}
	var got bundle.Player
	for _, p := range b.Players {
		if p.PID == roster[0].PID {
			got = p
		}
	}
	want := 300.0 / 2000.0 * 48.0
	if math.Abs(got.DefAST48-want) > 1e-9 {
		t.Errorf("DefAST48 = %v, want %v", got.DefAST48, want)
	}
}

// TestDefAST48_StandIn_NoRealLife (P3b): a player with RealLifeMIN==0 (no
// real-life AST data) falls back to the rating stand-in — floor1AST(rating)/50
// × leagueAST48Standin — and yields a positive, finite value (no divide-by-
// zero / NaN). A second roster player carries qualifying real-life AST/MIN so
// leagueAST48Standin (the population mean of computeLeagueAST48ByPos) is
// itself non-zero, proving the stand-in path is non-degenerate.
func TestDefAST48_StandIn_NoRealLife(t *testing.T) {
	roster := teamRoster(1)
	// roster[0] (PG, primary slot 1): no real-life AST/MIN -> stand-in path.
	roster[0].RatingAST = 70
	// roster[1] (SG, primary slot 2): qualifying real-life AST/MIN so the league
	// mean (leagueAST48Standin) is non-zero.
	roster[1].RealLifeGP = 10
	roster[1].RealLifeMIN = 500 // > 2×10
	roster[1].RealLifeAST = 100 // 100/500×48 = 9.6
	players := append(roster, teamRoster(2)...)
	sched := []SchGame{{VisitorTeamID: 1, HomeTeamID: 2, Month: 11, Day: 2, Played: true}}
	b, err := ToBundle(players, sched, AssembleOptions{})
	if err != nil {
		t.Fatalf("ToBundle: %v", err)
	}
	var got bundle.Player
	for _, p := range b.Players {
		if p.PID == roster[0].PID {
			got = p
		}
	}
	if got.DefAST48 <= 0 {
		t.Errorf("DefAST48 stand-in = %v, want > 0 (no MIN/AST -> rating stand-in path)", got.DefAST48)
	}
	if math.IsNaN(got.DefAST48) || math.IsInf(got.DefAST48, 0) {
		t.Errorf("DefAST48 stand-in = %v, want finite", got.DefAST48)
	}
	// Exact: floor1AST(70)/50 × leagueAST48Standin(=9.6, the sole qualifying bucket).
	want := 70.0 / 50.0 * 9.6
	if math.Abs(got.DefAST48-want) > 1e-9 {
		t.Errorf("DefAST48 stand-in = %v, want %v", got.DefAST48, want)
	}
}

// TestComputeLeagueAST48ByPos (P3c): each bucket is the pooled ΣAST/ΣMIN×48 of
// the qualifying players whose .plr position string names it, and a bucket with
// no qualifying players is 0.
func TestComputeLeagueAST48ByPos(t *testing.T) {
	players := []PlrPlayer{
		// PG bucket (index 1): two qualifying players -> (100+500)/(500+1000)×48 = 19.2.
		{RecordIndex: 1, Name: "A", Pos: "PG", SGDepth: 1, RealLifeGP: 10, RealLifeMIN: 500, RealLifeAST: 100},
		{RecordIndex: 2, Name: "B", Pos: " PG ", RealLifeGP: 10, RealLifeMIN: 1000, RealLifeAST: 500},
		// SG bucket (index 2): one qualifying player -> 12.0. Its depth chart says PG.
		{RecordIndex: 3, Name: "C", Pos: "SG", PGDepth: 1, RealLifeGP: 5, RealLifeMIN: 200, RealLifeAST: 50},
		// Non-qualifying: MIN not > 2×GP (boundary, strict >) — excluded.
		{RecordIndex: 4, Name: "D", Pos: "PG", RealLifeGP: 100, RealLifeMIN: 200, RealLifeAST: 999},
		// Empty name: excluded despite otherwise-qualifying stats.
		{RecordIndex: 5, Name: "", Pos: "PG", RealLifeGP: 10, RealLifeMIN: 500, RealLifeAST: 999},
		// RecordIndex beyond the scan boundary: excluded.
		{RecordIndex: 960, Name: "F", Pos: "PG", RealLifeGP: 10, RealLifeMIN: 500, RealLifeAST: 999},
		// Unknown position string: no bucket.
		{RecordIndex: 6, Name: "G", Pos: "G", RealLifeGP: 10, RealLifeMIN: 500, RealLifeAST: 999},
	}
	got := computeLeagueAST48ByPos(players)
	astPG, minPG := 600.0, 1500.0 // runtime float64 math, the same rounding as the builder
	wantPG := astPG / minPG * 48.0
	wantSG := 50.0 / 200.0 * 48.0
	if got[1] != wantPG {
		t.Errorf("PG bucket = %v, want %v", got[1], wantPG)
	}
	if got[2] != wantSG {
		t.Errorf("SG bucket = %v, want %v", got[2], wantSG)
	}
	// Index 0 and the SF/PF/C buckets have no qualifying players -> 0.
	if got[0] != 0 || got[3] != 0 || got[4] != 0 || got[5] != 0 {
		t.Errorf("empty buckets = %+v, want all zero", got)
	}

	// Fully-empty population -> [6]float64{} (all zero) — the graceful degrade.
	if empty := computeLeagueAST48ByPos(nil); empty != ([6]float64{}) {
		t.Errorf("empty population = %+v, want all-zero", empty)
	}
}

// TestToBundlePlayer_CopiesRealLifePF: toBundlePlayer copies PlrPlayer.RealLifePF
// into bundle.Player, which serialises it under the rl_pf key.
func TestToBundlePlayer_CopiesRealLifePF(t *testing.T) {
	p := mkBaselinePlr(1, "Foul Prone", 70, 2400, 1000, 200)
	p.RealLifePF = 37
	bp := toBundlePlayer(p, PlbSlot{}, 0, nonMatchedLeagueParams{})
	if bp.RealLifePF != 37 {
		t.Fatalf("bundle RealLifePF = %d, want 37", bp.RealLifePF)
	}
	raw, err := json.Marshal(bp)
	if err != nil {
		t.Fatalf("marshal: %v", err)
	}
	if !strings.Contains(string(raw), `"rl_pf":37`) {
		t.Errorf("bundle JSON lacks \"rl_pf\":37: %s", raw)
	}
}

// TestComputeLeagueRate48_J18Filter: only j18Eligible players feed the league
// per-48 rates. Record 960, MIN == 2×GP (strict > excludes it) and a blank
// name are all excluded; an all-ineligible population returns nil.
func TestComputeLeagueRate48_J18Filter(t *testing.T) {
	mk := func(rec int, name string, gp, min, pf, tov, fta, fga int) PlrPlayer {
		return PlrPlayer{
			RecordIndex: rec, Name: name, RealLifeGP: gp, RealLifeMIN: min,
			RealLifePF: pf, RealLifeTVR: tov, RealLifeFTA: fta, RealLifeFGA: fga,
		}
	}
	eligible := mk(1, "Eligible", 70, 2400, 180, 140, 300, 1000)
	players := []PlrPlayer{
		eligible,
		mk(960, "Past Scan", 70, 2400, 999, 999, 999, 999),
		mk(2, "Boundary", 60, 120, 999, 999, 999, 999),
		mk(3, "", 70, 2400, 999, 999, 999, 999),
	}
	got := computeLeagueRate48(players)
	if got == nil {
		t.Fatal("computeLeagueRate48 = nil, want the eligible player's rates")
	}
	want := func(sum int) float64 { return float64(sum) / float64(2400) * 48 }
	if got.PF != want(180) || got.TOV != want(140) || got.FTA != want(300) || got.FGA != want(1000) {
		t.Errorf("rates = %+v, want PF %v TOV %v FTA %v FGA %v",
			*got, want(180), want(140), want(300), want(1000))
	}
	if r := computeLeagueRate48(players[1:]); r != nil {
		t.Errorf("no eligible player: computeLeagueRate48 = %+v, want nil", *r)
	}
}

// df0TestBundle assembles a one-game bundle from two rosters (team 18 and an
// opponent, team 2) through ToBundle.
func df0TestBundle(t *testing.T, home, away []PlrPlayer) bundle.Bundle {
	t.Helper()
	players := append(append([]PlrPlayer{}, home...), away...)
	sched := []SchGame{{Month: 11, Day: 1, VisitorTeamID: 2, HomeTeamID: 18}}
	b, err := ToBundle(players, sched, AssembleOptions{})
	if err != nil {
		t.Fatalf("ToBundle: %v", err)
	}
	return b
}

func df0Roster(tid int, pf, min []int) []PlrPlayer {
	out := make([]PlrPlayer, len(pf))
	for i := range pf {
		out[i] = PlrPlayer{
			Ordinal: 30*(tid-1) + i + 1, PID: tid*100 + i + 1, TeamID: tid,
			Name: fmt.Sprintf("P%d-%d", tid, i), RealLifeGP: 70,
			RealLifePF: pf[i], RealLifeMIN: min[i],
			CanPlayInGame: 1, Confidence: 5, Conditioning: 100,
		}
	}
	return out
}

func teamByID(t *testing.T, b bundle.Bundle, id int) bundle.Team {
	t.Helper()
	for _, tm := range b.Teams {
		if tm.TeamID == id {
			return tm
		}
	}
	t.Fatalf("team %d missing from bundle", id)
	return bundle.Team{}
}

// TestToBundle_TeamDF0: five game-roster players carrying team 18's real
// roster totals (ΣPF 2094, ΣMIN 26154). Confidence 5 with conditioning 100
// leaves PF unprojected, and the 25 empty roster slots add one minute each, so
// DF0 = ΣPF / ((26154 + 25)/5 truncated) × 48.
func TestToBundle_TeamDF0(t *testing.T) {
	home := df0Roster(18, []int{500, 450, 400, 400, 344}, []int{6000, 5500, 5200, 5000, 4454})
	away := df0Roster(2, []int{100}, []int{2000})
	b := df0TestBundle(t, home, away)
	tm := teamByID(t, b, 18)
	if tm.DF0 == nil {
		t.Fatal("team 18 DF0 = nil, want ΣPF/D×48")
	}
	want := 2094.0 / float64((26154+25)/5) * 48
	if *tm.DF0 != want {
		t.Errorf("team 18 DF0 = %.17g, want %.17g (integer D = (ΣMIN+25)/5)", *tm.DF0, want)
	}
}

// TestToBundle_TeamDF0_NilWhenNoMinutes: a roster with no real-life minutes
// has D == 0, gets a nil DF0, and its JSON omits df0.
func TestToBundle_TeamDF0_NilWhenNoMinutes(t *testing.T) {
	home := df0Roster(18, []int{0, 0}, []int{0, 0})
	away := df0Roster(2, []int{100}, []int{2000})
	b := df0TestBundle(t, home, away)
	tm := teamByID(t, b, 18)
	if tm.DF0 != nil {
		t.Fatalf("team 18 DF0 = %v, want nil with no minutes", *tm.DF0)
	}
	raw, err := json.Marshal(tm)
	if err != nil {
		t.Fatalf("marshal: %v", err)
	}
	if strings.Contains(string(raw), "df0") {
		t.Errorf("team JSON carries df0 with no minutes: %s", raw)
	}
}

// TestToBundle_TeamPace: with the league's minutes per game, each team carries
// its base-time inputs, and its own minutes per game count one minute for each
// of the 30 roster slots left empty.
func TestToBundle_TeamPace(t *testing.T) {
	home := df0Roster(18, []int{500, 450}, []int{2000, 1500})
	for i := range home {
		home[i].RealLifeFGA, home[i].RealLife3GA = 900, 200
		home[i].RealLifeFTA, home[i].RealLifeTVR = 250, 150
		home[i].RealLifeORB, home[i].RealLifeSTL = 90, 80
	}
	away := df0Roster(2, []int{0}, []int{0}) // no minutes: no rates to read
	players := append(append([]PlrPlayer{}, home...), away...)
	sched := []SchGame{{Month: 11, Day: 1, VisitorTeamID: 2, HomeTeamID: 18}}
	for i := range players {
		players[i].RecordIndex = i + 1
	}
	players[2].RealLifeGP = 0

	b, err := ToBundle(players, sched, AssembleOptions{LeagueGameMinutes: 24.5})
	if err != nil {
		t.Fatal(err)
	}
	if b.LeagueGameMinutes != 24.5 {
		t.Errorf("bundle minutes per game = %v, want 24.5", b.LeagueGameMinutes)
	}
	p := teamByID(t, b, 18).Pace
	if p == nil {
		t.Fatal("team 18 has no Pace")
	}
	if want := (3500.0 + 28) / 140; p.GameMinutes != want {
		t.Errorf("GameMinutes = %v, want %v", p.GameMinutes, want)
	}
	rosters := gameRosterLines(players)
	lr := b.LeagueRate48
	c := teamCompositesFor(rosters[18], compositeLeague{Foul: leagueFoulTable{PF48: lr.PF, TOV48: lr.TOV, FTA48: lr.FTA}})
	got := [7]float64{p.D70, p.D88, p.DA8, p.DB8, p.DC0, p.DD0, p.DD8}
	if want := [7]float64{c.D70, c.D88, c.DA8, c.DB8, c.DC0, c.DD0, c.DD8}; got != want {
		t.Errorf("rates = %v, want %v", got, want)
	}
	if got[0] == 0 || got[1] == 0 {
		t.Errorf("rates = %v, want the free-throw and 2PA rates above 0", got)
	}
	if p := teamByID(t, b, 2).Pace; p != nil {
		t.Errorf("team 2 has no games, but Pace = %+v", *p)
	}

	// Without the league figure no team carries one.
	b, err = ToBundle(players, sched, AssembleOptions{})
	if err != nil {
		t.Fatal(err)
	}
	if p := teamByID(t, b, 18).Pace; p != nil {
		t.Errorf("no league minutes, but Pace = %+v", *p)
	}
}

// TestComputeLeaguePosTwoPtPct: per-position two-point FG% (x100) over the J18
// population, bucketed by the .plr position string (not the depth chart), with
// index 0 over every eligible player with a known position. Ineligible players,
// unknown position strings and empty buckets add nothing.
func TestComputeLeaguePosTwoPtPct(t *testing.T) {
	players := []PlrPlayer{
		// PG: (40-10)+(20-0) made of (90-30)+(40-0) tried = 50/100.
		{RecordIndex: 1, Name: "A", Pos: "PG", SGDepth: 1, RealLifeGP: 10, RealLifeMIN: 500, RealLifeFGM: 40, RealLife3GM: 10, RealLifeFGA: 90, RealLife3GA: 30},
		{RecordIndex: 2, Name: "B", Pos: " PG ", RealLifeGP: 10, RealLifeMIN: 500, RealLifeFGM: 20, RealLifeFGA: 40},
		// C: 30 made of 50 tried.
		{RecordIndex: 3, Name: "C", Pos: "C", PGDepth: 1, RealLifeGP: 10, RealLifeMIN: 500, RealLifeFGM: 30, RealLifeFGA: 50},
		// Unknown position string: excluded everywhere.
		{RecordIndex: 4, Name: "D", Pos: "G", RealLifeGP: 10, RealLifeMIN: 500, RealLifeFGM: 99, RealLifeFGA: 100},
		// MIN not > 2×GP: excluded.
		{RecordIndex: 5, Name: "E", Pos: "PG", RealLifeGP: 100, RealLifeMIN: 200, RealLifeFGM: 99, RealLifeFGA: 100},
		// Beyond the scan boundary: excluded.
		{RecordIndex: 960, Name: "F", Pos: "C", RealLifeGP: 10, RealLifeMIN: 500, RealLifeFGM: 0, RealLifeFGA: 100},
	}
	got := computeLeaguePosTwoPtPct(players)
	want := [6]float64{80.0 / 150.0 * 100, 50.0 / 100.0 * 100, 0, 0, 0, 30.0 / 50.0 * 100}
	if got != want {
		t.Errorf("computeLeaguePosTwoPtPct = %v, want %v", got, want)
	}
	if empty := computeLeaguePosTwoPtPct(nil); empty != ([6]float64{}) {
		t.Errorf("empty population = %v, want all zero", empty)
	}
}

// TestNonMatchedTerm_ConfidenceScale: the projection factor f grows a positive
// term and shrinks a negative one when the player is confident, and the reverse
// when he is not.
func TestNonMatchedTerm_ConfidenceScale(t *testing.T) {
	pl := PlrPlayer{RealLifeMIN: 1000, RealLifeAST: 250}
	even, hot := pl, pl
	even.Confidence, even.Conditioning = 5, 100 // f = 1.0
	hot.Confidence, hot.Conditioning = 9, 100   // f = 1.02
	for _, prod := range []float64{-5, 50} {
		lp := nonMatchedLeagueParams{Prod48: prod}
		base, got := computeNonMatchedTerm(even, lp), computeNonMatchedTerm(hot, lp)
		f := 1.02
		if base < 0 {
			f = 0.98
		}
		if math.Abs(got-base*f) > 1e-9 {
			t.Errorf("Prod48 %v: term = %v, want %v × %v", prod, got, base, f)
		}
	}
}

// TestPracticeRatings checks the between-games injury rating. The 9 is what
// the pl-0048 capture logged for this line (PID 4160).
func TestPracticeRatings(t *testing.T) {
	line := PlrPlayer{
		PID: 4160, RealLifeGP: 65, RealLifeMIN: 1950,
		RealLifeTVR: 146, RealLifeFTA: 178, RealLifeFGA: 1472, RealLife3GA: 421,
	}
	iron, fragile, idle := line, line, line
	iron.PID, iron.RealLifeGP = 1, 82
	fragile.PID, fragile.RealLifeGP = 2, 5
	fragile.RealLifeFGA = fragile.RealLife3GA
	idle.PID, idle.RealLifeGP = 3, 0
	got := PracticeRatings([]PlrPlayer{line, iron, fragile, idle})
	if want := map[int]int{4160: 9, 1: 1, 2: 14}; !reflect.DeepEqual(got, want) {
		t.Errorf("ratings = %v, want %v", got, want)
	}
}
