package main

import (
	"bytes"
	"fmt"
	"slices"
	"strconv"
	"strings"
)

// plrRecordLen is the width of one .plr player record, without its CRLF.
const plrRecordLen = 607

const (
	// plrMinLineLen and plrMaxOrdinal match the cuts in internal/backup/plr.go
	// and PlrLineParser.php.
	plrMinLineLen = 200
	plrMaxOrdinal = 1440
)

type plrKind int

const (
	kindInt plrKind = iota
	kindStr
	kindRaw
)

type plrField struct {
	Name  string
	Off   int
	Width int
	Kind  plrKind
}

// plrFields transcribes every substr read in classes/PlrParser/PlrLineParser.php.
// Names are the PHP array keys.
var plrFields = []plrField{
	{Name: "ordinal", Off: 0, Width: 4, Kind: kindInt},
	{Name: "name", Off: 4, Width: 32, Kind: kindStr},
	{Name: "age", Off: 36, Width: 2, Kind: kindInt},
	{Name: "pid", Off: 38, Width: 6, Kind: kindInt},
	{Name: "teamid", Off: 44, Width: 2, Kind: kindInt},
	{Name: "peak", Off: 46, Width: 4, Kind: kindInt},
	{Name: "pos", Off: 50, Width: 2, Kind: kindStr},
	{Name: "realLifeGP", Off: 52, Width: 4, Kind: kindInt},
	{Name: "realLifeMIN", Off: 56, Width: 4, Kind: kindInt},
	{Name: "realLifeFGM", Off: 60, Width: 4, Kind: kindInt},
	{Name: "realLifeFGA", Off: 64, Width: 4, Kind: kindInt},
	{Name: "realLifeFTM", Off: 68, Width: 4, Kind: kindInt},
	{Name: "realLifeFTA", Off: 72, Width: 4, Kind: kindInt},
	{Name: "realLife3GM", Off: 76, Width: 4, Kind: kindInt},
	{Name: "realLife3GA", Off: 80, Width: 4, Kind: kindInt},
	{Name: "realLifeORB", Off: 84, Width: 4, Kind: kindInt},
	{Name: "realLifeDRB", Off: 88, Width: 4, Kind: kindInt},
	{Name: "realLifeAST", Off: 92, Width: 4, Kind: kindInt},
	{Name: "realLifeSTL", Off: 96, Width: 4, Kind: kindInt},
	{Name: "realLifeTVR", Off: 100, Width: 4, Kind: kindInt},
	{Name: "realLifeBLK", Off: 104, Width: 4, Kind: kindInt},
	{Name: "realLifePF", Off: 108, Width: 4, Kind: kindInt},
	{Name: "unk_112", Off: 112, Width: 2, Kind: kindInt},
	{Name: "unk_114", Off: 114, Width: 2, Kind: kindInt},
	{Name: "unk_116", Off: 116, Width: 2, Kind: kindInt},
	{Name: "unk_118", Off: 118, Width: 2, Kind: kindInt},
	{Name: "unk_120", Off: 120, Width: 2, Kind: kindInt},
	{Name: "unk_122", Off: 122, Width: 2, Kind: kindInt},
	{Name: "unk_124", Off: 124, Width: 2, Kind: kindInt},
	{Name: "unk_126", Off: 126, Width: 2, Kind: kindInt},
	{Name: "clutch", Off: 128, Width: 2, Kind: kindInt},
	{Name: "consistency", Off: 130, Width: 2, Kind: kindInt},
	{Name: "PGDepth", Off: 132, Width: 1, Kind: kindInt},
	{Name: "SGDepth", Off: 133, Width: 1, Kind: kindInt},
	{Name: "SFDepth", Off: 134, Width: 1, Kind: kindInt},
	{Name: "PFDepth", Off: 135, Width: 1, Kind: kindInt},
	{Name: "CDepth", Off: 136, Width: 1, Kind: kindInt},
	{Name: "canPlayInGame", Off: 137, Width: 1, Kind: kindInt},
	{Name: "unk_138", Off: 138, Width: 2, Kind: kindInt},
	{Name: "injuryDaysLeft", Off: 140, Width: 4, Kind: kindInt},
	{Name: "seasonGamesStarted", Off: 144, Width: 4, Kind: kindInt},
	{Name: "seasonGamesPlayed", Off: 148, Width: 4, Kind: kindInt},
	{Name: "seasonMIN", Off: 152, Width: 4, Kind: kindInt},
	{Name: "season2GM", Off: 156, Width: 4, Kind: kindInt},
	{Name: "season2GA", Off: 160, Width: 4, Kind: kindInt},
	{Name: "seasonFTM", Off: 164, Width: 4, Kind: kindInt},
	{Name: "seasonFTA", Off: 168, Width: 4, Kind: kindInt},
	{Name: "season3GM", Off: 172, Width: 4, Kind: kindInt},
	{Name: "season3GA", Off: 176, Width: 4, Kind: kindInt},
	{Name: "seasonORB", Off: 180, Width: 4, Kind: kindInt},
	{Name: "seasonDRB", Off: 184, Width: 4, Kind: kindInt},
	{Name: "seasonAST", Off: 188, Width: 4, Kind: kindInt},
	{Name: "seasonSTL", Off: 192, Width: 4, Kind: kindInt},
	{Name: "seasonTVR", Off: 196, Width: 4, Kind: kindInt},
	{Name: "seasonBLK", Off: 200, Width: 4, Kind: kindInt},
	{Name: "seasonPF", Off: 204, Width: 4, Kind: kindInt},
	{Name: "playoffSeasonGP", Off: 208, Width: 4, Kind: kindInt},
	{Name: "playoffSeasonMIN", Off: 212, Width: 4, Kind: kindInt},
	{Name: "playoffSeason2GM", Off: 216, Width: 4, Kind: kindInt},
	{Name: "playoffSeason2GA", Off: 220, Width: 4, Kind: kindInt},
	{Name: "playoffSeasonFTM", Off: 224, Width: 4, Kind: kindInt},
	{Name: "playoffSeasonFTA", Off: 228, Width: 4, Kind: kindInt},
	{Name: "playoffSeason3GM", Off: 232, Width: 4, Kind: kindInt},
	{Name: "playoffSeason3GA", Off: 236, Width: 4, Kind: kindInt},
	{Name: "playoffSeasonORB", Off: 240, Width: 4, Kind: kindInt},
	{Name: "playoffSeasonDRB", Off: 244, Width: 4, Kind: kindInt},
	{Name: "playoffSeasonAST", Off: 248, Width: 4, Kind: kindInt},
	{Name: "playoffSeasonSTL", Off: 252, Width: 4, Kind: kindInt},
	{Name: "playoffSeasonTVR", Off: 256, Width: 4, Kind: kindInt},
	{Name: "playoffSeasonBLK", Off: 260, Width: 4, Kind: kindInt},
	{Name: "playoffSeasonPF", Off: 264, Width: 4, Kind: kindInt},
	{Name: "talent", Off: 268, Width: 2, Kind: kindInt},
	{Name: "skill", Off: 270, Width: 2, Kind: kindInt},
	{Name: "intangibles", Off: 272, Width: 2, Kind: kindInt},
	{Name: "coach", Off: 274, Width: 2, Kind: kindInt},
	{Name: "loyalty", Off: 276, Width: 2, Kind: kindInt},
	{Name: "playingTime", Off: 278, Width: 2, Kind: kindInt},
	{Name: "playForWinner", Off: 280, Width: 2, Kind: kindInt},
	{Name: "tradition", Off: 282, Width: 2, Kind: kindInt},
	{Name: "security", Off: 284, Width: 2, Kind: kindInt},
	{Name: "exp", Off: 286, Width: 2, Kind: kindInt},
	{Name: "bird", Off: 288, Width: 2, Kind: kindInt},
	{Name: "currentContractYear", Off: 290, Width: 2, Kind: kindInt},
	{Name: "totalContractYears", Off: 292, Width: 2, Kind: kindInt},
	{Name: "unk_294", Off: 294, Width: 2, Kind: kindInt},
	{Name: "unk_296", Off: 296, Width: 2, Kind: kindInt},
	{Name: "contractYear1", Off: 298, Width: 4, Kind: kindInt},
	{Name: "contractYear2", Off: 302, Width: 4, Kind: kindInt},
	{Name: "contractYear3", Off: 306, Width: 4, Kind: kindInt},
	{Name: "contractYear4", Off: 310, Width: 4, Kind: kindInt},
	{Name: "contractYear5", Off: 314, Width: 4, Kind: kindInt},
	{Name: "contractYear6", Off: 318, Width: 4, Kind: kindInt},
	{Name: "unk_322", Off: 322, Width: 2, Kind: kindInt},
	{Name: "unk_324", Off: 324, Width: 2, Kind: kindInt},
	{Name: "draftRound", Off: 326, Width: 2, Kind: kindInt},
	{Name: "draftPickNumber", Off: 328, Width: 2, Kind: kindInt},
	{Name: "freeAgentSigningFlag", Off: 330, Width: 1, Kind: kindInt},
	{Name: "unk_331", Off: 331, Width: 2, Kind: kindInt},
	{Name: "unk_333", Off: 333, Width: 2, Kind: kindInt},
	{Name: "unk_335", Off: 335, Width: 2, Kind: kindInt},
	{Name: "unk_337", Off: 337, Width: 2, Kind: kindInt},
	{Name: "unk_339", Off: 339, Width: 2, Kind: kindInt},
	{Name: "seasonHighPTS", Off: 341, Width: 2, Kind: kindInt},
	{Name: "seasonHighREB", Off: 343, Width: 2, Kind: kindInt},
	{Name: "seasonHighAST", Off: 345, Width: 2, Kind: kindInt},
	{Name: "seasonHighSTL", Off: 347, Width: 2, Kind: kindInt},
	{Name: "seasonHighBLK", Off: 349, Width: 2, Kind: kindInt},
	{Name: "seasonHighDoubleDoubles", Off: 351, Width: 2, Kind: kindInt},
	{Name: "seasonHighTripleDoubles", Off: 353, Width: 2, Kind: kindInt},
	{Name: "seasonPlayoffHighPTS", Off: 355, Width: 2, Kind: kindInt},
	{Name: "seasonPlayoffHighREB", Off: 357, Width: 2, Kind: kindInt},
	{Name: "seasonPlayoffHighAST", Off: 359, Width: 2, Kind: kindInt},
	{Name: "seasonPlayoffHighSTL", Off: 361, Width: 2, Kind: kindInt},
	{Name: "seasonPlayoffHighBLK", Off: 363, Width: 2, Kind: kindInt},
	{Name: "careerSeasonHighPTS", Off: 365, Width: 6, Kind: kindInt},
	{Name: "careerSeasonHighREB", Off: 371, Width: 6, Kind: kindInt},
	{Name: "careerSeasonHighAST", Off: 377, Width: 6, Kind: kindInt},
	{Name: "careerSeasonHighSTL", Off: 383, Width: 6, Kind: kindInt},
	{Name: "careerSeasonHighBLK", Off: 389, Width: 6, Kind: kindInt},
	{Name: "careerSeasonHighDoubleDoubles", Off: 395, Width: 6, Kind: kindInt},
	{Name: "careerSeasonHighTripleDoubles", Off: 401, Width: 6, Kind: kindInt},
	{Name: "careerPlayoffHighPTS", Off: 407, Width: 6, Kind: kindInt},
	{Name: "careerPlayoffHighREB", Off: 413, Width: 6, Kind: kindInt},
	{Name: "careerPlayoffHighAST", Off: 419, Width: 6, Kind: kindInt},
	{Name: "careerPlayoffHighSTL", Off: 425, Width: 6, Kind: kindInt},
	{Name: "careerPlayoffHighBLK", Off: 431, Width: 6, Kind: kindInt},
	{Name: "careerGP", Off: 437, Width: 5, Kind: kindInt},
	{Name: "careerMIN", Off: 442, Width: 5, Kind: kindInt},
	{Name: "career2GM", Off: 447, Width: 5, Kind: kindInt},
	{Name: "career2GA", Off: 452, Width: 5, Kind: kindInt},
	{Name: "careerFTM", Off: 457, Width: 5, Kind: kindInt},
	{Name: "careerFTA", Off: 462, Width: 5, Kind: kindInt},
	{Name: "career3GM", Off: 467, Width: 5, Kind: kindInt},
	{Name: "career3GA", Off: 472, Width: 5, Kind: kindInt},
	{Name: "careerORB", Off: 477, Width: 5, Kind: kindInt},
	{Name: "careerDRB", Off: 482, Width: 5, Kind: kindInt},
	{Name: "careerAST", Off: 487, Width: 5, Kind: kindInt},
	{Name: "careerSTL", Off: 492, Width: 5, Kind: kindInt},
	{Name: "careerTVR", Off: 497, Width: 5, Kind: kindInt},
	{Name: "careerBLK", Off: 502, Width: 5, Kind: kindInt},
	{Name: "careerPF", Off: 507, Width: 5, Kind: kindInt},
	{Name: "unk_512", Off: 512, Width: 2, Kind: kindInt},
	{Name: "unk_514", Off: 514, Width: 2, Kind: kindInt},
	{Name: "unk_516", Off: 516, Width: 2, Kind: kindInt},
	{Name: "unk_518", Off: 518, Width: 2, Kind: kindInt},
	{Name: "unk_520", Off: 520, Width: 2, Kind: kindInt},
	{Name: "unk_522", Off: 522, Width: 2, Kind: kindInt},
	{Name: "unk_524", Off: 524, Width: 2, Kind: kindInt},
	{Name: "unk_526", Off: 526, Width: 2, Kind: kindInt},
	{Name: "unk_528", Off: 528, Width: 2, Kind: kindInt},
	{Name: "unk_530", Off: 530, Width: 2, Kind: kindInt},
	{Name: "unk_532", Off: 532, Width: 2, Kind: kindInt},
	{Name: "unk_534", Off: 534, Width: 2, Kind: kindInt},
	{Name: "unk_536", Off: 536, Width: 2, Kind: kindInt},
	{Name: "unk_538", Off: 538, Width: 2, Kind: kindInt},
	{Name: "unk_540", Off: 540, Width: 2, Kind: kindInt},
	{Name: "unk_542", Off: 542, Width: 2, Kind: kindInt},
	{Name: "unk_544", Off: 544, Width: 2, Kind: kindInt},
	{Name: "unk_546", Off: 546, Width: 2, Kind: kindInt},
	{Name: "unk_548", Off: 548, Width: 2, Kind: kindInt},
	{Name: "heightInches", Off: 550, Width: 2, Kind: kindInt},
	{Name: "weight", Off: 552, Width: 3, Kind: kindInt},
	{Name: "rating2GA", Off: 555, Width: 3, Kind: kindInt},
	{Name: "rating2GP", Off: 558, Width: 3, Kind: kindInt},
	{Name: "ratingFTA", Off: 561, Width: 3, Kind: kindInt},
	{Name: "ratingFTP", Off: 564, Width: 3, Kind: kindInt},
	{Name: "rating3GA", Off: 567, Width: 3, Kind: kindInt},
	{Name: "rating3GP", Off: 570, Width: 3, Kind: kindInt},
	{Name: "ratingORB", Off: 573, Width: 3, Kind: kindInt},
	{Name: "ratingDRB", Off: 576, Width: 3, Kind: kindInt},
	{Name: "ratingAST", Off: 579, Width: 3, Kind: kindInt},
	{Name: "ratingSTL", Off: 582, Width: 3, Kind: kindInt},
	{Name: "ratingTVR", Off: 585, Width: 3, Kind: kindInt},
	{Name: "ratingBLK", Off: 588, Width: 3, Kind: kindInt},
	{Name: "ratingOO", Off: 591, Width: 2, Kind: kindInt},
	{Name: "ratingDO", Off: 593, Width: 2, Kind: kindInt},
	{Name: "ratingPO", Off: 595, Width: 2, Kind: kindInt},
	{Name: "ratingTO", Off: 597, Width: 2, Kind: kindInt},
	{Name: "ratingOD", Off: 599, Width: 2, Kind: kindInt},
	{Name: "ratingDD", Off: 601, Width: 2, Kind: kindInt},
	{Name: "ratingPD", Off: 603, Width: 2, Kind: kindInt},
	{Name: "ratingTD", Off: 605, Width: 2, Kind: kindInt},
}

