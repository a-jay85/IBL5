// Command go_writes reads one Go test file on stdin and prints, as JSON, the names of its
// top-level functions that may write state living past the test (a-jay85/IBL5-backlog#2558).
//
// It uses the real Go parser, so statement ends and variable scopes are Go's own. A name counts
// as local only when the parser resolves that use to a declaration inside the function.
// There are no types here, so a value of unknown origin counts as package state. The optional
// argument is the directory of the package. Its files, and those of the module's packages the test
// imports, show which names are constants, functions or types.
//
// A library function that gets package state is refused unless a table below says it only reads.
//
// Known limit: a product function the test calls can change package state, or return it or store it
// in an argument when no argument leads there. This file alone cannot show that.
package main

import (
	"encoding/json"
	"fmt"
	"go/ast"
	"go/parser"
	"go/token"
	"io"
	"os"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
)

// Each call changes the whole test process. t.Setenv and t.Chdir undo themselves.
var processCalls = map[string]string{
	"os":      " Setenv Unsetenv Clearenv Chdir ",
	"syscall": " Setenv Unsetenv Clearenv Chdir Fchdir Umask ",
	"flag": " Set CommandLine Parse Bool BoolFunc BoolVar Duration DurationVar Float64 Float64Var Func Int Int64 " +
		"Int64Var IntVar Lookup String StringVar TextVar Uint Uint64 Uint64Var UintVar Var Visit VisitAll ",
	"database/sql":  " Register ",
	"encoding/gob":  " Register RegisterName ",
	"math/rand":     " Seed ",
	"log":           " SetOutput SetFlags SetPrefix Default ",
	"log/slog":      " SetDefault SetLogLoggerLevel ",
	"expvar":        " NewFloat NewInt NewMap NewString Publish ",
	"mime":          " AddExtensionType ",
	"net/http":      " Handle HandleFunc ",
	"net/rpc":       " HandleHTTP ",
	"os/signal":     " Notify NotifyContext Ignore Reset Stop ",
	"runtime":       " GOMAXPROCS StartTrace StopTrace ",
	"runtime/debug": " SetGCPercent SetMaxStack SetMaxThreads SetMemoryLimit SetPanicOnFault ",

	"runtime/coverage": " ClearCounters ",
	"runtime/pprof":    " NewProfile StartCPUProfile StopCPUProfile ",
	"runtime/trace":    " Start Stop ",
}

// A library function with such a name changes the process too. http.SetCookie only writes its argument.
var processName = regexp.MustCompile(`^(Register|Set[A-Z])`)

// Each builtin changes its first argument in place. append can overwrite the array behind it.
const mutatingBuiltins = " delete clear copy close append "

// Each of these library calls changes its first argument.
var mutatesFirst = map[string]string{
	"sort":   " Sort Stable Slice SliceStable Ints Strings Float64s ",
	"slices": " Sort SortFunc SortStableFunc Reverse Delete DeleteFunc Insert Replace Compact CompactFunc AppendSeq ",
	"maps":   " Copy DeleteFunc Insert ",
	"fmt":    " Append Appendf Appendln Fprint Fprintf Fprintln ",
	"strconv": " AppendBool AppendFloat AppendInt AppendQuote AppendQuoteRune AppendQuoteRuneToASCII " +
		"AppendQuoteRuneToGraphic AppendQuoteToASCII AppendQuoteToGraphic AppendUint ",
	"io":              " WriteString ReadAll ReadFull ReadAtLeast ",
	"encoding/binary": " Append Encode PutUvarint PutVarint AppendUvarint AppendVarint Read Write ",
	"encoding/hex":    " Encode Decode AppendEncode AppendDecode ",
	"encoding/json":   " Compact Indent HTMLEscape ",
	"container/heap":  " Init Push Pop Remove Fix ",
	"unicode/utf8":    " EncodeRune AppendRune ",
}

// Each of these library calls changes its last argument.
var mutatesLast = map[string]string{
	"encoding/json":   " Unmarshal ",
	"encoding/xml":    " Unmarshal ",
	"encoding/binary": " Read Decode ",
	"io":              " ReadFull ",
	"errors":          " As ",
}

// Each of these library calls changes every argument. A copy also uses up the reader it reads.
var mutatesAll = map[string]string{
	"fmt": " Scan Scanf Scanln Fscan Fscanf Fscanln ",
	"io":  " Copy CopyN CopyBuffer ",
}

// Each of these library calls changes every argument but the first.
var mutatesRest = map[string]string{
	"fmt": " Sscan Sscanf Sscanln ",
}

// Each of these library calls also changes what its target leads to, not only the target itself.
var deepWriters = map[string]string{
	"container/heap":  " Init Push Pop Remove Fix ",
	"encoding/binary": " Read Decode Write ",
	"encoding/json":   " Unmarshal ",
	"encoding/xml":    " Unmarshal ",
	"fmt":             " Fprint Fprintf Fprintln Scan Scanf Scanln Fscan Fscanf Fscanln Sscan Sscanf Sscanln ",
	"io":              " Copy CopyN CopyBuffer WriteString ReadAll ",
	"sort":            " Sort Stable ",
}

// No function of these packages changes an argument, apart from those in the tables above.
const readerPackages = " bytes cmp context errors fmt math os path path/filepath strconv strings testing time unicode " +
	"unicode/utf8 "

// Each of these library calls only reads its arguments. What it returns may still lead to them.
var readerCalls = map[string]string{
	"bufio":           " NewReader NewScanner NewWriter ",
	"crypto/md5":      " Sum ",
	"crypto/sha1":     " Sum ",
	"crypto/sha256":   " Sum224 Sum256 ",
	"encoding/binary": " Size Uvarint Varint ",
	"encoding/hex":    " DecodeString DecodedLen Dump EncodeToString EncodedLen ",
	"encoding/json":   " Marshal MarshalIndent NewDecoder NewEncoder RawMessage Valid ",
	"encoding/xml":    " Marshal MarshalIndent NewDecoder NewEncoder ",
	"html":            " EscapeString UnescapeString ",
	"io":              " LimitReader MultiReader NopCloser TeeReader ",
	"maps":            " All Clone Collect Equal EqualFunc Keys Values ",
	"net/http":        " NewRequest NewRequestWithContext StatusText ",
	"net/url":         " Parse PathEscape PathUnescape QueryEscape QueryUnescape ",
	"reflect":         " DeepEqual Indirect TypeOf ValueOf ",
	"regexp":          " Compile Match MatchString MustCompile QuoteMeta ",
	"slices": " All Backward BinarySearch BinarySearchFunc Chunk Clip Clone Collect Compare CompareFunc Concat Contains " +
		"ContainsFunc Equal EqualFunc Index IndexFunc IsSorted IsSortedFunc Max MaxFunc Min MinFunc Repeat Sorted " +
		"SortedFunc SortedStableFunc Values ",
	"sort": " Find Float64sAreSorted IntSlice IntsAreSorted IsSorted Search SearchFloat64s SearchInts SearchStrings " +
		"SliceIsSorted StringSlice StringsAreSorted ",
}

