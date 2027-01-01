// Package bundle defines the engine's input contract: the simulation "bundle"
// the PHP side builds from the database (or, for validation, from a historical
// backup .plr) and hands to the engine as JSON on stdin.
//
// JSON tags deliberately match the source-of-truth ibl_plr column names so the
// PHP bundle-builder (a later PR) maps 1:1 with no translation layer.
package bundle

import (
	"encoding/json"
	"errors"
	"fmt"
)

// GameType is the JSB game-type flag (CEngine+0x63b4 in the decompile). Only the
// values IBL actually runs are valid: 2/3 regular season, 4 playoff, 5/6
// all-star game. Exhibition (1) is intentionally rejected — IBL never runs it.
type GameType int

const (
	GameTypeRegular    GameType = 2
	GameTypeRegularAlt GameType = 3
	GameTypePlayoff    GameType = 4
	GameTypeAllStarA   GameType = 5
	GameTypeAllStarB   GameType = 6
)

func (g GameType) valid() bool {
	switch g {
	case GameTypeRegular, GameTypeRegularAlt, GameTypePlayoff, GameTypeAllStarA, GameTypeAllStarB:
		return true
	}
	return false
}

// UnmarshalJSON decodes an integer game-type and rejects any value IBL does not
// use, so a bad game_type fails fast at the contract boundary rather than deep
// in the sim.
func (g *GameType) UnmarshalJSON(data []byte) error {
	var v int
	if err := json.Unmarshal(data, &v); err != nil {
		return fmt.Errorf("game_type: %w", err)
	}
	gt := GameType(v)
	if !gt.valid() {
		return fmt.Errorf("game_type: unknown value %d (valid: 2,3 regular; 4 playoff; 5,6 all-star)", v)
	}
	*g = gt
	return nil
}

// Team identifies one franchise in the bundle.
//
// DRBRate/ASTRate are the per-48 team defensive-rebound and assist rates that feed
// the JSB Branch-B usage-shrink (sim/bucketweights.go): the usage target is
// TransOff × (DRBRate + ASTRate) × 0.2 × 0.04. They are (Σ_player season_DRB /
// Σ_player season_GP)×48 and (Σ_player season_AST / Σ_player season_GP)×44 — the
// faithful JSB accumulation (COMPOSITE_DOUBLES_TRACE.md §1; team[+0xDC0]/[+0xDD0]).
// The backup-driven calibration path populates them (backup.ToBundle); the DB-built
// bundle leaves them 0 (Branch-B inert there) until a future PR wires DB rates.
// JSON tags drb_rate/ast_rate match the prospective PHP bundle columns.
type Team struct {
	TeamID  int     `json:"teamid"`
	Name    string  `json:"name"`
	DRBRate float64 `json:"drb_rate"`
	ASTRate float64 `json:"ast_rate"`
	// DF0 is the team +0xDF0 defensive-foul aggregate ΣPF/D×48 (D = integer
	// ΣMIN/5 over the full roster, backup.teamDF0). nil when the roster has no
	// real-life minutes; the sim then keeps the rating-path bucket-3 weight.
	DF0 *float64 `json:"df0,omitempty"`
	// StrategyAdj is the raw staff value JSB reads at +0x12c of the team's
	// coach record (1..5, 3 neutral; see backup.ReadStaffAdj). 0 means absent
	// and maps to no adjust, so bundles without the key behave as before.
	StrategyAdj int `json:"strategy_adj,omitempty"`
	// Staff holds the raw staff values that shift ratings on each trip. nil
	// means the league does not use its own staff, and no rating moves.
	Staff *TeamStaff `json:"staff,omitempty"`
	// Pace is what JSB's base-time routine reads from the team. nil when the
	// builder had no league minutes per game (Bundle.LeagueGameMinutes), and
	// the sim then runs its constant base time.
	Pace *TeamPace `json:"pace,omitempty"`
}