// plrUndecoded holds the ranges nobody has decoded: every gap between plrFields
// entries. It is empty because PlrLineParser.php reads all 607 bytes; the ranges
// it reads without knowing their meaning are the unk_ entries in plrFields.
var plrUndecoded = []plrField{}

// plrCompared returns plrFields and plrUndecoded in offset order.
func plrCompared() []plrField {
	all := slices.Concat(plrFields, plrUndecoded)
	slices.SortFunc(all, func(a, b plrField) int { return a.Off - b.Off })
	return all
}

type plrDiffEntry struct {
	PID    int    `json:"pid"`
	Field  string `json:"field"`
	JSB    string `json:"jsb"`
	Engine string `json:"engine"`
}

// clip returns the part of rec[off:off+width] that lies inside rec.
func clip(rec []byte, off, width int) []byte {
	if off >= len(rec) {
		return nil
	}
	return rec[off:min(off+width, len(rec))]
}

func fieldValue(rec []byte, f plrField) string {
	b := clip(rec, f.Off, f.Width)
	if i := bytes.IndexByte(b, 0); i >= 0 {
		b = b[:i]
	}
	s := strings.TrimSpace(string(b))
	if f.Kind == kindInt {
		if n, err := strconv.Atoi(s); err == nil {
			return strconv.Itoa(n)
		}
	}
	return s
}

