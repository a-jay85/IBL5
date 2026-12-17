package offseason

// lastNameCount is how many names JSB's lnames.txt holds. A higher roll finds a
// blank line.
const lastNameCount = 2683

// sameName lists the line pairs of fnames.txt and lnames.txt that hold the same
// word. JSB compares the two names and rolls again when they match. The port
// needs only these line numbers, so the name files stay out of the repo.
var sameName = map[[2]int]bool{
	{8, 849}: true, {9, 298}: true, {17, 2636}: true, {18, 2333}: true, {19, 508}: true, {19, 2029}: true, {19, 2285}: true, {23, 499}: true,
	{23, 500}: true, {23, 2079}: true, {23, 2080}: true, {25, 651}: true, {25, 1614}: true, {31, 2536}: true, {34, 769}: true, {34, 770}: true,
	{34, 1418}: true, {34, 1750}: true, {36, 993}: true, {39, 636}: true, {41, 1058}: true, {42, 486}: true, {45, 1053}: true, {46, 1590}: true,
	{47, 1644}: true, {47, 1647}: true, {49, 565}: true, {56, 2256}: true, {57, 732}: true, {57, 1695}: true, {71, 1030}: true, {74, 345}: true,
	{77, 1321}: true, {83, 2398}: true, {84, 408}: true, {84, 1323}: true, {84, 1622}: true, {85, 933}: true, {86, 586}: true, {87, 762}: true,
	{95, 701}: true, {95, 702}: true, {98, 487}: true, {99, 486}: true, {100, 488}: true, {101, 820}: true, {109, 826}: true, {118, 508}: true,
	{118, 2029}: true, {118, 2285}: true, {124, 512}: true, {126, 641}: true, {141, 516}: true, {141, 862}: true, {141, 1830}: true, {141, 2204}: true,
	{141, 2602}: true, {142, 541}: true, {142, 1572}: true, {153, 1321}: true, {158, 47}: true, {158, 906}: true, {158, 2509}: true, {179, 2177}: true,
	{189, 1686}: true, {205, 568}: true, {205, 569}: true, {205, 1756}: true, {205, 2247}: true, {205, 2386}: true, {205, 2552}: true, {210, 92}: true,
	{217, 2451}: true, {217, 2456}: true, {239, 1582}: true, {241, 2291}: true, {249, 453}: true, {249, 1761}: true, {249, 1762}: true, {249, 2182}: true,
	{251, 1607}: true, {253, 1971}: true, {260, 599}: true, {270, 1215}: true, {285, 148}: true, {290, 108}: true, {290, 333}: true, {290, 1882}: true,
	{290, 2492}: true, {291, 77}: true, {291, 332}: true, {291, 2009}: true, {291, 2575}: true, {291, 2576}: true, {292, 276}: true, {292, 613}: true,
	{296, 214}: true, {296, 2171}: true, {296, 2172}: true, {300, 194}: true, {313, 1590}: true, {333, 795}: true, {333, 796}: true, {333, 1460}: true,
	{333, 1923}: true, {333, 2339}: true, {333, 2676}: true, {358, 2547}: true, {362, 1341}: true, {371, 194}: true, {372, 732}: true, {372, 1695}: true,
	{380, 214}: true, {380, 2171}: true, {380, 2172}: true, {401, 2333}: true, {404, 1364}: true, {406, 2256}: true, {408, 161}: true, {412, 1356}: true,
	{421, 797}: true, {428, 1379}: true, {429, 1381}: true, {432, 46}: true, {432, 751}: true, {432, 2300}: true, {432, 2477}: true, {441, 762}: true,
	{445, 763}: true, {445, 764}: true, {445, 1403}: true, {445, 2069}: true, {456, 2316}: true, {458, 1310}: true, {458, 2523}: true, {458, 2524}: true,
	{459, 2291}: true, {461, 292}: true, {468, 565}: true, {480, 728}: true, {480, 1359}: true, {508, 849}: true, {517, 298}: true, {532, 1053}: true,
	{534, 2636}: true, {537, 2333}: true, {538, 508}: true, {538, 2029}: true, {538, 2285}: true, {552, 2432}: true, {552, 2433}: true, {554, 1149}: true,
	{555, 499}: true, {555, 500}: true, {555, 2079}: true, {555, 2080}: true, {563, 651}: true, {563, 1614}: true, {578, 769}: true, {578, 770}: true,
	{578, 1418}: true, {578, 1750}: true, {582, 993}: true, {586, 345}: true, {601, 636}: true, {604, 486}: true, {607, 1058}: true, {613, 1590}: true,
	{625, 1644}: true, {625, 1647}: true, {627, 2536}: true, {634, 565}: true, {654, 732}: true, {654, 1695}: true, {656, 1705}: true, {657, 2256}: true,
	{674, 1321}: true, {693, 2291}: true, {695, 1030}: true, {703, 472}: true, {714, 2398}: true, {717, 933}: true, {719, 762}: true, {720, 408}: true,
	{720, 1323}: true, {720, 1622}: true, {722, 586}: true, {732, 68}: true, {732, 212}: true, {732, 638}: true, {732, 639}: true, {732, 640}: true,
	{732, 1286}: true, {732, 2296}: true, {732, 2392}: true, {734, 541}: true, {734, 1572}: true, {736, 701}: true, {736, 702}: true, {740, 75}: true,
	{740, 501}: true, {740, 1600}: true, {740, 1851}: true, {743, 767}: true, {743, 768}: true, {743, 1988}: true, {743, 2551}: true, {752, 342}: true,
	{753, 426}: true, {753, 1363}: true, {756, 1583}: true, {772, 46}: true, {772, 751}: true, {772, 2300}: true, {772, 2477}: true, {774, 276}: true,
	{774, 613}: true, {783, 1719}: true, {790, 722}: true, {790, 723}: true, {790, 2370}: true, {790, 2671}: true, {790, 2672}: true, {801, 641}: true,
	{806, 1}: true, {806, 76}: true, {806, 2324}: true, {817, 1347}: true, {823, 2678}: true, {824, 516}: true, {824, 862}: true, {824, 1830}: true,
	{824, 2204}: true, {824, 2602}: true, {829, 1532}: true, {834, 224}: true, {837, 2}: true, {837, 686}: true, {837, 2325}: true, {837, 2562}: true,
	{837, 2563}: true, {837, 2640}: true, {839, 249}: true, {842, 61}: true, {842, 625}: true, {842, 1703}: true, {846, 140}: true, {849, 2581}: true,
	{849, 2588}: true, {855, 1364}: true, {867, 373}: true, {867, 562}: true, {867, 1011}: true, {867, 1755}: true, {867, 2271}: true, {873, 2316}: true,
	{882, 369}: true, {882, 959}: true, {890, 2230}: true, {891, 207}: true, {891, 591}: true, {891, 592}: true, {891, 1120}: true, {892, 584}: true,
	{892, 1096}: true, {892, 2511}: true, {912, 616}: true, {912, 1262}: true, {912, 1626}: true, {913, 820}: true, {918, 1012}: true, {927, 2458}: true,
	{928, 715}: true, {932, 1582}: true, {943, 514}: true, {943, 850}: true, {953, 1996}: true, {956, 667}: true, {956, 1698}: true, {961, 27}: true,
	{961, 134}: true, {961, 579}: true, {961, 580}: true, {961, 1804}: true, {974, 45}: true, {974, 730}: true, {974, 1362}: true, {974, 1586}: true,
	{974, 1863}: true, {974, 2158}: true, {974, 2535}: true, {975, 425}: true, {975, 729}: true, {975, 1888}: true, {975, 1930}: true, {979, 963}: true,
	{979, 1726}: true, {980, 453}: true, {980, 1761}: true, {980, 1762}: true, {980, 2182}: true, {986, 844}: true, {992, 672}: true,
}