// TeamStaff is the seven raw staff values JSB turns into rating shifts
// (sim/staffshift.go), read from the team's coach record at +0x63d8. Each is
// 1..5 with 3 neutral. 0 means a blank field and moves nothing. The JSON keys
// match the Player rating each value moves.
type TeamStaff struct {
	OO       int `json:"oo"`          // +0x120
	DriveOff int `json:"r_drive_off"` // +0x124
	PO       int `json:"po"`          // +0x128
	OD       int `json:"od"`          // +0x130
	DD       int `json:"dd"`          // +0x134
	PD       int `json:"pd"`          // +0x138
	TD       int `json:"td"`          // +0x13c
}

// TeamPace is the part of a team's block that sets the game's base possession
// time (sim/tempo.go): seven rates, named by their record offsets, and the
// game roster's real-life minutes per game.
type TeamPace struct {
	D70 float64 `json:"d70"` // free-throw composite
	D88 float64 `json:"d88"` // 2PA/48
	DA8 float64 `json:"da8"` // 3PA/48
	DB8 float64 `json:"db8"` // ORB/48
	DC0 float64 `json:"dc0"` // DRB/48
	DD0 float64 `json:"dd0"` // STL/44
	DD8 float64 `json:"dd8"` // TOV/48
	// GameMinutes is the roster's real-life MIN, plus one for each empty
	// roster slot, over its real-life GP.
	GameMinutes float64 `json:"game_minutes"`
}

