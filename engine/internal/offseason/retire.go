package offseason

import (
	"bytes"
	"fmt"
	"strings"

	"github.com/a-jay85/IBL5/engine/internal/backup"
	"github.com/a-jay85/IBL5/engine/internal/rng"
)

// retireRoll ports the one roll per slot in FUN_0059fea0, at decompile line
// 187826.
func retireRoll(r *rng.RNG) float64 { return uniform(r.Raw(), 1.0) }

// loadValuations maps each pid to the +0x540 valuation JSB computed when it
// loaded the .plr. Retirement reads that load-time value, so it comes from the
// input bytes before any End Season pass changes the roster.
func loadValuations(plr []byte) (map[int]float64, error) {
	players, err := backup.ReadPlr(bytes.NewReader(plr))
	if err != nil {
		return nil, fmt.Errorf("offseason: valuations: %w", err)
	}
	vals := make(map[int]float64, len(players))
	for _, p := range players {
		vals[p.PID] = backup.PlayerValuation(p)
	}
	return vals, nil
}

// retireGate is the rating test in FUN_0059fea0 (decompile 187760-187874). A
// player who fails it retires whatever the roll.
func retireGate(rec record) bool {
	s := rec.stats()
	gp, mins, twoA := s[colGP], s[colMIN], s[colFGA]-s[col3GA]
	if gp == 0 || mins == 0 || twoA == 0 {
		return false
	}
	scratch := append(record(nil), rec...)
	calcRatings(scratch)
	rating := func(i int) int { return scratch.num(offRatings+i*widthRating, widthRating) }
	two, pct, fta := rating(0), rating(1), rating(2)
	return two >= 3 && fta >= 3 && pct >= 25
}

// retirePass ports the retirement decision of FUN_0059fea0 (decompile
// 187760-187874). It rolls once for every slot from 0 to 1440, empty slots too,
// and returns the slots that retire in slot order. The retiree's .plr record
// stays as it was; Camp drops him through IBL5.ret.
func retirePass(ro *roster, vals map[int]float64, r *rng.RNG) []int {
	var retired []int
	for slot := 0; slot <= 1440; slot++ {
		rec := ro.at(slot)
		roll := retireRoll(r)
		var val float64
		if rec.named() {
			val = vals[rec.num(offPid, widthPid)]
		}
		if retires(rec, val, roll) {
			retired = append(retired, slot)
		}
	}
	return retired
}

// retires is the verdict for one record.
func retires(rec record, val, roll float64) bool {
	if !rec.named() || !hasPosition(rec) {
		return false
	}
	return roll < retireThreshold(rec, val) || !retireGate(rec)
}

// retireThreshold is the chance a player retires.
func retireThreshold(rec record, val float64) float64 {
	age, peak := rec.num(offAge, widthAge), rec.num(offPeak, widthStat)
	p := 0.0005
	if age > peak+5 {
		p = (float64(age-peak) + val) * 0.004
	}
	if age > 40 {
		p *= float64(age - 39)
	}
	return p
}

// hasPosition reports a non-blank position, which JSB requires of a retiree.
func hasPosition(rec record) bool {
	return strings.TrimRight(string(rec[offPos:offPos+widthPair]), " \x00") != ""
}

// retFileLen is the size FUN_005a07c0 gives IBL5.ret.
const retFileLen = 16000

// writeRet builds IBL5.ret: one "Name pid" line per retiree in slot order, " 0"
// for each unused line of the retNames that Camp reads, then spaces to
// retFileLen.
func writeRet(ro *roster, slots []int) []byte {
	n := min(len(slots), retNames)
	var b bytes.Buffer
	for i := 0; i < n; i++ {
		b.WriteString(retirementName(ro.at(slots[i])) + "\r\n")
	}
	for i := n; i < retNames; i++ {
		b.WriteString(" 0\r\n")
	}
	b.Write(bytes.Repeat([]byte{' '}, retFileLen-b.Len()))
	return b.Bytes()
}
