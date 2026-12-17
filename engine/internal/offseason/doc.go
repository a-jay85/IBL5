// Package offseason ports the two JSB 5.60 menu actions that move a save from
// one season to the next: End Season (FUN_00594ba0) and Training Camp
// (FUN_00593eb0). Both take the .plr and .lge files as bytes and return new
// bytes. Every random draw JSB makes is made here too, in JSB's order.
//
// Each line below names a part of JSB this package does not carry over, or
// carries over from a stand-in value. The same tag marks the code.
//
//   - TODO(gap retire-decision): the retirement rolls are made, but the verdict goes to .ret, which Files does not hold.
//   - TODO(gap conditioning-days): a counter of 195 to 279 needs the day count from .sch to know whether JSB rolls, so it is an error. One above 279 can be saved up to 84 too high.
//   - TODO(gap team-pass-fields): the team pass gates on .frn money fields, so payroll and games played stand in for them.
//   - TODO(gap season-games): the league season length is read off the most games any player has played. A wrong length changes new stat lines, and can change how many draws turnoverFloor makes.
//   - TODO(gap develop-coach): coach ratings live in .fro, so every coach counts as the neutral 3.
//   - TODO(gap season-end-rolls): the peak ages of the 96 new draft prospects are rolled, but the prospects live in a file Files does not hold.
//   - TODO(gap team-rows): JSB rolls height and weight on some 608-byte team rows while it opens the file, and this port keeps the values it read. jsbreplay does not compare those two fields. See parseRoster and LoadRollsHeightWeight.
//   - TODO(gap camp-loop-a): Camp's rookie ratings pass makes no draw and is not ported.
//   - TODO(gap camp-fa-slots): JSB moves dropped players to slots above 960, and this port leaves them in place.
//   - TODO(gap camp-removal): Camp removes some players' lines, and the rule is not located.
//
// backlog#2495 tracks retire-decision, backlog#2496 camp-removal, and
// backlog#2497 the rest.
package offseason
