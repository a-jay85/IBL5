// Command jsbreplay replays one JSB day's recorded raw draws through the Go
// engine and writes the engine's draw log and box scores beside the JSB box
// scores for that day, so a finder can diff the two.
//
// Usage:
//
//	jsbreplay -plr <ibl5.plr> [-sch <ibl5.sch>] -sco-pre <before.sco> \
//	    -sco-post <after.sco> -replay <replay.json> -out <dir>
//	jsbreplay -count-games -sco-pre <before.sco> -sco-post <after.sco>
//	jsbreplay -offseason end-season|camp -phase-dir <dir> -out <dir>
//
// The .sco is cumulative, so a day's games are the records the post file
// appends to the pre file. The replay file holds values only:
// {"format":"jsb-replay/1","games":[[v,...],...]}, one list per day game in the
// order JSB played them. IBL5 commits no recorded game day; the jsb-native
// recorder produces those at run time. It does commit one recorded End Season
// and one recorded Training Camp, as the offseason-* files in testdata.
//
// JSB's energy records (sim.EnergyRecords) and its practice injury state
// outlive a day, and one jsbreplay run plays one day. So each run writes both to
// energy_records.json in -out, and reads one from the directory of its -replay
// file when it is there. Without one the day starts from cleared records and the
// .plr's injuries, as day 1 of a run does.
//
// Offseason mode replays one recorded End Season or Camp phase dir. It writes
// engine_draws.jsonl (game 0) and plr_diff.json to -out and prints the first
// draw miss as one finder report line. It exits 0 on a mismatch, because the
// findings live in the files.
//
// Exit codes: 0 ok, 2 usage, 3 input error.
package main

import (
	"bytes"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"io/fs"
	"os"
	"path/filepath"
	"reflect"
	"slices"
	"sort"
	"strings"

	"github.com/a-jay85/IBL5/engine/internal/backup"
	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/result"
	"github.com/a-jay85/IBL5/engine/internal/rng"
	"github.com/a-jay85/IBL5/engine/internal/sim"
)

const (
	exitOK    = 0
	exitUsage = 2
	exitInput = 3

	replayFormat = "jsb-replay/1"

	energyRecordsFile = "energy_records.json"
)

func main() {
	os.Exit(run(os.Args[1:], os.Stdout, os.Stderr))
}

// replayFile is the on-disk replay input.
type replayFile struct {
	Format string  `json:"format"`
	Games  [][]int `json:"games"`
}

// gameOut is the outcome of replaying one game.
type gameOut struct {
	Draws     []rng.Draw
	Exhausted *rng.ExhaustedError // non-nil when the replay ran out of values
	Result    *result.GameResult  // nil when exhausted
}

// boxLine is one player's line, shared by the JSB and engine sides.
type boxLine struct {
	Team int `json:"team"`
	PID  int `json:"pid"`
	Min  int `json:"min"`
	TwoM int `json:"2gm"`
	TwoA int `json:"2ga"`
	FTM  int `json:"ftm"`
	FTA  int `json:"fta"`
	Thr  int `json:"3gm"`
	ThrA int `json:"3ga"`
	ORB  int `json:"orb"`
	DRB  int `json:"drb"`
	AST  int `json:"ast"`
	STL  int `json:"stl"`
	TOV  int `json:"tov"`
	BLK  int `json:"blk"`
	PF   int `json:"pf"`
}

// gameBox is one game's score and player lines, shared by both sides.
type gameBox struct {
	Visitor      int       `json:"visitor"`
	Home         int       `json:"home"`
	VisitorScore int       `json:"visitor_score"`
	HomeScore    int       `json:"home_score"`
	Players      []boxLine `json:"players"`
}

type drawLine struct {
	Game   int            `json:"game"`
	I      int            `json:"i"`
	API    string         `json:"api"`
	N      int            `json:"n"`
	V      int            `json:"v"`
	Caller string         `json:"caller"`
	Fn     string         `json:"fn"`
	Chain  []string       `json:"chain,omitempty"`
	St     map[string]any `json:"st,omitempty"`
}

