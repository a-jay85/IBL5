package main

import (
	"fmt"
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/offseason"
)

func TestJSBRoutinesCoverDrawSites(t *testing.T) {
	listed := make(map[string]bool)
	for i, r := range jsbRoutines {
		if r.start >= r.end {
			t.Errorf("row %d: start 0x%08x is not below end 0x%08x", i, r.start, r.end)
		}
		// Sorted rows that each start at or after the last end cannot overlap.
		if i > 0 && r.start < jsbRoutines[i-1].end {
			t.Errorf("row %d: 0x%08x starts before the row above ends", i, r.start)
		}
		listed[fmt.Sprintf("FUN_%08x", r.start)] = true
	}
	for caller, fn := range offseason.DrawSites {
		if !listed[fn] {
			t.Errorf("%s: %s has no row in jsbRoutines", caller, fn)
		}
	}
}

// The first group holds addresses taken from the recordings.
func TestRoutineAt(t *testing.T) {
	cases := []struct {
		addr int64
		want string
	}{
		{0x5a0333, "FUN_0059fea0"},
		{0x46759d, "FUN_00467260"},
		{0x46a15a, "FUN_00469f90"},
		{0x5dccf6, "FUN_005dcca0"},
		{0x414e90, "FUN_00414b10"},
		{0x463797, "FUN_00461b30"},
		{0x49897a, "FUN_00496e60"},
		{0x49930e, "FUN_00496e60"},
		{0x49b9b0, "FUN_00496e60"},
		{0x49ce61, "FUN_0049ce40"},

		{0x414b0f, "0x00414b0f"},
		{0x414b10, "FUN_00414b10"},
		{0x414f6f, "FUN_00414b10"},
		{0x414f70, "0x00414f70"},
		{0x469f8f, "FUN_00467260"},
		{0x469f90, "FUN_00469f90"},
		{0x7fffffff, "0x7fffffff"},
	}
	for _, c := range cases {
		if got := routineAt(c.addr); got != c.want {
			t.Errorf("routineAt(0x%x) = %s, want %s", c.addr, got, c.want)
		}
	}
}