// parsePLR maps pid to record for every player row in a .plr file.
func parsePLR(data []byte) (map[int][]byte, error) {
	players := make(map[int][]byte)
	for _, line := range bytes.Split(data, []byte("\n")) {
		line = bytes.TrimSuffix(line, []byte("\r"))
		if len(line) < plrMinLineLen {
			continue
		}
		// A non-numeric value reads as 0, as PHP's (int) cast does.
		ordinal, err := strconv.Atoi(strings.TrimSpace(string(clip(line, 0, 4))))
		if err != nil {
			ordinal = 0
		}
		pid, err := strconv.Atoi(strings.TrimSpace(string(clip(line, 38, 6))))
		if err != nil {
			pid = 0
		}
		if pid == 0 || ordinal > plrMaxOrdinal {
			continue
		}
		if _, dup := players[pid]; dup {
			return nil, fmt.Errorf("plr: duplicate pid %d", pid)
		}
		players[pid] = line
	}
	return players, nil
}

// diffPLR reports every field that differs between the JSB and engine .plr
// files, ordered by pid and then offset.
func diffPLR(jsb, eng []byte) ([]plrDiffEntry, error) {
	jsbPlayers, err := parsePLR(jsb)
	if err != nil {
		return nil, fmt.Errorf("jsb: %w", err)
	}
	engPlayers, err := parsePLR(eng)
	if err != nil {
		return nil, fmt.Errorf("engine: %w", err)
	}

	pids := make([]int, 0, len(jsbPlayers))
	for pid := range jsbPlayers {
		pids = append(pids, pid)
	}
	for pid := range engPlayers {
		if _, ok := jsbPlayers[pid]; !ok {
			pids = append(pids, pid)
		}
	}
	slices.Sort(pids)

	fields := plrCompared()
	entries := make([]plrDiffEntry, 0)
	for _, pid := range pids {
		jr, inJSB := jsbPlayers[pid]
		er, inEng := engPlayers[pid]
		switch {
		case !inEng:
			entries = append(entries, plrDiffEntry{PID: pid, Field: "player", JSB: "present", Engine: "absent"})
		case !inJSB:
			entries = append(entries, plrDiffEntry{PID: pid, Field: "player", JSB: "absent", Engine: "present"})
		default:
			for _, f := range fields {
				jv, ev := fieldValue(jr, f), fieldValue(er, f)
				if jv != ev {
					entries = append(entries, plrDiffEntry{PID: pid, Field: f.Name, JSB: jv, Engine: ev})
				}
			}
		}
	}
	return entries, nil
}
