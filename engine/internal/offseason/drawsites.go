package offseason

// DrawSites maps each function that makes an RNG draw to the JSB address it
// ports. Keys are rng.NormalizeCaller forms. A value is the one FUN_xxxxxxxx
// token in the function's doc comment. TestDrawSitesCoverEveryCallSite checks
// the key set against the code and TestDrawSitesAddressesMatchDocComments
// checks each value against the doc comment.
var DrawSites = map[string]string{
	"offseason.retireRoll": "FUN_0059fea0",
}
