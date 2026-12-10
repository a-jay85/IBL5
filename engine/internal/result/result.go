// Package result defines the engine's output contract: the structured result
// the engine writes as JSON on stdout, which the PHP loader (a later PR) commits
// to the database.
//
// The per-possession event stream is the single source of truth: both the box
// scores in this PR and the play-by-play commentary in a later PR derive from
// it. The box-score structs map 1:1 to the RAW columns of ibl_box_scores /
// ibl_box_scores_teams; they deliberately omit the MySQL-generated columns
// (calc_points, calc_rebounds, calc_fg_made, game_type, season_year), which the
// database computes and the engine must never emit.
package result

// EventKind is the discriminator for a per-possession Event.
type EventKind string

const (
	EventPossessionStart EventKind = "possession_start"
	EventShotAttempt     EventKind = "shot_attempt"
	EventShotMake        EventKind = "shot_make"
	EventShotMiss        EventKind = "shot_miss"
	EventRebound         EventKind = "rebound"
	EventTurnover        EventKind = "turnover"
	EventSteal           EventKind = "steal"
	EventBlock           EventKind = "block"
	EventFoul            EventKind = "foul"
	EventSubstitution    EventKind = "substitution"
	EventFreeThrow       EventKind = "free_throw"
	EventPeriodBoundary  EventKind = "period_boundary"
	EventInjury          EventKind = "injury"
)

// ShotType classifies a shot attempt; carried on shot_attempt/make/miss events.
type ShotType string

const (
	ShotTwoPoint  ShotType = "2pt"
	ShotThree     ShotType = "3pt"
	ShotFreeThrow ShotType = "ft"
)

// ShotOrigin tags WHERE in the possession a field-goal attempt arose, so the
// calibrate harness can decompose team FGA variance by source (the ADR-0042
// "empty-FGA split": which within-possession source — offensive-rebound
// continuation, transition, or the initial attempt — carries the miss-driven
// FGA variance). Meaningful only on EventShotAttempt / EventShotMake /
// EventShotMiss. The zero value is the empty string; every shot event carries
// an explicit non-empty origin (OriginInitial included), so a missing tag is a
// bug, never a defaulted "initial".
type ShotOrigin string

const (
	OriginInitial    ShotOrigin = "initial"           // first attempt of a half-court trip
	OriginOffReb     ShotOrigin = "oreb_continuation" // a putback after an offensive rebound (trip > 0)
	OriginTransition ShotOrigin = "transition"        // a fast-break attempt
)

// FoulSite names the engine call site that charged a personal foul. It is
// meaningful only on EventFoul and is excluded from JSON (json:"-"), so it
// never changes CLI output or golden.json. Calibration walks read it in memory
// to report PF per team-game by site (J27 pass 3).
type FoulSite uint8

const (
	FoulSiteUnknown           FoulSite = iota // zero value; a tagged run never emits it
	FoulSiteShootingTwo                       // shooting foul on a 2pt attempt
	FoulSiteShootingThree                     // 1% fouled missed 3 (threeptfoul.go)
	FoulSiteAndOne                            // foul on a made FG (and-one)
	FoulSiteNonShooting                       // non-shooting foul from the foul-weight roll
	FoulSiteLateGame                          // late-game forced foul (pass 1)
	FoulSiteAndOneMadeTwo                     // and-one from the 5% made-2 roll (andOneMadeTwoCut)
	FoulSiteNonShootingBonus                  // non-shooting foul that shot 2 FT in the team-foul bonus
	FoulSiteOffensiveTurnover                 // offensive foul on a code-4 turnover (no FTs)
)

// FoulSites lists every tagged site in declaration order, FoulSiteUnknown
// first, for walks that log one line per site.
var FoulSites = []FoulSite{
	FoulSiteUnknown, FoulSiteShootingTwo, FoulSiteShootingThree,
	FoulSiteAndOne, FoulSiteNonShooting, FoulSiteLateGame,
	FoulSiteAndOneMadeTwo, FoulSiteNonShootingBonus, FoulSiteOffensiveTurnover,
}

// String returns the walk-log label for a foul site.
func (s FoulSite) String() string {
	switch s {
	case FoulSiteShootingTwo:
		return "shooting-two"
	case FoulSiteShootingThree:
		return "shooting-three"
	case FoulSiteAndOne:
		return "and-one"
	case FoulSiteNonShooting:
		return "non-shooting"
	case FoulSiteLateGame:
		return "late-game"
	case FoulSiteAndOneMadeTwo:
		return "and-one-made-two"
	case FoulSiteNonShootingBonus:
		return "non-shooting-bonus"
	case FoulSiteOffensiveTurnover:
		return "offensive-turnover"
	default:
		return "unknown"
	}
}