type exhaustedLine struct {
	Game      int    `json:"game"`
	I         int    `json:"i"`
	Exhausted bool   `json:"exhausted"`
	API       string `json:"api"`
	Caller    string `json:"caller"`
	Fn        string `json:"fn"`
}

func run(args []string, stdout, stderr io.Writer) int {
	fs := flag.NewFlagSet("jsbreplay", flag.ContinueOnError)
	fs.SetOutput(io.Discard)
	plrPath := fs.String("plr", "", "JSB .plr roster file")
	schPath := fs.String("sch", "", "JSB .sch schedule (default: the .sch beside -plr)")
	plbPath := fs.String("plb", "", "JSB .plb depth chart (optional; without it every player's dc_minutes and game plan settings are 0)")
	scoPre := fs.String("sco-pre", "", ".sco before the day")
	scoPost := fs.String("sco-post", "", ".sco after the day")
	replayPath := fs.String("replay", "", "jsb-replay/1 draw file")
	outDir := fs.String("out", "", "output directory")
	countGames := fs.Bool("count-games", false, "print the day's game count as JSON and exit")
	offPhase := fs.String("offseason", "", "replay one offseason phase: end-season or camp")
	phaseDir := fs.String("phase-dir", "", "recorded offseason phase dir (jsb-offseason-phase/1)")
	warn := func(format string, a ...any) { _, _ = fmt.Fprintf(stderr, "jsbreplay: "+format+"\n", a...) }
	if err := fs.Parse(args); err != nil {
		warn("%v", err)
		return exitUsage
	}

	if *offPhase != "" || *phaseDir != "" {
		return runOffseasonCmd(fs, *offPhase, *phaseDir, *outDir, stdout, warn)
	}

	required := []struct{ name, val string }{{"sco-pre", *scoPre}, {"sco-post", *scoPost}}
	if !*countGames {
		required = []struct{ name, val string }{
			{"plr", *plrPath}, {"sco-pre", *scoPre}, {"sco-post", *scoPost},
			{"replay", *replayPath}, {"out", *outDir},
		}
	}
	for _, r := range required {
		if r.val == "" {
			warn("missing -%s", r.name)
			return exitUsage
		}
	}

	if *countGames {
		day, err := readDay(*scoPre, *scoPost)
		if err != nil {
			warn("%v", err)
			return exitInput
		}
		if _, err := fmt.Fprintf(stdout, "{\"games\":%d}\n", len(day)); err != nil {
			warn("%v", err)
			return exitInput
		}
		return exitOK
	}

	if err := replayDay(*plrPath, *schPath, *plbPath, *scoPre, *scoPost, *replayPath, *outDir); err != nil {
		warn("%v", err)
		return exitInput
	}
	return exitOK
}

func replayDay(plrPath, schPath, plbPath, scoPre, scoPost, replayPath, outDir string) error {
	rf, err := readReplay(replayPath)
	if err != nil {
		return err
	}
	pre, err := readFile(scoPre, backup.ReadSco)
	if err != nil {
		return err
	}
	day, err := readDay(scoPre, scoPost)
	if err != nil {
		return err
	}
	if len(rf.Games) != len(day) {
		return fmt.Errorf("replay has %d games, sco day has %d", len(rf.Games), len(day))
	}

	carried := filepath.Join(filepath.Dir(replayPath), energyRecordsFile)
	records, err := readEnergyRecords(carried)
	if err != nil {
		return err
	}
	left, err := readPracticeState(carried)
	if err != nil {
		return err
	}

	if schPath == "" {
		schPath = strings.TrimSuffix(plrPath, filepath.Ext(plrPath)) + ".sch"
	}
	players, err := readFile(plrPath, backup.ReadPlr)
	if err != nil {
		return err
	}
	sched, err := readFile(schPath, backup.ReadSch)
	if err != nil {
		return err
	}
	var opts backup.AssembleOptions
	if opts.LeagueGameMinutes, err = readLeagueGameMinutes(plrPath); err != nil {
		return err
	}
	if opts.EmptySlots, err = readFile(plrPath, backup.ReadPlrEmptySlots); err != nil {
		return err
	}
	if plbPath != "" {
		if opts.Depth, err = readPlb(plbPath); err != nil {
			return err
		}
	}
	// JSB works out r_fgp and the league tables only when it loads the
	// league, so they keep the .plr's values. The cut lines the days before
	// left go on next.
	opts.Loaded = slices.Clone(players)
	left.cutLines(players)
	// The trade and practice passes count injuries from the save, so practice
	// takes the .plr's counts before sitOut lowers them for this day's games.
	saved, err := backup.ToBundle(players, sched, opts)
	if err != nil {
		return err
	}
	season := sim.NewSeason(sim.SeasonInputs{
		Players:       saved.Players,
		Ratings:       backup.PracticeRatings(players),
		Confidence:    newConfidence(players),
		RealLifeGames: realLifeGames(players),
		SeasonGames:   backup.LeagueSeasonGames(opts.Loaded),
	})
	openers, err := readOpeners(scoPost)
	if err != nil {
		return err
	}
	season.Restore(left.seasonState())
	left.sitOut(players)
	applyConfidence(season, players)
	left.comeBack(players)
	b, err := backup.ToBundle(players, sched, opts)
	if err != nil {
		return err
	}
	return writeDay(b, day, rf.Games, records, dateHeals(sched, pre, day), season, openers, outDir)
}

