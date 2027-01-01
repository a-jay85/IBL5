package sim

import (
	"fmt"
	"maps"
	"math"
	"slices"
	"sort"
	"strconv"
	"strings"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/result"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// PlayoffDateHeal is how many games JSB heals every hurt player by after a
// playoff date's last game (0x4db1e5).
const PlayoffDateHeal = 3

// SeasonInputs is what a Season starts from.
type SeasonInputs struct {
	Players       []bundle.Player
	Ratings       map[int]int              // injury rating by PID
	Confidence    map[int][]ConfidenceSlot // by team, in JSB's roster order
	RealLifeGames map[int]int              // real-life games played by PID
	SeasonGames   int                      // the league's season length
}

// Season is what JSB's between-game steps read, kept current across the games
// of a run. PlayGame runs every step in JSB's order. The replay tool and the
// normal sim both play their games through it.
type Season struct {
	// players is a copy. Each InjuryGames counts from the save the .plr holds,
	// so a player hurt since then carries the games healed before that too.
	players []bundle.Player
	ratings map[int]int // injury rating by PID
	healed  int         // games healed by the last run

	playoffHealed int // games healed in the playoffs (healPlayoffs)

	realLifeGames map[int]int // real-life games played by PID
	seasonGames   int         // the league's season length

	confidence   seasonConfidence // JSB's post-game confidence rows
	conditioning map[int]int      // the last league date's conditioning rolls, by PID

	lines map[int]StatLine // cut records, by PID
}

// NewSeason starts a Season. It clones Players and copies Ratings, so the
// caller's data stays as it was.
func NewSeason(in SeasonInputs) *Season {
	s := &Season{
		players:       slices.Clone(in.Players),
		ratings:       make(map[int]int, len(in.Ratings)),
		realLifeGames: in.RealLifeGames,
		seasonGames:   in.SeasonGames,
		confidence:    in.Confidence,
	}
	maps.Copy(s.ratings, in.Ratings)
	return s
}

// SeasonState is the part of a Season that outlives a day.
type SeasonState struct {
	Healed int
	// PlayoffHealed is the games healed in the playoffs, PlayoffDateHeal a date.
	PlayoffHealed int
	Games         map[int]int // InjuryGames above 0, by PID
	Ratings       map[int]int // injury rating by PID

	Confidence map[int]ConfidenceLine // by PID

	// Conditioning is the roll of each player who healed on the last league
	// date, by PID.
	Conditioning map[int]int

	// Lines is the record of each player an injury stat cut has changed, by PID.
	Lines map[int]StatLine
}

// State is what the next day needs from s.
func (s *Season) State() SeasonState {
	st := SeasonState{Healed: s.healed, PlayoffHealed: s.playoffHealed, Games: map[int]int{}, Ratings: s.ratings, Confidence: s.confidence.state(), Conditioning: s.conditioning, Lines: s.lines}
	for _, p := range s.players {
		if p.InjuryGames > 0 {
			st.Games[p.PID] = p.InjuryGames
		}
	}
	return st
}

// Restore puts back what the day before left. A zero st changes nothing.
func (s *Season) Restore(st SeasonState) {
	s.healed = st.Healed
	s.playoffHealed = st.PlayoffHealed
	s.conditioning = st.Conditioning
	if len(st.Lines) > 0 {
		s.lines = maps.Clone(st.Lines)
	}
	maps.Copy(s.ratings, st.Ratings)
	s.confidence.restore(st.Confidence)
	for i := range s.players {
		if games, ok := st.Games[s.players[i].PID]; ok {
			s.players[i].InjuryGames = games
		}
	}
}

// ConfidenceByPID is each player's confidence, which scales his draw in the
// game settings pass.
func (s *Season) ConfidenceByPID() map[int]int { return s.confidence.byPID() }

// PlayGame plays g on a one-game copy of b and then runs JSB's between-game
// steps in JSB's order. heal is the healed-games count on a date's last game
// and 0 on every other game. opener marks a game of a playoff round's first series.
func (s *Season) PlayGame(b bundle.Bundle, g bundle.Game, r *rng.RNG, records *EnergyRecords, heal int, opener bool) (result.GameResult, error) {
	b1 := b
	b1.Schedule = []bundle.Game{g}
	// Every recorded game opens with JSB's game settings pass (60 draws, plus one
	// per rebound focus), so it runs on the same RNG before the game's own draws.
	settings, err := GameStartPass(b.Players, g, s.confidence.byPID(), r)
	if err != nil {
		return result.GameResult{}, err
	}
	res, err := SimulateWith(b1, 0, Options{RNG: r, EnergyRecords: records, CutInPlace: true, SettingsDraws: settings})
	if err != nil {
		return result.GameResult{}, err
	}
	gr := res.Games[0]
	s.addGame(gr, b.Players)
	playoffs := g.GameType == bundle.GameTypePlayoff
	// A playoff date's healing comes right after the final play (0x4db1e5). A
	// league date's comes last, with the trades.
	if heal > 0 && playoffs {
		s.healPlayoffs(heal, r)
	}
	// JSB rolls both teams' post-game amounts right after the final play.
	PostGamePass(r)
	// The home team's ticket, box, club and parking sales come next.
	HomeGatePass(r)
	// Then JSB rolls every player's confidence. A playoff game leaves it and the
	// season lines alone (0x4faa24).
	if !playoffs {
		s.confidence.addGame(gr, b.Players, r)
	}
	// An injury may have cut the hurt player's record in b.Players.
	for _, in := range gr.Injuries {
		s.keepLine(in.PID, b.Players, s.players)
	}
	// The date's last game is followed by a conditioning roll for each player
	// whose injury just healed, then JSB's computer trades, and then
	// an injury roll for every healthy player.
	if heal > 0 && !playoffs {
		s.condition(heal, r)
		if TradesOpen(g.Date) {
			TradePass(s.players, heal, r)
		}
		for pid := range s.run(heal, r) {
			s.keepLine(pid, s.players, b.Players)
		}
	}
	// The playoffs have no trades, and the injury rolls follow a game of the
	// round's first series instead.
	if playoffs && opener {
		for pid := range s.roll(r) {
			s.keepLine(pid, s.players, b.Players)
		}
	}
	return gr, nil
}

// TradesOpen reports whether JSB's computer still makes trades after a game on
// date ("MM-DD" or "YYYY-MM-DD"). The full-season recording rec-20261213-0731
// shows trade rolls after every league date through 02-28 and none from 03-01
// to the end of the season, so the trade deadline is the end of February. A
// date that does not parse leaves trades open.
func TradesOpen(date string) bool {
	parts := strings.Split(date, "-")
	if len(parts) < 2 {
		return true
	}
	month, errM := strconv.Atoi(parts[len(parts)-2])
	_, errD := strconv.Atoi(parts[len(parts)-1])
	if errM != nil || errD != nil {
		return true
	}
	return month >= 10 || month <= 2
}

// addGame records what one game changed: everyone on its two game rosters now
// has the game's injury rating, and its hurt players are out. players is the
// list the game was played from. A player too far down his team's records to
// dress keeps the rating he had.
func (s *Season) addGame(gr result.GameResult, players []bundle.Player) {
	for _, team := range []int{gr.VisitorTeamID, gr.HomeTeamID} {
		for _, p := range GameRoster(players, team) {
			s.ratings[p.PID] = p.DF8
		}
	}
	missed := make(map[int]int, len(gr.Injuries))
	for _, in := range gr.Injuries {
		missed[in.PID] = in.GamesMissed
	}
	for i := range s.players {
		p := &s.players[i]
		if p.TeamID != gr.VisitorTeamID && p.TeamID != gr.HomeTeamID {
			continue
		}
		if games, ok := missed[p.PID]; ok {
			p.InjuryGames = games + s.healedGames()
		}
	}
}

// condition rolls the conditioning of each player whose injury heals on this
// date. JSB puts everyone else back to 100 on the same date, so the rolls of
// the date before are dropped.
func (s *Season) condition(heal int, r *rng.RNG) {
	s.conditionBy(ConditioningRoll, heal, r)
}

// conditionBy is condition with the roll to use.
func (s *Season) conditionBy(roll func(games, seasonGames int, r *rng.RNG) int, heal int, r *rng.RNG) {
	s.conditioning = map[int]int{}
	for _, p := range s.players {
		if p.InjuryGames > 0 && p.InjuryGames == heal {
			s.conditioning[p.PID] = roll(s.realLifeGames[p.PID], s.seasonGames, r)
		}
	}
}

// healPlayoffs heals every hurt player by games after a playoff date's last
// game, with the same conditioning rolls as a league date.
func (s *Season) healPlayoffs(games int, r *rng.RNG) {
	s.playoffHealed += games
	s.conditionBy(PlayoffConditioningRoll, s.healedGames(), r)
}

// healedGames is how many games JSB has healed the hurt players by.
func (s *Season) healedGames() int { return s.healed + s.playoffHealed }

// run rolls the practice injuries after a league date's last game. heal is
// the healed-games count for that game. It returns the games each hurt player
// misses, by PID.
func (s *Season) run(heal int, r *rng.RNG) map[int]int {
	s.healed = heal
	return s.roll(r)
}

// roll rolls the practice injuries. It returns the games each hurt player
// misses, by PID.
func (s *Season) roll(r *rng.RNG) map[int]int {
	heal := s.healedGames()
	hurt := make(map[int]int)
	for _, in := range PracticeInjuryPass(s.players, s.ratings, heal, r) {
		hurt[in.PID] = in.Games
	}
	for i := range s.players {
		if games, ok := hurt[s.players[i].PID]; ok {
			s.players[i].InjuryGames = games + heal
		}
	}
	return hurt
}

// ConfidenceLine is one player's confidence and season line.
type ConfidenceLine struct {
	Confidence int `json:"confidence"`
	Games      int `json:"games"`
	Minutes    int `json:"minutes"`
}

// ConfidenceSlot is one player's place in his team's confidence rows.
type ConfidenceSlot struct {
	PID int
	Row ConfidenceRow
}

// seasonConfidence holds what JSB's post-game confidence step reads, by team and
// in JSB's roster order. JSB moves a player's confidence after each of his
// team's games, and the next game's rates use the new one. Nil means no players.
type seasonConfidence map[int][]ConfidenceSlot

func (c seasonConfidence) state() map[int]ConfidenceLine {
	st := map[int]ConfidenceLine{}
	for _, team := range c {
		for _, p := range team {
			st[p.PID] = ConfidenceLine{p.Row.Confidence, p.Row.Games, p.Row.Minutes}
		}
	}
	return st
}

func (c seasonConfidence) restore(st map[int]ConfidenceLine) {
	for _, team := range c {
		for i := range team {
			if l, ok := st[team[i].PID]; ok {
				team[i].Row.Confidence, team[i].Row.Games, team[i].Row.Minutes = l.Confidence, l.Games, l.Minutes
			}
		}
	}
}

// byPID is each player's confidence, which scales his draw in the game settings pass.
func (c seasonConfidence) byPID() map[int]int {
	out := make(map[int]int)
	for _, team := range c {
		for _, p := range team {
			out[p.PID] = p.Row.Confidence
		}
	}
	return out
}

// boxMinutes gives each player's minutes in a game and both team scores. A
// score is Q1+Q2+Q3+Q4 plus every OT period of that side's TeamBox.
func boxMinutes(gr result.GameResult) (minutes map[int]int, visitor, home int) {
	minutes = make(map[int]int, len(gr.PlayerBoxes))
	for _, p := range gr.PlayerBoxes {
		if p.GameMIN == 0 {
			continue
		}
		minutes[p.PID] = p.GameMIN
	}
	for _, tb := range gr.TeamBoxes {
		score := tb.Q1 + tb.Q2 + tb.Q3 + tb.Q4
		for _, ot := range tb.OT {
			score += ot
		}
		if tb.IsHome {
			home = score
		} else {
			visitor = score
		}
	}
	return minutes, visitor, home
}

// addGame adds one game to both teams' season lines and then runs JSB's
// confidence step on them. JSB fills the rows from the two game rosters, so a
// player who is hurt or held out of the game takes no row, and the player after
// him moves up one.
func (c seasonConfidence) addGame(gr result.GameResult, players []bundle.Player, r *rng.RNG) {
	onRoster := make(map[int]bool, len(players))
	for _, team := range []int{gr.VisitorTeamID, gr.HomeTeamID} {
		for _, p := range GameRoster(players, team) {
			onRoster[p.PID] = true
		}
	}
	minutes, visitorScore, homeScore := boxMinutes(gr)
	rows := func(team []ConfidenceSlot) (idx []int, out []ConfidenceRow) {
		for i := range team {
			if !onRoster[team[i].PID] {
				continue
			}
			if m := minutes[team[i].PID]; m > 0 {
				team[i].Row.Games++
				team[i].Row.Minutes += m
			}
			idx = append(idx, i)
			out = append(out, team[i].Row)
		}
		return idx, out
	}
	visitors, home := c[gr.VisitorTeamID], c[gr.HomeTeamID]
	firstIdx, firstRows := rows(visitors)
	secondIdx, secondRows := rows(home)
	first, second := ConfidencePass(firstRows, secondRows, visitorScore, homeScore, r)
	for i, v := range first {
		visitors[firstIdx[i]].Row.Confidence = v
	}
	for i, v := range second {
		home[secondIdx[i]].Row.Confidence = v
	}
}

// StatLine is the part of a player record an injury stat cut changes
// (injuryStatLossDraws): the 13 real-life season counts and the eight play
// ratings. JSB keeps the cut record for the rest of the run, so a Season keeps
// each cut line and a replay carries it to the days after.
type StatLine struct {
	FGM int `json:"fgm"`
	FGA int `json:"fga"`
	FTM int `json:"ftm"`
	FTA int `json:"fta"`
	TGM int `json:"3gm"`
	TGA int `json:"3ga"`
	ORB int `json:"orb"`
	REB int `json:"reb"`
	AST int `json:"ast"`
	STL int `json:"stl"`
	TVR int `json:"tvr"`
	BLK int `json:"blk"`
	PF  int `json:"pf"`

	OO int `json:"oo"`
	DO int `json:"do"`
	PO int `json:"po"`
	TO int `json:"to"`
	OD int `json:"od"`
	DD int `json:"dd"`
	PD int `json:"pd"`
	TD int `json:"td"`
}

// StatLineOf is the cut-able part of p.
func StatLineOf(p bundle.Player) StatLine {
	return StatLine{
		FGM: p.RealLifeFGM, FGA: p.RealLifeFGA, FTM: p.RealLifeFTM, FTA: p.RealLifeFTA,
		TGM: p.RealLife3GM, TGA: p.RealLife3GA, ORB: p.RealLifeORB, REB: p.RealLifeREB,
		AST: p.RealLifeAST, STL: p.RealLifeSTL, TVR: p.RealLifeTVR, BLK: p.RealLifeBLK,
		PF: p.RealLifePF,
		OO: p.OO, DO: p.DriveOff, PO: p.PO, TO: p.TransOff,
		OD: p.OD, DD: p.DD, PD: p.PD, TD: p.TD,
	}
}

// ToBundle writes l over p.
func (l StatLine) ToBundle(p *bundle.Player) {
	p.RealLifeFGM, p.RealLifeFGA, p.RealLifeFTM, p.RealLifeFTA = l.FGM, l.FGA, l.FTM, l.FTA
	p.RealLife3GM, p.RealLife3GA, p.RealLifeORB, p.RealLifeREB = l.TGM, l.TGA, l.ORB, l.REB
	p.RealLifeAST, p.RealLifeSTL, p.RealLifeTVR, p.RealLifeBLK = l.AST, l.STL, l.TVR, l.BLK
	p.RealLifePF = l.PF
	p.OO, p.DriveOff, p.PO, p.TransOff = l.OO, l.DO, l.PO, l.TO
	p.OD, p.DD, p.PD, p.TD = l.OD, l.DD, l.PD, l.TD
}

// keepLine records pid's line from the list that was cut and copies it into
// the other list, so the day's later games and practice rolls read the cut too.
func (s *Season) keepLine(pid int, from, to []bundle.Player) {
	for _, p := range from {
		if p.PID != pid {
			continue
		}
		l := StatLineOf(p)
		if s.lines == nil {
			s.lines = make(map[int]StatLine)
		}
		s.lines[pid] = l
		for i := range to {
			if to[i].PID == pid {
				l.ToBundle(&to[i])
			}
		}
		return
	}
}

// Matchup is two teams, the lower id first.
type Matchup [2]int

// NewMatchup orders a and b.
func NewMatchup(a, b int) Matchup { return Matchup{min(a, b), max(a, b)} }

// OpeningSeries gives the first series of each playoff round. JSB plays a
// round's series in one fixed order on every date, and it rolls practice
// injuries after the game in the first place (0x442dbf). A date with no game in
// that series gets no rolls.
//
// games is every game of the season so far, in the order JSB played them. A team
// meets one new opponent a round, so a series' round is one more than the
// opponents its teams had before.
func OpeningSeries(games []bundle.Game) map[Matchup]bool {
	openers := map[Matchup]bool{}
	seen := map[Matchup]bool{}
	opponents := map[int]int{}
	opened := map[int]bool{}
	for _, g := range games {
		m := NewMatchup(g.VisitorTeamID, g.HomeTeamID)
		if g.GameType != bundle.GameTypePlayoff || seen[m] {
			continue
		}
		seen[m] = true
		round := max(opponents[m[0]], opponents[m[1]]) + 1
		opponents[m[0]]++
		opponents[m[1]]++
		if !opened[round] {
			opened[round] = true
			openers[m] = true
		}
	}
	return openers
}

// bundleSeasonGames is the season length a bundle carries no value for: the
// default for the normal sim's conditioning roll.
const bundleSeasonGames = 82

// scheduleHeals gives each game's heal for PlayGame. A date's games must sit
// together in the schedule; a date that comes back after another date is an error.
// A league date's last game gets the running league-date count, a playoff date's
// last game gets PlayoffDateHeal, and every other game gets 0. It never sorts, so
// the output keeps schedule order. A date's type comes from its last game.
func scheduleHeals(games []bundle.Game) ([]int, error) {
	heals := make([]int, len(games))
	seen := make(map[string]bool)
	leagueDates := 0
	for k, g := range games {
		if k > 0 && games[k-1].Date == g.Date {
			continue
		}
		if seen[g.Date] {
			return nil, fmt.Errorf("schedule date %q comes back after %q; the schedule must list each date's games together", g.Date, games[k-1].Date)
		}
		seen[g.Date] = true
	}
	for k, g := range games {
		if k+1 < len(games) && games[k+1].Date == g.Date {
			continue
		}
		if g.GameType == bundle.GameTypePlayoff {
			heals[k] = PlayoffDateHeal
			continue
		}
		leagueDates++
		heals[k] = leagueDates
	}
	return heals, nil
}

// withSeasonStandIns returns b with everything a season run reads filled in: the
// rating stand-ins (withRatingStandIns) and the stand-in record numbers. The
// run must play from this bundle and the Season must hold it, so a game's injury
// ratings and stat cuts land on the players the next game reads. The caller's
// players are not changed. A second call changes nothing.
func withSeasonStandIns(b bundle.Bundle) bundle.Bundle {
	b = withRatingStandIns(b)
	b.Players = withStandInOrdinals(b.Players)
	return b
}

// withStandInOrdinals returns a copy of players with league record numbers when
// no player carries one, as on the website's bundle. Each team's players take
// that team's block of teamSlots records, in bundle order. A free agent
// (teamid 0) and a player past his team's block keep 0, since the next
// number would sit in another team's block. If any player carries a number,
// the copy is unchanged.
func withStandInOrdinals(players []bundle.Player) []bundle.Player {
	out := slices.Clone(players)
	if slices.ContainsFunc(out, func(p bundle.Player) bool { return p.Ordinal != 0 }) {
		return out
	}
	used := map[int]int{}
	for i := range out {
		team := out[i].TeamID
		if team < 1 || used[team] == teamSlots {
			continue
		}
		used[team]++
		out[i].Ordinal = (team-1)*teamSlots + used[team]
		out[i].StandInOrdinal = true
	}
	return out
}

// newBundleSeason starts a Season from a bundle that carries no season state.
// b is the bundle the run plays, after withSeasonStandIns. The inputs the
// website's bundle lacks take documented defaults: confidence 0, season
// games and minutes counted from 0 at the run's start, winner, loyalty and
// playing-time ratings 0, a season of bundleSeasonGames, the injury rating of
// withRatingStandIns, and the record numbers of withStandInOrdinals. With those
// numbers PracticeInjuryPass and TradePass see the players, and the
// bench-recovery cap (teamState.settlePlayer) reads teams 1 and 2 as JSB's does.
func newBundleSeason(b bundle.Bundle) *Season {
	ratings := make(map[int]int, len(b.Players))
	realLifeGames := make(map[int]int, len(b.Players))
	for _, p := range b.Players {
		ratings[p.PID] = p.DF8
		realLifeGames[p.PID] = p.RealLifeGP
	}
	// A player with no record number comes after the numbered ones.
	record := func(p bundle.Player) int {
		if p.Ordinal == 0 {
			return math.MaxInt
		}
		return p.Ordinal
	}
	sorted := slices.Clone(b.Players)
	sort.SliceStable(sorted, func(i, j int) bool { return record(sorted[i]) < record(sorted[j]) })
	conf := map[int][]ConfidenceSlot{}
	for _, p := range sorted {
		if p.TeamID == 0 {
			continue
		}
		conf[p.TeamID] = append(conf[p.TeamID], ConfidenceSlot{PID: p.PID, Row: ConfidenceRow{
			BaseGames: p.RealLifeGP, BaseMinutes: p.RealLifeMIN, Rating1: p.Intangibles,
		}})
	}
	return NewSeason(SeasonInputs{
		Players:       b.Players,
		Ratings:       ratings,
		Confidence:    conf,
		RealLifeGames: realLifeGames,
		SeasonGames:   bundleSeasonGames,
	})
}

// prepare sets each play-bundle player's injury games to what is left after the
// games healed so far, so a hurt player sits out until he heals. players is the
// play bundle's list, in the same order as s.players.
func (s *Season) prepare(players []bundle.Player) {
	healed := s.healedGames()
	for i := range players {
		players[i].InjuryGames = max(0, s.players[i].InjuryGames-healed)
	}
}

// minGamePlayers is the fewest players the kernel can play a team with. With
// fewer on the game roster, a game can loop forever.
const minGamePlayers = 5

// checkGameRosters returns an error when a team in g cannot put minGamePlayers
// on the floor by the kernel's own rule (GameRoster).
func checkGameRosters(players []bundle.Player, g bundle.Game) error {
	for _, team := range []int{g.VisitorTeamID, g.HomeTeamID} {
		if n := len(GameRoster(players, team)); n < minGamePlayers {
			return fmt.Errorf("team %d has %d players able to play, want at least %d", team, n, minGamePlayers)
		}
	}
	return nil
}

// RunSeason plays every game of b in schedule order through PlayGame, on one
// seeded stream, and hands each result to emit as soon as it is played. It stops
// with an error before a game that a team has too few healthy players for.
func RunSeason(b bundle.Bundle, seed uint64, emit func(result.GameResult) error) error {
	return runSeason(b, rng.New(seed), func(_ *Season, gr result.GameResult) error { return emit(gr) })
}

func runSeason(b bundle.Bundle, r *rng.RNG, after func(*Season, result.GameResult) error) error {
	heals, err := scheduleHeals(b.Schedule)
	if err != nil {
		return err
	}
	b = withSeasonStandIns(b)
	s := newBundleSeason(b)
	openers := OpeningSeries(b.Schedule)
	play := b
	play.Players = slices.Clone(b.Players)
	records := &EnergyRecords{}
	for k, g := range b.Schedule {
		s.prepare(play.Players)
		if err := checkGameRosters(play.Players, g); err != nil {
			return fmt.Errorf("game %d (%s): %w", k, g.Date, err)
		}
		gr, err := s.PlayGame(play, g, r, records, heals[k], openers[NewMatchup(g.VisitorTeamID, g.HomeTeamID)])
		if err != nil {
			return fmt.Errorf("game %d (%s): %w", k, g.Date, err)
		}
		if err := after(s, gr); err != nil {
			return err
		}
	}
	return nil
}