// Event is one structured per-possession event. Which fields are meaningful
// depends on Kind; a zero value means "not applicable to this event kind".
type Event struct {
	Kind   EventKind `json:"kind"`
	Period int       `json:"period"`
	Clock  int       `json:"clock_seconds"` // seconds remaining in the period

	TeamID     int `json:"team_id,omitempty"`
	PlayerID   int `json:"player_id,omitempty"`
	DefenderID int `json:"defender_id,omitempty"` // opposing player for steals/blocks

	// AssistID is the player credited with the assist on an EventShotMake, 0
	// when the basket has none.
	AssistID int `json:"assist_id,omitempty"`

	ShotType ShotType `json:"shot_type,omitempty"`

	// Origin tags the within-possession source of a field-goal attempt
	// (OriginInitial / OriginOffReb / OriginTransition). Meaningful only on
	// EventShotAttempt / EventShotMake / EventShotMiss. omitempty keeps it off
	// every non-shot event; because OriginInitial is a non-empty string it still
	// serializes on initial shots (omitempty drops only the "" zero value, which
	// no shot event carries).
	Origin ShotOrigin `json:"shot_origin,omitempty"`

	// FoulSite tags the engine site that charged this foul. Only meaningful
	// when Kind == EventFoul. json:"-" keeps it out of every serialized form.
	FoulSite FoulSite `json:"-"`

	// OffensiveRebound distinguishes an offensive (true) from a defensive
	// (false) rebound. Only meaningful when Kind == EventRebound.
	OffensiveRebound bool `json:"offensive_rebound,omitempty"`

	// FTAttempts / FTMade carry the free-throw counts for a single trip to the
	// line. Meaningful only when Kind == EventFreeThrow; a zero value is *not
	// applicable* for every other kind (omitted via omitempty). They let the box
	// aggregator reconstruct GameFTA/GameFTM exactly from the event stream.
	FTAttempts int `json:"ft_attempts,omitempty"`
	FTMade     int `json:"ft_made,omitempty"`

	// Severity / GamesMissed carry the in-game injury outcome for a single
	// turnover. Meaningful only when Kind == EventInjury; a zero value is *not
	// applicable* for every other kind (omitted via omitempty), exactly like the
	// FTAttempts/FTMade convention above. The derived Injuries slice is folded
	// from these fields by aggregateInjuries.
	Severity    int `json:"severity,omitempty"`
	GamesMissed int `json:"games_missed,omitempty"`
}

// PlayerBox is one player's stat line for one game. Fields map 1:1 to the RAW
// columns of ibl_box_scores. The engine establishes the did-not-play invariant
// (a DNP row is emitted as GameMIN == 0 with all stats zero); the PR8 loader
// persists that row as-is.
type PlayerBox struct {
	PID     int    `json:"pid"`
	Pos     string `json:"pos"`
	GameMIN int    `json:"gameMIN"`
	Game2GM int    `json:"game2GM"`
	Game2GA int    `json:"game2GA"`
	GameFTM int    `json:"gameFTM"`
	GameFTA int    `json:"gameFTA"`
	Game3GM int    `json:"game3GM"`
	Game3GA int    `json:"game3GA"`
	GameORB int    `json:"gameORB"`
	GameDRB int    `json:"gameDRB"`
	GameAST int    `json:"gameAST"`
	GameSTL int    `json:"gameSTL"`
	GameTOV int    `json:"gameTOV"`
	GameBLK int    `json:"gameBLK"`
	GamePF  int    `json:"gamePF"`
}

// TeamBox is one team's totals for one game, mapping to ibl_box_scores_teams.
// The engine emits the two TeamBoxes in a GameResult visitor-first. Separately,
// the PR8 loader enforces the database row-identity dedupe convention
// (visitor = lower team id) when persisting the pair.
type TeamBox struct {
	TeamID int  `json:"team_id"`
	IsHome bool `json:"is_home"`

	Q1 int   `json:"q1"`
	Q2 int   `json:"q2"`
	Q3 int   `json:"q3"`
	Q4 int   `json:"q4"`
	OT []int `json:"ot"` // points per overtime period in order; empty when no OT

	Game2GM int `json:"game2GM"`
	Game2GA int `json:"game2GA"`
	GameFTM int `json:"gameFTM"`
	GameFTA int `json:"gameFTA"`
	Game3GM int `json:"game3GM"`
	Game3GA int `json:"game3GA"`
	GameORB int `json:"gameORB"`
	GameDRB int `json:"gameDRB"`
	GameAST int `json:"gameAST"`
	GameSTL int `json:"gameSTL"`
	GameTOV int `json:"gameTOV"`
	GameBLK int `json:"gameBLK"`
	GamePF  int `json:"gamePF"`
}

// Injury is one in-game injury, derived from an EventInjury in the event stream.
// GamesMissed is the load-bearing value the PR8 loader persists to
// ibl_jsb_transactions.injury_games_missed; Severity is retained for diagnostics
// and validation. The 306-entry JSB description text table is deliberately not
// modeled (PR8 leaves injury_description NULL).
type Injury struct {
	PID         int `json:"pid"`
	TeamID      int `json:"team_id"`
	GamesMissed int `json:"games_missed"`
	Severity    int `json:"severity"`
	Period      int `json:"period"`
	Clock       int `json:"clock_seconds"`
}

// GameResult is the engine's full output for one scheduled game. SimGameType
// echoes the JSB-scale input game-type (2-6) for the loader's routing; it is
// NOT the ibl_box_scores.game_type generated column (which the database derives
// on a 1-3 scale).
type GameResult struct {
	Date          string `json:"date"`
	HomeTeamID    int    `json:"home_team_id"`
	VisitorTeamID int    `json:"visitor_team_id"`
	GameOfThatDay int    `json:"game_of_that_day"`
	SimGameType   int    `json:"sim_game_type"`

	Events      []Event     `json:"events"`
	PlayerBoxes []PlayerBox `json:"player_boxes"`
	TeamBoxes   []TeamBox   `json:"team_boxes"` // visitor first, then home

	// Injuries derives from the EventInjury stream (aggregateInjuries). omitempty
	// is MANDATORY: an injury-free game (e.g. the zero-turnover golden) must omit
	// the key entirely so the golden snapshot stays byte-stable.
	Injuries []Injury `json:"injuries,omitempty"`
}

// Result is the engine's complete output for one bundle: one GameResult per
// scheduled game, plus the seed actually used so the run can be replayed.
type Result struct {
	Seed  uint64       `json:"seed"`
	Games []GameResult `json:"games"`
}
