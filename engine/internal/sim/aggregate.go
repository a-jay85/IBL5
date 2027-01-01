package sim

import "github.com/a-jay85/IBL5/engine/internal/result"

// playerMeta is the per-player roster metadata the aggregator needs but cannot
// reconstruct from the event stream: identity (PID), position (Pos), and minutes
// (GameMIN, the PR4b possession-time accumulator). A DNP carries GameMIN == 0 and
// emits no events, so it can only be surfaced from this metadata.
type playerMeta struct {
	PID     int
	Pos     string
	GameMIN int
}

// rosterMeta is one team's identity plus its ordered player roster (bundle
// order). teamID/isHome are not derivable from events — a steal/block event
// carries the offense's TeamID, and DNPs emit nothing — so they are supplied
// here to label the TeamBox and to route each event's counter to the right team.
type rosterMeta struct {
	teamID  int
	isHome  bool
	players []playerMeta
	// undressed holds the players the closing refill can put on the floor for
	// this team who are not on its game roster (teamState.undressed).
	undressed map[int]bool
}

// aggregateBoxes derives every output PlayerBox stat counter and TeamBox total +
// quarter split purely by folding over the event stream, joined with the two
// teams' roster metadata. It is the single source of truth for the box score:
// the sim emits events and feeds roster metadata; nothing else writes box stats.
//
// It emits one PlayerBox per rostered player, visitor team first then home (in
// bundle order). Players with no events yield an all-zero stat line carrying
// their Pos and GameMIN (DNP == GameMIN 0). GameAST counts the made shots whose
// AssistID names the player.
//
// A player who did not dress for the team he is playing for gets no stat line,
// and his stats count only in that team's total. JSB adds each stat to the
// player's record and to a separate team record (0x4da150 to 0x4da1d5 for a free
// throw), and its box lists only dressed players.
func aggregateBoxes(events []result.Event, visitor, home rosterMeta) ([]result.PlayerBox, []result.TeamBox) {
	boxes := make([]result.PlayerBox, 0, len(visitor.players)+len(home.players))
	for _, m := range visitor.players {
		boxes = append(boxes, result.PlayerBox{PID: m.PID, Pos: m.Pos, GameMIN: m.GameMIN})
	}
	for _, m := range home.players {
		boxes = append(boxes, result.PlayerBox{PID: m.PID, Pos: m.Pos, GameMIN: m.GameMIN})
	}

	// Index the output rows for O(1) folding.
	byPID := make(map[int]*result.PlayerBox, len(boxes))
	for i := range boxes {
		byPID[boxes[i].PID] = &boxes[i]
	}

	// unlisted sums the stats of each team's undressed players. row returns where
	// a player's stat goes when he is playing for teamID.
	unlisted := map[int]*result.PlayerBox{visitor.teamID: {}, home.teamID: {}}
	row := func(teamID, pid int) *result.PlayerBox {
		if (teamID == visitor.teamID && visitor.undressed[pid]) || (teamID == home.teamID && home.undressed[pid]) {
			return unlisted[teamID]
		}
		return byPID[pid]
	}

	for _, e := range events {
		switch e.Kind {
		case result.EventShotAttempt:
			if b := row(e.TeamID, e.PlayerID); b != nil {
				if e.ShotType == result.ShotThree {
					b.Game3GA++
				} else {
					b.Game2GA++
				}
			}
		case result.EventShotMake:
			if b := row(e.TeamID, e.PlayerID); b != nil {
				if e.ShotType == result.ShotThree {
					b.Game3GM++
				} else {
					b.Game2GM++
				}
			}
			if b := row(e.TeamID, e.AssistID); b != nil {
				b.GameAST++
			}
		case result.EventRebound:
			if b := row(e.TeamID, e.PlayerID); b != nil {
				if e.OffensiveRebound {
					b.GameORB++
				} else {
					b.GameDRB++
				}
			}
		case result.EventTurnover:
			if b := row(e.TeamID, e.PlayerID); b != nil {
				b.GameTOV++
			}
		case result.EventFoul:
			if b := row(e.TeamID, e.PlayerID); b != nil {
				b.GamePF++
			}
		case result.EventSteal:
			if b := row(visitor.teamID+home.teamID-e.TeamID, e.DefenderID); b != nil { // the stealer, on the defending team
				b.GameSTL++
			}
		case result.EventBlock:
			if b := row(visitor.teamID+home.teamID-e.TeamID, e.DefenderID); b != nil { // the blocker, on the defending team
				b.GameBLK++
			}
		case result.EventFreeThrow:
			if b := row(e.TeamID, e.PlayerID); b != nil {
				b.GameFTA += e.FTAttempts
				b.GameFTM += e.FTMade
			}
		}
	}

	teams := []result.TeamBox{
		rollupTeam(visitor, byPID, unlisted[visitor.teamID], events),
		rollupTeam(home, byPID, unlisted[home.teamID], events),
	}
	return boxes, teams
}