// Player carries the source-of-truth ratings from ibl_plr plus depth-chart
// settings. JSON tags equal the ibl_plr column names exactly.
type Player struct {
	PID    int    `json:"pid"`
	Name   string `json:"name"`
	TeamID int    `json:"teamid"`
	// Ordinal is the player's league record number, 1 to 1440, from the .plr:
	// franchise N holds records 30(N-1)+1 to 30N. The bench-recovery cap
	// (sim/energy.go) reads it. 0 on a bundle built without a .plr.
	Ordinal int `json:"ordinal,omitempty"`
	// StandInOrdinal marks an Ordinal the sim made up because the bundle has no
	// .plr records (sim.withStandInOrdinals). The closing refill ignores it.
	StandInOrdinal bool `json:"-"`
	// Pos is the roster position text, trimmed (PG, SG, SF, PF, C). The sub
	// ladder reads it. Empty on a bundle built without a .plr.
	Pos string `json:"pos,omitempty"`

	// ODPT ratings, 1-9 scale (paired order: offense/defense per play type).
	OO       int `json:"oo"`          // outside offense
	OD       int `json:"od"`          // outside defense
	DriveOff int `json:"r_drive_off"` // drive offense
	DD       int `json:"dd"`          // drive defense
	PO       int `json:"po"`          // post offense
	PD       int `json:"pd"`          // post defense
	TransOff int `json:"r_trans_off"` // transition offense
	TD       int `json:"td"`          // transition defense

	// Main ratings, 0-99 scale.
	FGA  int `json:"r_fga"`
	FGP  int `json:"r_fgp"`
	FTA  int `json:"r_fta"`
	FTP  int `json:"r_ftp"`
	TGA  int `json:"r_3ga"`
	TGP  int `json:"r_3gp"`
	ORB  int `json:"r_orb"`
	DRB  int `json:"r_drb"`
	AST  int `json:"r_ast"`
	STL  int `json:"r_stl"`
	TVR  int `json:"r_tvr"`
	BLK  int `json:"r_blk"`
	Foul int `json:"r_foul"`

	// Real-life / previous-season counting-stat sums — the engine's per-48-MINUTE
	// rate inputs. JSON tags match PHP PlrParserService rl_* columns; the Go backup
	// assembler populates them from the static real-life .plr block (offsets 52-111).
	// Absent/zero MINUTES — rookie or un-wired bundle — falls back to rating stand-ins.
	//
	// Shot-volume rate inputs (D88/DB8/D70 = (stat/MIN)×48) for the 2pt-bucket
	// composite: RealLifeMIN/FGA/FTA/3GA/ORB. RealLifeFGA is total FG attempts (incl. 3PA).
	// RealLifeGP and RealLife3GA also feed the league 2PA/48 shot baseline
	// (sim/shotdecision.go leagueShotBaseline).
	//
	// Quality composite inputs for defQ/offQ (sim/teamquality.go):
	// RealLifeSTL (STL/MIN×44) and RealLifeTVR (TOV/MIN×48) — the faithful per-player
	// J22 wiring. PHP PlrParserService already emits rl_stl/rl_tvr; these JSON tags are
	// the matching Go half. Zero MINUTES → rating stand-in fallback (RealLifeMIN==0 guard).
	//
	// RealLifePF (PF, .plr offset 108) feeds the per-team DF0 = ΣPF/D×48 defensive
	// foul aggregate (bundle.Team.DF0) and the league PF/48 calibration.
	RealLifeGP  int `json:"rl_gp"`
	RealLifeMIN int `json:"rl_min"`
	RealLifeFGA int `json:"rl_fga"`
	RealLifeFTA int `json:"rl_fta"`
	RealLife3GA int `json:"rl_3ga"`
	RealLifeORB int `json:"rl_orb"`
	RealLifeSTL int `json:"rl_stl"`
	RealLifeTVR int `json:"rl_tvr"`
	RealLifeFGM int `json:"rl_fgm"`
	RealLife3GM int `json:"rl_3gm"`
	RealLifeBLK int `json:"rl_blk"`
	RealLifeAST int `json:"rl_ast"`
	RealLifePF  int `json:"rl_pf"`
	// RealLifeFTM and RealLifeREB (FTM, total rebounds) complete the season
	// line an injury can cut (sim/injury.go injuryStatLossDraws). The bundle
	// rates do not read them.
	RealLifeFTM int `json:"rl_ftm,omitempty"`
	RealLifeREB int `json:"rl_reb,omitempty"`

	// Per-player derived make-rate composites computed at bundle-build time
	// (backup/assemble.go toBundlePlayer). D80/D60/D64 are per-mille values;
	// DE8 is the Confidence-projected BLK/MIN×48. Zero when the player has no real-life counting-stat data
	// (rookies, DB-built bundles) — shotdecision.go falls back to fgpToPermille
	// for D64==0 and D60==0 (mirror of shotBaselineOrFallback).
	//
	// D80 = round(3GM/3GA×1000), 0 if 3GA≤0       [3pt make %‰]
	// D60 = round((FGM-3GM)/(FGA-3GA)×1000), 0 if (FGA-3GA)≤0  [2pt make %‰]
	// D64 is JSB's +0xD64 2pt base, built by assemble.go firstPass from the
	// Confidence-projected season line and the league PF/TOV/FTA per-48 table.
	// When it is 0, sim computeD64Base builds a shot-time stand-in instead.
	// D68 = round(FTM/FTA×1000) over the same projected line, 0 if FTA≤0  [FT make %‰].
	// The free-throw roll reads it when Composites is set.
	// DE8 = int(f×BLK)/MIN×48, 0 if MIN≤0      [blocks per 48 min; f = Confidence projection]
	D80 int     `json:"d80"`
	D60 int     `json:"d60"`
	D64 int     `json:"d64"`
	D68 int     `json:"d68"`
	DE8 float64 `json:"de8"`
	// DD0 and DD8 are JSB's +0xDD0 and +0xDD8: the Confidence-projected
	// STL/MIN×44 and TOV/MIN×48, built in backup/seasoncomposites.go. The steal
	// roll (sim/steal.go) reads them. DD8 is the raw turnover rate, before the
	// usage shrink JSB applies to +0xDE0. Both are zero when the player has no
	// real-life minutes, and the steal roll then uses its rating stand-in.
	//
	// DD0 = int(f×STL)/MIN×44, DD8 = int((2−f)×TOV)/MIN×48
	DD0 float64 `json:"dd0"`
	DD8 float64 `json:"dd8"`
	// DF0 is JSB's +0xDF0: the Confidence-projected foul rate
	// (PF − TOV/10)/MIN×48, both counts projected and the tenth truncated,
	// built in backup/seasoncomposites.go. The defender pick
	// (sim/rebound.go selectDefender) weighs it. Zero when the player has no
	// real-life minutes.
	DF0 float64 `json:"df0"`
	// DE0 is JSB's +0xDE0: the turnover rate after the usage shrink, which
	// scales it by (sum − target)/sum where the target grows with the
	// player's TO rating and the team's DRB and STL rates
	// (backup/seasoncomposites.go usageShrink). sim tovRate reads it. Zero
	// when the player has no real-life minutes.
	DE0 float64 `json:"de0,omitempty"`
	// Composites is set when D70, DB8, D78 and D90 hold JSB's first-pass
	// +0xD70, +0xDB8, +0xD78 and +0xD90, built in backup/seasoncomposites.go
	// from the Confidence-projected season line and the bundle's own league
	// PF/TOV/FTA per-48 table. The play-outcome weights, the code-3 chain, the
	// matchup and rebound reads all take these. When it is false (no real-life
	// minutes, or no league table) the sim keeps its rating and real-life
	// stand-ins.
	//
	// D70 = FTA·S/MIN×48 with S = (PF48·5 − TOV48·0.5)/(FTA48·5) over the league table
	// DB8 = int(f×ORB)/MIN×48
	// DC0 = (int(f×REB) − int(f×ORB))/MIN×48
	// D90 = D88 − D88/(D70+D88)·DB8·(D88/(DB8+D88)·0.5 + 0.25)
	//
	// DB8 and DC0 are the offensive and defensive rebound rates the team
	// rebound pick and the rebounder pick weigh (sim/rebound.go reboundRating).
	Composites bool    `json:"composites,omitempty"`
	D70        float64 `json:"d70,omitempty"`
	DB8        float64 `json:"db8,omitempty"`
	DC0        float64 `json:"dc0,omitempty"`
	D78        float64 `json:"d78,omitempty"`
	D90        float64 `json:"d90,omitempty"`
	// DB0 is JSB's +0xDB0, the three-point attempt rate, after one game's
	// depth-chart settings. Only the sim sets it. 0 means the season rate.
	DB0 float64 `json:"-"`
	// DF8 is JSB's +0xDF8 injury rating, built in backup/seasoncomposites.go
	// (df8Code) from the games missed in the real-life season and the workload
	// in the games played. It runs from 2 to 5, and a higher value hurts the
	// player more often and for longer. Zero means no rating, and the player is
	// never hurt, except that the sim fills it in for a rating-only bundle
	// (sim withRatingStandIns).
	DF8 int `json:"df8,omitempty"`
	// DefAST48 is the defender's f-projected assists-per-48-min career rate
	// (RealLifeAST/RealLifeMIN×48), feeding the matchupQuality Phase 3 MATCHED
	// term (matchup.go): (DefAST48 − LeagueAST48ByPos[pos]) · 0.8 · fatigue
	// (RE artifact §5, +0xDC8). Same STL/MIN×44 → RealLifeSTL precedent used by
	// defQ/offQ (teamquality.go). Zero MINUTES → AST-rating stand-in fallback
	// (RealLifeMIN==0 guard), identical to the RealLifeSTL/RealLifeTVR pattern.
	DefAST48 float64 `json:"def_ast48"`
	// NonMatchedTerm is the Phase 3 NON-MATCHED term (+0x350) as FUN_004cfa50
	// bakes it for each game, before that game's home/away factor (assemble.go).
	// The sim scales it by the factor (teammateTermFactors).
	// Precedent: DE8 is likewise a build-time derived float, not a raw column.
	NonMatchedTerm float64 `json:"non_matched_term"`

	// Attributes.
	Age int `json:"age"`
	// Stamina is JSB's tip-off energy (+0xDFC) from backup.tipoffEnergy; box seeding and restoreFull read it.
	// A rating-only bundle sends the 0-40 database rating, which the sim scales (withRatingStandIns).
	Stamina int `json:"stamina"`
	Clutch  int `json:"clutch"`
	// MatchupRating is the ball handler's rating in the matchup quality
	// calculator (JSB record +0x210, .plr offset 138). Zero means the bundle
	// carries none, and the engine falls back to FGP.
	MatchupRating int `json:"matchup_rating,omitempty"`
	Consistency   int `json:"consistency"`
	Talent        int `json:"talent"`
	Skill         int `json:"skill"`
	Intangibles   int `json:"intangibles"`
	// Valuation is JSB's player valuation (record +0x540). The sub ladder
	// breaks a starter tie with it. 0 on a bundle built without a .plr.
	Valuation float64 `json:"valuation,omitempty"`
	// Exp is years of experience (JSB record +0x700). The sim's per-game
	// teammate-term factor weighs it by Intangibles.
	Exp  int `json:"exp,omitempty"`
	Peak int `json:"peak"`

	// Depth-chart settings.
	DCMinutes       int `json:"dc_minutes"`
	DCPGDepth       int `json:"dc_pg_depth"`
	DCSGDepth       int `json:"dc_sg_depth"`
	DCSFDepth       int `json:"dc_sf_depth"`
	DCPFDepth       int `json:"dc_pf_depth"`
	DCCDepth        int `json:"dc_c_depth"`
	DCCanPlayInGame int `json:"dc_can_play_in_game"`
	// InjuryGames is JSB's +0x138, the team games an injured player still has to
	// miss. Above 0 the substitution sweep passes over the player.
	InjuryGames int `json:"injury_games,omitempty"`
	DCOf        int `json:"dc_of"`
	DCDf        int `json:"dc_df"`
	DCOi        int `json:"dc_oi"`
	DCDi        int `json:"dc_di"`
	DCBh        int `json:"dc_bh"`
}