// writeDay replays each day game from its recorded values and writes the draw
// log, both box-score files and the energy records after the last game to
// outDir. JSB keeps its league energy records across every game of a run, so
// records starts as the day before left them. heals is tradeHeals' answer; nil
// means no game of the day ends a league date. pr starts as the .plr and the day
// before left it, and goes into the energy records file too.
func writeDay(b bundle.Bundle, day []backup.ScoGame, games [][]int, records *sim.EnergyRecords, heals []int, pr *sim.Season, openers map[sim.Matchup]bool, outDir string) error {
	sched, err := replayGames(b, day)
	if err != nil {
		return err
	}
	teamOf := make(map[int]int, len(b.Players))
	for _, p := range b.Players {
		teamOf[p.PID] = p.TeamID
	}

	var draws bytes.Buffer
	jsbBoxes := make([]gameBox, 0, len(day))
	engBoxes := make([]*gameBox, 0, len(day))
	for k, sg := range day {
		heal := 0
		if k < len(heals) {
			heal = heals[k]
		}
		out, err := replayGame(b, sched[k], games[k], records, pr, heal, openers[sim.NewMatchup(sched[k].VisitorTeamID, sched[k].HomeTeamID)])
		if err != nil {
			return fmt.Errorf("game %d: %w", k, err)
		}
		if err := writeDrawLines(&draws, k, games[k], out); err != nil {
			return err
		}
		jsbBoxes = append(jsbBoxes, fromSco(sg))
		if out.Result == nil {
			engBoxes = append(engBoxes, nil)
		} else {
			eb := fromResult(*out.Result, teamOf)
			engBoxes = append(engBoxes, &eb)
		}
	}

	if err := os.MkdirAll(outDir, 0o755); err != nil {
		return fmt.Errorf("create %q: %w", outDir, err)
	}
	if err := os.WriteFile(filepath.Join(outDir, "engine_draws.jsonl"), draws.Bytes(), 0o644); err != nil {
		return err
	}
	if err := writeJSON(filepath.Join(outDir, "jsb_box.json"), jsbBoxes); err != nil {
		return err
	}
	if err := writeJSON(filepath.Join(outDir, "engine_box.json"), engBoxes); err != nil {
		return err
	}
	return writeCarried(filepath.Join(outDir, energyRecordsFile), records, practiceStateOf(pr.State()))
}

// readDay reads both .sco files and returns the day's appended games.
func readDay(prePath, postPath string) ([]backup.ScoGame, error) {
	pre, err := readFile(prePath, backup.ReadSco)
	if err != nil {
		return nil, err
	}
	post, err := readFile(postPath, backup.ReadSco)
	if err != nil {
		return nil, err
	}
	return dayGames(pre, post)
}

