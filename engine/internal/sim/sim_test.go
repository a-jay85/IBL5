package sim

import (
	"math"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/result"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// --- shared test helpers (package sim) -------------------------------------

// setSlot marks a player as first-string at the given lineup slot.
func setSlot(p *bundle.Player, slot int) {
	switch slot {
	case slotPG:
		p.DCPGDepth = 1
	case slotSG:
		p.DCSGDepth = 1
	case slotSF:
		p.DCSFDepth = 1
	case slotPF:
		p.DCPFDepth = 1
	case slotC:
		p.DCCDepth = 1
	}
}

// mkPlayer builds a fully-rated, playable starter at the given slot. Tests
// override individual fields on the returned value as needed.
func mkPlayer(pid, team, slot, fgp int) bundle.Player {
	p := bundle.Player{
		PID: pid, TeamID: team,
		OO: 6, DriveOff: 5, PO: 5, OD: 5, DD: 5, PD: 5, TD: 5, TransOff: 7,
		FGP: fgp, FTP: 75, TGA: 25, FGA: 60, FTA: 20, ORB: 20, DRB: 35,
		STL: 30, TVR: 70, BLK: 20, Foul: 30,
		Stamina: 50, Clutch: 5, Consistency: 5,
		DCMinutes: 32, DCCanPlayInGame: 1,
	}
	setSlot(&p, slot)
	return p
}

// oc wraps a bundle.Player as an on-court player at the given slot, with live
// energy seeded to base stamina (the tip-off rest value).
func oc(slot int, p bundle.Player) onCourt {
	return onCourt{Player: p, slot: slot, energy: p.Stamina, fatigue: fatigueFactor(p.Stamina)}
}

// richBundle is an asymmetric, fully-rated two-team fixture (5 starters each)
// used by full-game tests. The home team shoots better so games resolve to a
// winner rather than persistently tying.
func richBundle() bundle.Bundle {
	var players []bundle.Player
	pid := 100
	for _, tm := range []struct {
		id  int
		fgp int
	}{{7, 46}, {3, 50}} {
		for slot := slotPG; slot <= slotC; slot++ {
			pid++
			players = append(players, mkPlayer(pid, tm.id, slot, tm.fgp))
		}
	}
	return bundle.Bundle{
		Seed:    1988,
		Teams:   []bundle.Team{{TeamID: 3, Name: "Heat"}, {TeamID: 7, Name: "Lakers"}},
		Players: players,
		Schedule: []bundle.Game{
			{HomeTeamID: 3, VisitorTeamID: 7, Date: "1988-11-04", GameType: bundle.GameTypeRegular},
		},
	}
}

// symmetricBundle is a two-team fixture where BOTH teams carry identical ratings,
// so any home/away scoring difference is attributable purely to home-court
// advantage (never talent). richBundle is asymmetric by design (FGP 50 vs 46) and
// cannot isolate HCA. Home team is 3 (HomeTeamID), away team is 7 (matching the
// richBundle/twoTeams visitor=7 convention).
func symmetricBundle() bundle.Bundle {
	var players []bundle.Player
	pid := 100
	for _, teamID := range []int{7, 3} {
		for slot := slotPG; slot <= slotC; slot++ {
			pid++
			players = append(players, mkPlayer(pid, teamID, slot, 48))
		}
	}
	return bundle.Bundle{
		Seed:    1988,
		Teams:   []bundle.Team{{TeamID: 3, Name: "Home"}, {TeamID: 7, Name: "Away"}},
		Players: players,
		Schedule: []bundle.Game{
			{HomeTeamID: 3, VisitorTeamID: 7, Date: "1988-11-04", GameType: bundle.GameTypeRegular},
		},
	}
}

// teamPoints reconstructs a team's total points from its box (2×2GM + 3×3GM + FTM).
func teamPoints(tb result.TeamBox) int {
	return 2*tb.Game2GM + 3*tb.Game3GM + tb.GameFTM
}

// homeAwayMargins runs the symmetric fixture over seeds [1,n] at the given game
// type and returns the per-game home−away point margins (TeamBoxes[0]=visitor/away,
// [1]=home), plus cumulative home/away totals and home-win count.
func homeAwayMargins(t *testing.T, gt bundle.GameType, n int) (margins []float64, homeTotal, awayTotal, homeWins int) {
	t.Helper()
	base := symmetricBundle()
	base.Schedule[0].GameType = gt
	margins = make([]float64, 0, n)
	for seed := uint64(1); seed <= uint64(n); seed++ {
		g := Simulate(base, seed).Games[0]
		ap := teamPoints(g.TeamBoxes[0])
		hp := teamPoints(g.TeamBoxes[1])
		margins = append(margins, float64(hp-ap))
		homeTotal += hp
		awayTotal += ap
		if hp > ap {
			homeWins++
		}
	}
	return
}

// meanSE returns the sample mean and the standard error of the mean.
func meanSE(xs []float64) (mean, se float64) {
	n := float64(len(xs))
	for _, x := range xs {
		mean += x
	}
	mean /= n
	var ss float64
	for _, x := range xs {
		d := x - mean
		ss += d * d
	}
	sd := math.Sqrt(ss / (n - 1))
	return mean, sd / math.Sqrt(n)
}

// rotationBundle is a full-game fixture with a real bench: each team has a
// starter + one backup (depth 2) at PG/SG/SF/PF, and a single high-foul center
// with NO backup. Low Stamina (40) drives fatigue subs at PG-PF; the un-backed,
// foul-prone center accumulates personal fouls until it fouls out (it can never
// be pulled for foul-trouble, having no replacement). Home shoots better so the
// game resolves to a winner.
func rotationBundle() bundle.Bundle {
	var players []bundle.Player
	pid := 100
	mk := func(team, slot, fgp, depth, foul int) bundle.Player {
		pid++
		p := mkPlayer(pid, team, slot, fgp)
		setDepthAt(&p, slot, depth)
		p.Foul = foul
		p.Stamina = 40
		// Real-mean shot-volume rates (composite ≈ 161) so the fixture runs at a
		// representative pace under the volume→count channel (tempo.go) instead of
		// clamping to the slow base_time rail — keeps foul-outs/subs mid-game.
		p.FGA, p.TGA, p.FTA = 95, 40, 26
		return p
	}
	for _, tm := range []struct{ id, fgp int }{{7, 44}, {3, 52}} {
		for slot := slotPG; slot <= slotPF; slot++ {
			players = append(players, mk(tm.id, slot, tm.fgp, 1, 40)) // starter
			players = append(players, mk(tm.id, slot, tm.fgp, 2, 40)) // backup
		}
		players = append(players, mk(tm.id, slotC, tm.fgp, 1, 99)) // lone, foul-prone C
	}
	return bundle.Bundle{
		Seed:    1988,
		Teams:   []bundle.Team{{TeamID: 3, Name: "Heat"}, {TeamID: 7, Name: "Lakers"}},
		Players: players,
		Schedule: []bundle.Game{
			{HomeTeamID: 3, VisitorTeamID: 7, Date: "1988-11-04", GameType: bundle.GameTypeRegular},
		},
	}
}

// setDepthAt sets a player's depth ordinal at the given slot (setSlot only sets
// depth 1; this allows bench depths).
func setDepthAt(p *bundle.Player, slot, depth int) {
	switch slot {
	case slotPG:
		p.DCPGDepth = depth
	case slotSG:
		p.DCSGDepth = depth
	case slotSF:
		p.DCSFDepth = depth
	case slotPF:
		p.DCPFDepth = depth
	case slotC:
		p.DCCDepth = depth
	}
}

// --- matrix #15: substitutions fire over a full rotation game ---------------

func TestSimulate_SubstitutionsFire(t *testing.T) {
	res := Simulate(rotationBundle(), 1988)
	subs := 0
	for _, e := range res.Games[0].Events {
		if e.Kind == result.EventSubstitution {
			subs++
		}
	}
	if subs == 0 {
		t.Error("no EventSubstitution fired over a full rotation game")
	}
	if subs%2 != 0 {
		t.Errorf("substitution events = %d, want even (each swap is an out+in pair)", subs)
	}
}

// --- matrix #16: minutes conservation (iron-man richBundle, no subs) ---------
//
// In richBundle every team has exactly 5 eligible players, so no SUBSTITUTION can
// occur: a player only leaves the court by fouling out. Every player who does NOT
// foul out is therefore on court for every possession, for the entire game.
//
// Pre-J24-Phase-2, every possession removed the SAME shared step from the clock,
// so GameMIN == round(totalPossessions × step / 60) was a closed-form check. J24
// Phase 2 (FUN_004e42e0 half-court jitter) makes each possession draw its OWN
// step, so that formula is dead: the engine no longer has one `step` to plug in.
// What's still true — and still worth locking — is CONSERVATION itself: every
// player who finishes the game (never fouls out) shares the exact same GameMIN,
// because they were all on the floor for the same possessions regardless of how
// long any individual possession ran. This test now asserts that shared value
// directly (self-referential: no assumed step), within a coarse sanity band.
//
// A player who DOES foul out (GamePF >= 6) leaves early and accrues fewer
// minutes. The unscaled faithful foul pair (foulBucketWeight, ADR-0082) makes a
// foul-out reachable in this iron-man fixture, so the conservation assertion is
// split: exact equality for everyone who finishes, and strictly-not-more for
// anyone who fouls out (its exact short-minutes value is locked by
// TestSimulate_FoulOutStopsMinutes). An in-game injury (maybeInjure) also takes
// a player off for good, so an injured player gets the same strictly-not-more
// check.
func TestSimulate_MinutesConservation(t *testing.T) {
	b := richBundle()

	res := Simulate(b, 1988)
	g := res.Games[0]

	injured := map[int]bool{}
	for _, inj := range g.Injuries {
		injured[inj.PID] = true
	}
	leftEarly := func(pb result.PlayerBox) bool { return pb.GamePF >= 6 || injured[pb.PID] }

	sharedMin := -1
	for _, pb := range g.PlayerBoxes {
		if leftEarly(pb) {
			continue // fouled out or injured — checked separately below
		}
		if sharedMin == -1 {
			sharedMin = pb.GameMIN
			continue
		}
		if pb.GameMIN != sharedMin {
			t.Errorf("player %d GameMIN = %d, want %d (conservation: every finishing player shares one GameMIN)",
				pb.PID, pb.GameMIN, sharedMin)
		}
	}
	if sharedMin == -1 {
		t.Fatalf("no player finished the game (all fouled out) — cannot check conservation")
	}
	if sharedMin < 44 || sharedMin > 80 {
		t.Errorf("shared full-game GameMIN = %d, want in sanity band [44,80]", sharedMin)
	}

	for _, pb := range g.PlayerBoxes {
		if leftEarly(pb) {
			// Fouled out or injured → left the court early → cannot have accrued the full game.
			if pb.GameMIN > sharedMin {
				t.Errorf("early-exit player %d GameMIN = %d, want <= full-game %d", pb.PID, pb.GameMIN, sharedMin)
			}
		}
	}
}

// --- matrix #17: a fouled-out player stops accruing minutes -----------------
//
// rotationBundle's lone, foul-prone center (Foul=99, no backup) can never be
// pulled for foul-trouble — it plays until it fouls out, then is removed for
// good. Its minutes must stop short of a player who played the whole game. The
// fixture has no other centers (starters/backups fill PG–PF only), so a box with
// Pos=="C" IS one of the two lone C's.
//
// The seed is scanned deterministically rather than hardcoded: any RNG-shifting
// engine change re-shuffles which seed forces the deep-tail 6-PF game, so the
// test targets the invariant, not a particular seed. History of re-tunes: PR6's
// per-turnover injury draws retired the historical seed 1988; the J23 base-time
// re-center (step 14s → 13s) pushed the first qualifying seed past 200 and the
// bound was raised 200 → 1000 (322 at baseTimeMid 13.8). The w4 shot-clock
// foul-rescale port (jsb-shotclock-w4-foul-rescale) shifted it again: the first
// center foul-out is now seed 318, a BUZZER foul-out where the C commits its 6th
// on a near-final possession — its on-court seconds round to the same whole
// GameMIN as the iron-man max, so it does not exercise the invariant. We
// therefore require a foul-out that DEMONSTRABLY reduced minutes (GameMIN
// strictly below the max); the first such seed is 573.
// The pl-0028 tip-off port (jsb-port-pl-0028) flipped the start side and pushed
// the first qualifying seed to 1216, so the bound was raised 1000 → 1500.
// The pl-0025 opening-team fix swapped the start side again. The scan still
// finds a qualifying seed under the 1500 bound.
// The pl-0009 port moved the turnover path's offensive-foul draw to a raw draw,
// which pushed the first qualifying seed to 1977, so the bound was raised
// 1500 → 2500.
//
// Guard against a broken removal: if a fouled-out C kept playing it would log
// GameMIN == max in every foul-out game, so no seed would ever qualify and the
// scan would exhaust → t.Fatal. The strict reduction — not a mere tie — is the
// proof that removal fired. (Stub-validated: disabling foul-out removal in
// substitution.go makes this test fail, confirming the guard is live.)
func TestSimulate_FoulOutStopsMinutes(t *testing.T) {
	for seed := uint64(1); seed <= 2500; seed++ {
		g := Simulate(rotationBundle(), seed).Games[0]

		maxMin := 0
		for _, pb := range g.PlayerBoxes {
			if pb.GameMIN > maxMin {
				maxMin = pb.GameMIN
			}
		}

		for _, pb := range g.PlayerBoxes {
			// Pos=="C" ⇒ a lone, backup-less center; GamePF>=6 ⇒ fouled out;
			// GameMIN strictly below the iron-man max ⇒ removal reduced its minutes.
			if pb.Pos == "C" && pb.GamePF >= 6 && pb.GameMIN > 0 && pb.GameMIN < maxMin {
				return // invariant demonstrated
			}
		}
	}
	t.Fatal("no seed in [1,2500] produced a lone-C foul-out that reduced minutes below " +
		"the whole-game max (foul-out removal broken, or the fixture no longer forces a " +
		"mid-game center foul-out — re-scan and re-tune the bound as prior RNG shifts did)")
}

// --- matrix #18: bench players who entered have minutes ---------------------
//
// rotationBundle dresses 9 players per team (18 total) but starts only 5 per
// team (10). If more than 10 players have GameMIN > 0, bench players entered via
// substitution and accrued time.
func TestSimulate_BenchPlayersEnter(t *testing.T) {
	res := Simulate(rotationBundle(), 1988)
	played := 0
	for _, pb := range res.Games[0].PlayerBoxes {
		if pb.GameMIN > 0 {
			played++
		}
	}
	if played <= 10 {
		t.Errorf("players with minutes = %d, want > 10 (bench entered)", played)
	}
}

func testBundle() bundle.Bundle {
	return bundle.Bundle{
		Seed:  42,
		Teams: []bundle.Team{{TeamID: 3, Name: "Heat"}, {TeamID: 7, Name: "Lakers"}},
		Players: []bundle.Player{
			{PID: 101, TeamID: 3, DCMinutes: 34, DCPGDepth: 1, DCCanPlayInGame: 1},
			{PID: 102, TeamID: 3, DCMinutes: 0, DCCDepth: 1, DCCanPlayInGame: 0}, // DNP
			{PID: 201, TeamID: 7, DCMinutes: 30, DCSGDepth: 1, DCCanPlayInGame: 1},
		},
		Schedule: []bundle.Game{
			{HomeTeamID: 3, VisitorTeamID: 7, Date: "1988-11-04", GameType: bundle.GameTypeRegular},
		},
	}
}

// --- matrix #1: structural output contract ---------------------------------

func TestSimulate_StructurallyValid(t *testing.T) {
	res := Simulate(testBundle(), 42)

	if res.Seed != 42 {
		t.Errorf("seed = %d, want 42", res.Seed)
	}
	if len(res.Games) != 1 {
		t.Fatalf("games = %d, want 1", len(res.Games))
	}
	g := res.Games[0]

	if len(g.TeamBoxes) != 2 {
		t.Fatalf("team boxes = %d, want 2", len(g.TeamBoxes))
	}
	if g.TeamBoxes[0].TeamID != g.VisitorTeamID || g.TeamBoxes[0].IsHome {
		t.Errorf("team box order: first box should be the visitor (team %d), got %+v", g.VisitorTeamID, g.TeamBoxes[0])
	}
	if len(g.PlayerBoxes) != 3 {
		t.Fatalf("player boxes = %d, want 3 (all rostered players incl. DNP)", len(g.PlayerBoxes))
	}
	if len(g.Events) == 0 {
		t.Error("event stream is empty")
	}
	hasBoundary := false
	for _, e := range g.Events {
		if e.Kind == result.EventPeriodBoundary {
			hasBoundary = true
			break
		}
	}
	if !hasBoundary {
		t.Error("event stream has no period boundary")
	}

	dnp := findBox(g.PlayerBoxes, 102)
	if dnp == nil {
		t.Fatal("missing player box for DNP player 102")
	}
	if dnp.GameMIN != 0 {
		t.Errorf("DNP player GameMIN = %d, want 0", dnp.GameMIN)
	}
	// DNP row must be all-zero.
	if *dnp != (result.PlayerBox{PID: 102, Pos: "C"}) {
		t.Errorf("DNP row should be all-zero, got %+v", *dnp)
	}

	active := findBox(g.PlayerBoxes, 101)
	if active == nil || active.GameMIN == 0 {
		t.Errorf("active player 101 should have minutes, got %+v", active)
	}
}

// --- matrix #2: quarter points sum to real total ---------------------------

func TestSimulate_QuarterPointsSumToTotal(t *testing.T) {
	res := Simulate(testBundle(), 42)
	for _, tb := range res.Games[0].TeamBoxes {
		pts := 2*tb.Game2GM + 3*tb.Game3GM + tb.GameFTM
		q := tb.Q1 + tb.Q2 + tb.Q3 + tb.Q4
		for _, ot := range tb.OT {
			q += ot
		}
		if q != pts {
			t.Errorf("team %d: quarters sum to %d, total points %d", tb.TeamID, q, pts)
		}
	}
}

// --- matrix #23: full-game termination -------------------------------------

func TestSimulate_TerminatesWithWinner(t *testing.T) {
	for _, seed := range []uint64{1, 2, 42, 1988, 99999} {
		res := Simulate(richBundle(), seed)
		g := res.Games[0]
		v, h := g.TeamBoxes[0], g.TeamBoxes[1]
		vp := 2*v.Game2GM + 3*v.Game3GM + v.GameFTM
		hp := 2*h.Game2GM + 3*h.Game3GM + h.GameFTM
		if vp == hp {
			t.Errorf("seed %d: game tied %d-%d (no winner after max OT)", seed, vp, hp)
		}
		starts := 0
		for _, e := range g.Events {
			if e.Kind == result.EventPossessionStart {
				starts++
			}
		}
		if starts == 0 || starts > 600 {
			t.Errorf("seed %d: possession count %d out of expected bounds", seed, starts)
		}
	}
}

// --- matrix #24: full-game internal consistency ----------------------------

func TestSimulate_InternalConsistency(t *testing.T) {
	b := richBundle()
	teamByPID := map[int]int{}
	for _, p := range b.Players {
		teamByPID[p.PID] = p.TeamID
	}
	res := Simulate(b, 1988)
	g := res.Games[0]

	for ti, tb := range g.TeamBoxes {
		// Recompute team totals from the player rows for this team.
		var sum result.TeamBox
		teamID := g.VisitorTeamID
		if ti == 1 {
			teamID = g.HomeTeamID
		}
		for _, pb := range g.PlayerBoxes {
			if teamByPID[pb.PID] != teamID {
				continue
			}
			if pb.Game2GM > pb.Game2GA || pb.Game3GM > pb.Game3GA || pb.GameFTM > pb.GameFTA {
				t.Errorf("player %d: made > attempted (%+v)", pb.PID, pb)
			}
			if anyNegative(pb) {
				t.Errorf("player %d: negative stat (%+v)", pb.PID, pb)
			}
			sum.Game2GM += pb.Game2GM
			sum.Game2GA += pb.Game2GA
			sum.Game3GM += pb.Game3GM
			sum.Game3GA += pb.Game3GA
			sum.GameFTM += pb.GameFTM
			sum.GameFTA += pb.GameFTA
		}
		if sum.Game2GM != tb.Game2GM || sum.Game3GM != tb.Game3GM || sum.GameFTM != tb.GameFTM ||
			sum.Game2GA != tb.Game2GA || sum.Game3GA != tb.Game3GA || sum.GameFTA != tb.GameFTA {
			t.Errorf("team %d: team box != sum of player rows", tb.TeamID)
		}

		if tb.Game2GM > tb.Game2GA || tb.Game3GM > tb.Game3GA || tb.GameFTM > tb.GameFTA {
			t.Errorf("team %d: made > attempted (%+v)", tb.TeamID, tb)
		}
		pts := 2*tb.Game2GM + 3*tb.Game3GM + tb.GameFTM
		q := tb.Q1 + tb.Q2 + tb.Q3 + tb.Q4
		for _, ot := range tb.OT {
			q += ot
		}
		if q != pts {
			t.Errorf("team %d: quarters %d != points %d", tb.TeamID, q, pts)
		}
	}
}

// --- matrix #25: full-game balance -----------------------------------------

func TestSimulate_PossessionBalance(t *testing.T) {
	res := Simulate(richBundle(), 1988)
	g := res.Games[0]
	byTeam := map[int]int{}
	for _, e := range g.Events {
		if e.Kind == result.EventPossessionStart {
			byTeam[e.TeamID]++
		}
	}
	v, h := byTeam[g.VisitorTeamID], byTeam[g.HomeTeamID]
	diff := v - h
	if diff < 0 {
		diff = -diff
	}
	// Strict alternation should keep the two within a small margin.
	if diff > (v+h)/10+2 {
		t.Errorf("possession imbalance: visitor %d, home %d", v, h)
	}
}

// --- matrix #20/#21: steal & block attribution over a full game -------------

func TestSimulate_StealBlockCreditedToDefenders(t *testing.T) {
	b := richBundle()
	teamByPID := map[int]int{}
	for _, p := range b.Players {
		teamByPID[p.PID] = p.TeamID
	}
	res := Simulate(b, 1988)
	g := res.Games[0]

	var totalSTL, totalBLK int
	for _, pb := range g.PlayerBoxes {
		totalSTL += pb.GameSTL
		totalBLK += pb.GameBLK
	}
	if totalSTL == 0 {
		t.Error("total STL == 0 over a full game")
	}
	if totalBLK == 0 {
		t.Error("total BLK == 0 over a full game")
	}

	// Every steal/block event credits a player on the team that is NOT on offense
	// (the event's TeamID is the offense), i.e. a defender.
	steals, blocks := 0, 0
	for _, e := range g.Events {
		switch e.Kind {
		case result.EventSteal:
			steals++
			if teamByPID[e.DefenderID] == e.TeamID {
				t.Errorf("steal credited to offensive player %d (team %d)", e.DefenderID, e.TeamID)
			}
		case result.EventBlock:
			blocks++
			if teamByPID[e.DefenderID] == e.TeamID {
				t.Errorf("block credited to offensive player %d (team %d)", e.DefenderID, e.TeamID)
			}
		}
	}
	if steals == 0 || blocks == 0 {
		t.Errorf("event stream had %d steals, %d blocks; want both > 0", steals, blocks)
	}
}

// --- matrix #22: transition possessions occur over a full game ---------------
//
// Fast-break possessions leave no distinct marker in the (frozen) result
// contract, so the count is observed through simGame's internal return. The
// guarantee that a transition is never a 3pt attempt is proven structurally by
// TestRunTransitionPossession_NeverThreePoint (#10).
func TestSimulate_TransitionsOccur(t *testing.T) {
	b := richBundle()
	_, transitions, _, _ := simGame(b, b.Schedule[0], rng.New(1988))
	if transitions == 0 {
		t.Error("no fast-break possessions fired over a full game")
	}
}

// --- matrix #11: event-derived box conserves against the live tally ----------
//
// The box score is now derived purely from the event stream (aggregateBoxes),
// while the live teamState.quarters tally is still accumulated for in-game
// clutch/OT decisions. This proves the two agree end-to-end: the output TeamBox
// quarters (event-derived) equal the live tally bucketed Q1–Q4/OT, and the usual
// invariants hold (quarters == points, team == Σ player rows, made ≤ attempted,
// no negatives).
func TestSimulate_EventDerivedConservation(t *testing.T) {
	b := richBundle()
	teamByPID := map[int]int{}
	for _, p := range b.Players {
		teamByPID[p.PID] = p.TeamID
	}
	gr, _, visitor, home := simGame(b, b.Schedule[0], rng.New(1988))

	for ti, tb := range gr.TeamBoxes {
		live := visitor
		teamID := gr.VisitorTeamID
		if ti == 1 {
			live, teamID = home, gr.HomeTeamID
		}

		// Event-derived quarters must equal the live possession-time tally exactly,
		// including overtime periods.
		wantQ := live.quarters
		gotQ := append([]int{tb.Q1, tb.Q2, tb.Q3, tb.Q4}, tb.OT...)
		for len(gotQ) > 0 && gotQ[len(gotQ)-1] == 0 && len(gotQ) > len(wantQ) {
			gotQ = gotQ[:len(gotQ)-1] // trim trailing unreached regulation quarters
		}
		if len(gotQ) < len(wantQ) {
			t.Fatalf("team %d: event-derived quarters %v shorter than live tally %v", teamID, gotQ, wantQ)
		}
		for i, want := range wantQ {
			if gotQ[i] != want {
				t.Errorf("team %d Q%d: event-derived %d != live tally %d", teamID, i+1, gotQ[i], want)
			}
		}
		for i := len(wantQ); i < len(gotQ); i++ {
			if gotQ[i] != 0 {
				t.Errorf("team %d: event-derived quarter %d = %d past live tally (want 0)", teamID, i+1, gotQ[i])
			}
		}

		// team == Σ player rows; made ≤ attempted; no negatives.
		var sum result.TeamBox
		for _, pb := range gr.PlayerBoxes {
			if teamByPID[pb.PID] != teamID {
				continue
			}
			if pb.Game2GM > pb.Game2GA || pb.Game3GM > pb.Game3GA || pb.GameFTM > pb.GameFTA {
				t.Errorf("player %d: made > attempted (%+v)", pb.PID, pb)
			}
			if anyNegative(pb) {
				t.Errorf("player %d: negative stat (%+v)", pb.PID, pb)
			}
			sum.Game2GM += pb.Game2GM
			sum.Game2GA += pb.Game2GA
			sum.Game3GM += pb.Game3GM
			sum.Game3GA += pb.Game3GA
			sum.GameFTM += pb.GameFTM
			sum.GameFTA += pb.GameFTA
			sum.GameSTL += pb.GameSTL
			sum.GameBLK += pb.GameBLK
			sum.GameTOV += pb.GameTOV
			sum.GamePF += pb.GamePF
			sum.GameORB += pb.GameORB
			sum.GameDRB += pb.GameDRB
		}
		if sum.Game2GM != tb.Game2GM || sum.Game3GM != tb.Game3GM || sum.GameFTM != tb.GameFTM ||
			sum.Game2GA != tb.Game2GA || sum.Game3GA != tb.Game3GA || sum.GameFTA != tb.GameFTA ||
			sum.GameSTL != tb.GameSTL || sum.GameBLK != tb.GameBLK || sum.GameTOV != tb.GameTOV ||
			sum.GamePF != tb.GamePF || sum.GameORB != tb.GameORB || sum.GameDRB != tb.GameDRB {
			t.Errorf("team %d: team box != sum of player rows", teamID)
		}

		// quarters == points.
		pts := 2*tb.Game2GM + 3*tb.Game3GM + tb.GameFTM
		q := tb.Q1 + tb.Q2 + tb.Q3 + tb.Q4
		for _, ot := range tb.OT {
			q += ot
		}
		if q != pts {
			t.Errorf("team %d: quarters %d != points %d", teamID, q, pts)
		}
	}
}

func anyNegative(b result.PlayerBox) bool {
	return b.GameMIN < 0 || b.Game2GM < 0 || b.Game2GA < 0 || b.Game3GM < 0 || b.Game3GA < 0 ||
		b.GameFTM < 0 || b.GameFTA < 0 || b.GameORB < 0 || b.GameDRB < 0 || b.GameAST < 0 ||
		b.GameSTL < 0 || b.GameTOV < 0 || b.GameBLK < 0 || b.GamePF < 0
}

func findBox(boxes []result.PlayerBox, pid int) *result.PlayerBox {
	for i := range boxes {
		if boxes[i].PID == pid {
			return &boxes[i]
		}
	}
	return nil
}

// --- matrix #16: injury rate over a season-sized run ------------------------
//
// Three assertions over a fixed-seed, season-sized schedule:
//  1. Mechanical invariant (always true): injuries ≤ total turnovers — an injury
//     can only fire on a turnover possession.
//  2. Statistical, fixture-INDEPENDENT: the injury count is Binomial(turnovers,
//     injuryProbability), so |injuries − p·turnovers| ≤ 4σ where σ =
//     sqrt(p·(1−p)·turnovers). The fixed seed makes this deterministic; 4σ is a
//     principled bound, not a cuff around the observed value.
//  3. Calibration, fixture-DEPENDENT: injuries/game lands in the fixture band
//     [0.15, 0.38]. The band bounds the synthetic richBundle fixture. It is not
//     the corpus injury rate, which injury.go cites as about 0.2/game.
//     Upper bound WIDENED for J24 Phase 3 (0.25 -> 0.30): the
//     steal-transition step class (gameloop.go, possession.go's possOutcome)
//     drains the clock faster after a steal, so a season-sized run now packs
//     more possessions/game — and, since turnovers are steal-dominant
//     (ADR-0045), proportionally more turnovers/game too. Measured directly on
//     this fixture/seed: turnovers/game rose from the previously-documented
//     ~34/game to ~35.5/game, pushing the expected injury rate
//     (injuryProbability · turnovers/game) from ~0.2/game to ~0.25/game — right
//     at the old upper bound. 0.30 restores headroom around that new center
//     without loosening assertions 1-2 (the mechanical and statistical gates,
//     unaffected by the possession-count shift).
//     Upper bound WIDENED for backlog#1923 (0.30 -> 0.38): after the J27 code-4
//     port this fixture runs ~44.5 turnovers/game, so the expected rate is
//     0.007 × 44.55 = 0.312/game, already above 0.30. Master passed at 0.2917
//     by a low draw. At PR #4134, removing the stealer's RNG draw shifted the
//     stream and landed 0.3083, inside assertion 2's 4σ. On 2026-11-27 the tree
//     measured 0.3417 (410 injuries over 1200 games, 44.72 turnovers/game).
//     That is about 1.8σ above the expected 0.313. 0.38 is the expected value
//     plus 4σ per game (σ ≈ 0.016 over 1200 games), rounded up. See
//     engine/docs/j27-live-outcome-map-port.md.
func TestSimulate_InjuryRateBand(t *testing.T) {
	const n = 1200
	base := richBundle()
	sched := make([]bundle.Game, 0, n)
	for i := 0; i < n; i++ {
		sched = append(sched, base.Schedule[0])
	}
	base.Schedule = sched

	res := Simulate(base, 1988)
	var turnovers, injuries int
	for _, g := range res.Games {
		for _, e := range g.Events {
			switch e.Kind {
			case result.EventTurnover:
				turnovers++
			case result.EventInjury:
				injuries++
			}
		}
	}

	if injuries > turnovers {
		t.Fatalf("injuries (%d) exceed turnovers (%d) — impossible", injuries, turnovers)
	}
	if turnovers == 0 {
		t.Fatal("no turnovers over a season-sized run")
	}

	expected := injuryProbability * float64(turnovers)
	sigma := math.Sqrt(injuryProbability * (1 - injuryProbability) * float64(turnovers))
	if math.Abs(float64(injuries)-expected) > 4*sigma {
		t.Errorf("injuries = %d, expected ≈ %.1f ± %.1f (4σ) over %d turnovers — rate gate off",
			injuries, expected, 4*sigma, turnovers)
	}

	perGame := float64(injuries) / float64(n)
	// J25 faithful 16.0 re-center (baseTimeMid 17.7 -> 16.0, tempo.go) check:
	// at J25 the result was within that day's Phase-3 band [0.15, 0.30], so J25
	// needed no re-baseline.
	// At the retired 17.7 center this fixture/seed measured turnovers/game 27.71
	// and injuries/game 0.1783 (the previously-documented ~31.9/~0.21 pair was
	// stale). The J25 walkback to the faithful 16.0 raises them to
	// turnovers/game 30.40, injuries/game 0.1833 — turnovers rise with possession
	// count, as expected. Both J25 values sat comfortably inside the [0.15,0.30]
	// band of that time, with margin on both sides. The current upper bound is
	// 0.38 (see the header comment). See below for the observed value.
	t.Logf("injuries/game = %.4f (turnovers/game = %.2f) — J25 faithful 16.0 center, band [0.15, 0.38]",
		perGame, float64(turnovers)/float64(n))
	if perGame < 0.15 || perGame > 0.38 {
		t.Errorf("injuries/game = %.4f (%d over %d games), want corpus band [0.15, 0.38] "+
			"(turnovers/game = %.2f)", perGame, injuries, n, float64(turnovers)/float64(n))
	}
}

// --- matrix #11: non-degeneracy boundary guard ------------------------------
//
// The faithful foul bucket (0.6 floor + quality divisor) is non-degenerate on a
// realistically-rated fixture: it must NOT reproduce the #952-rejected regime
// (FTA>FGA, whole-team foul-outs, blocks→0). This guards the magnitude choice
// against that regression on richBundle (the only degenerate case is an all-zero-
// rated lineup, which real rosters never are — see teamquality.go). Thresholds are
// grounded in the instrumented richBundle run: FGA ≈ 91-112, FTA ≈ 16-36 per team.
func TestSimulate_NonDegeneracy(t *testing.T) {
	// Seed 42 re-pinned to 45 at ADR-0082: the faithful foul pair's away arm
	// consumes an extra RNG draw per foul-weight call, reshuffling realizations;
	// seed 42 now lands a legitimate zero-block tail game (zero-block rate ≈3.5%
	// over 200 seeds, mean 3.2 BLK/game — statistically identical to the pre-change
	// 3.0%/3.0, so the regime is unchanged; a pinned-seed artifact, same class as
	// the 11b foul-out note below).
	// Seed 99999 re-pinned to 100000 on 2026-12-02 for the pl-0011 play-outcome
	// selector port, which adds draws per pick. Seed 99999 now lands a zero-block
	// game. Over 400 seeds the zero-block rate is 0.75% (was 0%) and the mean is
	// 4.697 BLK/game (was 4.685), so the regime is unchanged.
	for _, seed := range []uint64{1, 45, 1988, 1989, 100000} {
		g := Simulate(richBundle(), seed).Games[0]
		var totalBLK int
		for _, tb := range g.TeamBoxes {
			fga := tb.Game2GA + tb.Game3GA
			if tb.GameFTA >= fga {
				t.Errorf("seed %d team %d: FTA (%d) ≥ FGA (%d) — degenerate foul-heavy regime",
					seed, tb.TeamID, tb.GameFTA, fga)
			}
			totalBLK += tb.GameBLK
		}
		if totalBLK == 0 {
			t.Errorf("seed %d: total blocks == 0 — degenerate (no contested shots)", seed)
		}
	}
}

// --- matrix #11b: full-team foul-out RATE guard -----------------------------
//
// richBundle carries exactly 5 players per team (one per slot), so a full-team
// foul-out (all five reaching GamePF ≥ 6) is a PROBABILISTIC artifact of the
// thin synthetic fixture, NOT a per-seed engine invariant — a real 12-man roster
// never fully fouls out. A zero-tolerance check on a hardcoded seed list is
// therefore brittle to any RNG-stream reshuffle (e.g. the ADR-0058 ORB swap moved
// seed 1 into the cascade set). The real degeneracy guard is the RATE: it must
// stay rare. Measured over N=2000 seeds (4000 team-games): faithful gate-1 ≈ 2.25%,
// the old linear gate-2 ≈ 3.25% — the faithful swap REDUCES foul-outs. The 8% bound
// sits comfortably above both yet far below any true foul-heavy degeneracy.
func TestSimulate_FoulOutRate(t *testing.T) {
	const n = 2000
	b := richBundle()
	teamByPID := map[int]int{}
	for _, p := range b.Players {
		teamByPID[p.PID] = p.TeamID
	}
	cascades, teamGames := 0, 0
	for seed := uint64(0); seed < n; seed++ {
		g := Simulate(b, seed).Games[0]
		active := map[int]int{}
		for _, pb := range g.PlayerBoxes {
			if pb.GamePF < 6 {
				active[teamByPID[pb.PID]]++
			}
		}
		for _, tb := range g.TeamBoxes {
			teamGames++
			if active[tb.TeamID] == 0 {
				cascades++
			}
		}
	}
	rate := float64(cascades) / float64(teamGames)
	if rate > 0.08 {
		t.Errorf("full-team foul-out rate = %.4f (%d/%d), want ≤ 0.08 — foul-heavy degeneracy", rate, cascades, teamGames)
	}
}

// --- matrix #7: DIRECTIONAL HCA (the centerpiece) ---------------------------
//
// On the symmetric fixture (identical ratings both teams) with HCA active
// (regular game_type), the only source of a home/away difference is home-court
// advantage. The faithful mechanism (site-3 offQuality divisor shrinking for the
// home team → larger home foul bucket → more trips to the higher-EV foul line,
// dominating the anti-home site-2 nudge) must make the home team score MORE.
//
// The assertion is the SIGN (home-favorable), grounded in the sites-2+3 mechanism,
// NOT an assumed magnitude (the exact ~55% home-edge is corpus-deferred). It must
// clear 0 by ≥3σ so the sign is statistically robust, and the per-game margin is
// reported for the dev calibration trail. PR7a shipped the wrong sign — this test
// is the guard against that regression.
//
// Source: symmetricBundle() (sim_test.go), seeds [1,2000], game_type regular.
func TestSimulate_HomeCourtAdvantage_Directional(t *testing.T) {
	const n = 2000
	margins, homeTotal, awayTotal, homeWins := homeAwayMargins(t, bundle.GameTypeRegular, n)
	mean, se := meanSE(margins)
	winRate := float64(homeWins) / float64(n)

	t.Logf("HCA directional (symmetric fixture, regular game_type, n=%d):", n)
	t.Logf("  home total=%d away total=%d (diff %+d)", homeTotal, awayTotal, homeTotal-awayTotal)
	t.Logf("  mean margin=%+.4f pts/game  SE=%.4f  (mean/SE=%.2fσ)", mean, se, mean/se)
	t.Logf("  home win-rate=%.4f over %d games", winRate, n)

	if homeTotal <= awayTotal {
		t.Errorf("home total points %d ≤ away %d — HCA not home-favorable (PR7a sign regression)", homeTotal, awayTotal)
	}
	if mean <= 3*se {
		t.Errorf("mean home margin %.4f not ≥ 3σ above 0 (SE=%.4f) — sign not statistically robust", mean, se)
	}
	if winRate <= 0.50 {
		t.Errorf("home win-rate %.4f ≤ 0.50 — HCA not home-favorable", winRate)
	}
}

// --- matrix #8: ASG-neutral (negative case) ---------------------------------
//
// With an all-star game_type (5/6) the HCA magnitude is zeroed, so the symmetric
// fixture must return to symmetry: the mean margin sits within sampling noise of 0
// and the home win-rate ≈ 0.50. This proves (a) HCA is correctly gated off for
// ASG, and (b) the home edge in the directional test is HCA-driven, not a fixture
// artifact (the same fixture is symmetric here).
func TestSimulate_HomeCourtAdvantage_ASGNeutral(t *testing.T) {
	// n is large so the symmetric fixture's true zero margin is well estimated and
	// the test is robust to RNG-stream shifts (the ADR-0045 turnover draw reshuffles
	// which seeds produce which games; at n=2000 a single seed range can land ~3σ
	// off zero, at n=8000 the margin converges to ≈0 / win-rate ≈0.50).
	const n = 8000
	margins, homeTotal, awayTotal, homeWins := homeAwayMargins(t, bundle.GameTypeAllStarA, n)
	mean, se := meanSE(margins)
	winRate := float64(homeWins) / float64(n)

	t.Logf("ASG-neutral (symmetric fixture, all-star game_type, n=%d):", n)
	t.Logf("  home total=%d away total=%d (diff %+d)", homeTotal, awayTotal, homeTotal-awayTotal)
	t.Logf("  mean margin=%+.4f pts/game  SE=%.4f  (mean/SE=%.2fσ)", mean, se, mean/se)
	t.Logf("  home win-rate=%.4f over %d games", winRate, n)

	// Symmetry: the mean margin must be within 3σ of 0 (no systematic edge either
	// way), and the win-rate near 0.50.
	if math.Abs(mean) > 3*se {
		t.Errorf("ASG mean margin %.4f exceeds 3σ (SE=%.4f) — HCA not zeroed for all-star games", mean, se)
	}
	if winRate < 0.47 || winRate > 0.53 {
		t.Errorf("ASG home win-rate %.4f outside [0.47,0.53] — symmetry not restored", winRate)
	}
}
