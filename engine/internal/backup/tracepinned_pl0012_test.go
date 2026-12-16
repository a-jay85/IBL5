package backup

import (
	"encoding/json"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/bundle"
	"github.com/a-jay85/IBL5/engine/internal/jsbtrace"
)

// pl0012SeasonLine is the part of a player's .plr record the rebound rates
// read: Confidence, conditioning, real-life minutes, offensive rebounds and
// total rebounds.
type pl0012SeasonLine struct {
	pid, conf, cond, min, orb, reb int
}

// pl0012SeasonLines holds the season line of every player in the pl-0012
// capture, read from the day-1 .plr of the run that recorded it.
var pl0012SeasonLines = []pl0012SeasonLine{
	{925, 9, 100, 1365, 62, 280},
	{1747, 9, 100, 1584, 122, 365},
	{1998, 6, 100, 1775, 86, 312},
	{2001, 9, 100, 1725, 241, 607},
	{2421, 9, 100, 1273, 109, 375},
	{2700, 9, 100, 1340, 57, 179},
	{2703, 9, 100, 2100, 41, 109},
	{2712, 9, 100, 1344, 57, 87},
	{2730, 9, 100, 1407, 140, 452},
	{2975, 9, 100, 2030, 347, 984},
	{2978, 9, 100, 1932, 319, 767},
	{2979, 9, 100, 1704, 233, 656},
	{2980, 9, 100, 1610, 133, 443},
	{2997, 2, 100, 1074, 19, 80},
	{3000, 9, 100, 1430, 106, 381},
	{3275, 9, 100, 2100, 41, 109},
	{3276, 9, 100, 2160, 240, 769},
	{3278, 9, 100, 1518, 190, 398},
	{3279, 9, 100, 1344, 19, 71},
	{3282, 9, 100, 2275, 194, 432},
	{3552, 9, 100, 1998, 233, 670},
	{3555, 9, 100, 1840, 388, 881},
	{3556, 9, 100, 1656, 141, 455},
	{3561, 9, 100, 1420, 48, 233},
	{3563, 8, 100, 1988, 85, 143},
	{3566, 1, 100, 1273, 214, 463},
	{3568, 9, 100, 1702, 335, 752},
	{3569, 9, 100, 1072, 30, 68},
	{3574, 9, 100, 1562, 129, 532},
	{3578, 9, 100, 1386, 27, 72},
	{3582, 9, 100, 1675, 43, 108},
	{3853, 9, 100, 1428, 236, 581},
	{3855, 9, 100, 1932, 126, 404},
	{3856, 9, 100, 1656, 42, 188},
	{3864, 9, 100, 1496, 166, 552},
	{3875, 8, 100, 2130, 243, 709},
	{3879, 2, 100, 1408, 285, 570},
	{4149, 9, 100, 1606, 261, 686},
	{4150, 9, 100, 1900, 189, 481},
	{4151, 9, 100, 2190, 281, 982},
	{4152, 9, 100, 2250, 57, 123},
	{4153, 9, 100, 1825, 57, 140},
	{4157, 6, 100, 1848, 126, 385},
	{4161, 9, 100, 1365, 50, 268},
	{4167, 9, 100, 1364, 46, 135},
	{4169, 9, 100, 2294, 150, 300},
	{4487, 9, 100, 2080, 350, 1030},
	{4494, 9, 100, 1836, 115, 289},
	{4497, 9, 100, 1407, 216, 616},
	{4501, 1, 100, 1680, 187, 560},
	{4502, 9, 100, 2310, 118, 624},
	{4503, 9, 100, 2010, 292, 804},
	{4506, 9, 100, 1876, 117, 448},
	{4507, 9, 100, 2040, 285, 872},
	{4509, 9, 100, 1540, 153, 495},
	{4514, 9, 100, 2079, 350, 968},
	{4516, 9, 100, 1518, 108, 510},
	{4522, 2, 100, 2117, 259, 896},
	{4825, 9, 100, 2070, 236, 716},
	{4826, 9, 100, 2220, 88, 559},
	{4827, 9, 100, 2002, 337, 985},
	{4829, 9, 100, 2133, 365, 1062},
	{4833, 1, 100, 1360, 135, 473},
	{4835, 9, 100, 1775, 35, 81},
	{4837, 7, 100, 2370, 236, 1011},
	{4839, 9, 100, 1587, 131, 551},
	{4840, 9, 100, 1771, 25, 106},
	{4841, 9, 100, 1500, 98, 299},
	{4849, 9, 100, 1704, 72, 367},
	{4851, 9, 100, 1700, 77, 216},
	{4852, 9, 100, 1768, 35, 283},
	{4854, 3, 100, 1349, 123, 374},
	{4859, 9, 100, 1896, 27, 126},
	{4879, 9, 100, 1650, 235, 585},
	{5258, 4, 100, 1656, 189, 611},
	{5260, 9, 100, 1800, 200, 582},
	{5261, 9, 100, 1633, 256, 795},
	{5263, 9, 100, 1273, 163, 446},
	{5265, 9, 100, 2250, 83, 355},
	{5268, 9, 100, 2000, 302, 936},
	{5271, 5, 100, 1800, 61, 219},
	{5273, 7, 100, 1694, 203, 568},
	{5278, 1, 100, 1824, 156, 364},
	{5281, 9, 100, 1972, 281, 738},
	{5282, 9, 100, 1650, 28, 157},
	{5294, 9, 100, 1562, 40, 126},
	{5641, 9, 100, 2464, 576, 1325},
	{5642, 9, 100, 2262, 25, 98},
	{5645, 9, 100, 2262, 71, 403},
	{5647, 8, 100, 2052, 70, 224},
	{5648, 9, 100, 1650, 80, 241},
	{5649, 9, 100, 1850, 31, 260},
	{5655, 5, 100, 1943, 166, 451},
	{5656, 9, 100, 1400, 75, 386},
	{5657, 9, 100, 1584, 203, 658},
	{5658, 8, 100, 1340, 218, 581},
	{5660, 9, 100, 1872, 256, 672},
	{5663, 1, 100, 1825, 203, 638},
	{5667, 7, 100, 1587, 190, 589},
	{5678, 5, 100, 2059, 235, 625},
	{5929, 1, 100, 1988, 187, 700},
	{5930, 9, 100, 2640, 165, 648},
	{5934, 4, 100, 1980, 226, 575},
	{5935, 6, 100, 1748, 244, 529},
	{5938, 3, 100, 1633, 97, 230},
	{5940, 1, 100, 1876, 235, 689},
	{5944, 9, 100, 2088, 53, 182},
	{5945, 9, 100, 1950, 122, 460},
	{5946, 1, 100, 1904, 124, 379},
	{5949, 8, 100, 2175, 242, 704},
	{5951, 4, 100, 2135, 274, 623},
	{5955, 9, 100, 1608, 156, 392},
	{5958, 9, 100, 1925, 43, 131},
	{5967, 2, 100, 1628, 185, 445},
	{6318, 9, 100, 2448, 223, 951},
	{6321, 9, 100, 2541, 188, 537},
	{6323, 9, 100, 1224, 94, 286},
	{6325, 9, 100, 1848, 110, 333},
	{6327, 9, 100, 1725, 93, 341},
	{6329, 9, 100, 2117, 241, 718},
	{6331, 7, 100, 1742, 94, 452},
	{6335, 9, 100, 1625, 78, 237},
	{6337, 9, 100, 1675, 81, 245},
	{6338, 9, 100, 1917, 229, 580},
	{6339, 8, 100, 2070, 70, 300},
	{6343, 9, 100, 1680, 52, 260},
	{6344, 9, 100, 2156, 135, 459},
	{6345, 7, 100, 1491, 131, 447},
	{6354, 9, 100, 1491, 127, 419},
	{6884, 9, 100, 2070, 200, 755},
	{6885, 9, 100, 1988, 39, 299},
	{6889, 9, 100, 1820, 119, 351},
	{6890, 9, 100, 2178, 105, 290},
	{6891, 9, 100, 1472, 71, 196},
	{6893, 2, 100, 1876, 321, 768},
	{6894, 8, 100, 1240, 162, 449},
	{6897, 5, 100, 1846, 210, 686},
	{6898, 9, 100, 1972, 123, 374},
	{6900, 5, 100, 2442, 320, 807},
	{6902, 4, 100, 2072, 70, 205},
	{6903, 8, 100, 2100, 239, 609},
	{6908, 8, 100, 1606, 187, 423},
	{6925, 1, 100, 1587, 108, 315},
	{6926, 8, 100, 1140, 87, 221},
	{6928, 6, 100, 2130, 303, 623},
}