// dayGames returns the records post appends to pre. The .sco is cumulative, so
// the day's games are the appended records, in the order JSB played them.
func dayGames(pre, post []backup.ScoGame) ([]backup.ScoGame, error) {
	if len(post) < len(pre) {
		return nil, errors.New("sco not append-only")
	}
	for i := range pre {
		if !reflect.DeepEqual(pre[i], post[i]) {
			return nil, errors.New("sco not append-only")
		}
	}
	return post[len(pre):], nil
}

func readReplay(path string) (replayFile, error) {
	data, err := os.ReadFile(path)
	if err != nil {
		return replayFile{}, fmt.Errorf("open %q: %w", path, err)
	}
	var rf replayFile
	if err := json.Unmarshal(data, &rf); err != nil {
		return replayFile{}, fmt.Errorf("parse %q: %w", path, err)
	}
	if rf.Format != replayFormat {
		return replayFile{}, fmt.Errorf("replay format %q, want %q", rf.Format, replayFormat)
	}
	return rf, nil
}

// readEnergyRecords reads the records the day before left. No file means
// cleared records. A file it cannot read is an error, because cleared records
// would replay a wrong day.
func readEnergyRecords(path string) (*sim.EnergyRecords, error) {
	records := &sim.EnergyRecords{}
	data, err := os.ReadFile(path)
	if errors.Is(err, fs.ErrNotExist) {
		return records, nil
	}
	if err != nil {
		return nil, fmt.Errorf("open %q: %w", path, err)
	}
	if err := json.Unmarshal(data, records); err != nil {
		return nil, fmt.Errorf("parse %q: %w", path, err)
	}
	return records, nil
}

// practiceState is the part of a sim.Season that outlives a day.
type practiceState struct {
	Healed int `json:"healed"`
	// PlayoffHealed is the games healed in the playoffs, playoffDateHeal a date.
	PlayoffHealed int         `json:"playoff_healed,omitempty"`
	Games         map[int]int `json:"games"`   // practice's InjuryGames above 0, by PID
	Ratings       map[int]int `json:"ratings"` // injury rating by PID

	Confidence map[int]sim.ConfidenceLine `json:"confidence,omitempty"` // by PID

	// Conditioning is the roll of each player who healed on the last league
	// date, by PID.
	Conditioning map[int]int `json:"conditioning,omitempty"`

	// Lines is the record of each player an injury stat cut has changed, by
	// PID (statcut.go).
	Lines map[int]sim.StatLine `json:"lines,omitempty"`
}

// sitOut gives each player the games he still has to miss, so a player hurt on
// an earlier day stays off his team's game roster until he heals. A zero st
// changes nothing.
func (st practiceState) sitOut(players []backup.PlrPlayer) {
	for i := range players {
		games, ok := st.Games[players[i].PID]
		if !ok {
			games = players[i].InjuryGames
		}
		players[i].InjuryGames = max(games-st.Healed-st.PlayoffHealed, 0)
	}
}

// comeBack gives each player the conditioning the last league date left:
// 100, or the roll of a player who healed on that date (FUN_00443d20). The
// player's projected rates use it until the next league date ends. A st with
// no league date behind it changes nothing.
func (st practiceState) comeBack(players []backup.PlrPlayer) {
	if st.Healed == 0 && st.PlayoffHealed == 0 {
		return
	}
	for i := range players {
		players[i].Conditioning = 100
		if c, ok := st.Conditioning[players[i].PID]; ok {
			players[i].Conditioning = c
		}
	}
}

// carriedPractice reads the practice state out of an energy records file. The
// energy records' own keys sit beside it.
type carriedPractice struct {
	Practice practiceState `json:"practice"`
}

// readPracticeState reads the practice state the day before left. No file, or
// a file without one, means the .plr's state.
func readPracticeState(path string) (practiceState, error) {
	data, err := os.ReadFile(path)
	if errors.Is(err, fs.ErrNotExist) {
		return practiceState{}, nil
	}
	if err != nil {
		return practiceState{}, fmt.Errorf("open %q: %w", path, err)
	}
	var in carriedPractice
	if err := json.Unmarshal(data, &in); err != nil {
		return practiceState{}, fmt.Errorf("parse %q: %w", path, err)
	}
	return in.Practice, nil
}

