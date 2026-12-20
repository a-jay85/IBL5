package sim

// DrawSites maps each function that makes an RNG draw to the JSB address it
// ports. Keys are rng.NormalizeCaller forms (sim.selectRebounder or
// sim.(*gameState).maybeInjure, in quotes). A value is set only when the function's own
// doc comment holds exactly one FUN_xxxxxxxx token, and is "" otherwise.
// TestDrawSitesCoverEveryCallSite regenerates the key set from the AST and
// TestDrawSitesAddressesMatchDocComments pins each value to the doc comment.
var DrawSites = map[string]string{
	"sim.(*gameState).maybeInjure":         "",
	"sim.(*gameState).resolveInjury":       "FUN_005c6100",
	"sim.(*gameState).resolveTurnoverPath": "FUN_005c6100",
	"sim.ConditioningRoll":                 "FUN_00443d20",
	"sim.PlayoffConditioningRoll":          "FUN_004d8570",
	"sim.andOneMadeTwoRoll":                "FUN_005c6100",
	"sim.blockRollDraw":                    "FUN_005c6100",
	"sim.blockTextDraws":                   "FUN_005c6100",
	"sim.boardFocusFactor":                 "FUN_005c6100",
	"sim.bucket3Weight":                    "FUN_005c6100",
	"sim.dayStartScaledPass":               "FUN_005c6100",
	"sim.defensiveReboundTextDraws":        "FUN_005c6100",
	"sim.focusCoin":                        "FUN_005c6100",
	"sim.foulBucketWeightLeague":           "FUN_005c6100",
	"sim.freeThrowTextDraws":               "FUN_005c6100",
	"sim.homeGateFactor":                   "FUN_005c6100",
	"sim.injuryStatLossDraws":              "FUN_0057e1f0",
	"sim.madeShotTextDraw":                 "FUN_005c6100",
	"sim.offensiveReboundTextDraws":        "FUN_005c6100",
	"sim.playCallShotRoll":                 "FUN_004d8570",
	"sim.possessionTime":                   "FUN_005c6100",
	"sim.postGameTeamAmount":               "FUN_005c6100",
	"sim.practiceInjuryRoll":               "FUN_0057e510",
	"sim.priorHandlerRoll":                 "FUN_005c6100",
	"sim.randInt":                          "FUN_0047f5a0",
	"sim.reboundFollowRoll":                "FUN_005c6100",
	"sim.reboundRetentionRoll":             "FUN_005c6100",
	"sim.reboundTeamRollDraw":              "FUN_005c6100",
	"sim.rebounderSlot":                    "FUN_005c6100",
	"sim.selectBallHandler":                "FUN_005c6100",
	"sim.selectBallHandlerJSB":             "FUN_005c6100",
	"sim.selectDefender":                   "FUN_005c6100",
	"sim.selectOutcome":                    "FUN_005c6100",
	"sim.selectPassTarget":                 "FUN_005c6100",
	"sim.shootingFoulDraw":                 "FUN_005c6100",
	"sim.stealTextDraws":                   "FUN_005c6100",
	"sim.subSweepRoll":                     "FUN_005c6100",
	"sim.threePtFoulRoll":                  "FUN_005c6100",
	"sim.usageDominanceFlagsFor":           "FUN_005c6100",
}
