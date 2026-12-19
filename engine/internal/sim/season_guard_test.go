package sim

import (
	"fmt"
	"go/ast"
	"go/parser"
	"go/token"
	"path/filepath"
	"slices"
	"strings"
	"testing"
)

// passNames are the between-game passes only Season.PlayGame may run. A command
// that calls one itself would run it in a different order from the other
// command.
var passNames = []string{
	"GameStartPass", "ConfidencePass", "PracticeInjuryPass", "PostGamePass",
	"HomeGatePass", "TradePass", "ConditioningRoll", "PlayoffConditioningRoll",
}

// simCalls lists "file:line name" for each call of sim.<Name> in f, for every
// Name accepted by want. The receiver must be the identifier sim, so a comment,
// a string and another package's call of the same name do not count.
func simCalls(fset *token.FileSet, f *ast.File, want func(name string) bool) []string {
	var hits []string
	ast.Inspect(f, func(n ast.Node) bool {
		call, ok := n.(*ast.CallExpr)
		if !ok {
			return true
		}
		sel, ok := call.Fun.(*ast.SelectorExpr)
		if !ok {
			return true
		}
		if id, ok := sel.X.(*ast.Ident); ok && id.Name == "sim" && want(sel.Sel.Name) {
			pos := fset.Position(call.Pos())
			hits = append(hits, fmt.Sprintf("%s:%d %s", pos.Filename, pos.Line, sel.Sel.Name))
		}
		return true
	})
	return hits
}

// passCalls lists each direct call of a between-game pass in f.
func passCalls(fset *token.FileSet, f *ast.File) []string {
	return simCalls(fset, f, func(name string) bool { return slices.Contains(passNames, name) })
}

func parseSnippet(t *testing.T, src string) (*token.FileSet, *ast.File) {
	t.Helper()
	fset := token.NewFileSet()
	f, err := parser.ParseFile(fset, "snippet.go", src, parser.ParseComments)
	if err != nil {
		t.Fatal(err)
	}
	return fset, f
}

func TestPassCallsIgnoresNearMiss(t *testing.T) {
	fset, f := parseSnippet(t, `package p

func f() {
	// sim.PostGamePass(r)
	_ = "sim.TradePass"
	other.PostGamePass(r)
	sim.PostGameTotals(r)
}
`)
	if hits := passCalls(fset, f); len(hits) != 0 {
		t.Errorf("near misses counted as pass calls: %v", hits)
	}
	fset, f = parseSnippet(t, `package p

func f() {
	sim.PostGamePass(r)
}
`)
	if hits := passCalls(fset, f); len(hits) != 1 {
		t.Errorf("pass calls = %v, want exactly one", hits)
	}
}

// parseCmd parses every non-test Go file of a command directory.
func parseCmd(t *testing.T, dir string) (*token.FileSet, []*ast.File) {
	t.Helper()
	paths, err := filepath.Glob(filepath.Join(dir, "*.go"))
	if err != nil {
		t.Fatal(err)
	}
	fset := token.NewFileSet()
	var files []*ast.File
	for _, path := range paths {
		if strings.HasSuffix(path, "_test.go") {
			continue
		}
		f, err := parser.ParseFile(fset, path, nil, 0)
		if err != nil {
			t.Fatal(err)
		}
		files = append(files, f)
	}
	if len(files) == 0 {
		t.Fatalf("no Go files in %s", dir)
	}
	return fset, files
}

// TestPassesRunOnlyInSharedDriver keeps both commands on Season.PlayGame: the
// replay tool and the normal sim run the between-game passes only through it.
func TestPassesRunOnlyInSharedDriver(t *testing.T) {
	all := func(string) bool { return true }
	for _, dir := range []string{"../../cmd/jsbreplay", "../../cmd/jsbsim"} {
		fset, files := parseCmd(t, dir)
		for _, f := range files {
			for _, hit := range passCalls(fset, f) {
				t.Errorf("%s calls a pass directly: %s", dir, hit)
			}
		}
	}

	fset, files := parseCmd(t, "../../cmd/jsbsim")
	called := map[string]bool{}
	for _, f := range files {
		for _, hit := range simCalls(fset, f, all) {
			called[hit[strings.LastIndex(hit, " ")+1:]] = true
		}
	}
	if !called["RunSeason"] {
		t.Error("cmd/jsbsim does not call sim.RunSeason")
	}
	for _, name := range []string{"Simulate", "SimulateWith"} {
		if called[name] {
			t.Errorf("cmd/jsbsim calls sim.%s, which skips the between-game passes", name)
		}
	}

	_, files = parseCmd(t, "../../cmd/jsbreplay")
	found := false
	for _, f := range files {
		ast.Inspect(f, func(n ast.Node) bool {
			if call, ok := n.(*ast.CallExpr); ok {
				if sel, ok := call.Fun.(*ast.SelectorExpr); ok && sel.Sel.Name == "PlayGame" {
					found = true
				}
			}
			return true
		})
	}
	if !found {
		t.Error("cmd/jsbreplay holds no .PlayGame( call")
	}
}
