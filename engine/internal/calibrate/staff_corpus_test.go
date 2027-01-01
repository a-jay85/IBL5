package calibrate

import (
	"bytes"
	"encoding/json"
	"os"
	"path/filepath"
	"slices"
	"strconv"
	"strings"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
)

// TestStaffAdjCorpusDiff loads every matched snapshot through the production
// loadSeasonBundle and diffs each bundle against a copy with Staff cleared,
// which is what a build without the rating shifts assembles. The corpus
// is untracked, so the test runs only when IBL5_CORPUS_DIR names it.
func TestStaffAdjCorpusDiff(t *testing.T) {
	dir := os.Getenv("IBL5_CORPUS_DIR")
	if dir == "" {
		t.Skip("IBL5_CORPUS_DIR unset or empty: the corpus is untracked and lives only in the main checkout")
	}
	zips, err := filepath.Glob(filepath.Join(dir, "*.zip"))
	if err != nil {
		t.Fatalf("glob %q: %v", dir, err)
	}
	if len(zips) != 98 {
		t.Fatalf("found %d zips in %q, want 98", len(zips), dir)
	}

	// Teams 1..28 values joined as digits, from an independent Python scan.
	pinned := map[string]string{
		"05-06_23_reg-sim16": "2551422531315325525224313221",
		"06-07_20_reg-sim14": "2453534154314341145145521422",
	}
	// How many of teams 1..28 hold 1, 2, 3, 4 and 5 in each field, in the order
	// OO, DriveOff, PO, OD, DD, PD, TD, from an independent Python scan.
	pinnedRatings := map[string][7][5]int{
		"05-06_23_reg-sim16": {{3, 7, 3, 12, 3}, {6, 5, 7, 4, 6}, {5, 5, 5, 4, 9}, {2, 7, 6, 4, 9}, {6, 7, 10, 2, 3}, {10, 3, 4, 6, 5}, {7, 5, 7, 3, 6}},
		"06-07_20_reg-sim14": {{6, 7, 6, 4, 5}, {5, 2, 8, 6, 7}, {4, 7, 3, 9, 5}, {4, 6, 6, 6, 6}, {1, 5, 12, 6, 4}, {7, 2, 6, 7, 6}, {6, 6, 5, 7, 4}},
	}
	seen := map[string]bool{}
	var changed, notLoaded []string
	identical := 0
	for _, zipPath := range zips {
		name := strings.TrimSuffix(filepath.Base(zipPath), ".zip")
		newB, skip := loadSeasonBundle(zipPath)
		if skip != nil {
			if strings.Contains(skip.Reason, "staff options") {
				t.Errorf("%s: unexpected staff skip: %s", name, skip.Reason)
			}
			notLoaded = append(notLoaded, name)
			t.Logf("NOTLOADED %s: %s", name, skip.Reason)
			continue
		}

		oldB := newB
		oldB.Teams = slices.Clone(newB.Teams)
		for i := range oldB.Teams {
			oldB.Teams[i].Staff = nil
		}
		oldJSON, err := json.Marshal(oldB)
		if err != nil {
			t.Fatalf("%s: marshal old bundle: %v", name, err)
		}
		newJSON, err := json.Marshal(newB)
		if err != nil {
			t.Fatalf("%s: marshal new bundle: %v", name, err)
		}
		if bytes.Equal(oldJSON, newJSON) {
			identical++
			t.Logf("IDENTICAL %s", name)
		} else {
			changed = append(changed, name)
			t.Logf("CHANGED %s", name)
		}

		if want, ok := pinned[name]; ok {
			seen[name] = true
			adj := map[int]int{}
			for _, tm := range newB.Teams {
				adj[tm.TeamID] = tm.StrategyAdj
			}
			var got strings.Builder
			for id := 1; id <= 28; id++ {
				got.WriteString(strconv.Itoa(adj[id]))
			}
			if got.String() != want {
				t.Errorf("%s: teams 1..28 StrategyAdj = %s, want %s", name, got.String(), want)
			}
			if got := staffRatingCounts(newB.Teams); got != pinnedRatings[name] {
				t.Errorf("%s: staff rating counts = %v, want %v", name, got, pinnedRatings[name])
			}
		}
	}
	for name := range pinned {
		if !seen[name] {
			t.Errorf("pinned snapshot %s was never loaded", name)
		}
	}

	wantChanged := []string{
		"05-06_23_reg-sim16", "05-06_24_reg-sim17", "05-06_25_reg-sim18",
		"06-07_20_reg-sim14", "06-07_21_reg-sim15", "06-07_22_reg-sim16", "06-07_23_reg-sim17",
	}
	t.Logf("identical=%d changed=%d notloaded=%d", identical, len(changed), len(notLoaded))
	if !slices.Equal(changed, wantChanged) {
		t.Errorf("changed = %v, want %v", changed, wantChanged)
	}
	if identical != 90 {
		t.Errorf("identical = %d, want 90", identical)
	}
	if want := []string{"06-07_12_reg-sim06"}; !slices.Equal(notLoaded, want) {
		t.Errorf("not loaded = %v, want %v", notLoaded, want)
	}
}

// staffRatingCounts tallies the values 1..5 of each staff field over teams 1..28.
func staffRatingCounts(teams []bundle.Team) [7][5]int {
	var counts [7][5]int
	for _, tm := range teams {
		if tm.TeamID < 1 || tm.TeamID > 28 || tm.Staff == nil {
			continue
		}
		s := tm.Staff
		for f, v := range [7]int{s.OO, s.DriveOff, s.PO, s.OD, s.DD, s.PD, s.TD} {
			if v >= 1 && v <= 5 {
				counts[f][v-1]++
			}
		}
	}
	return counts
}