// writeCarried writes the energy records with the practice state added under
// its own key, which sim.EnergyRecords skips when it reads the file.
func writeCarried(path string, records *sim.EnergyRecords, st practiceState) error {
	data, err := json.Marshal(records)
	if err != nil {
		return err
	}
	var fields map[string]json.RawMessage
	if err := json.Unmarshal(data, &fields); err != nil {
		return err
	}
	if fields["practice"], err = json.Marshal(st); err != nil {
		return err
	}
	return writeJSON(path, fields)
}

// isPlayoff reports whether a day game is a playoff game. The .sch lists none.
func isPlayoff(sg backup.ScoGame) bool { return sg.GameType == int(bundle.GameTypePlayoff) }

// playoffGame is the bundle game a playoff day game replays: the .sco
// record's own matchup and date, marked playoff.
func playoffGame(sg backup.ScoGame) bundle.Game {
	return bundle.Game{VisitorTeamID: sg.VisitorTeamID, HomeTeamID: sg.HomeTeamID, Date: sg.Date, GameType: bundle.GameTypePlayoff}
}

// replayGames gives the bundle game each day game replays. A regular-season
// game takes its .sch entry from matchSchedule; a playoff game has none and
// takes playoffGame.
func replayGames(b bundle.Bundle, day []backup.ScoGame) ([]bundle.Game, error) {
	idx, err := matchSchedule(b, day)
	if err != nil {
		return nil, err
	}
	out := make([]bundle.Game, len(day))
	for k, sg := range day {
		if idx[k] < 0 {
			out[k] = playoffGame(sg)
			continue
		}
		out[k] = b.Schedule[idx[k]]
	}
	return out, nil
}

// matchSchedule maps each day game to the unused schedule entry with the same
// visitor and home team ids and the same date. A game whose date is in no such
// entry takes the earliest one. A playoff game gets -1 and uses no entry.
func matchSchedule(b bundle.Bundle, day []backup.ScoGame) ([]int, error) {
	used := make([]bool, len(b.Schedule))
	idx := make([]int, len(day))
	for k, sg := range day {
		if isPlayoff(sg) { // playoff: no .sch entry
			idx[k] = -1
			continue
		}
		found := -1
		for i, g := range b.Schedule {
			if used[i] || g.VisitorTeamID != sg.VisitorTeamID || g.HomeTeamID != sg.HomeTeamID {
				continue
			}
			if g.Date == sg.Date {
				found = i
				break
			}
			if found < 0 {
				found = i
			}
		}
		if found < 0 {
			return nil, fmt.Errorf("game %d not in schedule", k)
		}
		used[found] = true
		idx[k] = found
	}
	return idx, nil
}

// tradeHeals gives, for each day game, how many games JSB has healed its hurt
// players by when it makes trades after that game. JSB heals them by one and
// then makes trades once a league date, after the date's last game. Any other
// game gets 0, and so does a game that sched lists as played or not at all.
//
// sched and the .plr come from the same save, so every date from the first
// unplayed one up to the game's own has healed one game since that save. Two
// teams can meet again at the same place, so the game's date picks the entry. A
// game whose date is in no entry takes the earliest one. A playoff game gets 0
// and uses no entry.
func tradeHeals(sched []backup.SchGame, day []backup.ScoGame) []int {
	left := make([]backup.SchGame, 0, len(sched))
	for _, g := range sched {
		if !g.Played {
			left = append(left, g)
		}
	}
	sameDate := func(i, j int) bool { return left[i].Month == left[j].Month && left[i].Day == left[j].Day }

	heals := make([]int, len(day))
	used := make([]bool, len(left))
	for k, sg := range day {
		if isPlayoff(sg) { // playoff: heals 0
			continue
		}
		dates, found, foundDates := 0, -1, 0
		for i, g := range left {
			if i == 0 || !sameDate(i-1, i) {
				dates++
			}
			if used[i] || g.VisitorTeamID != sg.VisitorTeamID || g.HomeTeamID != sg.HomeTeamID {
				continue
			}
			onDate := fmt.Sprintf("%02d-%02d", g.Month, g.Day) == sg.Date
			if onDate || found < 0 {
				found, foundDates = i, dates
			}
			if onDate {
				break
			}
		}
		if found < 0 {
			continue
		}
		used[found] = true
		if found == len(left)-1 || !sameDate(found, found+1) {
			heals[k] = foundDates
		}
	}
	return heals
}