// Each of these calls runs the function it gets as its last argument.
const runners = " Run Cleanup Fuzz Do Go AfterFunc OnceFunc OnceValue OnceValues "

// A result of these packages never leads back to an argument, but keepsArgs lists exceptions.
const freshPackages = " encoding/json encoding/xml fmt strconv os math path/filepath time strings unicode/utf8 "

// Each of these calls reads its arguments and stores none of them in another.
var comparers = map[string]string{
	"bytes":   " Compare Contains Equal HasPrefix HasSuffix Index ",
	"errors":  " Is ",
	"io":      " WriteString ",
	"maps":    " Equal EqualFunc ",
	"reflect": " DeepEqual ",
	"slices":  " Compare Contains ContainsFunc Equal EqualFunc Index IndexFunc IsSorted Max Min ",
}

// Each of these builtins makes a value of its own. So does a conversion to a scalar type.
const freshBuiltins = " new make len cap real imag complex copy string bool byte rune int int8 int16 int32 int64 " +
	"uint uint8 uint16 uint32 uint64 uintptr float32 float64 complex64 complex128 panic print println "

// Library constants, and variables whose value the caller only copies.
var constants = map[string]*regexp.Regexp{
	"archive/zip":     regexp.MustCompile(`^(Store|Deflate)$`),
	"crypto/sha256":   regexp.MustCompile(`^(Size|BlockSize)`),
	"encoding/binary": regexp.MustCompile(`^(LittleEndian|BigEndian|NativeEndian|MaxVarint)`),
	"go/parser":       regexp.MustCompile(`.`),
	"go/token":        regexp.MustCompile(`.`),
	"math":            regexp.MustCompile(`.`),
	"net/http":        regexp.MustCompile(`^(Status|Method)[A-Z]`),
	"os":              regexp.MustCompile(`^(O_|Mode|Path|DevNull)`),
	"reflect":         regexp.MustCompile(`.`),
	"time":            regexp.MustCompile(`^([^LU]|Layout)`), // all but Local and UTC
}

var majorVersion = regexp.MustCompile(`[./]v[0-9]+$`)

// typed is a type expression, and the import path of the package it stands in.
type typed struct {
	expr ast.Expr
	pkg  string
}

type checker struct {
	fn      *ast.FuncDecl
	imports map[string]string // name in this file -> import path
	dots    []string          // paths imported with `.`
	// What other files declare: import path ("" for the test's own package) -> name -> kind.
	kinds   map[string]map[string]ast.ObjKind
	flat    map[string]bool             // "path.Name" of each struct type in those files -> no embedded field
	decls   map[string]*ast.Object      // "path.Name" of each name in those files; nil when two files declare it
	testing map[*ast.Object]bool        // parameters typed testing.T and its kind
	inner   []*ast.Ident                // parameters of the closures inside the test
	shared  map[*ast.Object]int         // how much of each local may be package state
	foreign map[*ast.Object]bool        // locals that may hold something other than a closure of this test
	pointed map[*ast.Object]bool        // locals whose address the test takes, so a pointer can replace them
	plain   map[*ast.Object]bool        // locals of a library type that keeps no package state
	carried map[*ast.Object]bool        // locals that may hold or lead to a closure of this test
	makers  map[*ast.Object]bool        // locals that may hold a closure whose result can lead to another
	elided  map[*ast.CompositeLit]typed // types of the literals that leave their type out
}

func main() {
	source, err := io.ReadAll(os.Stdin)
	if err != nil {
		fail(err)
	}
	file, err := parser.ParseFile(token.NewFileSet(), "", source, 0)
	if err != nil {
		fail(err)
	}
	imports := map[string]string{}
	var dots []string
	for _, spec := range file.Imports {
		path, _ := strconv.Unquote(spec.Path.Value)
		// `math/rand/v2` is package rand.
		stem := majorVersion.ReplaceAllString(path, "")
		name := stem[strings.LastIndex(stem, "/")+1:]
		if spec.Name != nil {
			name = spec.Name.Name
		}
		if name == "." {
			dots = append(dots, path)
		}
		imports[name] = path
	}
	kinds, flat := map[string]map[string]ast.ObjKind{}, map[string]bool{}
	decls := map[string]*ast.Object{}
	if len(os.Args) > 1 {
		if kinds, err = packageKinds(os.Args[1], imports, flat, decls); err != nil {
			fail(err)
		}
	}
	names := []string{}
	for _, decl := range file.Decls {
		if fn, ok := decl.(*ast.FuncDecl); ok && fn.Body != nil {
			c := &checker{fn: fn, imports: imports, dots: dots, kinds: kinds, flat: flat, decls: decls}
			if c.writes() {
				names = append(names, fn.Name.Name)
			}
		}
	}
	if err := json.NewEncoder(os.Stdout).Encode(names); err != nil {
		fail(err)
	}
}

var modulePath = regexp.MustCompile(`(?m)^module[ \t]+"?([^\s"]+)`)

// packageKinds reads the package in dir and the packages of the same module that the test imports.
// It also fills flat and decls.
func packageKinds(
	dir string, imports map[string]string, flat map[string]bool, decls map[string]*ast.Object,
) (map[string]map[string]ast.ObjKind, error) {
	own, err := declaredKinds(dir, "", flat, decls)
	if err != nil {
		return nil, err
	}
	kinds := map[string]map[string]ast.ObjKind{"": own}
	root, err := filepath.Abs(dir)
	if err != nil {
		return nil, err
	}
	module := ""
	for {
		if text, err := os.ReadFile(filepath.Join(root, "go.mod")); err == nil {
			if found := modulePath.FindSubmatch(text); found != nil {
				module = string(found[1])
			}
			break
		}
		if filepath.Dir(root) == root {
			return kinds, nil
		}
		root = filepath.Dir(root)
	}
	for _, path := range imports {
		if below, ok := strings.CutPrefix(path+"/", module+"/"); ok && module != "" {
			if kinds[path], err = declaredKinds(filepath.Join(root, filepath.FromSlash(below)), path, flat, decls); err != nil {
				return nil, err
			}
		}
	}
	return kinds, nil
}