// Game is one scheduled matchup to simulate.
type Game struct {
	HomeTeamID    int      `json:"home_team_id"`
	VisitorTeamID int      `json:"visitor_team_id"`
	Date          string   `json:"date"`
	GameType      GameType `json:"game_type"`
}

// Bundle is the complete engine input for one sim run.
//
// LeagueShotBaseline is the league 2PA-per-48-player-minutes shot baseline
// (CEngine+0x6638, the FUN_004385f0 league-table port — sim/shotdecision.go
// shotValue2pt/shotValue3pt). It is assembled ONCE per snapshot from the raw
// .plr records (backup.ToBundle's computeLeagueShotBaseline), NOT from the
// bundle's player list: the qualifying population is .plr file records 1-959
// with a non-empty name and RealLifeMIN > 2×RealLifeGP, which is narrower than
// (and record-position-gated relative to) the assembled Players slice. A
// bundle that has not wired this field (e.g. a hand-built test bundle) leaves
// it 0, and the sim degrades to the documented constant fallback
// (sim/state.go shotBaselineOrFallback) rather than dividing by zero.
type Bundle struct {
	LeagueID           int      `json:"league_id"`
	Seed               uint64   `json:"seed"`
	Teams              []Team   `json:"teams"`
	Players            []Player `json:"players"`
	Schedule           []Game   `json:"schedule"`
	LeagueShotBaseline float64  `json:"league_shot_baseline"`
	// LeagueBlk48 is the league BLK-per-48-player-minutes rate (analogous to
	// LeagueShotBaseline), assembled once per snapshot by backup.ToBundle's
	// computeLeagueBlk48 over raw .plr records ≤959 with MIN>2×GP and non-empty
	// Name. Expected ~1.7484 on the game-install IBL5.plr. When this and
	// LeagueRate48 are both unset, the bundle is rating-only and the sim fills in
	// the league rate and each player's block rate (sim withRatingStandIns).
	LeagueBlk48 float64 `json:"league_blk48"`
	// LeagueAST48ByPos is the league AST-per-48-player-minutes rate per lineup
	// position (index 1-5 = PG/SG/SF/PF/C; index 0 unused/self-slot), the
	// matchupQuality Phase 3 MATCHED-term baseline leagueAST48[pos] (RE artifact
	// §5, +0xDC8). Assembled once per snapshot by backup.ToBundle
	// (computeLeagueAST48ByPos), analogous to LeagueShotBaseline/LeagueBlk48. A
	// zero entry (unwired bundle) makes the matched term reduce to DefAST48·0.8·
	// fatigue — a graceful degrade, no divide-by-zero.
	LeagueAST48ByPos [6]float64 `json:"league_ast48_by_pos"`
	// LeaguePosTwoPtPct is the league two-point FG% (x100) per listed position:
	// index 1-5 = PG/SG/SF/PF/C by the .plr position string, index 0 = every
	// eligible player. The ball-handler pick divides by the entry for each
	// lineup slot. Assembled once per snapshot by backup.ToBundle
	// (computeLeaguePosTwoPtPct) over the same population as LeagueBlk48. A zero
	// entry (unwired bundle) turns the pick's handling multiplier off.
	LeaguePosTwoPtPct [6]float64 `json:"league_pos_two_pt_pct"`
	// LeagueRate48 carries the league PF/TOV/FTA/FGA per-48-player-minute rates
	// over the same J18 population (backup.computeLeagueRate48). The sim reads
	// static pins (sim/bucketweights.go); this field lets a committed real-life
	// fixture re-prove those pins in CI. nil (and omitted) on rating-only bundles.
	LeagueRate48 *LeagueRate48 `json:"league_rate48,omitempty"`
	// LeagueGameMinutes is the league's real-life minutes per game
	// (backup.ReadLeagueGameMinutes), the scale in JSB's base possession time.
	// 0, and omitted, when the builder did not read it.
	LeagueGameMinutes float64 `json:"league_game_minutes,omitempty"`
}