const (
	// playoffSeries is the series in the first round. Each later round has half.
	playoffSeries = 8
	// playoffWins is the wins that end a series.
	playoffWins = 4
)

// dateHeals is tradeHeals plus the playoff dates: the last game of each gets
// sim.PlayoffDateHeal. pre is every game before day.
func dateHeals(sched []backup.SchGame, pre, day []backup.ScoGame) []int {
	heals := tradeHeals(sched, day)
	for k := range day {
		if endsPlayoffDate(slices.Concat(pre, day[:k+1])) {
			heals[k] = sim.PlayoffDateHeal
		}
	}
	return heals
}

// endsPlayoffDate reports whether the last of games is the last one of its
// playoff date. JSB looks for a scheduled game of the date with no score yet.
// Every series still going plays once a date, and a round starts only when the
// round before is over, so the date ends when each live series has played.
func endsPlayoffDate(games []backup.ScoGame) bool {
	if len(games) == 0 || !isPlayoff(games[len(games)-1]) {
		return false
	}
	date := games[len(games)-1].Date
	rounds := map[sim.Matchup]int{}
	opponents := map[int]int{}
	wins := map[sim.Matchup]map[int]int{}
	over := map[int]int{} // series over before the date, by round
	onDate, round := 0, 0
	for _, g := range games {
		if !isPlayoff(g) {
			continue
		}
		m := sim.NewMatchup(g.VisitorTeamID, g.HomeTeamID)
		if rounds[m] == 0 {
			rounds[m] = max(opponents[m[0]], opponents[m[1]]) + 1
			opponents[m[0]]++
			opponents[m[1]]++
			wins[m] = map[int]int{}
		}
		round = rounds[m]
		if g.Date == date {
			onDate++
			continue
		}
		winner := g.HomeTeamID
		if box := fromSco(g); box.VisitorScore > box.HomeScore {
			winner = g.VisitorTeamID
		}
		if wins[m][winner]++; wins[m][winner] == playoffWins {
			over[round]++
		}
	}
	return onDate == playoffSeries>>(round-1)-over[round]
}

// readOpeners is sim.OpeningSeries of the .sco at path.
func readOpeners(path string) (map[sim.Matchup]bool, error) {
	games, err := readFile(path, backup.ReadSco)
	if err != nil {
		return nil, err
	}
	sched := make([]bundle.Game, len(games))
	for i, sg := range games {
		sched[i] = bundle.Game{VisitorTeamID: sg.VisitorTeamID, HomeTeamID: sg.HomeTeamID, Date: sg.Date, GameType: bundle.GameType(sg.GameType)}
	}
	return sim.OpeningSeries(sched), nil
}

// replayGame plays one game from the recorded values on a one-game copy of the
// bundle. Running out of values marks the game exhausted; any other panic
// propagates. The steps around the game run in sim.Season.PlayGame: the game
// settings pass first, matching the draws at the head of every recorded game,
// then the post-game, home-gate and confidence passes, matching the first 138
// draws JSB takes after the final play. After a league date's last game JSB
// makes trades and then rolls practice injuries, so heal above 0 runs the trade
// and practice passes (see tradeHeals).
func replayGame(b bundle.Bundle, g bundle.Game, values []int, records *sim.EnergyRecords, pr *sim.Season, heal int, opener bool) (out gameOut, err error) {
	rep, err := rng.NewReplay(values)
	if err != nil {
		return gameOut{}, err
	}
	b1 := b
	b1.Schedule = []bundle.Game{g}
	defer func() {
		if r := recover(); r != nil {
			ex, ok := r.(*rng.ExhaustedError)
			if !ok {
				panic(r)
			}
			out = gameOut{Draws: rep.Draws(), Exhausted: ex}
			err = nil
		}
	}()
	gr, err := pr.PlayGame(b, g, rep, records, heal, opener)
	if err != nil {
		return gameOut{}, err
	}
	return gameOut{Draws: rep.Draws(), Result: &gr}, nil
}