// aggregateInjuries folds the event stream into the derived Injuries slice, a
// sibling of aggregateBoxes' fold: each EventInjury becomes one Injury carrying
// the injured player, team, severity, games-missed, and game clock. It returns
// nil when there are no EventInjury events — combined with json:"injuries,
// omitempty" this drops the key entirely on injury-free games, keeping the
// zero-turnover golden byte-stable.
func aggregateInjuries(events []result.Event) []result.Injury {
	var injuries []result.Injury
	for _, e := range events {
		if e.Kind != result.EventInjury {
			continue
		}
		injuries = append(injuries, result.Injury{
			PID:         e.PlayerID,
			TeamID:      e.TeamID,
			GamesMissed: e.GamesMissed,
			Severity:    e.Severity,
			Period:      e.Period,
			Clock:       e.Clock,
		})
	}
	return injuries
}

// rollupTeam sums the team's player rows, plus the unlisted stats of its
// undressed players, into one TeamBox and lays its scoring
// out by period (Q1–Q4, then OT in order). Points bucket from EventShotMake (2
// or 3 by ShotType) and EventFreeThrow (FTMade). A period is "reached" by any
// EventShotMake OR EventFreeThrow for the team — mirroring the live path, which
// calls addPeriodPoints on every made FG and every FT trip (even a 0-made trip),
// so a 0-made free throw still extends the quarter slice.
func rollupTeam(meta rosterMeta, byPID map[int]*result.PlayerBox, unlisted *result.PlayerBox, events []result.Event) result.TeamBox {
	tb := result.TeamBox{TeamID: meta.teamID, IsHome: meta.isHome, OT: []int{}}
	rows := []*result.PlayerBox{unlisted}
	for _, m := range meta.players {
		rows = append(rows, byPID[m.PID])
	}
	for _, b := range rows {
		tb.Game2GM += b.Game2GM
		tb.Game2GA += b.Game2GA
		tb.GameFTM += b.GameFTM
		tb.GameFTA += b.GameFTA
		tb.Game3GM += b.Game3GM
		tb.Game3GA += b.Game3GA
		tb.GameORB += b.GameORB
		tb.GameDRB += b.GameDRB
		tb.GameAST += b.GameAST
		tb.GameSTL += b.GameSTL
		tb.GameTOV += b.GameTOV
		tb.GameBLK += b.GameBLK
		tb.GamePF += b.GamePF
	}

	periodPts := map[int]int{}
	maxPeriod := 0
	for _, e := range events {
		var pts int
		switch e.Kind {
		case result.EventShotMake:
			if e.ShotType == result.ShotThree {
				pts = 3
			} else {
				pts = 2
			}
		case result.EventFreeThrow:
			pts = e.FTMade // may be 0; still extends the quarter slice
		default:
			continue
		}
		if e.TeamID != meta.teamID {
			continue
		}
		periodPts[e.Period] += pts
		if e.Period > maxPeriod {
			maxPeriod = e.Period
		}
	}
	for p := 1; p <= maxPeriod; p++ {
		switch p {
		case 1:
			tb.Q1 = periodPts[p]
		case 2:
			tb.Q2 = periodPts[p]
		case 3:
			tb.Q3 = periodPts[p]
		case 4:
			tb.Q4 = periodPts[p]
		default:
			tb.OT = append(tb.OT, periodPts[p])
		}
	}
	return tb
}
