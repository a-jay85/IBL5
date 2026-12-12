package main

import (
	"github.com/a-jay85/IBL5/engine/internal/backup"
	"github.com/a-jay85/IBL5/engine/internal/bundle"
)

// statLine is the part of a player record an injury stat cut changes
// (sim.injuryStatLossDraws): the 13 real-life season counts and the eight play
// ratings. JSB keeps the cut record for the rest of the run, so the replay
// carries each cut line to the days after it, and every day lays it over the
// .plr before the day's rates are worked out.
type statLine struct {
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

func statLineOf(p bundle.Player) statLine {
	return statLine{
		FGM: p.RealLifeFGM, FGA: p.RealLifeFGA, FTM: p.RealLifeFTM, FTA: p.RealLifeFTA,
		TGM: p.RealLife3GM, TGA: p.RealLife3GA, ORB: p.RealLifeORB, REB: p.RealLifeREB,
		AST: p.RealLifeAST, STL: p.RealLifeSTL, TVR: p.RealLifeTVR, BLK: p.RealLifeBLK,
		PF: p.RealLifePF,
		OO: p.OO, DO: p.DriveOff, PO: p.PO, TO: p.TransOff,
		OD: p.OD, DD: p.DD, PD: p.PD, TD: p.TD,
	}
}

// toBundle writes l over p.
func (l statLine) toBundle(p *bundle.Player) {
	p.RealLifeFGM, p.RealLifeFGA, p.RealLifeFTM, p.RealLifeFTA = l.FGM, l.FGA, l.FTM, l.FTA
	p.RealLife3GM, p.RealLife3GA, p.RealLifeORB, p.RealLifeREB = l.TGM, l.TGA, l.ORB, l.REB
	p.RealLifeAST, p.RealLifeSTL, p.RealLifeTVR, p.RealLifeBLK = l.AST, l.STL, l.TVR, l.BLK
	p.RealLifePF = l.PF
	p.OO, p.DriveOff, p.PO, p.TransOff = l.OO, l.DO, l.PO, l.TO
	p.OD, p.DD, p.PD, p.TD = l.OD, l.DD, l.PD, l.TD
}

// toPlr writes l over p.
func (l statLine) toPlr(p *backup.PlrPlayer) {
	p.RealLifeFGM, p.RealLifeFGA, p.RealLifeFTM, p.RealLifeFTA = l.FGM, l.FGA, l.FTM, l.FTA
	p.RealLife3GM, p.RealLife3GA, p.RealLifeORB, p.RealLifeREB = l.TGM, l.TGA, l.ORB, l.REB
	p.RealLifeAST, p.RealLifeSTL, p.RealLifeTVR, p.RealLifeBLK = l.AST, l.STL, l.TVR, l.BLK
	p.RealLifePF = l.PF
	p.RatingOO, p.RatingDO, p.RatingPO, p.RatingTO = l.OO, l.DO, l.PO, l.TO
	p.RatingOD, p.RatingDD, p.RatingPD, p.RatingTD = l.OD, l.DD, l.PD, l.TD
}

// cutLines lays the carried cut lines over the .plr's players. A zero st
// changes nothing.
func (st practiceState) cutLines(players []backup.PlrPlayer) {
	for i := range players {
		if l, ok := st.Lines[players[i].PID]; ok {
			l.toPlr(&players[i])
		}
	}
}

// keepLine records pid's line from the list that was cut and copies it into
// the other list, so the day's later games and practice rolls read the cut too.
func (pr *practice) keepLine(pid int, from, to []bundle.Player) {
	for _, p := range from {
		if p.PID != pid {
			continue
		}
		l := statLineOf(p)
		if pr.lines == nil {
			pr.lines = make(map[int]statLine)
		}
		pr.lines[pid] = l
		for i := range to {
			if to[i].PID == pid {
				l.toBundle(&to[i])
			}
		}
		return
	}
}