// declaredKinds maps the top-level names of a package to their kinds. A name that any file declares
// as a variable counts as one, whatever build tags the file has.
func declaredKinds(
	dir, path string, flat map[string]bool, decls map[string]*ast.Object,
) (map[string]ast.ObjKind, error) {
	entries, err := os.ReadDir(dir)
	if err != nil {
		return nil, err
	}
	kinds := map[string]ast.ObjKind{}
	for _, entry := range entries {
		if !strings.HasSuffix(entry.Name(), ".go") {
			continue
		}
		file, err := parser.ParseFile(token.NewFileSet(), filepath.Join(dir, entry.Name()), nil, 0)
		if err != nil {
			return nil, err
		}
		for name, object := range file.Scope.Objects {
			if kinds[name] != ast.Var {
				kinds[name] = object.Kind
			}
			if _, seen := decls[path+"."+name]; seen {
				decls[path+"."+name] = nil
			} else {
				decls[path+"."+name] = object
			}
			if spec, ok := object.Decl.(*ast.TypeSpec); ok {
				known, seen := flat[path+"."+name]
				body, isStruct := spec.Type.(*ast.StructType)
				flat[path+"."+name] = isStruct && !embeds(body) && (known || !seen)
			}
		}
	}
	return kinds, nil
}

// embeds reports a struct type with an embedded field. A write to `v.N` may then land in what the
// embedded pointer leads to.
func embeds(body *ast.StructType) bool {
	for _, field := range body.Fields.List {
		if len(field.Names) == 0 {
			return true
		}
	}
	return false
}

func fail(err error) {
	fmt.Fprintln(os.Stderr, err)
	os.Exit(1)
}

func (c *checker) local(id *ast.Ident) bool {
	return id.Obj != nil && id.Obj.Pos() >= c.fn.Pos() && id.Obj.Pos() < c.fn.End()
}

// path returns the name an access path starts from, and how many steps lead away from it. The
// name is nil when the path starts from something else. `x.at(3)[0]` starts from x.
func path(e ast.Expr) (*ast.Ident, int) {
	for steps := 0; ; steps++ {
		switch x := e.(type) {
		case *ast.Ident:
			return x, steps
		case *ast.ParenExpr:
			e = x.X
			steps--
		case *ast.SliceExpr:
			e = x.X
			steps--
		case *ast.TypeAssertExpr:
			e = x.X
			steps--
		case *ast.SelectorExpr:
			e = x.X
		case *ast.IndexExpr:
			e = x.X
		case *ast.StarExpr:
			e = x.X
		case *ast.CallExpr:
			fun, ok := x.Fun.(*ast.SelectorExpr)
			if !ok {
				return nil, 0
			}
			e = fun.X
		default:
			return nil, 0
		}
	}
}

// How much of a value may be package state.
const (
	none   = 0
	inside = 1 // the test made the value, but something it holds may be shared
	all    = 2 // the value itself may be shared
)

// share says how much of a value may be package state.
func (c *checker) share(e ast.Expr) int {
	switch x := e.(type) {
	case *ast.Ident:
		if c.local(x) {
			return c.shared[x.Obj]
		}
		// Another file of the package may declare the name as a variable.
		if x.Obj == nil && !predeclared(x.Name) && !fixed(c.kinds[""][x.Name]) || x.Obj != nil && x.Obj.Kind == ast.Var {
			return all
		}
	case *ast.ParenExpr:
		return c.share(x.X)
	case *ast.SliceExpr:
		return c.share(x.X)
	case *ast.TypeAssertExpr:
		return c.share(x.X)
	case *ast.SelectorExpr:
		if from := c.imported(x.X); from != "" {
			if fixed(c.kinds[from][x.Sel.Name]) {
				return none
			}
			if known := constants[from]; known != nil && known.MatchString(x.Sel.Name) {
				return none
			}
			return all
		}
		// `Registry.Add` is a function that writes whatever it gets first.
		if c.isType(x.X) {
			return all
		}
		return part(c.share(x.X))
	case *ast.IndexExpr:
		return part(c.share(x.X))
	case *ast.StarExpr:
		return part(c.share(x.X))
	case *ast.KeyValueExpr:
		return c.share(x.Value)
	case *ast.UnaryExpr:
		if x.Op == token.AND {
			return c.share(x.X)
		}
		if x.Op == token.ARROW {
			return part(c.share(x.X))
		}
	case *ast.CompositeLit:
		found := c.most(x.Elts)
		of, _ := c.underlying(c.literalType(x))
		for _, elt := range x.Elts {
			if pair, ok := elt.(*ast.KeyValueExpr); ok {
				found = max(found, c.keyShare(of, pair.Key))
			}
		}
		return min(inside, found)
	case *ast.FuncLit:
		found := none
		ast.Inspect(x, func(n ast.Node) bool {
			if ret, ok := n.(*ast.ReturnStmt); ok {
				found = max(found, c.most(ret.Results))
				if len(ret.Results) == 0 && x.Type.Results != nil {
					for _, field := range x.Type.Results.List {
						for _, name := range field.Names {
							found = max(found, c.shared[name.Obj])
						}
					}
				}
			}
			return true
		})
		return found
	case *ast.CallExpr:
		return c.result(x)
	}
	return none
}

// literalType gives the type of a literal. `{1, 2}` inside another literal has the type notes found for it.
func (c *checker) literalType(x *ast.CompositeLit) (ast.Expr, string) {
	if x.Type != nil {
		return x.Type, ""
	}
	return c.elided[x].expr, c.elided[x].pkg
}

// keyShare is the share of a key in a literal of type of. A field name or an array index holds
// nothing. When the type is unknown, a plain name counts only if a variable has that name.
func (c *checker) keyShare(of, key ast.Expr) int {
	switch of.(type) {
	case *ast.StructType, *ast.ArrayType:
		return none
	case *ast.MapType:
		return c.share(key)
	}
	if id, ok := key.(*ast.Ident); ok && id.Obj == nil && c.kinds[""][id.Name] != ast.Var {
		return none
	}
	return c.share(key)
}

// underlying follows names to a struct, map, array or other written-out type. It gives nil for a
// type it cannot read. pkg is the import path of the package that holds e, or "" for the test's own.
func (c *checker) underlying(e ast.Expr, pkg string) (ast.Expr, string) {
	for depth := 0; depth < 10; depth++ {
		var object *ast.Object
		switch x := e.(type) {
		case *ast.ParenExpr:
			e = x.X
			continue
		case *ast.IndexExpr:
			e = x.X
			continue
		case *ast.IndexListExpr:
			e = x.X
			continue
		case *ast.SelectorExpr:
			// The imports known here are those of the test file.
			from := c.imported(x.X)
			if pkg != "" || from == "" {
				return nil, ""
			}
			object, pkg = c.decls[from+"."+x.Sel.Name], from
		case *ast.Ident:
			if object = x.Obj; object == nil {
				object = c.decls[pkg+"."+x.Name]
			}
		default:
			return e, pkg
		}
		if object == nil {
			return nil, ""
		}
		spec, ok := object.Decl.(*ast.TypeSpec)
		if !ok {
			return nil, ""
		}
		e = spec.Type
	}
	return nil, ""
}

