package offseason

// DrawSites maps each function that makes an RNG draw to the JSB address it
// ports. Keys are rng.NormalizeCaller forms. A value is the one FUN_xxxxxxxx
// token in the function's doc comment. TestDrawSitesCoverEveryCallSite checks
// the key set against the code and TestDrawSitesAddressesMatchDocComments
// checks each value against the doc comment.
var DrawSites = map[string]string{
	"offseason.devChangeRoll":     "FUN_00469f90",
	"offseason.devDirectionRoll":  "FUN_00469f90",
	"offseason.devLateRoll":       "FUN_00469f90",
	"offseason.devSpreadRoll":     "FUN_00469f90",
	"offseason.devWildGateRoll":   "FUN_00469f90",
	"offseason.devWildRoll":       "FUN_00469f90",
	"offseason.fewThreesRoll":     "FUN_00467260",
	"offseason.firstThreesRoll":   "FUN_00467260",
	"offseason.ftHighRoll":        "FUN_00467260",
	"offseason.ftLowRoll":         "FUN_00467260",
	"offseason.ftNoiseRoll":       "FUN_00467260",
	"offseason.gamesRoll":         "FUN_00467260",
	"offseason.groupDoubleRoll":   "FUN_00467260",
	"offseason.groupDownRoll":     "FUN_00467260",
	"offseason.groupUpRoll":       "FUN_00467260",
	"offseason.heightRoll":        "FUN_00467260",
	"offseason.lowThreeMakesRoll": "FUN_00467260",
	"offseason.lowThreesRoll":     "FUN_00467260",
	"offseason.midThreeMakesRoll": "FUN_00467260",
	"offseason.midThreesRoll":     "FUN_00467260",
	"offseason.minutesRoll":       "FUN_00467260",
	"offseason.missedThreesRoll":  "FUN_00467260",
	"offseason.peakRoll":          "FUN_00467260",
	"offseason.retireRoll":        "FUN_0059fea0",
	"offseason.slotGapRoll":       "FUN_00467260",
	"offseason.stealResetRoll":    "FUN_00467260",
	"offseason.teamPassRoll":      "FUN_005dcca0",
	"offseason.threeCapRoll":      "FUN_00467260",
	"offseason.threeNoiseRoll":    "FUN_00467260",
	"offseason.threePctFloorRoll": "FUN_00467260",
	"offseason.threePctHighRoll":  "FUN_00467260",
	"offseason.turnoverFloorRoll": "FUN_00467260",
	"offseason.turnoverResetRoll": "FUN_00467260",
	"offseason.twoPctHighRoll":    "FUN_00467260",
	"offseason.twoPctLowRoll":     "FUN_00467260",
	"offseason.valueDropRoll":     "FUN_00467260",
	"offseason.valueRiseRoll":     "FUN_00467260",
	"offseason.weightRoll":        "FUN_00467260",
}
