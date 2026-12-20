package offseason

import (
	"bytes"
	"fmt"
	"math"
	"strings"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/backup"
)

func TestLoadValuations(t *testing.T) {
	a := starter(1, 7, 27, 28)
	a.stats = [statCount]int{10, 300, 60, 120, 20, 30, 8, 24, 10, 40, 30, 8, 15, 3, 20}
	b := a
	b.slot, b.pid = 2, 8
	plr := buildPLR(t, a, b)
	// Player B is out 5 games, which JSB values at 0.
	rows, err := backup.ReadPlr(bytes.NewReader(plr))
	if err != nil {
		t.Fatal(err)
	}
	byPID := map[int]backup.PlrPlayer{}
	for _, p := range rows {
		byPID[p.PID] = p
	}
	if len(byPID) != 2 {
		t.Fatalf("ReadPlr gave %d players, want 2", len(byPID))
	}
	roster := mustParse(t, plr)
	put(t, roster.at(2), offCounter, widthStat, 5)
	vals, err := loadValuations(roster.bytes())
	if err != nil {
		t.Fatal(err)
	}
	if want := backup.PlayerValuation(byPID[7]); vals[7] != want || vals[7] == 0 {
		t.Errorf("valuation of pid 7 = %v, want %v and nonzero", vals[7], want)
	}
	if vals[8] != 0 {
		t.Errorf("valuation of pid 8 (out 5 games) = %v, want 0", vals[8])
	}
	empty, err := loadValuations(nil)
	if err != nil || len(empty) != 0 {
		t.Errorf("a blank .plr gave %v, %v; want an empty map and no error", empty, err)
	}
}

func TestRetireGate(t *testing.T) {
	// 100 two-point attempts in 2400 minutes: 2GA rating 6. 50 free throw
	// attempts give an FTA rating of 7.
	line := func(twoMade int) [statCount]int {
		return [statCount]int{70, 2400, twoMade, 100, 30, 50, 0, 0, 40, 200, 100, 30, 60, 20, 100}
	}
	for _, c := range []struct {
		name  string
		stats [statCount]int
		want  bool
	}{
		{"2G% 25 passes", line(25), true},
		{"2G% 24 fails", line(24), false},
		{"no games fails despite passing saved ratings", func() [statCount]int { s := line(50); s[colGP] = 0; return s }(), false},
		{"no minutes fails despite passing saved ratings", func() [statCount]int { s := line(50); s[colMIN] = 0; return s }(), false},
		{"FGA equal to 3GA fails", func() [statCount]int { s := line(50); s[col3GA], s[col3GM] = 100, 50; return s }(), false},
	} {
		p := starter(1, 1, 25, 28)
		p.stats = c.stats
		if got := retireGate(buildRoster(t, p).at(1)); got != c.want {
			t.Errorf("%s: retireGate = %v, want %v", c.name, got, c.want)
		}
	}
}

func TestRetireThreshold(t *testing.T) {
	for _, c := range []struct {
		age, peak int
		val, want float64
	}{
		{35, 28, 10, 0.068},
		{33, 28, 10, 0.0005},
		{41, 30, 0, 0.088},
		{40, 30, 0, 0.04},
	} {
		rec := buildRoster(t, starter(1, 1, c.age, c.peak)).at(1)
		if got := retireThreshold(rec, c.val); math.Abs(got-c.want) > 1e-12 {
			t.Errorf("age %d peak %d val %v: threshold = %v, want %v", c.age, c.peak, c.val, got, c.want)
		}
	}
}

func TestRetires(t *testing.T) {
	failing := starter(1, 1, 25, 28)
	failing.stats = [statCount]int{} // no games: the gate fails
	passing := starter(2, 2, 25, 28)
	blankPos := failing
	blankPos.slot = 3
	blankName := failing
	blankName.slot, blankName.name = 4, ""
	ro := buildRoster(t, failing, passing, blankPos, blankName)
	copy(ro.at(3)[offPos:], "  ")
	if !retires(ro.at(1), 0, 0.99) {
		t.Error("a named, positioned player who fails the gate must retire at roll 0.99")
	}
	if retires(ro.at(3), 0, 0) {
		t.Error("a blank-position player must not retire")
	}
	if retires(ro.at(4), 0, 0) {
		t.Error("a blank-name record must not retire")
	}
	if retires(ro.at(2), 0, 0.0005) {
		t.Error("a roll equal to the threshold must not retire a player who passes the gate")
	}
	if !retires(ro.at(2), 0, 0.0004) {
		t.Error("a roll under the threshold must retire")
	}
}

func TestRetirePassDrawCount(t *testing.T) {
	r := replay(t, 1441, 0)
	if got := retirePass(buildRoster(t), nil, r); len(got) != 0 {
		t.Errorf("a blank roster retired %v", got)
	}
	if got := len(r.Draws()); got != 1441 {
		t.Errorf("retirePass took %d draws, want 1441", got)
	}
	wantExhausted(t, func() { retirePass(buildRoster(t), nil, replay(t, 1440, 0)) })
}

func TestRetirePassReturnsSlotsInOrder(t *testing.T) {
	failing := func(slot int) player {
		p := starter(slot, slot, 25, 28)
		p.stats = [statCount]int{}
		return p
	}
	ro := buildRoster(t, failing(3), starter(4, 4, 25, 28), failing(5))
	r := replay(t, 1441, raw(0.99))
	got := retirePass(ro, nil, r)
	if fmt.Sprint(got) != "[3 5]" {
		t.Errorf("retired slots = %v, want [3 5]", got)
	}
}

func TestWriteRet(t *testing.T) {
	got := writeRet(buildRoster(t), nil)
	if len(got) != 16000 {
		t.Fatalf("IBL5.ret is %d bytes, want 16000", len(got))
	}
	head := strings.Repeat(" 0\r\n", 32)
	if string(got[:len(head)]) != head {
		t.Errorf("head = %q, want 32 \" 0\" lines", got[:len(head)])
	}
	if pad := got[len(head):]; len(bytes.Trim(pad, " ")) != 0 {
		t.Error("the padding after line 32 must be all 0x20 bytes")
	}
}

func TestWriteRetTruncates(t *testing.T) {
	var players []player
	var slots []int
	for i := 1; i <= 33; i++ {
		p := starter(i, 100+i, 25, 28)
		p.name = "P"
		players = append(players, p)
		slots = append(slots, i)
	}
	got := string(writeRet(buildRoster(t, players...), slots))
	lines := strings.Split(got[:strings.LastIndex(got, "\r\n")], "\r\n")
	if len(lines) != 32 || lines[0] != "P 101" || lines[31] != "P 132" {
		t.Errorf("name lines = %d (first %q, last %q), want 32 from P 101 to P 132", len(lines), lines[0], lines[len(lines)-1])
	}
	if strings.Contains(got, " 0\r\n") || len(got) != 16000 {
		t.Errorf("a full list must hold no \" 0\" line and 16000 bytes (len %d)", len(got))
	}
}