// elide records the type of each literal inside x that leaves its type out.
func (c *checker) elide(x *ast.CompositeLit) {
	of, pkg := c.underlying(c.literalType(x))
	var key, value ast.Expr
	switch t := of.(type) {
	case *ast.ArrayType:
		value = t.Elt
	case *ast.MapType:
		key, value = t.Key, t.Value
	default:
		return
	}
	note := func(e, kind ast.Expr) {
		if lit, ok := e.(*ast.CompositeLit); ok && lit.Type == nil && kind != nil {
			// `{1}` stands for `&T{1}` where the element type is *T.
			if star, ok := ast.Unparen(kind).(*ast.StarExpr); ok {
				kind = star.X
			}
			c.elided[lit] = typed{kind, pkg}
		}
	}
	for _, elt := range x.Elts {
		if pair, ok := elt.(*ast.KeyValueExpr); ok {
			note(pair.Key, key)
			elt = pair.Value
		}
		note(elt, value)
	}
}

// fixed reports a kind that no test can assign to. An unknown name has kind ast.Bad.
func fixed(kind ast.ObjKind) bool {
	return kind == ast.Con || kind == ast.Typ || kind == ast.Fun
}

func predeclared(name string) bool {
	return name == "nil" || name == "true" || name == "false" || name == "iota" || name == "_"
}

// part is the share of something read out of a value.
func part(share int) int {
	if share == none {
		return none
	}
	return all
}

func (c *checker) most(list []ast.Expr) int {
	found := none
	for _, e := range list {
		found = max(found, c.share(e))
	}
	return found
}

// imported returns the import path a name stands for, or "" for any other expression.
func (c *checker) imported(e ast.Expr) string {
	if id, ok := ast.Unparen(e).(*ast.Ident); ok && id.Obj == nil {
		return c.imports[id.Name]
	}
	return ""
}

// isType reports a type of this module, or a pointer to one.
func (c *checker) isType(e ast.Expr) bool {
	e = ast.Unparen(e)
	if star, ok := e.(*ast.StarExpr); ok {
		e = ast.Unparen(star.X)
	}
	if sel, ok := e.(*ast.SelectorExpr); ok {
		from := c.imported(sel.X)
		return from != "" && c.kinds[from][sel.Sel.Name] == ast.Typ
	}
	id, ok := e.(*ast.Ident)
	if !ok {
		return false
	}
	if id.Obj == nil {
		return c.kinds[""][id.Name] == ast.Typ
	}
	return id.Obj.Kind == ast.Typ
}

// result is the share of what a call returns. A conversion looks like a call and returns its
// argument, and so may a function. Only names listed above surely return a value of their own.
func (c *checker) result(call *ast.CallExpr) int {
	args := c.most(call.Args)
	switch fun := ast.Unparen(call.Fun).(type) {
	case *ast.FuncLit:
		return max(c.share(fun), args)
	case *ast.Ident:
		if c.local(fun) {
			return max(c.shared[fun.Obj], args)
		}
		// `recover` hands back whatever some code gave to `panic`, which can be package state.
		if fun.Obj == nil && fun.Name == "recover" {
			return all
		}
		if fun.Obj == nil && holds(freshBuiltins, fun.Name) {
			return none
		}
		if fun.Obj == nil && fun.Name == "append" && len(call.Args) > 0 {
			return max(c.share(call.Args[0]), min(inside, c.most(call.Args[1:])))
		}
	case *ast.SelectorExpr:
		if from := c.imported(fun.X); from != "" {
			if holds(freshPackages, from) && !keepsArgs(from, fun.Sel.Name) {
				return none
			}
			return args
		}
		if !c.isType(fun.X) {
			return max(part(c.share(fun.X)), args)
		}
	}
	return args
}

// keepsArgs reports a call of a fresh package whose result leads back to an argument.
func keepsArgs(from, name string) bool {
	if strings.HasPrefix(name, "Append") {
		return true
	}
	// `json.RawMessage(b)` is a conversion, so it is `b` itself. So are these three of encoding/xml.
	conversion := holds(" RawMessage CharData Comment Directive ", name)
	return strings.HasPrefix(from, "encoding/") && (conversion || strings.HasPrefix(name, "New"))
}

// flatLocal reports a local whose type is a struct known to have no embedded field.
func (c *checker) flatLocal(id *ast.Ident) bool {
	switch decl := id.Obj.Decl.(type) {
	case *ast.AssignStmt:
		for i, target := range decl.Lhs {
			if name, ok := target.(*ast.Ident); ok && name.Obj == id.Obj && len(decl.Lhs) == len(decl.Rhs) {
				return c.flatValue(decl.Rhs[i])
			}
		}
	case *ast.ValueSpec:
		if decl.Type != nil {
			return c.flatType(decl.Type, 0)
		}
		for i, name := range decl.Names {
			if name.Obj == id.Obj && len(decl.Names) == len(decl.Values) {
				return c.flatValue(decl.Values[i])
			}
		}
	case *ast.Field:
		return c.flatType(decl.Type, 0)
	}
	return false
}

func (c *checker) flatValue(e ast.Expr) bool {
	e = ast.Unparen(e)
	if address, ok := e.(*ast.UnaryExpr); ok && address.Op == token.AND {
		e = ast.Unparen(address.X)
	}
	switch x := e.(type) {
	case *ast.CompositeLit:
		return c.flatType(x.Type, 0)
	case *ast.CallExpr:
		if made, ok := x.Fun.(*ast.Ident); ok && made.Obj == nil && made.Name == "new" && len(x.Args) == 1 {
			return c.flatType(x.Args[0], 0)
		}
	}
	return false
}

// flatType follows names to a struct type. Invalid source can name a type after itself, so it stops.
func (c *checker) flatType(e ast.Expr, depth int) bool {
	if depth > 9 {
		return false
	}
	switch x := e.(type) {
	case *ast.ParenExpr:
		return c.flatType(x.X, depth+1)
	case *ast.StarExpr:
		return c.flatType(x.X, depth+1)
	case *ast.IndexExpr:
		return c.flatType(x.X, depth+1)
	case *ast.StructType:
		return !embeds(x)
	case *ast.SelectorExpr:
		from := c.imported(x.X)
		return from != "" && c.flat[from+"."+x.Sel.Name]
	case *ast.Ident:
		if x.Obj == nil {
			return c.flat["."+x.Name]
		}
		spec, ok := x.Obj.Decl.(*ast.TypeSpec)
		return ok && c.flatType(spec.Type, depth+1)
	}
	return false
}

// receives reports a range that may take values out of a channel the test did not make, or that may
// run a method of package state: a range over a function calls it, with any number of variables.
func (c *checker) receives(x *ast.RangeStmt) bool {
	return c.share(x.X) == all && !c.noChannel(x.X, "", 0)
}