// writeDrawLines appends game k's draw log as JSON lines. An exhausted game
// ends with a line marking the draw the engine wanted past the recorded values.
func writeDrawLines(w io.Writer, k int, values []int, out gameOut) error {
	return writeDrawLinesWith(w, k, values, out, func(c string) string { return sim.DrawSites[c] })
}

// writeDrawLinesWith is writeDrawLines with the caller-to-FUN_ lookup passed in.
func writeDrawLinesWith(w io.Writer, k int, values []int, out gameOut, site func(string) string) error {
	enc := json.NewEncoder(w)
	for i, d := range out.Draws {
		line := drawLine{Game: k, I: i, API: d.API, N: d.N, V: d.Value, Caller: d.Caller, Fn: site(d.Caller), Chain: d.Chain, St: d.State}
		if err := enc.Encode(line); err != nil {
			return err
		}
	}
	if out.Exhausted != nil {
		e := out.Exhausted
		return enc.Encode(exhaustedLine{
			Game: k, I: len(values), Exhausted: true,
			API: e.API, Caller: e.Caller, Fn: site(e.Caller),
		})
	}
	return nil
}

func sortLines(lines []boxLine) []boxLine {
	sort.Slice(lines, func(i, j int) bool {
		if lines[i].Team != lines[j].Team {
			return lines[i].Team < lines[j].Team
		}
		return lines[i].PID < lines[j].PID
	})
	return lines
}

// fromSco maps a .sco game to the shared box shape. The .sco FGM/FGA slots are
// 2-point only, which is what TwoGM/TwoGA hold. Team-total rows (pid 0) and
// DNP rows (min 0) are dropped.
func fromSco(g backup.ScoGame) gameBox {
	lines := make([]boxLine, 0, len(g.Boxes))
	for _, x := range g.Boxes {
		if x.PlayerID == 0 || x.Min == 0 {
			continue
		}
		lines = append(lines, boxLine{
			Team: x.TeamID, PID: x.PlayerID, Min: x.Min,
			TwoM: x.TwoGM, TwoA: x.TwoGA, FTM: x.FTM, FTA: x.FTA,
			Thr: x.ThreeGM, ThrA: x.ThreeGA, ORB: x.ORB, DRB: x.DRB,
			AST: x.AST, STL: x.STL, TOV: x.TOV, BLK: x.BLK, PF: x.PF,
		})
	}
	return gameBox{
		Visitor: g.VisitorTeamID, Home: g.HomeTeamID,
		VisitorScore: g.VisitorScore, HomeScore: g.HomeScore,
		Players: sortLines(lines),
	}
}

// fromResult maps an engine game to the shared box shape. PlayerBox carries no
// team id, so teamOf (pid to team id, from the bundle) supplies it. Each score
// is Q1+Q2+Q3+Q4 plus every OT period of that side's TeamBox.
func fromResult(gr result.GameResult, teamOf map[int]int) gameBox {
	lines := make([]boxLine, 0, len(gr.PlayerBoxes))
	for _, p := range gr.PlayerBoxes {
		if p.GameMIN == 0 {
			continue
		}
		lines = append(lines, boxLine{
			Team: teamOf[p.PID], PID: p.PID, Min: p.GameMIN,
			TwoM: p.Game2GM, TwoA: p.Game2GA, FTM: p.GameFTM, FTA: p.GameFTA,
			Thr: p.Game3GM, ThrA: p.Game3GA, ORB: p.GameORB, DRB: p.GameDRB,
			AST: p.GameAST, STL: p.GameSTL, TOV: p.GameTOV, BLK: p.GameBLK, PF: p.GamePF,
		})
	}
	gb := gameBox{Visitor: gr.VisitorTeamID, Home: gr.HomeTeamID, Players: sortLines(lines)}
	for _, tb := range gr.TeamBoxes {
		score := tb.Q1 + tb.Q2 + tb.Q3 + tb.Q4
		for _, ot := range tb.OT {
			score += ot
		}
		if tb.IsHome {
			gb.HomeScore = score
		} else {
			gb.VisitorScore = score
		}
	}
	return gb
}

