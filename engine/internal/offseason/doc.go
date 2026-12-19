// Package offseason ports the two JSB 5.60 menu actions that move a save from
// one season to the next: End Season (FUN_00594ba0) and Training Camp
// (FUN_00593eb0). Both take the .plr and .lge files as bytes and return new
// bytes. Every random draw JSB makes is made here too, in JSB's order.
//
// Each line below names a part of JSB this package does not carry over, or
// carries over from a stand-in value. The same tag marks the code.
//
//   - TODO(gap retire-decision): End Season makes the retirement rolls, but does not write the verdict to .ret. Camp reads that file when Files holds it.
//   - TODO(gap team-pass-fields): JSB skips a team when its money in .bud or a divisor is 0 (decompile 64502-64594). No known save byte holds the divisor, so games played stand in for it. With no .bud, payroll stands in for the money.
//   - TODO(gap season-end-rolls): the 96 new draft prospects live in a file Files does not hold. End Season rolls their peak ages, and Camp makes the next 96. Both make every draw and drop the players.
//   - TODO(gap team-rows): JSB rolls height and weight on some 608-byte team rows while it opens the file, and this port keeps the values it read. jsbreplay does not compare those two fields. See parseRoster and LoadRollsHeightWeight.
//   - TODO(gap camp-empty-blocks): JSB saves a junk turnover rating, -1270 or -740, for the empty slots 841 to 960. The port saves 99, and jsbreplay lists those ratings apart from the misses. In the one recorded Camp the number follows the games saved in the slot, but real saves after a Camp hold 99 there.
//
// Coaches need no tag: JSB reads their ratings from .fro only when individual
// coaches are on. IBL keeps them off, so the neutral 3 here is exact.
//
// backlog#2495 tracks retire-decision, and backlog#2497 the rest.
package offseason