// LeagueRate48 is the league per-48-player-minute rate row set: PF/48, TOV/48,
// FTA/48 and total FGA/48 (3GA+2PA, CEngine+0x6668). ORB and DRB are the
// league ORB/48 and DRB/48 (Σ(REB−ORB)), CEngine+0x6818 and +0x6848, which the
// team rebound pick turns into its baseline. STL is the league STL/48 the steal
// cap and the foul bucket read. A bundle built before these were added leaves
// them 0, and the sim keeps its fallbacks.
type LeagueRate48 struct {
	PF  float64 `json:"pf48"`
	TOV float64 `json:"tov48"`
	FTA float64 `json:"fta48"`
	FGA float64 `json:"fga48"`
	ORB float64 `json:"orb48,omitempty"`
	DRB float64 `json:"drb48,omitempty"`
	STL float64 `json:"stl48,omitempty"`
}

// Validation errors surfaced at the contract boundary.
var (
	ErrEmptyRoster = errors.New("bundle: players is empty")
	ErrNoSchedule  = errors.New("bundle: schedule is empty")
)

// Decode reads and validates a bundle from JSON. Structurally-invalid input
// (bad JSON, unknown game_type, empty roster) is rejected here so it surfaces
// as a clean error rather than a panic inside the sim.
func Decode(data []byte) (Bundle, error) {
	var b Bundle
	if err := json.Unmarshal(data, &b); err != nil {
		return Bundle{}, err
	}
	if err := b.Validate(); err != nil {
		return Bundle{}, err
	}
	return b, nil
}

// Validate checks invariants that must hold for any bundle, whether decoded
// from JSON or constructed in code. (game_type is already validated during
// unmarshal; the loop here defends bundles built directly in Go.)
func (b Bundle) Validate() error {
	if len(b.Players) == 0 {
		return ErrEmptyRoster
	}
	if len(b.Schedule) == 0 {
		return ErrNoSchedule
	}
	for i, g := range b.Schedule {
		if !g.GameType.valid() {
			return fmt.Errorf("bundle: schedule[%d]: invalid game_type %d", i, int(g.GameType))
		}
	}
	return nil
}
