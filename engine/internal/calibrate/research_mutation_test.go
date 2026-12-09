package calibrate

import (
	"fmt"
	"math"
	"path/filepath"
	"strings"
	"testing"
)

// plrSetField right-aligns v into buf[off:off+width].
func plrSetField(buf []byte, off, width, v int) {
	s := fmt.Sprintf("%*d", width, v)
	copy(buf[off:off+width], s)
}

// synthPlrBytes encodes one team-roster as the fixed-width .plr text the reader
// parses (offsets mirror backup/plr.go). Two teams of five starters each.
func synthPlrBytes(fgp0, fgp1 int) string {
	return synthPlrBytesTeams([]struct{ id, fgp int }{{3, fgp0}, {7, fgp1}})
}

func synthPlrBytesTeams(teams []struct{ id, fgp int }) string {
	pos := []string{"PG", "SG", "SF", "PF", "C"}
	var sb strings.Builder
	ord := 0
	for _, tm := range teams {
		for i := range pos {
			ord++
			buf := []byte(strings.Repeat(" ", 700))
			plrSetField(buf, 0, 4, ord)
			plrSetField(buf, 36, 2, 25)
			plrSetField(buf, 38, 6, 100+ord)
			plrSetField(buf, 44, 2, tm.id)
			plrSetField(buf, 46, 4, 27)
			plrSetField(buf, 128, 2, 5)
			plrSetField(buf, 130, 2, 5)
			plrSetField(buf, 132+i, 1, 1) // depth at this slot's position
			plrSetField(buf, 137, 1, 1)
			plrSetField(buf, 555, 3, 60)
			plrSetField(buf, 558, 3, tm.fgp-i)
			plrSetField(buf, 561, 3, 20)
			plrSetField(buf, 564, 3, 75)
			plrSetField(buf, 567, 3, 25)
			plrSetField(buf, 570, 3, 35)
			plrSetField(buf, 573, 3, 20)
			plrSetField(buf, 576, 3, 35)
			plrSetField(buf, 579, 3, 30)
			plrSetField(buf, 582, 3, 30)
			plrSetField(buf, 585, 3, 40)
			plrSetField(buf, 588, 3, 20)
			for k, off := range []int{591, 593, 595, 597, 599, 601, 603, 605} {
				plrSetField(buf, off, 2, []int{6, 5, 5, 7, 5, 5, 5, 5}[k])
			}
			sb.Write(buf)
			sb.WriteString("\r\n")
		}
	}
	return sb.String()
}

// synthSchBytes encodes an 80,000-byte .sch holding six unplayed Nov games
// between teams 3 and 7, one per date group.
func synthSchBytes() string {
	const recSize, slotsPerDate, daysPerMonth = 10, 16, 31
	buf := []byte(strings.Repeat("0   0     ", 8000))
	for d := 0; d < 6; d++ {
		slot := (daysPerMonth+d)*slotsPerDate + 0
		teams := "0703"
		if d%2 == 1 {
			teams = "0307"
		}
		copy(buf[slot*recSize:], teams+"0     ")
	}
	return string(buf)
}

func writeSynthSeasonZip(t *testing.T, root, season string, fgp0, fgp1 int) {
	t.Helper()
	makeZip(t, filepath.Join(root, season, season+"_08_reg-sim01.zip"), map[string]string{
		"IBL5.plr": synthPlrBytes(fgp0, fgp1),
		"IBL5.sch": synthSchBytes(),
		"IBL5.sco": "sco",
	})
}

// researchWalk over a synthetic archive: stride selection, per-run seeding, and
// the possession-coupling / ending-mix term arithmetic are pinned to the values
// of the unmutated code on this fixed input.
func TestResearchWalkSyntheticArchiveTerms(t *testing.T) {
	root := t.TempDir()
	writeSynthSeasonZip(t, root, "s1", 50, 44)
	writeSynthSeasonZip(t, root, "s2", 40, 52)
	writeSynthSeasonZip(t, root, "s3", 55, 38)

	terms, err := researchWalk(root, Options{Runs: 2, SampleStride: 2, Seed: 5}, func(*Options) {})
	if err != nil {
		t.Fatalf("researchWalk: %v", err)
	}
	want := map[string]float64{
		"cov_poss_pps":           9.503434190382476e-05,
		"cov_shots_per_poss_pps": -0.0016551639102856278,
		"non_steal_to_share":     0.07020221289584128,
		"steal_share":            0.05303319343761923,
	}
	for k, v := range want {
		if math.Abs(terms[k]-v) > 1e-9 {
			t.Errorf("%s = %v, want %v", k, terms[k], v)
		}
	}
}
