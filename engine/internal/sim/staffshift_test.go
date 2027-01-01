package sim

import (
	"reflect"
	"slices"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

func staffedTeam(s bundle.TeamStaff) *teamState { return &teamState{team: &bundle.Team{Staff: &s}} }

func staffPlayer() onCourt {
	return onCourt{Player: bundle.Player{OO: 5, DriveOff: 5, PO: 5, TransOff: 5, OD: 5, DD: 5, PD: 5, TD: 5}}
}

// staffMoves is the change from 5 in OO, DriveOff, PO, TransOff, OD, DD, PD, TD.
func staffMoves(p onCourt) [8]int {
	return [8]int{p.OO - 5, p.DriveOff - 5, p.PO - 5, p.TransOff - 5, p.OD - 5, p.DD - 5, p.PD - 5, p.TD - 5}
}

func shiftBoth(gs *gameState, tm *teamState) [8]int {
	return staffMoves(gs.staffDefense(gs.staffOffense(staffPlayer(), 0, tm, tm), tm))
}

func staffRaws(seed uint64) []int {
	src := rng.New(seed)
	values := make([]int, 4000)
	for i := range values {
		values[i] = src.Raw()
	}
	return values
}

func samePlay(a, b *gameState) bool {
	return reflect.DeepEqual(a.events, b.events) && a.accum.makeSum == b.accum.makeSum
}

func TestStaffShiftMovesOnlyItsRating(t *testing.T) {
	neutral := bundle.TeamStaff{OO: 3, DriveOff: 3, PO: 3, OD: 3, DD: 3, PD: 3, TD: 3}
	cases := []struct {
		name  string
		set   func(s *bundle.TeamStaff)
		moved int // position in the staffMoves array
	}{
		{"oo", func(s *bundle.TeamStaff) { s.OO = 5 }, 0},
		{"drive off", func(s *bundle.TeamStaff) { s.DriveOff = 5 }, 1},
		{"po", func(s *bundle.TeamStaff) { s.PO = 5 }, 2},
		{"od", func(s *bundle.TeamStaff) { s.OD = 5 }, 4},
		{"dd", func(s *bundle.TeamStaff) { s.DD = 5 }, 5},
		{"pd", func(s *bundle.TeamStaff) { s.PD = 5 }, 6},
		{"td", func(s *bundle.TeamStaff) { s.TD = 5 }, 7},
	}
	for _, tc := range cases {
		staff := neutral
		tc.set(&staff)
		var want [8]int
		want[tc.moved] = 1
		gs := &gameState{openingCoin: 2}
		if got := shiftBoth(gs, staffedTeam(staff)); got != want {
			t.Errorf("%s: moves = %v, want %v", tc.name, got, want)
		}
	}
}

func TestStaffShiftFollowsCoin(t *testing.T) {
	want := map[int]map[int]int{ // coin -> raw staff value -> rating move
		1: {5: 1, 4: 1, 3: 0, 2: -1, 1: -1, 0: 0, 6: 0},
		2: {5: 1, 4: 0, 3: 0, 2: 0, 1: -1, 0: 0, 6: 0},
	}
	for coin, byValue := range want {
		for v, d := range byValue {
			staff := bundle.TeamStaff{OO: v, DriveOff: v, PO: v, OD: v, DD: v, PD: v, TD: v}
			gs := &gameState{openingCoin: coin}
			wantMoves := [8]int{d, d, d, 0, d, d, d, d}
			if got := shiftBoth(gs, staffedTeam(staff)); got != wantMoves {
				t.Errorf("coin %d value %d: moves = %v, want %v", coin, v, got, wantMoves)
			}
		}
	}
}

func TestStaffShiftSkipsAllStar(t *testing.T) {
	all := func(v int) *teamState {
		return staffedTeam(bundle.TeamStaff{OO: v, DriveOff: v, PO: v, OD: v, DD: v, PD: v, TD: v})
	}
	for _, v := range []int{5, 1} {
		for _, gameType := range []bundle.GameType{bundle.GameTypeAllStarA, bundle.GameTypeAllStarB} {
			gs := &gameState{gameType: gameType, openingCoin: 1}
			if got := shiftBoth(gs, all(v)); got != ([8]int{}) {
				t.Errorf("game type %d value %d: moves = %v, want none", gameType, v, got)
			}
		}
		gs := &gameState{gameType: bundle.GameTypePlayoff, openingCoin: 1}
		d := 1
		if v == 1 {
			d = -1
		}
		want := [8]int{d, d, d, 0, d, d, d, d}
		if got := shiftBoth(gs, all(v)); got != want {
			t.Errorf("playoff value %d: moves = %v, want %v", v, got, want)
		}
	}
}

func TestStaffShiftNeutralWithoutRecord(t *testing.T) {
	for name, tm := range map[string]*teamState{
		"no bundle entry": {},
		"no staff record": {team: &bundle.Team{}},
	} {
		gs := &gameState{openingCoin: 1}
		if got := shiftBoth(gs, tm); got != ([8]int{}) {
			t.Errorf("%s: moves = %v, want none", name, got)
		}
	}
}

func TestStaffOffensePutbackReadsDefenseRecord(t *testing.T) {
	offense := staffedTeam(bundle.TeamStaff{OO: 5, DriveOff: 5, PO: 5})
	defense := staffedTeam(bundle.TeamStaff{OO: 1, DriveOff: 1, PO: 1})
	gs := &gameState{openingCoin: 1}
	for trip, d := range []int{1, -1, -1} {
		want := [8]int{d, d, d}
		if got := staffMoves(gs.staffOffense(staffPlayer(), trip, offense, defense)); got != want {
			t.Errorf("trip %d: moves = %v, want %v", trip, got, want)
		}
	}
}

func TestPossessionStoresOpeningCoin(t *testing.T) {
	for face := 1; face <= 2; face++ {
		values := staffRaws(7)
		values[0] = dieRaw(face, 2)
		r, err := rng.NewReplay(values)
		if err != nil {
			t.Fatal(err)
		}
		offense, defense := twoTeams()
		gs := &gameState{rng: r, period: 1, clock: 500, accum: &FreezeAccum{}}
		possession(gs, offense, defense, 0, possNormal)
		if gs.openingCoin != face {
			t.Errorf("openingCoin = %d, want %d", gs.openingCoin, face)
		}
	}
}

// A defense staff of all 5 must play out like defense ratings raised by hand.
func TestStaffDefenseShiftLive(t *testing.T) {
	paths := []struct {
		name string
		run  func(gs *gameState, o, d *teamState)
	}{
		{"half court", func(gs *gameState, o, d *teamState) { possession(gs, o, d, 0, possNormal) }},
		{"fast break", func(gs *gameState, o, d *teamState) { gs.runTransitionPossession(o, d, 0, o.players[0]) }},
	}
	for _, p := range paths {
		t.Run(p.name, func(t *testing.T) {
			run := func(seed uint64, value, raise int) *gameState {
				r, err := rng.NewReplay(staffRaws(seed))
				if err != nil {
					t.Fatal(err)
				}
				offense, defense := twoTeams()
				defense.team = &bundle.Team{Staff: &bundle.TeamStaff{OD: value, DD: value, PD: value, TD: value}}
				for i := range defense.players {
					d := &defense.players[i]
					d.OD, d.DD, d.PD, d.TD = d.OD+raise, d.DD+raise, d.PD+raise, d.TD+raise
				}
				gs := &gameState{rng: r, period: 1, clock: 500, accum: &FreezeAccum{}}
				p.run(gs, offense, defense)
				return gs
			}
			moved := 0
			for seed := uint64(1); seed <= 200; seed++ {
				staffed, raised := run(seed, 5, 0), run(seed, 3, 1)
				if !samePlay(staffed, raised) {
					t.Fatalf("seed %d: staff value 5 and ratings raised by hand play out differently", seed)
				}
				if plain := run(seed, 3, 0); plain.accum.makeSum != staffed.accum.makeSum {
					moved++
				}
			}
			if moved == 0 {
				t.Error("the staff shift never moved the make value, so the check proves nothing")
			}
		})
	}
}

// The offense's record moves the first trip. The defense's record moves only
// the trips after an offensive rebound. The offense focus setting takes one
// coin per trip, which is how this test counts trips.
//
// A faithful putback's make value is net-free, and net is the only reader of the
// handler's offense ratings, so the putback record read cannot change a default
// game. UnfaithfulPutback couples the putback make value to the net again, which
// lets this test see which record the possession passed for those trips.
func TestStaffOffenseShiftLive(t *testing.T) {
	run := func(seed uint64, own, other int) (*gameState, int) {
		r, err := rng.NewReplay(staffRaws(seed))
		if err != nil {
			t.Fatal(err)
		}
		offense, defense := twoTeams()
		for i := range offense.players {
			offense.players[i].DCOf = focusOutside
		}
		offense.team = &bundle.Team{Staff: &bundle.TeamStaff{OO: own, DriveOff: own, PO: own}}
		defense.team = &bundle.Team{Staff: &bundle.TeamStaff{OO: other, DriveOff: other, PO: other}}
		gs := &gameState{rng: r, period: 1, clock: 500, accum: &FreezeAccum{}}
		gs.freeze.UnfaithfulPutback = true
		possession(gs, offense, defense, 0, possNormal)
		trips := 0
		for _, d := range r.Draws() {
			if slices.Contains(d.Chain, "sim.offenseGamePlan") {
				trips++
			}
		}
		return gs, trips
	}
	firstTripMoved, putbackMoved := 0, 0
	for seed := uint64(1); seed <= 1000; seed++ {
		plain, trips := run(seed, 3, 3)
		own, _ := run(seed, 5, 3)
		other, _ := run(seed, 3, 5)
		if trips == 1 {
			if !samePlay(plain, own) {
				firstTripMoved++
			}
			if !samePlay(plain, other) {
				t.Fatalf("seed %d: the defense's record moved a one-trip possession", seed)
			}
		} else if !samePlay(plain, other) {
			putbackMoved++
		}
	}
	if firstTripMoved == 0 {
		t.Error("the offense's record never moved a first trip")
	}
	if putbackMoved == 0 {
		t.Error("the defense's record never moved a putback trip")
	}
}
