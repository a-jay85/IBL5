package main

import (
	"github.com/a-jay85/IBL5/engine/internal/backup"
	"github.com/a-jay85/IBL5/engine/internal/sim"
)

// plrFromLine writes l over p.
func plrFromLine(l sim.StatLine, p *backup.PlrPlayer) {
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
			plrFromLine(l, &players[i])
		}
	}
}
