package main

import "fmt"

// jsbRoutine is the address range of one JSB routine: start up to, but not
// including, end.
type jsbRoutine struct{ start, end int64 }

// jsbRoutines holds the routines that take draws through a random-number wrapper
// in the offseason: every value in offseason.DrawSites, plus the routines that the
// End Season and Camp recordings of 2026-12-16 hit. The bounds come from
// parity/functions.json in the private jsb-native repo, which lists the start of
// every JSB routine. A routine ends where the next one starts, and that next
// routine is often not in this table, so each row carries its own end.
var jsbRoutines = []jsbRoutine{
	{0x00414b10, 0x00414f70},
	{0x0044e640, 0x0044e670},
	{0x00461b30, 0x00464120},
	{0x00467260, 0x00469f90},
	{0x00469f90, 0x0046a1c0},
	{0x00496e60, 0x0049c720},
	{0x0049ce40, 0x0049d000},
	{0x0057ce80, 0x0057d260},
	{0x0059fea0, 0x005a0510},
	{0x005dcca0, 0x005dcf90},
}

// routineAt names the routine that holds addr. An address in no listed routine
// comes back as the address itself, which no draw site can match.
func routineAt(addr int64) string {
	for _, r := range jsbRoutines {
		if addr >= r.start && addr < r.end {
			return fmt.Sprintf("FUN_%08x", r.start)
		}
	}
	return fmt.Sprintf("0x%08x", addr)
}