func writeJSON(path string, v any) error {
	data, err := json.Marshal(v)
	if err != nil {
		return fmt.Errorf("marshal %q: %w", path, err)
	}
	data = append(data, '\n')
	if err := os.WriteFile(path, data, 0o644); err != nil {
		return fmt.Errorf("write %q: %w", path, err)
	}
	return nil
}

// readFile opens path and applies a backup reader, wrapping any error with
// the path.
// readPlb reads a .plb depth chart into the ordinal -> entry map ToBundle takes.
// The sub ladder reads the minutes and the defender's game plan reads the
// settings, so a replay without the .plb leaves JSB's draws.
func readPlb(path string) (map[int]backup.PlbSlot, error) {
	f, err := os.Open(path)
	if err != nil {
		return nil, fmt.Errorf("open %q: %w", path, err)
	}
	defer func() { _ = f.Close() }()
	m, err := backup.ReadPlb(f)
	if err != nil {
		return nil, fmt.Errorf("parse %q: %w", path, err)
	}
	return m, nil
}

// readLeagueGameMinutes reads the league's real-life minutes per game from the
// .plr, which sets each game's base possession time.
func readLeagueGameMinutes(path string) (float64, error) {
	one := func(r io.Reader) ([]float64, error) {
		m, err := backup.ReadLeagueGameMinutes(r)
		return []float64{m}, err
	}
	out, err := readFile(path, one)
	if err != nil {
		return 0, err
	}
	return out[0], nil
}

func readFile[T any](path string, read func(io.Reader) ([]T, error)) ([]T, error) {
	f, err := os.Open(path)
	if err != nil {
		return nil, fmt.Errorf("open %q: %w", path, err)
	}
	defer func() { _ = f.Close() }()
	out, err := read(f)
	if err != nil {
		return nil, fmt.Errorf("parse %q: %w", path, err)
	}
	return out, nil
}

// seasonState is st as the sim.Season state it restores.
func (st practiceState) seasonState() sim.SeasonState {
	return sim.SeasonState{
		Healed: st.Healed, PlayoffHealed: st.PlayoffHealed, Games: st.Games, Ratings: st.Ratings,
		Confidence: st.Confidence, Conditioning: st.Conditioning, Lines: st.Lines,
	}
}

// practiceStateOf is the carried form of a sim.Season's state.
func practiceStateOf(st sim.SeasonState) practiceState {
	return practiceState{
		Healed: st.Healed, PlayoffHealed: st.PlayoffHealed, Games: st.Games, Ratings: st.Ratings,
		Confidence: st.Confidence, Conditioning: st.Conditioning, Lines: st.Lines,
	}
}

// realLifeGames gives each player's real-life games played, by PID.
func realLifeGames(players []backup.PlrPlayer) map[int]int {
	games := make(map[int]int, len(players))
	for _, p := range players {
		games[p.PID] = p.RealLifeGP
	}
	return games
}

// newConfidence holds what JSB's post-game confidence step reads, by team and in
// JSB's roster order.
func newConfidence(players []backup.PlrPlayer) map[int][]sim.ConfidenceSlot {
	sorted := slices.Clone(players)
	sort.SliceStable(sorted, func(i, j int) bool { return sorted[i].Ordinal < sorted[j].Ordinal })
	c := map[int][]sim.ConfidenceSlot{}
	for _, p := range sorted {
		if p.TeamID == 0 {
			continue
		}
		c[p.TeamID] = append(c[p.TeamID], sim.ConfidenceSlot{PID: p.PID, Row: sim.ConfidenceRow{
			Confidence: p.Confidence, Games: p.SeasonGP, Minutes: p.SeasonMIN,
			BaseGames: p.RealLifeGP, BaseMinutes: p.RealLifeMIN,
			ResultRating: p.Winner, Rating1: p.Intangibles, Rating2: p.Loyalty, Rating3: p.PlayingTime,
		}})
	}
	return c
}

// applyConfidence gives each player the confidence the games before left him with.
func applyConfidence(s *sim.Season, players []backup.PlrPlayer) {
	st := s.State().Confidence
	for i := range players {
		if l, ok := st[players[i].PID]; ok {
			players[i].Confidence = l.Confidence
		}
	}
}