// noChannel reports a value that is surely neither a channel nor a function. An unknown one is not
// sure. pkg is the import path of the package that holds the expression, or "" for the test's own.
func (c *checker) noChannel(e ast.Expr, pkg string, depth int) bool {
	if depth > 9 {
		return false
	}
	switch x := e.(type) {
	case *ast.ParenExpr:
		return c.noChannel(x.X, pkg, depth+1)
	case *ast.CompositeLit, *ast.BasicLit, *ast.SliceExpr:
		return true
	case *ast.UnaryExpr:
		return x.Op == token.AND
	case *ast.TypeAssertExpr:
		return x.Type != nil && c.noChannelType(x.Type, pkg, depth+1)
	case *ast.CallExpr:
		made, ok := x.Fun.(*ast.Ident)
		if ok && made.Obj == nil && made.Name == "make" && len(x.Args) > 0 {
			return c.noChannelType(x.Args[0], pkg, depth+1)
		}
		if ok && made.Obj == nil && (made.Name == "append" || made.Name == "len" || made.Name == "new") {
			return true
		}
		// `[]int(rows)` is a conversion.
		return c.noChannelType(x.Fun, pkg, depth+1)
	case *ast.SelectorExpr:
		// The imports known here are those of the test file.
		if from := c.imported(x.X); pkg == "" && from != "" {
			return c.noChannelObject(c.decls[from+"."+x.Sel.Name], x.Sel.Name, from, depth+1)
		}
		// A name that is not a field may be a method.
		field, from := c.field(x, pkg, depth+1)
		return field != nil && c.noChannelType(field, from, depth+1)
	case *ast.Ident:
		object := x.Obj
		if object == nil {
			object = c.decls[pkg+"."+x.Name]
		}
		return c.noChannelObject(object, x.Name, pkg, depth+1)
	}
	return false
}

// field gives the type of the struct field a selector names, and the package that declares it. It
// gives nil when the name may be something else, such as a method or a field of an embedded struct.
func (c *checker) field(x *ast.SelectorExpr, pkg string, depth int) (ast.Expr, string) {
	of, from := c.typeOf(x.X, pkg, depth+1)
	for of != nil && depth < 9 {
		depth++
		switch t := of.(type) {
		case *ast.ParenExpr:
			of = t.X
		case *ast.StarExpr:
			of = t.X
		case *ast.Ident:
			object := t.Obj
			if object == nil {
				object = c.decls[from+"."+t.Name]
			}
			of = nil
			if object != nil {
				if spec, ok := object.Decl.(*ast.TypeSpec); ok {
					of = spec.Type
				}
			}
		case *ast.StructType:
			for _, field := range t.Fields.List {
				for _, name := range field.Names {
					if name.Name == x.Sel.Name {
						return field.Type, from
					}
				}
			}
			return nil, ""
		default:
			return nil, ""
		}
	}
	return nil, ""
}

// typeOf reads the type of a variable or a field from its declaration, or gives nil.
func (c *checker) typeOf(e ast.Expr, pkg string, depth int) (ast.Expr, string) {
	if depth > 9 {
		return nil, ""
	}
	switch x := e.(type) {
	case *ast.ParenExpr:
		return c.typeOf(x.X, pkg, depth+1)
	case *ast.CompositeLit:
		return x.Type, pkg
	case *ast.UnaryExpr:
		if x.Op == token.AND {
			return c.typeOf(x.X, pkg, depth+1)
		}
	case *ast.SelectorExpr:
		if from := c.imported(x.X); pkg == "" && from != "" {
			return c.declared(c.decls[from+"."+x.Sel.Name], x.Sel.Name, from, depth+1)
		}
		return c.field(x, pkg, depth+1)
	case *ast.Ident:
		object := x.Obj
		if object == nil {
			object = c.decls[pkg+"."+x.Name]
		}
		return c.declared(object, x.Name, pkg, depth+1)
	}
	return nil, ""
}

// declared gives the type of a variable declared with `var`.
func (c *checker) declared(object *ast.Object, name, pkg string, depth int) (ast.Expr, string) {
	if object == nil {
		return nil, ""
	}
	decl, ok := object.Decl.(*ast.ValueSpec)
	if !ok {
		return nil, ""
	}
	if decl.Type != nil {
		return decl.Type, pkg
	}
	for i, spec := range decl.Names {
		if spec.Name == name && len(decl.Names) == len(decl.Values) {
			return c.typeOf(decl.Values[i], pkg, depth+1)
		}
	}
	return nil, ""
}

// noChannelObject reads the declaration of a variable or a type.
func (c *checker) noChannelObject(object *ast.Object, name, pkg string, depth int) bool {
	if object == nil {
		return false
	}
	switch decl := object.Decl.(type) {
	case *ast.TypeSpec:
		return c.noChannelType(decl.Type, pkg, depth+1)
	case *ast.Field:
		return c.noChannelType(decl.Type, pkg, depth+1)
	case *ast.ValueSpec:
		if decl.Type != nil {
			return c.noChannelType(decl.Type, pkg, depth+1)
		}
		for i, spec := range decl.Names {
			if spec.Name == name && len(decl.Names) == len(decl.Values) {
				return c.noChannel(decl.Values[i], pkg, depth+1)
			}
		}
	case *ast.AssignStmt:
		for i, target := range decl.Lhs {
			if id, ok := target.(*ast.Ident); ok && id.Name == name && len(decl.Lhs) == len(decl.Rhs) {
				return c.noChannel(decl.Rhs[i], pkg, depth+1)
			}
		}
	}
	return false
}

func (c *checker) noChannelType(e ast.Expr, pkg string, depth int) bool {
	if depth > 9 {
		return false
	}
	switch x := e.(type) {
	case *ast.ParenExpr:
		return c.noChannelType(x.X, pkg, depth+1)
	case *ast.ArrayType, *ast.MapType, *ast.StarExpr, *ast.Ellipsis:
		return true
	case *ast.SelectorExpr:
		// The imports known here are those of the test file.
		if pkg != "" {
			return false
		}
		from := c.imported(x.X)
		object := c.decls[from+"."+x.Sel.Name]
		return from != "" && object != nil && object.Kind == ast.Typ && c.noChannelObject(object, x.Sel.Name, from, depth+1)
	case *ast.Ident:
		object := x.Obj
		if object == nil {
			object = c.decls[pkg+"."+x.Name]
		}
		if object == nil {
			return x.Name == "string" || x.Name == "int"
		}
		return object.Kind == ast.Typ && c.noChannelObject(object, x.Name, pkg, depth+1)
	}
	return false
}