// pl0012League holds the j18Eligible sums over that .plr: ΣORB, Σ(REB − ORB)
// and ΣMIN.
const (
	pl0012LeagueORB = 52571
	pl0012LeagueDRB = 105583
	pl0012LeagueMIN = 657280
)

// pl0012RatesIn is the part of a pl-0012 capture input this test reads: the
// two lineups by PID, each slot's rebound rating, and the two league terms.
type pl0012RatesIn struct {
	OffPids   []int     `json:"off_pids"`
	DefPids   []int     `json:"def_pids"`
	OffRating []float64 `json:"off_rating"`
	DefRating []float64 `json:"def_rating"`
	LeagueO   *float64  `json:"eng_6818"`
	LeagueD   *float64  `json:"eng_6848"`
}

// TestTracePinnedPl0012ReboundRates pins the inputs of the team rebound pick
// that the bundle builds. Each player's bundle DB8 and DC0, built the live way
// (firstPass, then the applyFirstPass copy ToBundle runs), must equal the
// rating the capture logged for that player on every record: DB8 when the
// player's team holds the offense, DC0 when it defends. The league ORB/48 and
// DRB/48 that computeLeagueRate48 builds must equal the two league terms on
// every record. The asserts are exact.
func TestTracePinnedPl0012ReboundRates(t *testing.T) {
	c := jsbtrace.MustLoad(t, "pl-0012.jsonl")
	if len(c.Records) == 0 {
		t.Fatal("capture holds no records")
	}

	lr := computeLeagueRate48([]PlrPlayer{{
		Name: "league", RealLifeGP: 1, RealLifeMIN: pl0012LeagueMIN,
		RealLifeORB: pl0012LeagueORB, RealLifeREB: pl0012LeagueORB + pl0012LeagueDRB,
		RealLifeFTA: 1,
	}})
	if lr == nil {
		t.Fatal("computeLeagueRate48 returned nil")
	}

	live := map[int]bundle.Player{}
	confs := map[int]bool{}
	for _, l := range pl0012SeasonLines {
		p := PlrPlayer{
			PID: l.pid, Confidence: l.conf, Conditioning: l.cond,
			RealLifeMIN: l.min, RealLifeORB: l.orb, RealLifeREB: l.reb,
		}
		bp := toBundlePlayer(p, PlbSlot{}, 0, nonMatchedLeagueParams{})
		// The season length feeds only DF8, which no rebound rate reads.
		fp, ok := firstPass(p, lr, 1)
		if !ok {
			t.Fatalf("pid %d: firstPass found no composites", l.pid)
		}
		applyFirstPass(&bp, fp)
		live[l.pid] = bp
		confs[l.conf] = true
	}
	if len(confs) < 5 {
		t.Fatalf("season lines cover %d Confidence values, want at least 5", len(confs))
	}

	seen := map[int]bool{}
	for i, raw := range c.Records {
		var in pl0012RatesIn
		if err := json.Unmarshal(raw.In, &in); err != nil {
			t.Fatalf("record %d: decode in: %v", i, err)
		}
		if len(in.OffPids) != 5 || len(in.DefPids) != 5 || len(in.OffRating) != 5 || len(in.DefRating) != 5 {
			t.Fatalf("record %d: capture in lacks a lineup PID or slot rating; port blocked", i)
		}
		if in.LeagueO == nil || in.LeagueD == nil {
			t.Fatalf("record %d: capture in lacks a league rebound term; port blocked", i)
		}
		if lr.ORB != *in.LeagueO || lr.DRB != *in.LeagueD {
			t.Fatalf("record %d: league ORB/48 %v, DRB/48 %v, capture %v, %v", i, lr.ORB, lr.DRB, *in.LeagueO, *in.LeagueD)
		}
		for s := 0; s < 5; s++ {
			off, ok := live[in.OffPids[s]]
			if !ok {
				t.Fatalf("record %d: offense pid %d has no season line", i, in.OffPids[s])
			}
			if !off.Composites || off.DB8 != in.OffRating[s] {
				t.Fatalf("record %d offense slot %d pid %d: DB8 %v, capture %v", i, s+1, off.PID, off.DB8, in.OffRating[s])
			}
			def, ok := live[in.DefPids[s]]
			if !ok {
				t.Fatalf("record %d: defense pid %d has no season line", i, in.DefPids[s])
			}
			if !def.Composites || def.DC0 != in.DefRating[s] {
				t.Fatalf("record %d defense slot %d pid %d: DC0 %v, capture %v", i, s+1, def.PID, def.DC0, in.DefRating[s])
			}
			seen[off.PID], seen[def.PID] = true, true
		}
	}
	if len(seen) != len(pl0012SeasonLines) {
		t.Fatalf("capture names %d players, season lines hold %d", len(seen), len(pl0012SeasonLines))
	}
}
