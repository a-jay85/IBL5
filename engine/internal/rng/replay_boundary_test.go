package rng_test

import (
	"testing"

	"github.com/a-jay85/IBL5/engine/internal/rng"
)

func TestReplayIntNZeroPanicsWithInvalidArgument(t *testing.T) {
	r, _ := rng.NewReplay([]int{5})
	defer func() {
		got := recover()
		if s, ok := got.(string); !ok || s != "invalid argument to IntN" {
			t.Fatalf("panic = %#v, want the string %q", got, "invalid argument to IntN")
		}
	}()
	r.IntN(0)
}

func TestNormalizeCallerLeadingSlashIsTrimmed(t *testing.T) {
	if got := rng.NormalizeCaller("/pkg.Fn"); got != "pkg.Fn" {
		t.Errorf("NormalizeCaller(%q) = %q, want %q", "/pkg.Fn", got, "pkg.Fn")
	}
}
