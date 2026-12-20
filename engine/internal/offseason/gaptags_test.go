package offseason

import (
	"io/fs"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"testing"
)

// gapListRE matches one entry in the gap list in doc.go.
var gapListRE = regexp.MustCompile(`^//\s+- TODO\(gap ([a-z0-9-]+)\):`)

// gapTagRE matches a well-formed gap tag anywhere in a line.
var gapTagRE = regexp.MustCompile(`TODO\(gap ([a-z0-9-]+)\):`)

// gapStart is how every gap tag begins. It is split so this file does not
// match itself.
var gapStart = "TODO(" + "gap"

// TestGapTagsMatchDocList checks that the gap list in doc.go and the gap tags
// in the engine code name the same ids. A tag with no list entry is a gap
// that the list does not show. A list entry with no tag is a gap that was
// closed but never taken off the list.
func TestGapTagsMatchDocList(t *testing.T) {
	doc, err := os.ReadFile("doc.go")
	if err != nil {
		t.Fatal(err)
	}
	listed := map[string]bool{}
	for _, line := range strings.Split(string(doc), "\n") {
		if m := gapListRE.FindStringSubmatch(line); m != nil {
			listed[m[1]] = true
		}
	}
	if len(listed) == 0 {
		t.Fatal("doc.go lists no gaps: the list format changed or the parse broke")
	}

	self, err := filepath.Abs("doc.go")
	if err != nil {
		t.Fatal(err)
	}
	used := map[string][]string{}
	var bad []string
	root := filepath.Join("..", "..")
	err = filepath.WalkDir(root, func(path string, d fs.DirEntry, err error) error {
		if err != nil {
			return err
		}
		if d.IsDir() {
			name := d.Name()
			if path != root && (name == "testdata" || name == "vendor" || strings.HasPrefix(name, ".")) {
				return filepath.SkipDir
			}
			return nil
		}
		if !strings.HasSuffix(path, ".go") || d.Name() == "gaptags_test.go" {
			return nil
		}
		abs, err := filepath.Abs(path)
		if err != nil {
			return err
		}
		if abs == self {
			return nil
		}
		src, err := os.ReadFile(path)
		if err != nil {
			return err
		}
		for i, line := range strings.Split(string(src), "\n") {
			if !strings.Contains(line, gapStart) {
				continue
			}
			where := path + ":" + strconv.Itoa(i+1)
			m := gapTagRE.FindStringSubmatch(line)
			if m == nil {
				bad = append(bad, where+": malformed gap tag, want TODO(gap <kebab-id>):")
				continue
			}
			used[m[1]] = append(used[m[1]], where)
		}
		return nil
	})
	if err != nil {
		t.Fatal(err)
	}

	for id, sites := range used {
		if !listed[id] {
			bad = append(bad, "gap "+id+" is tagged at "+strings.Join(sites, ", ")+" but doc.go does not list it")
		}
	}
	for id := range listed {
		if len(used[id]) == 0 {
			bad = append(bad, "doc.go lists gap "+id+" but no code carries the tag: drop the list line if the gap is closed")
		}
	}
	sort.Strings(bad)
	for _, b := range bad {
		t.Error(b)
	}
}