// owned reports whether the test itself made the value a path leads to.
func (c *checker) owned(id *ast.Ident, steps int) bool {
	return id != nil && c.local(id) && (c.shared[id.Obj] == none || c.shared[id.Obj] == inside && steps <= 0)
}

func (c *checker) writable(e ast.Expr) bool {
	e = ast.Unparen(e)
	if id, ok := e.(*ast.Ident); ok {
		return id.Name == "_" || c.local(id)
	}
	id, steps := path(e)
	if !c.owned(id, steps-1) {
		return false
	}
	// `v.N` may be a field of an embedded pointer to package state.
	if _, ok := e.(*ast.SelectorExpr); ok && c.shared[id.Obj] != none && !c.flatLocal(id) {
		return false
	}
	return part(c.share(e)) == part(c.shared[id.Obj])
}

func (c *checker) raise(id *ast.Ident, share int) bool {
	if id == nil || !c.local(id) || c.testing[id.Obj] || c.shared[id.Obj] >= share {
		return false
	}
	c.shared[id.Obj] = share
	return true
}

// flow records that target now holds value. Both names may then lead to the same thing, so
// what one of them holds also counts for the other.
func (c *checker) flow(target, value ast.Expr) bool {
	id, steps := path(target)
	if id == nil {
		return false
	}
	share := c.share(value)
	if steps > 0 {
		share = min(inside, share)
	}
	changed := c.raise(id, share)
	if index, ok := ast.Unparen(target).(*ast.IndexExpr); ok {
		changed = c.raise(id, min(inside, c.share(index.Index))) || changed
	}
	if _, ok := ast.Unparen(value).(*ast.FuncLit); !ok && c.local(id) && !c.foreign[id.Obj] {
		c.foreign[id.Obj] = true
		changed = true
	}
	if c.local(id) && c.shared[id.Obj] != none {
		changed = c.taint(value) || changed
	}
	if c.local(id) && !c.carried[id.Obj] && c.carries(value) {
		c.carried[id.Obj] = true
		changed = true
	}
	if c.local(id) && !c.makers[id.Obj] && c.makes(value) {
		c.makers[id.Obj] = true
		changed = true
	}
	return changed
}

// These packages hand back data and never a function they got.
const dataPackages = " bytes sort strings testing "

// carries reports a value that may be, or may lead to, a closure of the test.
func (c *checker) carries(value ast.Expr) bool {
	found := false
	ast.Inspect(value, func(n ast.Node) bool {
		switch x := n.(type) {
		case *ast.FuncLit:
			found = true
		case *ast.Ident:
			found = found || x.Obj != nil && c.carried[x.Obj]
		case *ast.CallExpr:
			// The call runs the closure, so only what comes back counts.
			found = found || c.returnsClosure(x)
			return false
		}
		return !found
	})
	return found
}

func (c *checker) returnsClosure(call *ast.CallExpr) bool {
	fun := ast.Unparen(call.Fun)
	if id, _ := path(fun); c.makes(fun) || id != nil && c.testing[id.Obj] {
		return c.makes(fun)
	}
	switch x := fun.(type) {
	case *ast.FuncLit:
		return false
	case *ast.Ident:
		if x.Obj == nil && holds(" len cap make new copy min max ", x.Name) {
			return false
		}
		// A closure of the test that is no maker gives back a plain value.
		if c.local(x) && c.carried[x.Obj] && !c.foreign[x.Obj] {
			return false
		}
	case *ast.SelectorExpr:
		from := c.imported(x.X)
		if holds(comparers[from], x.Sel.Name) || holds(dataPackages, from) {
			return false
		}
		if c.carries(x.X) {
			return true
		}
	}
	return c.anyCarries(call.Args)
}

func (c *checker) anyCarries(list []ast.Expr) bool {
	for _, e := range list {
		if c.carries(e) {
			return true
		}
	}
	return false
}

// makes reports a function value of the test whose result is more than a plain value such as a bool.
func (c *checker) makes(fun ast.Expr) bool {
	found := false
	ast.Inspect(fun, func(n ast.Node) bool {
		switch x := n.(type) {
		case *ast.FuncLit:
			if x.Type.Results != nil {
				for _, field := range x.Type.Results.List {
					kind, ok := field.Type.(*ast.Ident)
					plain := ok && kind.Obj == nil && holds(freshBuiltins+"error ", kind.Name)
					found = found || !plain
				}
			}
			return false
		case *ast.Ident:
			found = found || x.Obj != nil && c.makers[x.Obj]
		}
		return !found
	})
	return found
}

// taint records that package state may now sit behind value. A pointer to a local can replace the
// whole local, so such a local counts as shared itself.
func (c *checker) taint(value ast.Expr) bool {
	changed := false
	for _, source := range sources(value) {
		share := inside
		if c.pointed[source.Obj] {
			share = all
		}
		if !c.plain[source.Obj] {
			changed = c.raise(source, share) || changed
		}
	}
	return changed
}

// stores marks the arguments of a call that may put package state into them. The state comes from
// another argument, or from a closure of the test.
func (c *checker) stores(call *ast.CallExpr) bool {
	fun := ast.Unparen(call.Fun)
	args := call.Args
	switch x := fun.(type) {
	case *ast.Ident:
		if x.Obj == nil && holds(freshBuiltins+mutatingBuiltins, x.Name) {
			if x.Name != "copy" && x.Name != "append" || len(args) < 2 || c.most(args[1:]) == none {
				return false
			}
			args = args[:1]
		}
	case *ast.SelectorExpr:
		from := c.imported(x.X)
		if holds(comparers[from], x.Sel.Name) || holds(freshPackages, from) {
			return false
		}
	}
	id, _ := path(fun)
	if id != nil && c.testing[id.Obj] {
		return false
	}
	closure := id == nil || c.local(id) || c.anyCarries(call.Args)
	shared := c.most(call.Args) != none
	for _, param := range c.inner {
		shared = shared || closure && c.shared[param.Obj] != none
	}
	if !shared {
		return false
	}
	changed := false
	for _, arg := range args {
		changed = c.taint(arg) || changed
	}
	// `f := h.Set; f(table)` may leave package state inside h.
	if ident, ok := fun.(*ast.Ident); ok && c.local(ident) && c.foreign[ident.Obj] {
		changed = c.raise(ident, inside) || changed
	}
	return changed
}

// notes finds the locals a pointer leads to, and those of a type that only keeps copies.
func (c *checker) notes(n ast.Node) {
	switch x := n.(type) {
	case *ast.UnaryExpr:
		if id, ok := ast.Unparen(x.X).(*ast.Ident); ok && x.Op == token.AND && c.local(id) {
			c.pointed[id.Obj] = true
		}
	case *ast.CompositeLit:
		// A literal comes before the ones inside it, so its own type is known by now.
		c.elide(x)
	case *ast.ValueSpec:
		if sel, ok := x.Type.(*ast.SelectorExpr); ok && len(x.Values) == 0 {
			switch c.imported(sel.X) + "." + sel.Sel.Name {
			case "bytes.Buffer", "strings.Builder", "sync.Mutex", "sync.RWMutex", "sync.WaitGroup":
				for _, name := range x.Names {
					c.plain[name.Obj] = true
				}
			}
		}
	}
}

