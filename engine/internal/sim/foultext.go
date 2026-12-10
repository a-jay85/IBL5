package sim

// foulCallText ports the routine JSB runs to write the play-by-play line for a
// called foul (parity row pl-0023). It draws nothing and changes no game state.
//
// Only a foulKind of 0 writes a line. The line names where the foul happened:
// an over-the-back foul wins, then a foul before the shot, else a foul away
// from the ball. When the fouling team's count is exactly 5, a second line
// says that team is now over the limit. Any other foulKind writes nothing.
//
// The two flags are char arguments that JSB compares to exactly 1, so callers
// pass true only for a flag equal to 1.
//
// This engine writes no play-by-play text yet, so nothing in the sim calls the
// port. It exists so the text stays pinned to the JSB capture.
func foulCallText(foulKind, teamFouls int, teamName string, beforeShot, overTheBack bool) string {
	if foulKind != 0 {
		return ""
	}
	var line string
	switch {
	case overTheBack:
		line = "Over the back foul.\n"
	case beforeShot:
		line = "Foul called before the shot.\n"
	default:
		line = "Foul called away from the ball.\n"
	}
	if teamFouls == 5 {
		line += teamName + " now over the limit.\n"
	}
	return line
}