// sources lists the names a value may lead back to.
func sources(value ast.Expr) []*ast.Ident {
	var found []*ast.Ident
	add := func(list ...ast.Expr) {
		for _, e := range list {
			found = append(found, sources(e)...)
		}
	}
	switch x := value.(type) {
	case *ast.Ident:
		return []*ast.Ident{x}
	case *ast.ParenExpr:
		add(x.X)
	case *ast.UnaryExpr:
		add(x.X)
	case *ast.StarExpr:
		add(x.X)
	case *ast.SelectorExpr:
		add(x.X)
	case *ast.IndexExpr:
		add(x.X)
	case *ast.SliceExpr:
		add(x.X)
	case *ast.TypeAssertExpr:
		add(x.X)
	case *ast.KeyValueExpr:
		add(x.Key, x.Value)
	case *ast.CompositeLit:
		add(x.Elts...)
	case *ast.CallExpr:
		add(x.Fun)
		add(x.Args...)
	case *ast.FuncLit:
		ast.Inspect(x, func(n ast.Node) bool {
			if ret, ok := n.(*ast.ReturnStmt); ok {
				add(ret.Results...)
			}
			return true
		})
	}
	return found
}

// passesShared reports a call that may hand package state to a closure of the test.
func (c *checker) passesShared(call *ast.CallExpr) bool {
	fun := ast.Unparen(call.Fun)
	id, _ := path(fun)
	reaches := id == nil || c.local(id) && !c.testing[id.Obj] || c.anyCarries(call.Args)
	return reaches && c.most(call.Args) != none
}

// params records which parameters are testing.T and its kind, and which belong to a closure.
func (c *checker) params(list *ast.FieldList, nested bool) {
	for _, field := range list.List {
		kind := field.Type
		if star, ok := kind.(*ast.StarExpr); ok {
			kind = star.X
		}
		isTesting := false
		if sel, ok := kind.(*ast.SelectorExpr); ok {
			pkg, ok := sel.X.(*ast.Ident)
			isTesting = ok && c.imports[pkg.Name] == "testing"
		}
		for _, name := range field.Names {
			if isTesting {
				c.testing[name.Obj] = true
			} else if nested {
				c.inner = append(c.inner, name)
				if of, _ := c.underlying(field.Type, ""); of != nil {
					_, c.carried[name.Obj] = of.(*ast.FuncType)
				}
			}
		}
	}
}

// collect follows aliases until no new one appears.
func (c *checker) collect() {
	c.testing, c.shared, c.foreign = map[*ast.Object]bool{}, map[*ast.Object]int{}, map[*ast.Object]bool{}
	c.pointed, c.plain = map[*ast.Object]bool{}, map[*ast.Object]bool{}
	c.carried, c.makers = map[*ast.Object]bool{}, map[*ast.Object]bool{}
	c.elided = map[*ast.CompositeLit]typed{}
	c.params(c.fn.Type.Params, false)
	ast.Inspect(c.fn.Body, func(n ast.Node) bool {
		c.notes(n)
		if lit, ok := n.(*ast.FuncLit); ok {
			c.params(lit.Type.Params, true)
		}
		return true
	})
	for changed := true; changed; {
		changed = false
		ast.Inspect(c.fn.Body, func(n ast.Node) bool {
			switch x := n.(type) {
			case *ast.AssignStmt:
				for i, target := range x.Lhs {
					value := x.Rhs[0]
					if len(x.Rhs) == len(x.Lhs) {
						value = x.Rhs[i]
					}
					changed = c.flow(target, value) || changed
				}
			case *ast.ValueSpec:
				for i, name := range x.Names {
					if len(x.Values) == 0 {
						break
					}
					value := x.Values[0]
					if len(x.Values) == len(x.Names) {
						value = x.Values[i]
					}
					changed = c.flow(name, value) || changed
				}
			case *ast.RangeStmt:
				for _, target := range []ast.Expr{x.Key, x.Value} {
					if target != nil {
						changed = c.flow(target, &ast.IndexExpr{X: x.X, Index: x.X}) || changed
					}
				}
			case *ast.SendStmt:
				changed = c.flow(&ast.StarExpr{X: x.Chan}, x.Value) || changed
			case *ast.CallExpr:
				if c.passesShared(x) {
					for _, param := range c.inner {
						c.foreign[param.Obj] = true
						changed = c.raise(param, all) || changed
					}
				}
				changed = c.stores(x) || changed
				// `box.Set(table)` may leave package state inside box.
				if fun, ok := ast.Unparen(x.Fun).(*ast.SelectorExpr); ok && c.most(x.Args) != none {
					id, _ := path(fun.X)
					// A bytes.Buffer or strings.Builder keeps a copy of what it gets.
					copies := id != nil && c.plain[id.Obj] && holds(copiers, fun.Sel.Name)
					if id != nil && c.local(id) && !c.testing[id.Obj] && !copies {
						changed = c.raise(id, inside) || changed
					}
				}
			}
			return true
		})
	}
}

func (c *checker) writes() bool {
	c.collect()
	found := false
	ast.Inspect(c.fn.Body, func(n ast.Node) bool {
		found = found || c.writesHere(n)
		return !found
	})
	return found
}

func (c *checker) writesHere(n ast.Node) bool {
	switch x := n.(type) {
	case *ast.AssignStmt:
		if x.Tok == token.DEFINE {
			return false
		}
		for _, target := range x.Lhs {
			if !c.writable(target) {
				return true
			}
		}
	case *ast.IncDecStmt:
		return !c.writable(x.X)
	case *ast.RangeStmt:
		if c.receives(x) {
			return true
		}
		if x.Tok != token.ASSIGN {
			return false
		}
		return !c.writable(x.Key) || x.Value != nil && !c.writable(x.Value)
	case *ast.SendStmt:
		return c.share(x.Chan) == all
	case *ast.UnaryExpr:
		if x.Op == token.ARROW {
			return c.share(x.X) == all
		}
		// The address of package state lets a later line write it.
		if id, _ := path(x.X); x.Op == token.AND && id != nil {
			return !c.local(id)
		}
	case *ast.CallExpr:
		return c.callWrites(x)
	case *ast.SelectorExpr:
		if id, ok := ast.Unparen(x.X).(*ast.Ident); ok && !c.local(id) {
			return c.processWide(c.imports[id.Name], x.Sel.Name)
		}
	case *ast.Ident:
		for _, name := range c.dots {
			if x.Obj == nil && c.processWide(name, x.Name) {
				return true
			}
		}
	}
	return false
}

// standard reports a package of the standard library.
func (c *checker) standard(from string) bool {
	first, _, _ := strings.Cut(from, "/")
	_, product := c.kinds[from]
	return from != "" && !product && !strings.Contains(first, ".")
}

// processWide reports a library function that changes the whole test process.
func (c *checker) processWide(from, name string) bool {
	return holds(processCalls[from], name) ||
		c.standard(from) && processName.MatchString(name) && from+"."+name != "net/http.SetCookie"
}

func holds(list, name string) bool {
	return strings.Contains(list, " "+name+" ")
}

// callWrites reports a call that may change something the test did not make.
func (c *checker) callWrites(call *ast.CallExpr) bool {
	fun := ast.Unparen(call.Fun)
	args := call.Args
	// `slices.Sort[[]int](x)` names the same function as `slices.Sort(x)`.
	generic := fun
	switch x := fun.(type) {
	case *ast.IndexExpr:
		generic = ast.Unparen(x.X)
	case *ast.IndexListExpr:
		generic = ast.Unparen(x.X)
	}
	if sel, ok := generic.(*ast.SelectorExpr); ok && c.imported(sel.X) != "" {
		fun = generic
	}
	switch x := fun.(type) {
	case *ast.CallExpr, *ast.TypeAssertExpr:
		// `reflect.Swapper(table)(0, 1)` calls a function that got package state.
		return c.share(fun) != none
	case *ast.UnaryExpr:
		// `(<-ch)()` calls a function that came out of a channel.
		return c.share(x) != none
	case *ast.StarExpr:
		// `(*p)()` calls the function p points at. `(*Registry)(nil)` is a conversion.
		// No library variable outside this module points at a function, so such a name is a type.
		if sel, ok := ast.Unparen(x.X).(*ast.SelectorExpr); ok {
			if from := c.imported(sel.X); from != "" && c.kinds[from] == nil {
				return false
			}
		}
		return !c.isType(x.X) && c.share(x) != none
	case *ast.Ident:
		if x.Obj == nil && holds(mutatingBuiltins, x.Name) {
			return len(args) > 0 && c.share(args[0]) == all
		}
		// The local may hold a method of a package variable, as in `f := reg.Add`.
		return c.local(x) && c.foreign[x.Obj] && c.shared[x.Obj] != none
	case *ast.IndexExpr:
		// `Map[int](x)` names a generic function. `hooks[0](x)` calls something a local holds.
		// `[]func(){reg.Reset}[0]()` has no name at all, so only a package name counts as the generic one.
		id, _ := path(x)
		return (id == nil || c.local(id)) && c.share(x) != none
	case *ast.SelectorExpr:
		if holds(runners, x.Sel.Name) && len(args) > 0 && c.runsShared(args[len(args)-1]) {
			return true
		}
		if c.isType(x.X) {
			return c.most(args) != none
		}
		from := c.imported(x.X)
		if from == "" {
			// A method may change the value it is called on, or anything inside it.
			return c.share(x.X) != none || c.most(args) != none && c.unnamed(x.X) && !c.reads(x)
		}
		return c.libraryWrites(from, x.Sel.Name, args)
	}
	return false
}

// libraryWrites reports a call of an imported function that may change package state it gets.
func (c *checker) libraryWrites(from, name string, args []ast.Expr) bool {
	if len(args) == 0 {
		return false
	}
	if c.runsCallback(from, name, args) {
		return true
	}
	var targets []ast.Expr
	if holds(mutatesFirst[from], name) {
		targets = append(targets, args[0])
	}
	if holds(mutatesLast[from], name) {
		targets = append(targets, args[len(args)-1])
	}
	if holds(mutatesAll[from], name) {
		targets = args
	}
	if holds(mutatesRest[from], name) {
		targets = args[1:]
	}
	if targets == nil {
		reads := holds(readerPackages, from) || holds(readerCalls[from], name)
		return c.standard(from) && !reads && c.most(args) != none
	}
	least := all
	if holds(deepWriters[from], name) {
		least = inside
	}
	for _, target := range targets {
		if c.changes(target, least) {
			return true
		}
	}
	return false
}

// A library function with one of these names, or with a name that ends in Func, runs a function it gets.
const callbackCalls = " AllocsPerRun Benchmark Find Search Slice SliceIsSorted SliceStable Walk WalkDir "

// runsCallback reports a library call such as `testing.AllocsPerRun(1, reg.Reset)`, which runs a
// method of package state. The function comes first in `strings.Map` and last everywhere else.
func (c *checker) runsCallback(from, name string, args []ast.Expr) bool {
	if name == "Map" && (from == "strings" || from == "bytes") {
		return c.runsShared(args[0])
	}
	takes := strings.HasSuffix(name, "Func") || holds(callbackCalls, name)
	return takes && c.standard(from) && c.runsShared(args[len(args)-1])
}

// These methods of bytes.Buffer and strings.Builder keep only a copy of their argument.
const copiers = " Write WriteString WriteByte WriteRune "

// Each of these methods of a value that a library package gives only reads its arguments.
var readers = map[string]string{
	"encoding/binary": " Uint16 Uint32 Uint64 String ",
	"regexp": " Find FindAll FindAllString FindAllStringSubmatch FindString FindStringIndex FindStringSubmatch Match " +
		"MatchString ReplaceAllString Split ",
	"strings": " Replace ",
	"time":    " Add After Before Compare Equal Format Sub ",
}

// unnamed reports a value that no local holds, such as the result of a call.
func (c *checker) unnamed(e ast.Expr) bool {
	id, _ := path(e)
	return id == nil || !c.local(id)
}

// reads reports a call such as `regexp.MustCompile("a").MatchString(name)`.
func (c *checker) reads(method *ast.SelectorExpr) bool {
	id, _ := path(method.X)
	return id != nil && holds(readers[c.imported(id)], method.Sel.Name)
}

// changes reports a value of which at least this much is package state, except the process's own output streams.
func (c *checker) changes(e ast.Expr, least int) bool {
	if sel, ok := ast.Unparen(e).(*ast.SelectorExpr); ok {
		switch c.imported(sel.X) + "." + sel.Sel.Name {
		case "os.Stdout", "os.Stderr", "io.Discard":
			return false
		}
	}
	return c.share(e) >= least
}

// runsShared reports a function value that may be a method of package state.
func (c *checker) runsShared(e ast.Expr) bool {
	switch x := ast.Unparen(e).(type) {
	case *ast.FuncLit:
		return false
	case *ast.Ident:
		if c.local(x) {
			return c.foreign[x.Obj] && c.shared[x.Obj] != none
		}
	}
	return c.share(e) != none
}
